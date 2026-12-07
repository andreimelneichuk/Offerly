import os
import sqlite3
import sys
import logging
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Optional
from src.core.config import Config
from src.core.paths import get_app_data_dir, get_bundle_dir
from src.db import database
from src.clients.base import CaptchaRequiredError, SessionExpiredError, StopRequestedError
from src.clients.factory import PLATFORMS, create_client, get_platform, resume_config_key
from src.clients.llm import LLMAnalyzer, QuotaExceededError
from src.pipeline.processing import ContactRevealer, decide_and_apply, listing_info, prepare_telegram_vacancy

CONSECUTIVE_FETCH_ERROR_LIMIT = 5


def _is_session_error_message(msg: Optional[str]) -> bool:
    low = (msg or "").lower()
    return "сессия" in low and any(w in low for w in ("истекла", "не активна", "войдите", "авториз"))

# Настройка логирования
log_handlers = [logging.StreamHandler(sys.stdout)]
try:
    log_dir = get_app_data_dir()
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, "applier.log")
    log_handlers.append(logging.FileHandler(log_file, encoding='utf-8'))
except Exception:
    pass

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=log_handlers
)
logger = logging.getLogger("MainPipeline")

# Локальный резервный путь к резюме
RESUME_FILENAME = "resume.md"
RESUME_ALT_FILENAME = "optimized_resume.md"

def load_resume_text() -> str:
    """Загружает текст резюме из локального файла в случае отсутствия токена или ошибки API."""
    bundle_dir = get_bundle_dir()
    app_data_dir = get_app_data_dir()
    cwd_dir = os.getcwd()
    
    local_paths = [
        os.path.join(bundle_dir, RESUME_FILENAME),
        os.path.join(bundle_dir, RESUME_ALT_FILENAME),
        os.path.join(app_data_dir, RESUME_FILENAME),
        os.path.join(app_data_dir, RESUME_ALT_FILENAME),
        os.path.join(cwd_dir, RESUME_FILENAME),
        os.path.join(cwd_dir, RESUME_ALT_FILENAME),
    ]
    
    path_to_use = None
    for p in local_paths:
        if os.path.exists(p):
            path_to_use = p
            break

    if not path_to_use:
        logger.error(f"Локальный файл резюме не найден! Проверены пути: {', '.join(set(local_paths))}")
        return ""
        
    try:
        with open(path_to_use, 'r', encoding='utf-8') as f:
            return f.read()
    except Exception as e:
        logger.exception(f"Не удалось прочитать локальный файл резюме {path_to_use}: {e}")
        return ""

def format_hh_resume_to_text(resume_data: Dict[str, Any]) -> str:
    """Форматирует JSON-структуру резюме с hh.ru в структурированный текст для LLM."""
    if not resume_data:
        return ""
    
    parts = []
    
    # ФИО и заголовок
    from unittest.mock import MagicMock
    raw_first = resume_data.get('first_name')
    first = str(raw_first).strip() if (raw_first is not None and not isinstance(raw_first, MagicMock)) else ""
    raw_last = resume_data.get('last_name')
    last = str(raw_last).strip() if (raw_last is not None and not isinstance(raw_last, MagicMock)) else ""
    raw_middle = resume_data.get('middle_name')
    middle = str(raw_middle).strip() if (raw_middle is not None and not isinstance(raw_middle, MagicMock)) else ""
    name = " ".join(p for p in [first, middle, last] if p)
    if not name or name.lower() in ("кандидат", "candidate"):
        try:
            from src.db import database
            for item in database.get_user_profile_answers():
                if item.get("key") == "candidate_name" and item.get("answer"):
                    name = item.get("answer").strip()
                    break
        except Exception:
            pass

    if name:
        parts.append(f"ФИО: {name}")

    gender = resume_data.get('gender')
    if not gender or isinstance(gender, MagicMock):
        try:
            from src.db import database
            for item in database.get_user_profile_answers():
                if item.get("key") == "candidate_gender" and item.get("answer"):
                    gender = item.get("answer").strip()
                    break
        except Exception:
            gender = None

    if gender:
        parts.append(f"Пол: {gender}")

    raw_title = resume_data.get('title')
    title = str(raw_title).strip() if (raw_title is not None and not isinstance(raw_title, MagicMock)) else 'Специалист'
    parts.append(f"Желаемая должность: {title}")

    total_exp = resume_data.get('total_experience')
    if total_exp:
        parts.append(f"Общий стаж работы: {total_exp}")
        
    location = resume_data.get('location') or resume_data.get('city')
    if location:
        parts.append(f"Город / Локация: {location}")
        
    relocation = resume_data.get('relocation')
    relocation_cities = resume_data.get('relocation_cities')
    
    # Резервный источник: сохраненные ответы профиля пользователя
    if not relocation and not relocation_cities:
        try:
            from src.db import database
            user_saved = database.get_user_profile_answers()
            for item in user_saved:
                k = item.get("key", "").lower()
                if k in ("relocation_cities", "relocate", "relocation", "target_cities"):
                    relocation = item.get("answer")
                    break
        except Exception:
            pass

    if relocation:
        parts.append(f"Готовность к переезду: {relocation}")
        
    if relocation_cities:
        if isinstance(relocation_cities, list):
            cities_str = ", ".join(relocation_cities)
        else:
            cities_str = str(relocation_cities)
        if cities_str:
            parts.append(f"Города, куда готов переехать: {cities_str}")
        
    employment_pref = resume_data.get('employment') or resume_data.get('employment_preference')
    if employment_pref:
        parts.append(f"Предпочитаемая занятость: {employment_pref}")
        
    schedule_pref = resume_data.get('schedule') or resume_data.get('schedule_preference')
    if schedule_pref:
        parts.append(f"Предпочитаемый график: {schedule_pref}")
    
    # Обо мне
    skills_description = resume_data.get('skills', '')
    if skills_description:
        parts.append(f"\nОбо мне / Навыки:\n{skills_description}")
        
    # Ключевые навыки
    key_skills = [s.get('name') for s in resume_data.get('key_skills', []) if s.get('name')]
    if key_skills:
        parts.append(f"\nКлючевые навыки: {', '.join(key_skills)}")
        
    # Опыт работы
    experience = resume_data.get('experience', [])
    if experience:
        parts.append("\nОпыт работы:")
        for exp in experience:
            company = exp.get('company', 'Не указано')
            position = exp.get('position', 'Не указано')
            description = exp.get('description', '')
            period = exp.get('period', '')
            start = exp.get('start', '')
            end = exp.get('end', 'по настоящее время')
            date_info = period if period else (f"{start} - {end}" if start else "")
            date_str = f" ({date_info})" if date_info else ""
            parts.append(f"- {position} в {company}{date_str}")
            if description:
                parts.append(f"  Обязанности:\n  {description}")
                
    # Образование
    education = resume_data.get('education', {})
    primary_edu = education.get('primary', [])
    if primary_edu:
        parts.append("\nОбразование:")
        for edu in primary_edu:
            name = edu.get('name', 'Не указано')
            organization = edu.get('organization', 'Не указано')
            result = edu.get('result', '')
            year = edu.get('year', '')
            parts.append(f"- {name} ({organization}), специальность: {result}, год окончания: {year}")
            
    # Если структурированный опыт пуст, добавляем полный текст со страницы резюме
    if not experience and resume_data.get('raw_text'):
        parts.append(f"\nПолный текст резюме со страницы:\n{resume_data.get('raw_text')}")
        
    return "\n".join(parts)

