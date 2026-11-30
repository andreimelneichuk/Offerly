"""Репозиторий конфигурации приложения, системных настроек и FAQ-ответов пользователя."""
import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from .connection import db_session
from .defaults import DEFAULT_PROVIDERS, DEFAULT_SYSTEM_PROMPT


def get_user_profile_answers() -> list:
    """Возвращает список всех сохраненных профильных ответов."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT key, question_hint, answer, updated_at FROM user_profile_answers ORDER BY updated_at ASC")
        rows = cursor.fetchall()
        return [{"key": r[0], "question_hint": r[1], "answer": r[2], "updated_at": r[3]} for r in rows]

def set_user_profile_answer(key: str, question_hint: str, answer: str):
    """Сохраняет или обновляет профильный ответ."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO user_profile_answers (key, question_hint, answer, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
        """, (key, question_hint, answer))
        conn.commit()

def delete_user_profile_answer(key: str):
    """Удаляет профильный ответ."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM user_profile_answers WHERE key = ?", (key,))
        conn.commit()


def set_config_value(key: str, value: str):
    """Сохраняет или обновляет значение конфигурации (например, токены)."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO app_config (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """, (key, value))
        conn.commit()

def get_config_value(key: str) -> str:
    """Возвращает значение конфигурации по ключу."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM app_config WHERE key = ?", (key,))
        row = cursor.fetchone()
        return row[0] if row else None

def set_system_setting(key: str, value: str):
    """Сохраняет системную настройку (например, системный промпт)."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO system_settings (key, value, updated_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        """, (key, value))
        conn.commit()

def get_provider_order() -> List[str]:
    """ID всех провайдеров в порядке использования: первый — основной, дальше резервные.
    Провайдеры, которых нет в сохранённом порядке (новые, свои), идут в конце."""
    with db_session() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM providers_config ORDER BY is_custom ASC, id ASC").fetchall()]
        try:
            stored = json.loads(get_system_setting("provider_order", "[]") or "[]")
        except (TypeError, ValueError):
            stored = []
        default_rank = {p["id"]: i for i, p in enumerate(DEFAULT_PROVIDERS)}
        ordered = [pid for pid in dict.fromkeys(stored) if pid in ids]
        rest = sorted((pid for pid in ids if pid not in ordered), key=lambda pid: (default_rank.get(pid, len(default_rank)), pid))
        return ordered + rest

def set_provider_order(order: List[str]) -> List[str]:
    """Сохраняет порядок провайдеров; неизвестные id отбрасываются, пропущенные добавляются в конец."""
    set_system_setting("provider_order", json.dumps([str(pid).strip().lower() for pid in order or []]))
    normalized = get_provider_order()
    set_system_setting("provider_order", json.dumps(normalized))
    return normalized

def get_primary_provider() -> str:
    """ID основного LLM-провайдера — первого в порядке использования."""
    order = get_provider_order()
    return order[0] if order else "gemini"

def set_primary_provider(provider_id: str) -> List[str]:
    """Делает провайдера основным, перемещая его в начало порядка."""
    pid = (provider_id or "").strip().lower()
    return set_provider_order([pid] + [p for p in get_provider_order() if p != pid])

def get_system_setting(key: str, default: Optional[str] = None) -> Optional[str]:
    """Возвращает системную настройку по ключу или дефолтное значение."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT value FROM system_settings WHERE key = ?", (key,))
        row = cursor.fetchone()
        if row and row[0] is not None:
            return row[0]
        return default

def get_all_system_settings() -> dict:
    """Возвращает словарь всех системных настроек."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT key, value FROM system_settings")
        rows = cursor.fetchall()
        settings = {r[0]: r[1] for r in rows}
        if "system_prompt" not in settings or not settings["system_prompt"]:
            settings["system_prompt"] = DEFAULT_SYSTEM_PROMPT
        if "fallback_enabled" not in settings:
            settings["fallback_enabled"] = "true"
        if "temperature" not in settings:
            settings["temperature"] = "0.2"
        return settings

def reset_system_prompt_to_default() -> str:
    """Сбрасывает системный промпт к эталонному значению."""
    set_system_setting("system_prompt", DEFAULT_SYSTEM_PROMPT)
    return DEFAULT_SYSTEM_PROMPT
