"""Репозиторий подогнанных резюме и сохранённых фактов кандидата."""
import json
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from .connection import db_session


def save_tailored_resume(vacancy_id: str, base_resume_id: str, base_hash: str, data: Dict[str, Any],
                         markdown: str, provider: Optional[str] = None, model: Optional[str] = None):
    """Сохраняет резюме, подогнанное под вакансию (перезаписывает прошлую версию)."""
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO tailored_resumes (vacancy_id, base_resume_id, base_hash, data_json, markdown, edited, provider, model, created_at) "
            "VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?)",
            (vacancy_id, base_resume_id or "", base_hash, json.dumps(data, ensure_ascii=False), markdown, provider, model,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()


def get_tailored_resume(vacancy_id: str) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM tailored_resumes WHERE vacancy_id = ?", (vacancy_id,)).fetchone()
        if not row:
            return None
        return {**dict(row), "data": json.loads(row["data_json"]), "edited": bool(row["edited"])}


def update_tailored_resume_markdown(vacancy_id: str, markdown: str) -> bool:
    """Ручные правки пользователя поверх сгенерированного текста."""
    with db_session() as conn:
        cursor = conn.execute("UPDATE tailored_resumes SET markdown = ?, edited = 1 WHERE vacancy_id = ?", (markdown, vacancy_id))
        conn.commit()
        return cursor.rowcount > 0


def resume_fact_key(requirement: str) -> str:
    return " ".join(str(requirement or "").casefold().split())


def get_resume_facts() -> List[Dict[str, Any]]:
    """Ответы кандидата на уточняющие вопросы при подгонке резюме: опыт, который был, но не указан."""
    with db_session() as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT * FROM resume_facts ORDER BY updated_at ASC").fetchall()
        return [{**dict(r), "has_experience": bool(r["has_experience"])} for r in rows]


def save_resume_fact(requirement: str, question: str, answer: str, has_experience: bool, where_id: str = ""):
    with db_session() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO resume_facts (key, requirement, question, answer, has_experience, where_id, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (resume_fact_key(requirement), requirement, question or "", answer or "", int(bool(has_experience)), where_id or "",
             datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        conn.commit()


def delete_resume_fact(key: str) -> bool:
    with db_session() as conn:
        cursor = conn.execute("DELETE FROM resume_facts WHERE key = ?", (key,))
        conn.commit()
        return cursor.rowcount > 0
