import json
import logging
import re
import urllib.parse
import webbrowser
from pathlib import Path
from typing import List, Dict, Any, Optional
from fastapi import APIRouter, HTTPException, BackgroundTasks
from src.core.config import Config
from src.db import database
from src.clients.base import CaptchaRequiredError, SessionExpiredError, StopRequestedError
from src.clients.browser import BrowserBusyError
from src.clients.factory import PLATFORMS, create_client, get_platform, resume_config_key
from src.clients.habr import HabrCareerClient
from src.clients.hirify import APPLYABLE_SOURCES, HirifyClient, HirifyAuthError, HirifyLimitError
from src.clients.telegram import (
    ID_PREFIX as TG_ID_PREFIX,
    make_vacancy_id as make_tg_vacancy_id,
    merge_parsed_tg_post,
    parse_vacancy_id as parse_tg_vacancy_id,
)
from src.core.contacts import CONTACT_TYPES, contact_types, refresh_stored_contacts
from src.core.errors import ERROR_CATEGORIES, describe_vacancy_error
from src.clients.llm import LLMAnalyzer, QuotaExceededError
from src.pipeline.runner import load_candidate_resumes
from src.pipeline.processing import decide_and_apply, listing_info, prepare_telegram_vacancy
from src.pipeline import resume_tailor
from src.pipeline.resume_pdf import render_pdf
from src.api.state import (
    ApplyPayload,
    MarkAppliedPayload,
    OpenUrlPayload,
    TriagePayload,
    resume_save_dir,
    QuickApplyPayload,
    SaveDraftPayload,
    TailoredResumePayload,
    TailoredResumeTextPayload,
    run_in_clean_thread,
    ensure_ai_provider_configured,
    ensure_browser_available
)
import src.api.state as state

logger = logging.getLogger("VacanciesRoutes")
router = APIRouter(tags=["Vacancies"])

def _target_resume_id(preferred: str = None) -> str:
    target = preferred or database.get_config_value(resume_config_key()) or Config.HH_RESUME_ID
    return "" if target and target.startswith("your_") else target

def _match_threshold() -> int:
    value = database.get_config_value("match_threshold")
    return int(value) if value else Config.MATCH_THRESHOLD

def _is_dry_run() -> bool:
    value = database.get_config_value("dry_run")
    return value.lower() in ("true", "1", "yes") if value is not None else Config.DRY_RUN

RESUME_NOT_FOUND = "Резюме не найдено ни в профиле HH, ни локально. Выберите резюме в настройках."

def _require_resumes(hh_client, target_resume_id: str) -> List[Dict[str, Any]]:
    candidate_resumes = load_candidate_resumes(hh_client, target_resume_id)
    if not candidate_resumes:
        raise HTTPException(status_code=400, detail=RESUME_NOT_FOUND)
    return candidate_resumes

def extract_vacancy_id_from_url(url_or_id: str) -> str:
    """Извлекает ID вакансии из URL или сырой строки. Вакансии Хабр Карьеры получают префикс habr_, Telegram — tg_."""
    url_or_id = url_or_id.strip()
    import re
    habr = re.search(r'career\.habr\.com/vacancies/(\d+)', url_or_id)
    if habr:
        return f"{HabrCareerClient.ID_PREFIX}{habr.group(1)}"
    hirify = re.search(r'hirify\.me/jobs/(\d+)', url_or_id)
    if hirify:
        return f"{HirifyClient.ID_PREFIX}{hirify.group(1)}"
    tg = re.search(r'(?:t|telegram)\.me/(?:s/)?([a-zA-Z][a-zA-Z0-9_]{3,63})/(\d+)', url_or_id, re.I)
    if tg:
        return make_tg_vacancy_id(tg.group(1), int(tg.group(2)))
    if url_or_id.startswith((HabrCareerClient.ID_PREFIX, HirifyClient.ID_PREFIX, TG_ID_PREFIX)):
        return url_or_id
    if get_platform() == "habr" and url_or_id.isdigit():
        return f"{HabrCareerClient.ID_PREFIX}{url_or_id}"
    if get_platform() == "hirify" and url_or_id.isdigit():
        return f"{HirifyClient.ID_PREFIX}{url_or_id}"
    if url_or_id.isdigit():
        return url_or_id
    m = re.search(r'(?:vacancy/|vacancyId=)(\d+)', url_or_id)
    if m:
        return m.group(1)
    m2 = re.search(r'\b(\d{7,11})\b', url_or_id)
    if m2:
        return m2.group(1)
    return url_or_id