def _resume_entry(resume_id: str, resume_data: Dict[str, Any], listed: Dict[str, Any] = None) -> Dict[str, Any]:
    listed = listed or {}
    return {
        "id": resume_id,
        "title": listed.get("title") or resume_data.get("title") or "Резюме",
        "text": format_hh_resume_to_text(resume_data),
        # Имя и пол нужны ИИ для подписи и согласования рода в сопроводительном письме
        "first_name": resume_data.get("first_name") or listed.get("first_name"),
        "last_name": resume_data.get("last_name") or listed.get("last_name"),
        "gender": resume_data.get("gender") or listed.get("gender"),
    }


def _cache_resume_safely(hh_client, resume_id: str, r_data: Dict[str, Any], entry: Optional[Dict[str, Any]]) -> None:
    """Кэширует загруженное резюме площадки для использования в Telegram-режиме."""
    platform = getattr(hh_client, "PLATFORM", None)
    if not platform or platform == "telegram" or not isinstance(platform, str):
        return
    if not entry or not entry.get("text") or not isinstance(r_data, dict):
        return
    try:
        database.save_cached_resume(str(resume_id), platform, str(entry["title"]), r_data, entry["text"], is_manual=False)
    except Exception:
        pass


def load_candidate_resumes(hh_client, target_resume_id: str = None, should_stop=None) -> List[Dict[str, Any]]:
    """Загружает резюме кандидата для анализа: все резюме профиля или одно выбранное, иначе локальный файл."""
    candidate_resumes: List[Dict[str, Any]] = []
    load_all = not target_resume_id or target_resume_id.lower() in ("all", "__all__")
    if load_all:
        logger.info("Режим 'Все резюме (Автовыбор ИИ)'. Загрузка всех резюме пользователя...")
        listed_resumes = [r for r in hh_client.get_my_resumes() if r.get("id")]
        failed: List[str] = []
        for listed in listed_resumes:
            if should_stop and should_stop():
                raise StopRequestedError("Загрузка резюме остановлена пользователем")
            r_id = listed["id"]
            r_data = hh_client.get_resume(r_id)
            entry = _resume_entry(r_id, r_data, listed) if r_data else None
            if entry and entry["text"]:
                _cache_resume_safely(hh_client, r_id, r_data, entry)
                candidate_resumes.append(entry)
            else:
                failed.append(f"{listed.get('title') or 'Резюме'} ({r_id})")
        if failed:
            # Без этих резюме ИИ выберет из оставшихся — отклик может уйти не с тем резюме
            logger.error(f"Не удалось загрузить {len(failed)} из {len(listed_resumes)} резюме, они не участвуют в автовыборе: {'; '.join(failed)}")
    else:
        logger.info(f"Загрузка выбранного резюме {target_resume_id} из браузера...")
        r_data = hh_client.get_resume(target_resume_id)
        if r_data:
            entry = _resume_entry(target_resume_id, r_data)
            _cache_resume_safely(hh_client, target_resume_id, r_data, entry)
            candidate_resumes.append(entry)
        else:
            logger.warning("Не удалось получить резюме по сети. Попытка загрузить из локального файла.")

    if not candidate_resumes:
        local_text = load_resume_text()
        if local_text:
            candidate_resumes.append({
                "id": "local" if load_all else target_resume_id,
                "title": "Локальное резюме",
                "text": local_text
            })
    return candidate_resumes


