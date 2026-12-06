"""
Общий шаг обработки вакансии после LLM-анализа: проверка порога → вопросы работодателя → отклик.

Используется пайплайном, быстрым откликом и переоценкой, чтобы правила принятия решения
(порог, блокеры, уверенность ответов, dry run) были одинаковыми во всех сценариях.
"""
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from src.clients.hirify import HirifyClient, HirifyPremiumVacancy
from src.clients.telegram import ID_PREFIX as TG_ID_PREFIX, merge_parsed_tg_post
from src.core.contacts import contact_types
from src.db import database

logger = logging.getLogger("VacancyProcessing")

# Ответ ИИ ниже этой уверенности требует подтверждения пользователем
QUESTION_CONFIDENCE_THRESHOLD = 85


@dataclass
class VacancyDecision:
    status: str  # new | needs_answers | applied | already_applied | ignored | failed
    analysis: Any
    is_eligible: bool
    resume_id: Optional[str]
    resume_title: Optional[str]
    cover_letter: str
    question_answers: List[Dict[str, Any]] = field(default_factory=list)
    # Причина отказа, которая сохраняется в БД вместо обоснования ИИ
    error: Optional[str] = None
    # Ответ площадки при неудачном отклике (в БД пишется перед обоснованием анализа)
    apply_error: Optional[str] = None
    # Пользователь нажал «Стоп» до отклика — решение не принято и не должно сохраняться
    stopped: bool = False

    @property
    def questions_data(self) -> Optional[str]:
        return json.dumps(self.question_answers, ensure_ascii=False) if self.question_answers else None

    @property
    def scores(self) -> Optional[Dict[str, Any]]:
        if not self.analysis.scores:
            return None
        scores = self.analysis.scores.model_dump()
        scores["has_hard_blocker"] = self.analysis.has_hard_blocker
        scores["blocker_reason"] = self.analysis.blocker_reason
        return scores

    def _reason_with_apply_error(self) -> str:
        reasoning = self.analysis.reasoning or ""
        if not self.apply_error:
            return reasoning
        return f"Отклик не отправлен — {self.apply_error}\n\n{reasoning}".strip()

    def save(self, vacancy_id: str, title: str, company: str, salary: Optional[str] = None,
             logo_url: Optional[str] = None, source: Optional[str] = None, contacts: Optional[str] = None):
        scores = self.scores
        database.save_vacancy(
            vacancy_id=vacancy_id,
            title=title,
            company=company,
            status=self.status,
            match_score=self.analysis.match_score,
            analysis_reason=self.error or self._reason_with_apply_error(),
            cover_letter=self.cover_letter,
            questions_data=self.questions_data,
            applied_resume_id=self.resume_id,
            applied_resume_title=self.resume_title,
            scores_data=json.dumps(scores, ensure_ascii=False) if scores else None,
            analyzed_by_provider=getattr(self.analysis, "analyzed_by_provider", None),
            analyzed_by_model=getattr(self.analysis, "analyzed_by_model", None),
            salary=salary,
            logo_url=logo_url,
            source=source,
            contacts=contacts
        )


class ContactRevealer:
    """Раскрывает при сканировании бесплатные контакты Hirify; лимит не тратит, после ошибки больше не пытается."""

    def __init__(self, client):
        self.client = client
        self.blocked = False

    def reveal_into(self, vacancy_id: str, listing: Dict[str, Optional[str]]) -> None:
        """Подменяет контакты в данных для списка раскрытыми. Без успеха вакансия остаётся «Контакт скрыт»."""
        if self.blocked or not vacancy_id.startswith(HirifyClient.ID_PREFIX):
            return
        if contact_types(listing.get("contacts"), listing.get("source")) != ["hidden"]:
            return
        try:
            contacts = self.client.reveal_contacts(vacancy_id, allow_premium=False)
        except HirifyPremiumVacancy:
            return
        except (RuntimeError, ValueError, requests.RequestException) as e:
            self.blocked = True
            logger.warning(f"Раскрытие контактов Hirify остановлено до конца сканирования: {e}")
            return
        listing["contacts"] = json.dumps(contacts, ensure_ascii=False)


def listing_info(details: Dict[str, Any], base_info: Optional[Dict[str, Any]] = None) -> Dict[str, Optional[str]]:
    """Зарплата, логотип, источник и контакты для списка: со страницы вакансии, иначе из карточки выдачи."""
    base_info = base_info or {}
    contacts_val = (details or {}).get("contacts") or base_info.get("contacts")
    if isinstance(contacts_val, (dict, list)):
        contacts_str = json.dumps(contacts_val, ensure_ascii=False)
    else:
        contacts_str = str(contacts_val) if contacts_val else None

    info: Dict[str, Optional[str]] = {
        "salary": database.clean_salary((details or {}).get("salary")) or database.clean_salary(base_info.get("salary")),
        "logo_url": (details or {}).get("logo_url") or base_info.get("logo_url"),
    }
    src = (details or {}).get("source") or base_info.get("source")
    if src is not None:
        info["source"] = src
    if contacts_str is not None:
        info["contacts"] = contacts_str
    return info


def is_eligible(analysis, threshold: int) -> bool:
    """Вакансия проходит: нет блокирующего фактора и совпадение не ниже порога."""
    return (not analysis.has_hard_blocker) and (analysis.match_score >= threshold)