@router.get("/api/jobs")
def get_jobs(status: str = "all", limit: int = 50, offset: int = 0, contact_filter: str = "", error_filter: str = ""):
    """Возвращает список обработанных вакансий порциями и общие счётчики.

    contact_filter — типы контакта через запятую; error_filter — категория ошибки (llm/apply/session/resume/other).
    """
    limit = max(1, min(limit, 1000))
    offset = max(0, offset)
    platform = get_platform()
    type_keys = sorted({t.strip() for t in contact_filter.split(",") if t.strip() in CONTACT_TYPES})
    err_cat = error_filter.strip() if error_filter.strip() in ERROR_CATEGORIES else None
    rows = database.get_processed_paginated(status=status, limit=limit, offset=offset, platform=platform,
                                            types=type_keys, error_category=err_cat)
    jobs = []
    for r in rows:
        vid = r["id"]
        has_contacts = str(vid).startswith((HirifyClient.ID_PREFIX, TG_ID_PREFIX))
        item = {
            "id": vid,
            "title": r["title"],
            "company": r["company"],
            "status": r["status"],
            "match_score": r["match_score"],
            "reasoning": r["analysis_reason"],
            "cover_letter": r["cover_letter"],
            "questions_data": r["questions_data"],
            "applied_resume_id": r["applied_resume_id"],
            "applied_resume_title": r["applied_resume_title"],
            "processed_at": r["processed_at"] or "",
            "scores_data": r["scores_data"],
            "analyzed_by_provider": r["analyzed_by_provider"],
            "analyzed_by_model": r["analyzed_by_model"],
            "salary": r["salary"],
            "logo_url": r["logo_url"],
            "source": r["source"],
            "contacts": refresh_stored_contacts(r["contacts"], r["source"]) if has_contacts else r["contacts"],
            "contact_types": contact_types(r["contacts"], r["source"]) if has_contacts else []
        }
        if r["status"] == "failed":
            err_info = describe_vacancy_error(r["analysis_reason"], r["match_score"])
            item["error_category"] = err_info["category"]
            item["error_label"] = err_info["label"]
            item["error_summary"] = err_info["summary"]
            item["error_action"] = err_info["action"]
            item["error_action_label"] = err_info["action_label"]
        jobs.append(item)
        
    stats = database.get_all_counts(platform)
    result = {"jobs": jobs, "stats": stats}
    if platform in ("hirify", "telegram"):
        result["contact_counts"] = database.get_contact_type_counts(status, platform)
    if status == "failed":
        result["error_counts"] = database.get_error_category_counts(platform)
    return result

@router.get("/api/vacancies/{vacancy_id}/questions")
async def get_vacancy_questions(vacancy_id: str):
    """Извлекает вопросы работодателя со страницы вакансии и генерирует ИИ-ответы."""
    ensure_browser_available()
    def _fetch():
        hh_client = create_client()
        try:
            questions = hh_client.get_vacancy_questions(vacancy_id)
            if not questions:
                return {"questions": [], "answers": []}
                
            candidate_resumes = load_candidate_resumes(hh_client, _target_resume_id())
            resume_text = candidate_resumes[0]["text"] if candidate_resumes else ""
                
            details = hh_client.get_vacancy_details(vacancy_id) or {"title": "", "company": ""}
            
            analyzer = LLMAnalyzer()
            user_saved_answers = database.get_user_profile_answers()
            res = analyzer.answer_questions(resume_text, details, questions, user_saved_answers)
            
            return {
                "questions": questions,
                "answers": [a.model_dump() for a in res.answers],
                "all_confident": res.all_confident
            }
        finally:
            hh_client.stop()
            
    result = await run_in_clean_thread(_fetch)
    return result

@router.post("/api/apply")
def apply_vacancy(payload: ApplyPayload):
    """Ручной отклик на вакансию в браузере с вопросами и сопроводительным письмом."""
    ensure_browser_available()
    hh_client = create_client()
    try:
        success, err_msg = hh_client.apply_to_vacancy(
            vacancy_id=payload.vacancy_id,
            resume_title_or_id=payload.resume_id,
            cover_letter=payload.cover_letter,
            answers=payload.answers,
            dry_run=False
        )
    finally:
        hh_client.stop()
    
    if success:
        status = "already_applied" if err_msg == "ALREADY_APPLIED" else "applied"
    else:
        status = "failed"

    # Сохраняем письмо и ответы, которые реально ушли работодателю (или были подготовлены при ошибке)
    database.update_vacancy_user_data(
        payload.vacancy_id,
        cover_letter=payload.cover_letter,
        answers=payload.answers,
        status=status
    )
    
    if not success:
        raise HTTPException(status_code=400, detail=err_msg)
        
    return {"status": "ok", "vacancy_status": status}