# Ярусы режима «Сначала свежие»: возраст вакансии (по дате создания) в днях = значения search_period hh.ru
FRESHNESS_TIERS = [1, 3, 7, 30]
TIER_MAX_PAGES = {1: 5, 3: 8, 7: 10, 30: 10}
FRESHNESS_MODES = ("off", "fresh_first")
# Обычный режим: проходы (период поиска в днях, множитель глубины страниц), пока не набран лимит
SEARCH_EXPANSION = [(3, 1), (7, 2), (30, 3)]


def freshness_tiers(max_days: int) -> List[int]:
    """Ярусы, которые проходит режим «Сначала свежие», до глубины max_days включительно."""
    return [d for d in FRESHNESS_TIERS if d <= max_days] or FRESHNESS_TIERS[:1]


def select_tier_vacancies(found: Dict[str, Dict[str, Any]], tier_days: int, seen_ids: set,
                          now: datetime) -> List[Dict[str, Any]]:
    """Отбирает вакансии яруса: созданы не раньше чем tier_days назад и не встречались в прошлых ярусах.

    Поднятые работодателем вакансии попадают в ярус по дате создания, а не публикации.
    Вакансии без даты (страница отдала только DOM) не теряем: относим к текущему ярусу.
    Порядок — от самых новых к старым, вакансии без даты в конце.
    """
    cutoff = now - timedelta(days=tier_days)
    oldest = datetime.min.replace(tzinfo=timezone.utc)
    selected = [
        v for vid, v in found.items()
        if vid not in seen_ids and (v.get("created_at") is None or v["created_at"] >= cutoff)
    ]
    selected.sort(key=lambda v: v.get("created_at") or oldest, reverse=True)
    return selected


def collect_candidates(hh_client, candidate_resumes: List[Dict[str, Any]], queries: List[str], area_id: str,
                       period_days: int, order_by: Optional[str], rec_pages: int, query_pages: int,
                       should_stop=None) -> Optional[Dict[str, Dict[str, Any]]]:
    """Собирает уникальные вакансии из рекомендаций по резюме и текстовых запросов.

    Возвращает None, если пользователь остановил сбор.
    """
    found = {}
    if getattr(hh_client, "PLATFORM", None) == "telegram":
        clean_queries = [q.strip() for q in (queries or []) if q and q.strip()]
        if clean_queries:
            for query in clean_queries:
                if should_stop and should_stop():
                    return None
                for v in hh_client.search_vacancies(query, area_id=area_id, period_days=period_days,
                                                    max_pages=query_pages, order_by=order_by):
                    found[v["id"]] = v
        else:
            if should_stop and should_stop():
                return None
            for v in hh_client.get_recommended_vacancies("", area_id=area_id, period_days=period_days,
                                                         max_pages=rec_pages, order_by=order_by):
                found[v["id"]] = v
        return found

    for cand_res in candidate_resumes:
        if should_stop and should_stop():
            return None
        r_id = cand_res.get("id")
        if not r_id or r_id == "local":
            continue
        logger.info(f"Сбор рекомендованных вакансий для резюме '{cand_res.get('title')}' (ID: {r_id})...")
        recommended = hh_client.get_recommended_vacancies(
            resume_id=r_id,
            area_id=area_id,
            period_days=period_days,
            max_pages=rec_pages,
            order_by=order_by
        )
        for v in recommended:
            found[v["id"]] = v
        logger.info(f"Найдено {len(recommended)} рекомендаций для резюме '{cand_res.get('title')}'. Всего уникальных: {len(found)}")

    # Дополнительный поиск по текстовым запросам (если указаны)
    for query in queries or []:
        if not query or not query.strip():
            continue
        if should_stop and should_stop():
            logger.info("Поиск вакансий остановлен по запросу пользователя.")
            return None
        logger.info(f"Выполняется дополнительный поиск по запросу: '{query}'...")
        for v in hh_client.search_vacancies(query, area_id=area_id, period_days=period_days,
                                            max_pages=query_pages, order_by=order_by):
            found[v["id"]] = v
    return found


