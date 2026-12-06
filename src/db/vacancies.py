"""Репозиторий обработанных вакансий: сохранение, фильтрация, пагинация, счётчики и статусы."""
import json
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.core.contacts import CONTACT_TYPES, contact_types
from src.core.errors import ERROR_CATEGORIES, classify_error_category

from .connection import db_session


def is_vacancy_processed(vacancy_id: str) -> bool:
    """Проверяет, была ли вакансия уже обработана ранее (проигнорирована или отправлена)."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT 1 FROM processed_vacancies WHERE id = ?", (vacancy_id,))
        row = cursor.fetchone()
        return row is not None

# Заглушки клиентов, когда зарплата не указана: в БД такие не пишем
_NO_SALARY = {"", "не указана", "не указано", "з/п не указана", "уровень дохода не указан"}


def clean_salary(value: Any) -> Optional[str]:
    """Зарплата строкой без лишних пробелов; None, если её нет."""
    text = " ".join(str(value or "").split())
    return None if text.lower() in _NO_SALARY else text


def save_vacancy(vacancy_id: str, title: str, company: str, status: str, 
                 match_score: int = None, analysis_reason: str = None, 
                 cover_letter: str = None, questions_data: str = None,
                 applied_resume_id: str = None, applied_resume_title: str = None,
                 scores_data: str = None,
                 analyzed_by_provider: str = None,
                 analyzed_by_model: str = None,
                 salary: str = None,
                 logo_url: str = None,
                 source: str = None,
                 contacts: str = None):
    """Сохраняет или обновляет информацию о вакансии в базе данных.

    Зарплата, логотип, источник и контакты, если не переданы, остаются от прошлой записи.
    """
    with db_session() as conn:
        cursor = conn.cursor()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cursor.execute("""
            INSERT OR REPLACE INTO processed_vacancies 
            (id, title, company, status, match_score, analysis_reason, cover_letter, questions_data, applied_resume_id, applied_resume_title, scores_data, analyzed_by_provider, analyzed_by_model, salary, logo_url, source, contacts, processed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    COALESCE(?, (SELECT salary FROM processed_vacancies WHERE id = ?)),
                    COALESCE(?, (SELECT logo_url FROM processed_vacancies WHERE id = ?)),
                    COALESCE(?, (SELECT source FROM processed_vacancies WHERE id = ?)),
                    COALESCE(?, (SELECT contacts FROM processed_vacancies WHERE id = ?)),
                    ?)
        """, (vacancy_id, title, company, status, match_score, analysis_reason, cover_letter, questions_data, applied_resume_id, applied_resume_title, scores_data, analyzed_by_provider, analyzed_by_model,
              clean_salary(salary), vacancy_id, logo_url or None, vacancy_id, source or None, vacancy_id, contacts or None, vacancy_id, now))
        conn.commit()

# Алиас для единообразия
save_processed_vacancy = save_vacancy

def get_all_processed():
    """Возвращает все записи из базы данных."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM processed_vacancies ORDER BY processed_at ASC")
        rows = cursor.fetchall()
        return rows

get_all_vacancies = get_all_processed

# Вакансии других площадок хранятся с префиксом id; без префикса — hh.ru
PLATFORM_ID_PREFIXES = {"habr": "habr_", "hirify": "hirify_", "telegram": "tg_"}


def vacancy_platform(vacancy_id: str) -> str:
    """Площадка вакансии по префиксу её id (без префикса — hh.ru)."""
    for platform, prefix in PLATFORM_ID_PREFIXES.items():
        if str(vacancy_id).startswith(prefix):
            return platform
    return "hh"