@router.post("/api/vacancies/{vacancy_id}/reveal-contacts")
def reveal_vacancy_contacts(vacancy_id: str):
    """Раскрывает скрытый Hirify контакт рекрутера по клику пользователя и сохраняет его в БД."""
    if not vacancy_id.startswith(HirifyClient.ID_PREFIX):
        raise HTTPException(status_code=400, detail="Раскрытие контактов есть только у Hirify")
    if not database.get_vacancy(vacancy_id):
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    try:
        contacts = HirifyClient().reveal_contacts(vacancy_id)
    except HirifyAuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except HirifyLimitError as e:
        raise HTTPException(status_code=429, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    database.update_vacancy_contacts(vacancy_id, json.dumps(contacts, ensure_ascii=False))
    return {"status": "ok", "contacts": contacts}

@router.post("/api/vacancies/{vacancy_id}/mark-applied")
def mark_vacancy_applied(vacancy_id: str, payload: Optional[MarkAppliedPayload] = None):
    """Отмечает вакансию как отправленную вручную (по контактам рекрутера), сохраняя отредактированное письмо."""
    row = database.get_vacancy(vacancy_id)
    if not row:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    kwargs = {"status": "applied"}
    if payload and payload.cover_letter is not None:
        kwargs["cover_letter"] = payload.cover_letter.strip()
    database.update_vacancy_user_data(vacancy_id, **kwargs)
    return {"status": "ok", "vacancy_status": "applied"}

TRIAGE_STATUSES = {"defer": "deferred", "reject": "rejected", "restore": "new"}

@router.post("/api/vacancies/{vacancy_id}/triage")
def triage_vacancy(vacancy_id: str, payload: TriagePayload):
    """Ручная сортировка: отложить, отсеять или вернуть вакансию в неотправленные."""
    new_status = TRIAGE_STATUSES.get(payload.action)
    if not new_status:
        raise HTTPException(status_code=400, detail="Неизвестное действие")
    row = database.get_vacancy(vacancy_id)
    if not row:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    if row["status"] in ("applied", "already_applied"):
        raise HTTPException(status_code=400, detail="Отклик по этой вакансии уже отправлен")
    database.update_vacancy_user_data(vacancy_id, status=new_status)
    return {"status": "ok", "vacancy_status": new_status}

@router.post("/api/open-url")
def open_url(payload: OpenUrlPayload):
    """Открывает ссылку в системном браузере: window.open в окне pywebview не работает."""
    url = payload.url.strip()
    if urllib.parse.urlparse(url).scheme.lower() not in ("http", "https", "mailto", "tg"):
        raise HTTPException(status_code=400, detail="Недопустимая ссылка")
    if not webbrowser.open(url):
        raise HTTPException(status_code=500, detail="Не удалось открыть браузер")
    return {"status": "ok"}

@router.post("/api/quick-apply")
async def quick_apply(payload: QuickApplyPayload):
    """Быстрый ИИ-отклик по ссылке/ID вакансии."""
    vacancy_id = extract_vacancy_id_from_url(payload.url_or_id)
    vacancy_site = database.vacancy_platform(vacancy_id)
    is_valid_id = (
        parse_tg_vacancy_id(vacancy_id) is not None
        if vacancy_site == "telegram"
        else bool(vacancy_id and vacancy_id.removeprefix(database.PLATFORM_ID_PREFIXES.get(vacancy_site, "")).isdigit())
    )
    if not is_valid_id:
        raise HTTPException(status_code=400, detail="Некорректная ссылка или ID вакансии")
    if vacancy_site != get_platform():
        target = PLATFORMS[vacancy_site]["title"] if vacancy_site != "hh" else "hh.ru"
        raise HTTPException(status_code=400, detail=f"Это вакансия с другой площадки — переключитесь на {target}")
    ensure_ai_provider_configured()
    ensure_browser_available()

    def _do_quick_apply():
        hh_client = create_client()
        try:
            candidate_resumes = _require_resumes(hh_client, _target_resume_id(payload.resume_id))

            details = hh_client.get_vacancy_details(vacancy_id)
            if not details or not details.get("title"):
                raise HTTPException(status_code=404, detail=f"Вакансия {vacancy_id} не найдена или недоступна")

            threshold = _match_threshold()
            is_dry_run = _is_dry_run()

            analyzer = LLMAnalyzer()
            if vacancy_id.startswith(TG_ID_PREFIX):
                tg_parsed = analyzer.parse_telegram_post(
                    raw_text=details.get("description", ""),
                    extracted_contacts=details.get("contacts"),
                    html_links=details.get("html_links"),
                    channel_name=details.get("source_title", ""),
                )
                details = merge_parsed_tg_post(details, tg_parsed)

            title = details.get("title", "Без названия")
            company = details.get("company", "")

            try:
                analysis = analyzer.analyze_vacancy(resumes=candidate_resumes, vacancy=details, threshold=threshold)
            except Exception as e:
                logger.warning(f"LLM ошибка при быстром отклике ({e}). Используем базовое сопроводительное письмо.")
                analysis = analyzer._mock_analysis(details, match_threshold=threshold, resumes=candidate_resumes)

            cover_letter = (payload.cover_letter or "").strip() or analysis.cover_letter
            if not cover_letter or not cover_letter.strip():
                chosen_text = next((r.get("text", "") for r in candidate_resumes if r.get("id") == analysis.selected_resume_id), candidate_resumes[0].get("text", ""))
                cover_letter = analyzer.generate_cover_letter(chosen_text, details, resumes=candidate_resumes)
            postfix = (database.get_system_setting("cover_letter_postfix") or "").strip()
            if postfix and not cover_letter.endswith(postfix):
                cover_letter = f"{cover_letter.strip()}\n\n{postfix}"

            # В Dry Run отклик не уходит, поэтому неподходящую вакансию можно подготовить без подтверждения
            decision = decide_and_apply(
                hh_client, analyzer, vacancy_id, details, analysis, candidate_resumes,
                threshold=threshold,
                dry_run=is_dry_run,
                cover_letter=cover_letter,
                force=payload.force or is_dry_run,
                allow_local_resume=True
            )
            decision.save(vacancy_id, title, company, **listing_info(details))

            response = {
                "vacancy_id": vacancy_id,
                "title": title,
                "company": company,
                "match_score": analysis.match_score,
                "reasoning": analysis.reasoning,
                "cover_letter": decision.cover_letter,
                "questions_data": decision.question_answers,
                "applied_resume_id": decision.resume_id,
                "applied_resume_title": decision.resume_title,
                "scores_data": decision.scores,
                "source": details.get("source"),
                "source_title": details.get("source_title"),
                "can_apply": details.get("can_apply", True),
                "contacts": details.get("contacts"),
            }
            if decision.status == "ignored":
                # Не отправляем отклик на неподходящую вакансию без явного подтверждения пользователя
                return {
                    **response,
                    "status": "not_eligible",
                    "threshold": threshold,
                    "has_hard_blocker": analysis.has_hard_blocker,
                    "blocker_reason": analysis.blocker_reason,
                    "message": "Вакансия не прошла порог соответствия — отклик не отправлен."
                }
            if decision.status == "needs_answers":
                return {**response, "status": "needs_answers",
                        "message": f"ИИ выбрал резюме '{decision.resume_title}' и подготовил ответы, но некоторые требуют вашей проверки перед отправкой."}
            if decision.status == "new":
                if not details.get("can_apply", True):
                    src_title = details.get("source_title") or "этого источника"
                    return {**response, "status": "manual",
                            "message": f"Вакансия добавлена. Прямой отклик не поддерживается для источника {src_title} — свяжитесь с работодателем вручную по найденным контактам."}
                return {**response, "status": "dry_run",
                        "message": f"[Тестовый режим Dry Run] Отклик сформирован для резюме '{decision.resume_title}' и сохранен."}
            if decision.status == "failed":
                if decision.error:
                    raise HTTPException(status_code=400, detail=decision.error)
                raise HTTPException(status_code=502, detail=f"hh.ru не принял отклик: {decision.apply_error}")
            return {**response, "status": decision.status,
                    "message": f"Отклик с резюме '{decision.resume_title}' и ответы успешно отправлены работодателю!"}
        finally:
            hh_client.stop()

    try:
        return await run_in_clean_thread(_do_quick_apply)
    except (HTTPException, BrowserBusyError, CaptchaRequiredError, SessionExpiredError):
        raise
    except Exception as e:
        logger.error(f"Ошибка в quick_apply: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/api/reanalyze/{vacancy_id}")
async def reanalyze_vacancy(vacancy_id: str):
    """Повторный LLM-анализ вакансии, которая завершилась с ошибкой."""
    row = database.get_vacancy(vacancy_id)
    if not row:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    
    ensure_ai_provider_configured()
    ensure_browser_available()
    if not state.try_claim_pipeline():
        raise HTTPException(status_code=409, detail="Сканирование или переоценка уже запущены, подождите")
    
    def run_reanalyze():
        hh_client = create_client()
        try:
            state.update_pipeline(currently_processing={
                "id": vacancy_id,
                "title": row["title"] or "Переоценка...",
                "company": row["company"] or ""
            })
            candidate_resumes = _require_resumes(hh_client, _target_resume_id())

            vacancy_details = hh_client.get_vacancy_details(vacancy_id)
            if not vacancy_details or not vacancy_details.get("description"):
                logger.error(f"Не удалось получить детали вакансии {vacancy_id}")
                raise HTTPException(status_code=404, detail="Вакансия не найдена на hh.ru или недоступна")

            threshold = _match_threshold()
            analyzer = LLMAnalyzer()
            vacancy_details, tg_parsed, is_tg_vac = prepare_telegram_vacancy(analyzer, vacancy_id, vacancy_details)
            if not is_tg_vac:
                reason = f"[{getattr(tg_parsed, 'post_kind', 'other')}] {getattr(tg_parsed, 'non_vacancy_reason', '') or 'Пост не является вакансией'}"
                database.save_vacancy(
                    vacancy_id=vacancy_id, title=vacancy_details.get("title", row["title"] or "Пост Telegram"),
                    company=vacancy_details.get("company", row["company"] or ""),
                    status="ignored", match_score=0, analysis_reason=reason, cover_letter="",
                    **listing_info(vacancy_details)
                )
                return {"status": "ok", "new_status": "ignored", "score": 0, "resume": None}
            analysis = analyzer.analyze_vacancy(resumes=candidate_resumes, vacancy=vacancy_details, threshold=threshold)
            decision = decide_and_apply(
                hh_client, analyzer, vacancy_id, vacancy_details, analysis, candidate_resumes,
                threshold=threshold,
                dry_run=_is_dry_run()
            )
            decision.save(vacancy_id, vacancy_details.get("title", "Без названия"), vacancy_details.get("company", ""),
                          **listing_info(vacancy_details))
            logger.info(f"Переоценка вакансии {vacancy_id}: статус={decision.status}, score={analysis.match_score}, резюме={decision.resume_title}")
            return {"status": "ok", "new_status": decision.status, "score": analysis.match_score, "resume": decision.resume_title}
        finally:
            hh_client.stop()
            state.update_pipeline(currently_processing=None)

    try:
        return await run_in_clean_thread(run_reanalyze)
    except (HTTPException, BrowserBusyError, CaptchaRequiredError, SessionExpiredError):
        raise
    except QuotaExceededError as e:
        raise HTTPException(status_code=429, detail=f"Превышена квота запросов к ИИ: {e}")
    except Exception as e:
        logger.error(f"Ошибка при переоценке вакансии {vacancy_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        state.release_pipeline()

@router.post("/api/generate-cover-letter/{vacancy_id}")
async def generate_cover_letter_endpoint(vacancy_id: str):
    """Генерация персонализированного сопроводительного письма с ИИ для конкретной вакансии."""
    ensure_ai_provider_configured()
    ensure_browser_available()
    row = database.get_vacancy(vacancy_id)

    def _do_generate():
        hh_client = create_client()
        try:
            # По имени колонки: в БД, мигрированных со старых версий, порядок колонок другой
            applied_resume_id = row["applied_resume_id"] if row else None
            candidate_resumes = _require_resumes(hh_client, _target_resume_id(applied_resume_id))

            details = None
            try:
                details = hh_client.get_vacancy_details(vacancy_id)
            except Exception as e:
                logger.warning(f"Не удалось загрузить страницу вакансии {vacancy_id} через браузер: {e}")

            if not details or not details.get("title") or not details.get("description"):
                details = {
                    "title": (row["title"] if row else None) or "Вакансия",
                    "company": (row["company"] if row else None) or "",
                    "description": "",
                    "skills": []
                }

            chosen_resume = next((r for r in candidate_resumes if r.get("id") == applied_resume_id), candidate_resumes[0])
            chosen_resume_text = chosen_resume.get("text", "")

            analyzer = LLMAnalyzer()
            letter = analyzer.generate_cover_letter(chosen_resume_text, details, resumes=candidate_resumes)

            if row:
                database.update_vacancy_user_data(vacancy_id, cover_letter=letter)

            logger.info(f"Сопроводительное письмо для вакансии {vacancy_id} успешно сгенерировано ({len(letter)} симв.).")
            return {
                "status": "ok",
                "cover_letter": letter,
                "vacancy_id": vacancy_id
            }
        finally:
            hh_client.stop()

    try:
        return await run_in_clean_thread(_do_generate)
    except (HTTPException, BrowserBusyError, CaptchaRequiredError, SessionExpiredError):
        raise
    except QuotaExceededError as e:
        raise HTTPException(status_code=429, detail=f"Превышена квота запросов к ИИ: {e}")
    except Exception as e:
        logger.error(f"Ошибка при генерации сопроводительного письма для {vacancy_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e) or "Ошибка генерации письма")

def _tailored_payload(saved: Dict[str, Any]) -> Dict[str, Any]:
    data = saved["data"]
    return {
        "vacancy_id": saved["vacancy_id"],
        "markdown": saved["markdown"],
        "edited": saved["edited"],
        "base_resume_title": data.get("base_resume_title", ""),
        "applied": data.get("applied", []),
        "rejected": data.get("rejected", []),
        "coverage": data.get("coverage", []),
        "original_markdown": data.get("original_markdown", ""),
        "used_ai": data.get("used_ai", False),
        "provider": saved.get("provider"),
        "model": saved.get("model"),
        "created_at": saved.get("created_at"),
    }


def _require_external_vacancy(vacancy_id: str):
    """Подгонка резюме — для внешних источников Hirify и Telegram-каналов (где нет прямой анкеты площадки)."""
    row = database.get_vacancy(vacancy_id)
    if not row:
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    platform = get_platform()
    is_tg = platform == "telegram" or str(vacancy_id).startswith(TG_ID_PREFIX)
    is_external_hirify = platform == "hirify" and bool(row["source"]) and row["source"] not in APPLYABLE_SOURCES
    if not is_tg and not is_external_hirify:
        raise HTTPException(status_code=400, detail="Резюме под вакансию нужно только для внешних источников Hirify и Telegram")
    return row


@router.get("/api/vacancies/{vacancy_id}/tailored-resume")
def get_tailored_resume(vacancy_id: str):
    saved = database.get_tailored_resume(vacancy_id)
    if not saved:
        raise HTTPException(status_code=404, detail="Резюме под вакансию ещё не сгенерировано")
    return _tailored_payload(saved)


@router.post("/api/vacancies/{vacancy_id}/tailored-resume")
async def generate_tailored_resume(vacancy_id: str, payload: Optional[TailoredResumePayload] = None):
    """Правки существующего резюме под вакансию: ИИ предлагает, код проверяет и применяет."""
    row = _require_external_vacancy(vacancy_id)
    payload = payload or TailoredResumePayload()
    for a in payload.answers:
        if a.requirement.strip():
            database.save_resume_fact(a.requirement.strip(), a.question, a.answer.strip(), a.has_experience, a.where)
    # После ответов вопросы не повторяем, даже если модель придумает новые
    ask = not payload.answers and not payload.skip_questions
    force = payload.force or bool(payload.answers)

    def _do_generate():
        client = create_client()
        try:
            resume_id = _target_resume_id(row["applied_resume_id"])
            if hasattr(client, "get_resume"):
                try:
                    resume = client.get_resume(resume_id, full=True)
                except TypeError:
                    resume = client.get_resume(resume_id)
            else:
                resume = {}
            if not resume:
                fallback = load_candidate_resumes(client, resume_id)
                if fallback:
                    resume = {"title": fallback[0].get("title", "Резюме"), "skills": fallback[0].get("text", "")}
            if not resume:
                raise HTTPException(status_code=400, detail=RESUME_NOT_FOUND)
            doc = resume_tailor.build_document(resume)
            base_hash = resume_tailor.document_hash(doc)
            saved = database.get_tailored_resume(vacancy_id)
            if saved and not force and saved["base_hash"] == base_hash:
                return _tailored_payload(saved)

            details = client.get_vacancy_details(vacancy_id) or {}
            if not details.get("title"):
                details = {"title": row["title"], "company": row["company"], "description": "", "skills": []}

            ai = resume_tailor.tailor_with_ai(doc, details, LLMAnalyzer(), facts=database.get_resume_facts(), ask=ask)
            if ai and ai.get("questions"):
                blocks = next(s for s in doc["sections"] if s["id"] == "experience")["blocks"]
                return {"status": "questions", "questions": ai["questions"],
                        "blocks": [{"id": b["id"], "header": b["header"]} for b in blocks]}
            if ai:
                result, applied, rejected, provider, model = (ai["document"], ai["applied"], ai["rejected"],
                                                              ai["provider"], ai["model"])
                requirements = ai["requirements"]
            else:
                result, applied, rejected = resume_tailor.apply_edits(doc, resume_tailor.heuristic_edits(doc, details), details)
                provider = model = requirements = None
            data = {
                "base_resume_title": resume.get("title", ""),
                "applied": applied,
                "rejected": rejected,
                "coverage": resume_tailor.coverage(result, applied, details, requirements),
                "original_markdown": resume_tailor.render_markdown(doc),
                "used_ai": ai is not None,
                "document": result,
            }
            database.save_tailored_resume(vacancy_id, resume_id, base_hash, data,
                                          resume_tailor.render_markdown(result), provider, model)
            logger.info(f"Резюме под вакансию {vacancy_id}: принято правок {len(applied)}, отклонено {len(rejected)}.")
            return _tailored_payload(database.get_tailored_resume(vacancy_id))
        finally:
            client.stop()

    try:
        return await run_in_clean_thread(_do_generate)
    except (HTTPException, BrowserBusyError, CaptchaRequiredError, SessionExpiredError):
        raise
    except HirifyAuthError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        logger.error(f"Ошибка подгонки резюме под вакансию {vacancy_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e) or "Ошибка генерации резюме")


@router.get("/api/resume-facts")
def list_resume_facts():
    return {"facts": database.get_resume_facts()}


@router.delete("/api/resume-facts")
def delete_resume_fact(key: str):
    if not database.delete_resume_fact(key):
        raise HTTPException(status_code=404, detail="Ответ не найден")
    return {"status": "ok"}


@router.put("/api/vacancies/{vacancy_id}/tailored-resume")
def save_tailored_resume_text(vacancy_id: str, payload: TailoredResumeTextPayload):
    if not database.update_tailored_resume_markdown(vacancy_id, payload.markdown):
        raise HTTPException(status_code=404, detail="Резюме под вакансию ещё не сгенерировано")
    return {"status": "ok"}


def _resume_file_path(vacancy_id: str, suffix: str):
    """Сохранённое резюме под вакансию и путь файла в папке из настроек."""
    saved = database.get_tailored_resume(vacancy_id)
    if not saved:
        raise HTTPException(status_code=404, detail="Резюме под вакансию ещё не сгенерировано")
    row = database.get_vacancy(vacancy_id)
    vacancy_title = (row["title"] if row else "") or vacancy_id
    name = re.sub(r'[\\/:*?"<>|\n]+', " ", f"Резюме — {vacancy_title}").strip()[:120]
    folder = Path(resume_save_dir())
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Папка для резюме недоступна: {e}")
    return saved, folder / f"{name}.{suffix}", name


@router.post("/api/vacancies/{vacancy_id}/tailored-resume/pdf")
async def save_tailored_resume_pdf(vacancy_id: str):
    """Сохраняет текущее резюме под вакансию (с правками пользователя) в PDF в папку из настроек."""
    saved, path, name = _resume_file_path(vacancy_id, "pdf")
    try:
        await run_in_clean_thread(render_pdf, saved["markdown"], path, name)
    except Exception as e:
        logger.error(f"Не удалось сохранить PDF резюме {vacancy_id}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Не удалось сохранить PDF: {e}")
    return {"status": "ok", "path": str(path)}


@router.post("/api/vacancies/{vacancy_id}/tailored-resume/md")
def save_tailored_resume_md(vacancy_id: str):
    """Сохраняет текущее резюме под вакансию в Markdown в папку из настроек."""
    saved, path, _ = _resume_file_path(vacancy_id, "md")
    try:
        path.write_text(saved["markdown"], encoding="utf-8")
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"Не удалось сохранить файл: {e}")
    return {"status": "ok", "path": str(path)}


@router.post("/api/vacancies/{vacancy_id}/save-draft")
def save_vacancy_draft(vacancy_id: str, payload: SaveDraftPayload):
    """Сохраняет отредактированное пользователем сопроводительное письмо и ответы в БД как черновик."""
    if not database.update_vacancy_user_data(vacancy_id, cover_letter=payload.cover_letter, answers=payload.answers):
        raise HTTPException(status_code=404, detail="Вакансия не найдена")
    return {"status": "ok"}

@router.post("/api/reanalyze-all-failed")
def reanalyze_all_failed(background_tasks: BackgroundTasks, category: str = ""):
    """Повторный анализ вакансий с ошибками по очереди в фоне (опционально — только выбранной категории)."""
    ensure_ai_provider_configured()
    ensure_browser_available()
        
    # Берём снимок всех вакансий с ошибкой: повторно упавшие не попадут в этот же прогон второй раз
    # Только текущая площадка: вакансию другой площадки нечем переоценить
    platform = get_platform()
    err_cat = category.strip() if category.strip() in ERROR_CATEGORIES else None
    failed_count = database.get_processed_count("failed", platform, error_category=err_cat)
    failed_rows = database.get_processed_paginated(
        status="failed", limit=max(failed_count, 1), offset=0, platform=platform, error_category=err_cat
    )
    if not failed_rows:
        return {"status": "ok", "processed": 0, "message": "Нет вакансий со статусом Ошибка"}
    if not state.try_claim_pipeline():
        raise HTTPException(status_code=409, detail="Сканирование или переоценка уже запущены, подождите")
        
    def process_all_task(failed_rows):
        hh_client = create_client()
        
        stats = {
            "processed": 0,
            "matched": 0,
            "applied": 0,
            "ignored": 0,
            "failed": 0,
            "skipped": 0
        }
        stopped_by_user = False
        
        try:
            if hasattr(hh_client, "set_should_stop"):
                hh_client.set_should_stop(state.is_stop_requested)
            hh_client.start()
            candidate_resumes = load_candidate_resumes(hh_client, _target_resume_id(), should_stop=state.is_stop_requested)
            if not candidate_resumes:
                logger.error("Резюме не найдено при переоценке.")
                state.update_pipeline(last_error="Резюме не найдено при переоценке")
                return
                
            analyzer = LLMAnalyzer(should_stop=state.is_stop_requested)
            user_saved_answers = database.get_user_profile_answers()
            
            stop_status = None
            for row in failed_rows:
                if state.is_stop_requested():
                    logger.info("Переоценка ошибок остановлена по запросу пользователя.")
                    stopped_by_user = True
                    break
                vacancy_id = row["id"]
                try:
                    state.update_pipeline(currently_processing={
                        "id": vacancy_id,
                        "title": row["title"] or "Переоценка...",
                        "company": row["company"] or ""
                    })
                    
                    vacancy_details = hh_client.get_vacancy_details(vacancy_id)
                    if not vacancy_details or not vacancy_details.get("description"):
                        # Вакансия удалена или в архиве — оставляем статус ошибки, но показываем в итогах
                        logger.warning(f"Вакансия {vacancy_id} недоступна на hh.ru, пропускаем.")
                        stats["skipped"] += 1
                        continue
                    
                    if state.is_stop_requested():
                        logger.info("Переоценка ошибок остановлена перед анализом LLM.")
                        stopped_by_user = True
                        break

                    threshold = _match_threshold()
                    vacancy_details, tg_parsed, is_tg_vac = prepare_telegram_vacancy(analyzer, vacancy_id, vacancy_details)
                    if not is_tg_vac:
                        reason = f"[{getattr(tg_parsed, 'post_kind', 'other')}] {getattr(tg_parsed, 'non_vacancy_reason', '') or 'Пост не является вакансией'}"
                        database.save_vacancy(
                            vacancy_id=vacancy_id, title=vacancy_details.get("title", row["title"] or "Пост Telegram"),
                            company=vacancy_details.get("company", row["company"] or ""),
                            status="ignored", match_score=0, analysis_reason=reason, cover_letter="",
                            **listing_info(vacancy_details)
                        )
                        stats["ignored"] += 1
                        continue
                    analysis = analyzer.analyze_vacancy(
                        resumes=candidate_resumes,
                        vacancy=vacancy_details,
                        threshold=threshold
                    )
                    decision = decide_and_apply(
                        hh_client, analyzer, vacancy_id, vacancy_details, analysis, candidate_resumes,
                        threshold=threshold,
                        dry_run=_is_dry_run(),
                        user_saved_answers=user_saved_answers,
                        should_stop=state.is_stop_requested
                    )
                    if decision.stopped:
                        logger.info("Переоценка ошибок остановлена перед откликом.")
                        stopped_by_user = True
                        break
                    decision.save(vacancy_id, vacancy_details.get("title", "Без названия"), vacancy_details.get("company", ""),
                                  **listing_info(vacancy_details))

                    stats["processed"] += 1
                    if decision.is_eligible:
                        stats["matched"] += 1
                    if decision.status == "applied":
                        stats["applied"] += 1
                    elif decision.status == "ignored":
                        stats["ignored"] += 1
                    elif decision.status == "failed":
                        stats["failed"] += 1
                except StopRequestedError:
                    logger.info("Переоценка ошибок остановлена по запросу пользователя.")
                    stopped_by_user = True
                    break
                except QuotaExceededError as qe:
                    logger.error(f"Все ИИ-провайдеры недоступны при переоценке: {qe}")
                    state.update_pipeline(last_error=f"ИИ недоступен: {qe}. Переоценка остановлена.")
                    stop_status = "error"
                    stats["failed"] += 1
                    break
                except Exception as e:
                    stats["failed"] += 1
                    logger.error(f"Не удалось переоценить вакансию {vacancy_id}: {e}")
                    
            state.update_pipeline(
                last_run_stats=stats,
                last_status=stop_status or ("stopped" if stopped_by_user else "success"),
            )
        except Exception as outer_e:
            logger.error(f"Глобальная ошибка в фоновой переоценке: {outer_e}")
            state.update_pipeline(last_error=str(outer_e))
        finally:
            hh_client.stop()
            state.release_pipeline()

    background_tasks.add_task(process_all_task, failed_rows)
    return {"status": "started", "message": f"Запущена переоценка {len(failed_rows)} вакансий"}