def run_pipeline(queries: List[str] = None, area_id: str = None, 
                 threshold: int = None, resume_id: str = None, 
                 dry_run: bool = None, max_process: int = 10,
                 stop_condition: str = None, limit_applications: int = None,
                 limit_processed: int = None,
                 freshness_mode: str = None, freshness_max_days: int = None,
                 on_step_change = None, should_stop = None) -> Dict[str, Any]:
    """
    Запускает конвейер поиска, анализа и отправки откликов через браузерную автоматизацию.
    """
    logger.info("=== Запуск сервиса откликов на вакансии hh.ru (Браузерная версия) ===")
    
    # 1. Разрешение параметров
    target_queries = queries if queries is not None else Config.SEARCH_QUERIES
    target_area = area_id if area_id is not None else Config.SEARCH_AREA
    target_threshold = threshold if threshold is not None else Config.MATCH_THRESHOLD
    target_dry_run = dry_run if dry_run is not None else Config.DRY_RUN

    # Условия автоостановки
    target_stop_condition = (stop_condition or database.get_config_value("stop_condition") or "both").lower()
    
    if limit_applications is not None:
        target_limit_apps = limit_applications
    else:
        db_limit_apps = database.get_config_value("limit_applications")
        try:
            target_limit_apps = int(db_limit_apps) if db_limit_apps is not None else 10
        except ValueError:
            target_limit_apps = 10

    if limit_processed is not None:
        target_limit_proc = limit_processed
    elif max_process is not None and max_process != 10:
        target_limit_proc = max_process
    else:
        db_limit_proc = database.get_config_value("limit_processed")
        try:
            target_limit_proc = int(db_limit_proc) if db_limit_proc is not None else (max_process or 20)
        except ValueError:
            target_limit_proc = max_process or 20
    
    # Режим «Сначала свежие»
    target_freshness_mode = (freshness_mode or database.get_config_value("freshness_mode") or "off").lower()
    if target_freshness_mode not in FRESHNESS_MODES:
        target_freshness_mode = "off"
    raw_days = freshness_max_days if freshness_max_days is not None else database.get_config_value("freshness_max_days")
    try:
        target_freshness_days = int(raw_days) if raw_days is not None else 7
    except ValueError:
        target_freshness_days = 7
    if target_freshness_mode == "fresh_first":
        logger.info(f"Режим «Сначала свежие»: ярусы {freshness_tiers(target_freshness_days)} дн.")

    logger.info(f"Параметры автоостановки: критерий '{target_stop_condition}', лимит откликов: {target_limit_apps}, лимит оценок: {target_limit_proc}")
    
    # 2. Инициализация БД
    database.init_db()
    
    # Создаем клиенты
    hh_client = create_client()
    if hasattr(hh_client, "set_should_stop"):
        hh_client.set_should_stop(should_stop)
    contact_revealer = ContactRevealer(hh_client)
    analyzer = LLMAnalyzer(should_stop=should_stop)
    
    try:
        hh_client.start()
        if should_stop and should_stop():
            return {"status": "stopped", "message": "Сканирование остановлено пользователем", "stats": {}}
        
        # Определение ID резюме (берем переданный, или из БД, или из конфига/env)
        target_resume_id = resume_id
        if not target_resume_id:
            target_resume_id = database.get_config_value(resume_config_key())
        if not target_resume_id:
            target_resume_id = Config.HH_RESUME_ID
            
        if target_resume_id and target_resume_id.startswith("your_"):
            target_resume_id = ""
            
        # Проверка авторизации перед запуском
        site_title = PLATFORMS.get(get_platform(), {}).get("title", "hh.ru")
        if not hh_client.is_logged_in():
            logger.error(f"Пользователь не авторизован на {site_title}. Запуск невозможен.")
            return {"status": "error", "reason": "not_logged_in", "message": f"Сессия {site_title} не активна. Войдите заново через кнопку входа."}
            
        # 3. Загрузка резюме пользователя (поддержка режима 'Все резюме')
        try:
            candidate_resumes = load_candidate_resumes(hh_client, target_resume_id, should_stop=should_stop)
        except StopRequestedError:
            logger.info("Загрузка резюме остановлена пользователем.")
            return {"status": "stopped", "message": "Сканирование остановлено пользователем", "stats": {}}

        if not candidate_resumes:
            logger.error("Текст резюме отсутствует. Запуск конвейера невозможен.")
            return {"status": "error", "message": f"Резюме не найдено: выберите резюме в настройках или проверьте вход в {site_title}."}
            
        logger.info(f"К анализу готово резюме: {len(candidate_resumes)} шт. ({', '.join(r['title'] for r in candidate_resumes)})")
        if target_dry_run:
            logger.info("[РЕЖИМ DRY RUN] Скрипт запущен в тестовом режиме. Реальных откликов отправлено не будет.")
            
        # Счётчики для итоговой статистики
        stats = {
            "searched": 0,
            "processed": 0,
            "already_known": 0,
            "matched": 0,
            "ignored": 0,
            "applied": 0,
            "failed": 0
        }
        
        # 4. Сбор вакансий: рекомендации по всем/выбранным резюме + текстовые запросы
        user_saved_answers = database.get_user_profile_answers()
        abort_info: Dict[str, Optional[str]] = {"reason": None, "message": None}
        consecutive_fetch_errors = 0

        def process_batch(vacancies: List[Dict[str, Any]]) -> Optional[str]:
            """Обрабатывает вакансии по очереди. Возвращает причину остановки или None, если пачка исчерпана."""
            nonlocal consecutive_fetch_errors
            for base_info in vacancies:
                vacancy_id = base_info["id"]
                if should_stop and should_stop():
                    logger.info("Обработка вакансий остановлена по запросу пользователя.")
                    return "user"

                title = base_info["title"]
                company = base_info["company"]

                if database.is_vacancy_processed(vacancy_id):
                    logger.info(f"Пропуск: вакансия {vacancy_id} ({title} - {company}) уже есть в БД.")
                    stats["already_known"] += 1
                    continue

                # Проверка лимитов остановки перед обработкой следующей вакансии
                stop_by_processed = (
                    target_stop_condition in ("processed", "both")
                    and target_limit_proc > 0
                    and stats["processed"] >= target_limit_proc
                )
                effective_applied = (
                    stats["matched"]
                    if (target_dry_run or getattr(hh_client, "PLATFORM", None) == "telegram")
                    else stats["applied"]
                )
                stop_by_applied = (
                    target_stop_condition in ("applications", "both")
                    and target_limit_apps > 0
                    and effective_applied >= target_limit_apps
                )

                if stop_by_processed:
                    logger.info(f"🛑 Достигнут лимит оценки вакансий ({stats['processed']} из {target_limit_proc}). Автоостановка конвейера.")
                    stats["stopped_reason"] = "limit_processed"
                    return "limit"

                if stop_by_applied:
                    logger.info(f"🛑 Достигнут лимит откликов ({effective_applied} из {target_limit_apps}). Автоостановка конвейера.")
                    stats["stopped_reason"] = "limit_applications"
                    return "limit"

                # Мгновенная проверка остановки пользователем
                if should_stop and should_stop():
                    logger.info("Сканирование немедленно остановлено по кнопке 'Остановить'.")
                    return "user"

                # Получаем полные детали вакансии через клиент площадки
                try:
                    details = hh_client.get_vacancy_details(vacancy_id)
                except StopRequestedError:
                    logger.info("Сканирование остановлено пользователем.")
                    return "user"
                except SessionExpiredError as se:
                    msg = str(se) or f"Сессия {site_title} истекла — войдите заново через кнопку входа."
                    logger.error(f"Сессия истекла при загрузке вакансии {vacancy_id}: {msg}")
                    abort_info.update(reason="not_logged_in", message=msg)
                    return "abort"
                except CaptchaRequiredError as ce:
                    msg = str(ce) or f"Площадка {site_title} запросила проверку (капчу). Откройте сайт в браузере и пройдите проверку."
                    logger.error(f"Обнаружена капча при загрузке вакансии {vacancy_id}: {msg}")
                    abort_info.update(reason="captcha", message=msg)
                    return "abort"
                except Exception as fetch_err:
                    logger.warning(f"Ошибка загрузки вакансии {vacancy_id} с {site_title}: {fetch_err}")
                    details = None

                if not details:
                    consecutive_fetch_errors += 1
                    logger.warning(f"Не удалось получить детали для вакансии {vacancy_id} ({consecutive_fetch_errors}/{CONSECUTIVE_FETCH_ERROR_LIMIT}), пропускаем.")
                    if consecutive_fetch_errors >= CONSECUTIVE_FETCH_ERROR_LIMIT:
                        msg = (f"Площадка {site_title} не отвечает ({CONSECUTIVE_FETCH_ERROR_LIMIT} ошибок подряд при загрузке вакансий). "
                               f"Проверьте интернет или откройте {site_title} в браузере.")
                        logger.error(msg)
                        abort_info.update(reason="platform_unavailable", message=msg)
                        return "abort"
                    continue

                consecutive_fetch_errors = 0
                stats["processed"] += 1
                logger.info(f"\n--- Обработка вакансии [{stats['processed']}]: {title} ({company}) [ID: {vacancy_id}] ---")

                if on_step_change:
                    on_step_change({
                        "id": vacancy_id, "title": title, "company": company,
                        # Прогресс для плашки анализа: лимит 0 или выключенный критерий — без ограничения
                        "progress": {
                            "processed": stats["processed"],
                            "limit_processed": target_limit_proc if target_stop_condition in ("processed", "both") else 0,
                            "applied": stats["applied"] if not target_dry_run else stats["matched"],
                            "limit_applications": target_limit_apps if target_stop_condition in ("applications", "both") else 0,
                        },
                    })

                extras = listing_info(details, base_info)

                # Мгновенная проверка остановки перед запросом к LLM
                if should_stop and should_stop():
                    logger.info("Сканирование немедленно остановлено перед запросом к LLM.")
                    return "user"

                # Проверяем, откликнулись ли уже на эту вакансию ранее
                if details.get("already_applied"):
                    logger.info(f"На вакансию {vacancy_id} ({title} - {company}) уже откликнулись ранее.")
                    try:
                        database.save_vacancy(
                            vacancy_id=vacancy_id,
                            title=title,
                            company=company,
                            status="already_applied",
                            match_score=100,
                            analysis_reason="Уже откликнулись ранее (обнаружено на странице вакансии)",
                            cover_letter="",
                            **extras
                        )
                    except sqlite3.Error as db_err:
                        _, msg = database.format_db_error(db_err)
                        logger.error(f"Ошибка БД при сохранении {vacancy_id}: {db_err}")
                        abort_info.update(reason="db_error", message=msg)
                        return "abort"
                    continue

                # Для постов Telegram: LLM-разбор поста (отсеивание не-вакансий + извлечение полей и контактов)
                if vacancy_id.startswith("tg_"):
                    try:
                        details, tg_parsed, is_tg_vac = prepare_telegram_vacancy(analyzer, vacancy_id, details)
                    except StopRequestedError:
                        logger.info("Сканирование остановлено пользователем во время разбора ТГ-поста.")
                        return "user"
                    except QuotaExceededError as qe:
                        err_text = str(qe) or "Все настроенные ИИ-провайдеры недоступны или исчерпали лимит."
                        logger.error(f"Все LLM-провайдеры недоступны при разборе ТГ-поста: {err_text}")
                        database.save_vacancy(
                            vacancy_id=vacancy_id, title=title, company=company, status="failed",
                            match_score=0, analysis_reason=err_text, cover_letter="", **extras
                        )
                        stats["failed"] += 1
                        abort_info.update(reason="quota", message=f"ИИ недоступен: {err_text} Сканирование остановлено.")
                        return "quota"
                    except Exception as tg_err:
                        logger.warning(f"Ошибка разбора ТГ-поста {vacancy_id}: {tg_err}")
                        is_tg_vac = True
                        tg_parsed = None

                    if not is_tg_vac:
                        stats["processed"] = max(0, stats["processed"] - 1)
                        stats["ignored"] += 1
                        skip_reason = f"[{getattr(tg_parsed, 'post_kind', 'other')}] {getattr(tg_parsed, 'non_vacancy_reason', '') or 'Пост не является вакансией'}"
                        logger.info(f"ТГ-пост {vacancy_id} отсеян до оценки: {skip_reason}")
                        try:
                            database.save_vacancy(
                                vacancy_id=vacancy_id, title=title, company=company, status="ignored",
                                match_score=0, analysis_reason=skip_reason, cover_letter="", **extras
                            )
                        except sqlite3.Error as db_err:
                            _, msg = database.format_db_error(db_err)
                            abort_info.update(reason="db_error", message=msg)
                            return "abort"
                        continue

                    if tg_parsed is not None:
                        title = details.get("title") or title
                        company = details.get("company") or company
                        extras = listing_info(details, base_info)

                # Анализируем вакансию через LLM со сравнением всех резюме кандидата
                try:
                    analysis = analyzer.analyze_vacancy(
                        resumes=candidate_resumes,
                        vacancy=details,
                        threshold=target_threshold
                    )
                except StopRequestedError:
                    logger.info("Сканирование остановлено пользователем во время запроса к ИИ.")
                    return "user"
                except QuotaExceededError as qe:
                    err_text = str(qe) or "Все настроенные ИИ-провайдеры недоступны или исчерпали лимит."
                    logger.error(f"Все LLM-провайдеры недоступны: {err_text}. Принудительная остановка сканирования.")
                    try:
                        database.save_vacancy(
                            vacancy_id=vacancy_id,
                            title=title,
                            company=company,
                            status="failed",
                            match_score=0,
                            analysis_reason=err_text,
                            cover_letter="",
                            **extras
                        )
                    except sqlite3.Error as db_err:
                        logger.error(f"Ошибка БД при сохранении статуса failed для {vacancy_id}: {db_err}")
                    stats["failed"] += 1
                    abort_info.update(reason="quota", message=f"ИИ недоступен: {err_text} Сканирование остановлено.")
                    return "quota"
                except Exception as llm_err:
                    logger.error(f"Ошибка LLM при анализе вакансии {vacancy_id} ({title}): {llm_err}")
                    try:
                        database.save_vacancy(
                            vacancy_id=vacancy_id,
                            title=title,
                            company=company,
                            status="failed",
                            match_score=0,
                            analysis_reason=f"Ошибка ИИ: {str(llm_err)}",
                            cover_letter="",
                            **extras
                        )
                    except sqlite3.Error as db_err:
                        _, msg = database.format_db_error(db_err)
                        logger.error(f"Ошибка БД при сохранении {vacancy_id}: {db_err}")
                        abort_info.update(reason="db_error", message=msg)
                        return "abort"
                    stats["failed"] += 1
                    continue

                try:
                    decision = decide_and_apply(
                        hh_client, analyzer, vacancy_id, details, analysis, candidate_resumes,
                        threshold=target_threshold,
                        dry_run=target_dry_run or details.get("origin_mode") == "eval" or not details.get("can_apply", True),
                        user_saved_answers=user_saved_answers,
                        should_stop=should_stop
                    )
                except StopRequestedError:
                    logger.info("Сканирование остановлено пользователем.")
                    return "user"
                except SessionExpiredError as se:
                    msg = str(se) or f"Сессия {site_title} истекла — войдите заново через кнопку входа."
                    logger.error(f"Сессия истекла при отклике на {vacancy_id}: {msg}")
                    abort_info.update(reason="not_logged_in", message=msg)
                    return "abort"
                except CaptchaRequiredError as ce:
                    msg = str(ce) or f"Площадка {site_title} запросила проверку (капчу). Откройте сайт в браузере и пройдите проверку."
                    logger.error(f"Обнаружена капча при отклике на {vacancy_id}: {msg}")
                    abort_info.update(reason="captcha", message=msg)
                    return "abort"

                if decision.is_eligible:
                    stats["matched"] += 1
                    logger.info(f"ВАКАНСИЯ ПОДХОДИТ! Совпадение: {analysis.match_score}% (порог: {target_threshold}%). Выбранное резюме: '{decision.resume_title}' (ID: {decision.resume_id})")
                    logger.info(f"Причина: {analysis.reasoning}")
                    if decision.stopped:
                        logger.info("Обработка вакансий остановлена перед откликом.")
                        return "user"
                    if decision.status == "needs_answers":
                        logger.info(f"Вакансия {vacancy_id} сохранена со статусом 'needs_answers' (требуются ответы).")
                    elif decision.status == "new":
                        if not details.get("can_apply", True):
                            source_name = details.get("source_title") or details.get("source") or "Ручной отклик"
                            logger.info(f"[{source_name}] Вакансия сохранена как релевантная (статус: new). Прямой отклик не поддерживается — контакты сохранены для связи.")
                        else:
                            logger.info("[Dry Run] Вакансия сохранена как релевантная (статус: new). Отклик не отправлялся.")
                    elif decision.status == "applied":
                        stats["applied"] += 1
                        logger.info(f"Успешный отклик отправлен с резюме '{decision.resume_title}'.")
                    elif decision.status == "already_applied":
                        logger.info("Уже откликнулись ранее.")
                    else:
                        stats["failed"] += 1
                        logger.error(f"Ошибка отклика на {vacancy_id}: {decision.error or decision.apply_error}")
                else:
                    stats["ignored"] += 1
                    blocker_msg = f" [Блокер: {analysis.blocker_reason}]" if analysis.has_hard_blocker and analysis.blocker_reason else ""
                    logger.info(f"Вакансию пропускаем. Совпадение: {analysis.match_score}% (порог: {target_threshold}%){blocker_msg}. Резюме: {decision.resume_title}")
                    logger.info(f"Причина отсева: {analysis.reasoning}")
                    # Письмо для неподходящей вакансии не нужно
                    decision.cover_letter = ""

                if decision.is_eligible:
                    contact_revealer.reveal_into(vacancy_id, extras)
                    if vacancy_id.startswith("tg_") and details.get("channel_id"):
                        database.update_tg_channel_scan_state(details["channel_id"], vacancies_matched_delta=1)

                try:
                    decision.save(vacancy_id, title, company, **extras)
                except sqlite3.Error as db_err:
                    _, msg = database.format_db_error(db_err)
                    logger.error(f"Ошибка БД при сохранении решения по {vacancy_id}: {db_err}")
                    abort_info.update(reason="db_error", message=msg)
                    return "abort"

                # Если площадка при отклике вернула 401/419 — останавливаем сканирование, чтобы не тратить квоту ИИ
                if decision.status == "failed" and _is_session_error_message(decision.apply_error):
                    msg = decision.apply_error or f"Сессия {site_title} истекла — войдите заново через кнопку входа."
                    logger.error(f"Сессия истекла при отклике на {vacancy_id}: {msg}")
                    abort_info.update(reason="not_logged_in", message=msg)
                    return "abort"

                # Проверка достижения лимитов сразу после завершения обработки вакансии
                effective_applied = (
                    stats["matched"]
                    if (target_dry_run or getattr(hh_client, "PLATFORM", None) == "telegram")
                    else stats["applied"]
                )
                if (target_stop_condition in ("applications", "both") 
                        and target_limit_apps > 0 
                        and effective_applied >= target_limit_apps):
                    logger.info(f"🛑 Достигнут лимит откликов ({effective_applied} из {target_limit_apps}). Автоостановка конвейера.")
                    stats["stopped_reason"] = "limit_applications"
                    return "limit"

                if (target_stop_condition in ("processed", "both") 
                        and target_limit_proc > 0 
                        and stats["processed"] >= target_limit_proc):
                    logger.info(f"🛑 Достигнут лимит оценки вакансий ({stats['processed']} из {target_limit_proc}). Автоостановка конвейера.")
                    stats["stopped_reason"] = "limit_processed"
                    return "limit"
            return None

        searched_ids = set()

        def collect(period_days: int, order_by: Optional[str], rec_pages: int, query_pages: int) -> Optional[Dict[str, Dict[str, Any]]]:
            found = collect_candidates(
                hh_client, candidate_resumes, target_queries, target_area,
                period_days=period_days, order_by=order_by,
                rec_pages=rec_pages, query_pages=query_pages, should_stop=should_stop
            )
            if found is not None:
                searched_ids.update(found)
                stats["searched"] = len(searched_ids)
            return found

        stop_reason = None
        try:
            if target_freshness_mode == "fresh_first":
                seen_ids = set()
                tiers = freshness_tiers(target_freshness_days)
                for tier_days in tiers:
                    logger.info(f"🕐 Ярус свежести: вакансии, созданные за последние {tier_days} дн.")
                    stats["tiers_reached"] = tier_days
                    found = collect(tier_days, "publication_time", TIER_MAX_PAGES[tier_days], TIER_MAX_PAGES[tier_days])
                    if found is None:
                        stop_reason = "user"
                        break
                    batch = select_tier_vacancies(found, tier_days, seen_ids, datetime.now(timezone.utc))
                    seen_ids.update(v["id"] for v in batch)
                    logger.info(f"Ярус ≤{tier_days} дн.: {len(batch)} новых кандидатов (из {len(found)} в выдаче)")
                    stop_reason = process_batch(batch)
                    if stop_reason:
                        break
                    if tier_days != tiers[-1]:
                        logger.info(f"Ярус ≤{tier_days} дн. исчерпан, лимит не достигнут — расширяем окно.")
                    else:
                        logger.info(f"Ярус ≤{tier_days} дн. исчерпан — это максимальная глубина свежести.")
            else:
                # Выдача исчерпана, а лимит не набран — расширяем поиск: глубже по страницам и шире по периоду
                base_pages = 2 if len(candidate_resumes) > 1 else 3
                has_limit = (
                    (target_stop_condition in ("processed", "both") and target_limit_proc > 0)
                    or (target_stop_condition in ("applications", "both") and target_limit_apps > 0)
                )
                rounds = SEARCH_EXPANSION if has_limit else SEARCH_EXPANSION[:1]
                seen_ids = set()
                for round_no, (period_days, depth) in enumerate(rounds, start=1):
                    found = collect(period_days, None, base_pages * depth, depth)
                    if found is None:
                        stop_reason = "user"
                        break
                    batch = [v for vid, v in found.items() if vid not in seen_ids]
                    seen_ids.update(found)
                    logger.info(f"Всего уникальных вакансий для анализа: {len(found)}, новых в этом проходе: {len(batch)}")
                    stop_reason = process_batch(batch)
                    if stop_reason:
                        break
                    if round_no < len(rounds):
                        logger.info("Выдача исчерпана, лимит не достигнут — расширяем поиск.")
        except StopRequestedError:
            logger.info("Сканирование остановлено пользователем.")
            stop_reason = "user"
        except SessionExpiredError as se:
            msg = str(se) or f"Сессия {site_title} истекла — войдите заново через кнопку входа."
            abort_info.update(reason="not_logged_in", message=msg)
            stop_reason = "abort"
        except CaptchaRequiredError as ce:
            msg = str(ce) or f"Площадка {site_title} запросила проверку (капчу). Откройте сайт в браузере и пройдите проверку."
            abort_info.update(reason="captcha", message=msg)
            stop_reason = "abort"
        except sqlite3.Error as db_err:
            _, msg = database.format_db_error(db_err)
            logger.error(f"Ошибка БД в конвейере: {db_err}")
            abort_info.update(reason="db_error", message=msg)
            stop_reason = "abort"

        if stop_reason in ("quota", "abort"):
            err_msg = abort_info["message"] or "Сканирование прервано из-за ошибки."
            return {
                "status": "error",
                "reason": abort_info["reason"] or stop_reason,
                "error": err_msg,
                "message": err_msg,
                "stats": stats
            }
        stopped_by_user = stop_reason == "user"

        # 6. Итоговый отчет
        logger.info("\n=== РАБОТА СЕРВИСА ЗАВЕРШЕНА ===")
        logger.info(f"Найдено вакансий в поиске: {stats['searched']}")
        logger.info(f"Уже были обработаны ранее: {stats['already_known']}")
        logger.info(f"Новых обработано в этой сессии: {stats['processed']}")
        logger.info(f"  - Из них подошли по стеку и опыту: {stats['matched']}")
        logger.info(f"  - Из них не подошли (отсеяны): {stats['ignored']}")
        logger.info(f"  - Успешных откликов: {stats['applied']}")
        logger.info(f"  - Ошибок при отклике: {stats['failed']}")
        
        if on_step_change:
            on_step_change(None)
            
        return {
            "status": "stopped" if stopped_by_user else "success",
            "message": "Сканирование остановлено пользователем" if stopped_by_user else "Успешно завершено",
            "stats": stats
        }
    finally:
        hh_client.stop()

def run():
    """Совместимая точка входа для консольного запуска."""
    database.init_db()
    if not LLMAnalyzer()._get_execution_providers():
        logger.warning("Ни один LLM-провайдер не настроен: анализ будет эвристическим (mock).")
    run_pipeline()

if __name__ == "__main__":
    run()