def _filter_clause(status: Optional[str] = None, platform: Optional[str] = None,
                   types: Optional[List[str]] = None, error_category: Optional[str] = None):
    """WHERE по статусу, площадке (platform=None — все площадки), типам контакта и категории ошибки."""
    conditions, params = [], []
    if types:
        conditions.append("(" + " OR ".join("contact_types(contacts, source) LIKE ?" for _ in types) + ")")
        params.extend(f"%,{t},%" for t in types)
    if error_category and error_category in ERROR_CATEGORIES:
        conditions.append("error_category(analysis_reason, match_score) = ?")
        params.append(error_category)
    if status == "matched":
        conditions.append("status IN ('new', 'needs_answers', 'deferred', 'applied', 'already_applied')")
    elif status == "unsent":
        conditions.append("status IN ('new', 'needs_answers', 'deferred')")
    elif status == "applied":
        conditions.append("status IN ('applied', 'already_applied')")
    elif status and status != "all":
        conditions.append("status = ?")
        params.append(status)
    if platform in PLATFORM_ID_PREFIXES:
        conditions.append("id LIKE ? ESCAPE '\\'")
        params.append(PLATFORM_ID_PREFIXES[platform].replace("_", "\\_") + "%")
    elif platform:
        for prefix in PLATFORM_ID_PREFIXES.values():
            conditions.append("id NOT LIKE ? ESCAPE '\\'")
            params.append(prefix.replace("_", "\\_") + "%")
    return (" WHERE " + " AND ".join(conditions)) if conditions else "", params


def get_processed_paginated(status: Optional[str] = None, limit: int = 20, offset: int = 0,
                            platform: Optional[str] = None, types: Optional[List[str]] = None,
                            error_category: Optional[str] = None):
    """Возвращает отфильтрованные вакансии порциями."""
    with db_session() as conn:
        cursor = conn.cursor()

        query = "SELECT id, title, company, status, match_score, analysis_reason, cover_letter, questions_data, applied_resume_id, applied_resume_title, processed_at, scores_data, analyzed_by_provider, analyzed_by_model, salary, logo_url, source, contacts FROM processed_vacancies"
        where, params = _filter_clause(status, platform, types, error_category)
        query += where

        # Отложенные — в конце неотправленных, чтобы не мешали разбирать новые
        query += " ORDER BY " + ("status = 'deferred', " if status == "unsent" else "") + "processed_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        cursor.execute(query, params)
        rows = cursor.fetchall()
        return rows

def get_processed_count(status: Optional[str] = None, platform: Optional[str] = None,
                        error_category: Optional[str] = None):
    """Возвращает количество вакансий по фильтру."""
    with db_session() as conn:
        cursor = conn.cursor()

        where, params = _filter_clause(status, platform, error_category=error_category)
        cursor.execute("SELECT COUNT(*) FROM processed_vacancies" + where, params)
        count = cursor.fetchone()[0]
        return count


def get_error_category_counts(platform: Optional[str] = None) -> Dict[str, int]:
    """Число вакансий со статусом failed по категориям ошибок."""
    with db_session() as conn:
        where, params = _filter_clause("failed", platform)
        rows = conn.execute("SELECT analysis_reason, match_score FROM processed_vacancies" + where, params).fetchall()
        counts = dict.fromkeys(ERROR_CATEGORIES, 0)
        for reason, score in rows:
            cat = classify_error_category(reason, score)
            counts[cat] += 1
        return {cat: n for cat, n in counts.items() if n}

def get_contact_type_counts(status: Optional[str] = None, platform: Optional[str] = None) -> Dict[str, int]:
    """Число вакансий по типам контакта при текущем статусе; вакансия с двумя контактами считается в обоих типах."""
    with db_session() as conn:
        where, params = _filter_clause(status, platform)
        rows = conn.execute("SELECT contacts, source FROM processed_vacancies" + where, params).fetchall()
        counts = dict.fromkeys(CONTACT_TYPES, 0)
        for contacts, source in rows:
            for kind in contact_types(contacts, source):
                counts[kind] += 1
        return {kind: n for kind, n in counts.items() if n}