def choose_resume(analysis, candidate_resumes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Резюме, выбранное ИИ, или первое из кандидатов."""
    fallback = candidate_resumes[0] if candidate_resumes else {"id": None, "title": "Резюме", "text": ""}
    resume_id = analysis.selected_resume_id or fallback.get("id")
    chosen = next((r for r in candidate_resumes if r.get("id") == resume_id), fallback)
    return {
        "id": resume_id,
        "title": analysis.selected_resume_title or chosen.get("title") or "Резюме",
        "text": chosen.get("text", "")
    }


def prepare_telegram_vacancy(
    analyzer,
    vacancy_id: str,
    details: Dict[str, Any],
) -> Tuple[Dict[str, Any], Optional[Any], bool]:
    """Для постов Telegram запускает LLM-разбор: выделяет поля вакансии и проверяет каналы отклика.

    Возвращает (обогащённый details, результат parse_telegram_post, is_vacancy).
    Для других площадок сразу возвращает (details, None, True).
    """
    if not str(vacancy_id or "").startswith(TG_ID_PREFIX):
        return details, None, True
    if analyzer is None or not hasattr(analyzer, "parse_telegram_post"):
        return details, None, True
    parsed = analyzer.parse_telegram_post(
        raw_text=details.get("description", ""),
        extracted_contacts=details.get("contacts"),
        html_links=details.get("html_links"),
        channel_name=details.get("source_title", ""),
    )
    if not getattr(parsed, "is_vacancy", True):
        return details, parsed, False
    return merge_parsed_tg_post(details, parsed), parsed, True


def decide_and_apply(
    hh_client,
    analyzer,
    vacancy_id: str,
    details: Dict[str, Any],
    analysis,
    candidate_resumes: List[Dict[str, Any]],
    *,
    threshold: int,
    dry_run: bool,
    user_saved_answers: Optional[List[Dict[str, Any]]] = None,
    cover_letter: Optional[str] = None,
    force: bool = False,
    allow_local_resume: bool = False,
    should_stop: Optional[Callable[[], bool]] = None,
) -> VacancyDecision:
    """Принимает решение по проанализированной вакансии и при необходимости отправляет отклик.

    cover_letter — письмо, заданное пользователем (иначе берётся письмо из анализа).
    force — обработать вакансию как подходящую, даже если она не прошла порог.
    allow_local_resume — разрешить отклик без резюме из профиля HH (hh.ru выберет резюме по умолчанию);
    автоматические сценарии так не делают, чтобы не откликаться неподходящим резюме.
    """
    resume = choose_resume(analysis, candidate_resumes)
    decision = VacancyDecision(
        status="ignored",
        analysis=analysis,
        is_eligible=is_eligible(analysis, threshold),
        resume_id=resume["id"],
        resume_title=resume["title"],
        cover_letter=(cover_letter if cover_letter is not None else analysis.cover_letter) or "",
    )

    if not decision.is_eligible and not force:
        return decision

    # При принудительном отклике (force=True) или если анализ не вернул письмо — догенерируем его до отправки
    if cover_letter is None and not decision.cover_letter.strip() and analyzer is not None and hasattr(analyzer, "generate_cover_letter"):
        try:
            generated = analyzer.generate_cover_letter(resume["text"], details, resumes=candidate_resumes)
            if isinstance(generated, str) and generated.strip():
                decision.cover_letter = generated.strip()
        except Exception as gen_err:
            logger.warning(f"Не удалось догенерировать сопроводительное письмо для {vacancy_id}: {gen_err}")

    if should_stop and should_stop():
        decision.stopped = True
        return decision

    # can_apply вычисляет клиент площадки; вакансия без прямого отклика остаётся для ручной связи
    if not details.get("can_apply", True):
        decision.status = "new"
        return decision

    answers_dict = None
    needs_user_answers = False
    questions = hh_client.get_vacancy_questions(vacancy_id)
    if questions and isinstance(questions, list):
        logger.info(f"Обнаружено {len(questions)} вопросов от работодателя. Генерация ответов через ИИ...")
        if user_saved_answers is None:
            user_saved_answers = database.get_user_profile_answers()
        q_res = analyzer.answer_questions(resume["text"], details, questions, user_saved_answers)
        decision.question_answers = [a.model_dump() for a in q_res.answers]
        answers_dict = {a.id: a.answer for a in q_res.answers}
        needs_user_answers = (not q_res.all_confident) or any(
            a.requires_user_input or a.confidence < QUESTION_CONFIDENCE_THRESHOLD for a in q_res.answers
        )

    if needs_user_answers:
        decision.status = "needs_answers"
    elif dry_run:
        decision.status = "new"
    elif not allow_local_resume and (not decision.resume_id or decision.resume_id == "local"):
        decision.status = "failed"
        decision.error = "Резюме не найдено в профиле HH для отклика"
    else:
        success, err_msg = hh_client.apply_to_vacancy(
            vacancy_id=vacancy_id,
            resume_title_or_id=decision.resume_id,
            cover_letter=decision.cover_letter,
            answers=answers_dict,
            dry_run=False
        )
        if success:
            decision.status = "already_applied" if err_msg == "ALREADY_APPLIED" else "applied"
        else:
            decision.status = "failed"
            decision.apply_error = err_msg or "неизвестная ошибка"
    return decision