def get_all_counts(platform: Optional[str] = None) -> dict:
    """Возвращает все счетчики одним быстрым агрегирующим запросом."""
    with db_session() as conn:
        cursor = conn.cursor()
        where, params = _filter_clause(platform=platform)
        cursor.execute("""
            SELECT 
                COUNT(*),
                SUM(CASE WHEN status IN ('new', 'needs_answers', 'deferred', 'applied', 'already_applied') THEN 1 ELSE 0 END),
                SUM(CASE WHEN status = 'needs_answers' THEN 1 ELSE 0 END),
                SUM(CASE WHEN status IN ('applied', 'already_applied') THEN 1 ELSE 0 END),
                SUM(CASE WHEN status = 'ignored' THEN 1 ELSE 0 END),
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END),
                SUM(CASE WHEN status IN ('new', 'needs_answers', 'deferred') THEN 1 ELSE 0 END),
                SUM(CASE WHEN status = 'rejected' THEN 1 ELSE 0 END)
            FROM processed_vacancies""" + where, params)
        row = cursor.fetchone()
        if not row:
            return {"total": 0, "matched": 0, "needs_answers": 0, "applied": 0, "ignored": 0, "failed": 0,
                    "unsent": 0, "rejected": 0}
        return {
            "total": row[0] or 0,
            "matched": row[1] or 0,
            "needs_answers": row[2] or 0,
            "applied": row[3] or 0,
            "ignored": row[4] or 0,
            "failed": row[5] or 0,
            "unsent": row[6] or 0,
            "rejected": row[7] or 0
        }


def update_vacancy_status(vacancy_id: str, status: str):
    """Обновляет статус вакансии."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE processed_vacancies SET status = ? WHERE id = ?", (status, vacancy_id))
        conn.commit()

def _merge_answers_into_questions(questions_data: Optional[str], answers: Dict[str, Any]) -> Optional[str]:
    """Переносит ответы пользователя {question_id|q_<idx>|текст вопроса: ответ} в JSON questions_data."""
    try:
        questions = json.loads(questions_data) if questions_data else []
    except (TypeError, ValueError):
        questions = []
    if not isinstance(questions, list):
        questions = []

    for idx, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        for key in (q.get("id"), f"q_{idx}", q.get("question_text") or q.get("text")):
            if key and key in answers:
                answer = str(answers[key] if answers[key] is not None else "").strip()
                if answer != (q.get("answer") or ""):
                    q["answer"] = answer
                    q["answered_by_user"] = True
                    q["requires_user_input"] = not answer
                break
    return json.dumps(questions, ensure_ascii=False) if questions else questions_data


def update_vacancy_contacts(vacancy_id: str, contacts: str) -> None:
    """Перезаписывает контакты рекрутера (JSON) у вакансии."""
    with db_session() as conn:
        conn.execute("UPDATE processed_vacancies SET contacts = ? WHERE id = ?", (contacts, vacancy_id))
        conn.commit()


def update_vacancy_user_data(vacancy_id: str, cover_letter: Optional[str] = None,
                             answers: Optional[Dict[str, Any]] = None, status: Optional[str] = None) -> bool:
    """Сохраняет правки пользователя (письмо, ответы на вопросы, статус) одной транзакцией.

    Возвращает False, если вакансии нет в БД.
    """
    with db_session() as conn:
        try:
            cursor = conn.cursor()
            # IMMEDIATE: читаем questions_data и пишем обратно без риска потерять параллельное обновление
            cursor.execute("BEGIN IMMEDIATE")
            cursor.execute("SELECT questions_data FROM processed_vacancies WHERE id = ?", (vacancy_id,))
            row = cursor.fetchone()
            if not row:
                conn.rollback()
                return False

            updates, params = [], []
            if cover_letter is not None:
                updates.append("cover_letter = ?")
                params.append(cover_letter)
            if answers:
                updates.append("questions_data = ?")
                params.append(_merge_answers_into_questions(row[0], answers))
            if status is not None:
                updates.append("status = ?")
                params.append(status)
            if updates:
                params.append(vacancy_id)
                cursor.execute(f"UPDATE processed_vacancies SET {', '.join(updates)} WHERE id = ?", params)
            conn.commit()
            return True
        except Exception:
            conn.rollback()
            raise

def get_vacancy(vacancy_id: str):
    """Возвращает одну запись о вакансии по ID."""
    with db_session() as conn:
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM processed_vacancies WHERE id = ?", (vacancy_id,))
        row = cursor.fetchone()
        return row
