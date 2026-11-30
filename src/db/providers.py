"""Репозиторий конфигурации LLM-провайдеров и каталога моделей."""
import json
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from .connection import db_session
from .defaults import (
    _parse_keys_field,
    is_dead_model,
    mask_api_key,
    resolve_masked_keys,
)
from .settings import get_provider_order, set_primary_provider, set_provider_order


def prune_provider_models(provider: str, keep_ids: List[str]) -> int:
    """Удаляет из каталога модели провайдера, которых нет в актуальном списке API."""
    keep = [k for k in keep_ids if k]
    if not keep:
        return 0
    with db_session() as conn:
        cur = conn.execute(
            f"DELETE FROM provider_models WHERE provider = ? AND model_id NOT IN ({','.join('?' * len(keep))})",
            (provider, *keep)
        )
        conn.commit()
        removed = cur.rowcount
        return removed

def save_provider_models(provider: str, models: List[Dict[str, Any]]) -> int:
    """Сохраняет или обновляет список моделей для указанного провайдера в БД."""
    if not models:
        return 0
    with db_session() as conn:
        cursor = conn.cursor()
        saved_count = 0
        for m in models:
            model_id = m.get("id") or m.get("model_id")
            if not model_id:
                continue
            record_id = f"{provider}:{model_id}"
            display_name = m.get("name") or m.get("display_name") or model_id
            desc = m.get("description", "")
            cw_val = m.get("context_window") or m.get("context_length") or 0
            if isinstance(cw_val, str):
                cw_str = cw_val.lower().strip()
                if cw_str.endswith("k"):
                    try:
                        context_window = int(float(cw_str[:-1]) * 1000)
                    except Exception:
                        context_window = 0
                elif cw_str.endswith("m"):
                    try:
                        context_window = int(float(cw_str[:-1]) * 1000000)
                    except Exception:
                        context_window = 0
                else:
                    try:
                        context_window = int(cw_str)
                    except Exception:
                        context_window = 0
            else:
                try:
                    context_window = int(cw_val)
                except Exception:
                    context_window = 0

            is_free = 1 if m.get("is_free") else 0
            is_default = 1 if m.get("is_default") else 0
            cursor.execute("""
                INSERT INTO provider_models (id, provider, model_id, display_name, description, context_window, is_free, is_default, last_synced)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(id) DO UPDATE SET
                    display_name=excluded.display_name,
                    description=excluded.description,
                    context_window=excluded.context_window,
                    is_free=excluded.is_free,
                    is_default=excluded.is_default,
                    last_synced=CURRENT_TIMESTAMP
            """, (record_id, provider, model_id, display_name, desc, context_window, is_free, is_default))
            saved_count += 1
        conn.commit()
        return saved_count

def get_provider_models(provider: Optional[str] = None, is_free_only: bool = False, free_only: bool = False) -> List[Dict[str, Any]]:
    """Возвращает сохраненные модели из БД с возможностью фильтрации."""
    with db_session() as conn:
        cursor = conn.cursor()
        query = "SELECT provider, model_id, display_name, description, context_window, is_free, is_default, last_synced FROM provider_models"
        params = []
        conditions = []
        if provider and provider != "all":
            conditions.append("provider = ?")
            params.append(provider)
        if is_free_only or free_only:
            conditions.append("is_free = 1")
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY is_default DESC, is_free DESC, display_name ASC"
        cursor.execute(query, tuple(params))
        rows = cursor.fetchall()
        return [
            {
                "provider": r[0],
                "id": r[1],
                "model_id": r[1],
                "name": r[2],
                "display_name": r[2],
                "description": r[3],
                "context_window": r[4],
                "is_free": bool(r[5]),
                "is_default": bool(r[6]),
                "last_synced": r[7]
            }
            for r in rows
        ]

def set_active_provider_model(provider: str, model_id: str):
    """Устанавливает активную модель провайдера (providers_config) и флаг is_default в каталоге."""
    norm_id = "gemini" if provider == "google" else provider
    # Также обновляем флаг is_default в таблице provider_models и active_model в providers_config
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("UPDATE provider_models SET is_default = 0 WHERE provider = ?", (norm_id,))
        cursor.execute("UPDATE provider_models SET is_default = 1 WHERE provider = ? AND model_id = ?", (norm_id, model_id))
        cursor.execute("UPDATE providers_config SET active_model = ? WHERE id = ?", (model_id, norm_id))
        conn.commit()


def get_all_providers_config() -> List[Dict[str, Any]]:
    """Возвращает список всех провайдеров (системных и кастомных) с их настройками."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, name, protocol, base_url, api_keys, active_model, temperature, is_enabled, is_custom, description, get_key_url, metadata, updated_at
            FROM providers_config
            ORDER BY is_custom ASC, id ASC
        """)
        rows = cursor.fetchall()

        result = []
        for r in rows:
            keys = _parse_keys_field(r[4])
            try:
                meta = json.loads(r[11]) if r[11] else {}
            except Exception:
                meta = {}

            result.append({
                "id": r[0],
                "name": r[1],
                "protocol": r[2],
                "base_url": r[3] or "",
                "api_keys": keys,
                "keys_count": len(keys),
                "has_keys": len(keys) > 0,
                "masked_keys": [mask_api_key(k) for k in keys],
                "active_model": r[5] or "",
                "temperature": float(r[6]) if r[6] is not None else 0.2,
                "is_enabled": bool(r[7]),
                "is_custom": bool(r[8]),
                "description": r[9] or "",
                "get_key_url": r[10] or "",
                "metadata": meta,
                "updated_at": r[12]
            })
        return result

def get_provider_config(provider_id: str) -> Optional[Dict[str, Any]]:
    """Возвращает конфигурацию конкретного провайдера по ID (поддерживает псевдоним google -> gemini)."""
    norm_id = "gemini" if provider_id == "google" else provider_id
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT id, name, protocol, base_url, api_keys, active_model, temperature, is_enabled, is_custom, description, get_key_url, metadata, updated_at
            FROM providers_config
            WHERE id = ?
        """, (norm_id,))
        r = cursor.fetchone()
        if not r:
            return None

        keys = _parse_keys_field(r[4])
        try:
            meta = json.loads(r[11]) if r[11] else {}
        except Exception:
            meta = {}

        return {
            "id": r[0],
            "name": r[1],
            "protocol": r[2],
            "base_url": r[3] or "",
            "api_keys": keys,
            "keys_count": len(keys),
            "has_keys": len(keys) > 0,
            "masked_keys": [mask_api_key(k) for k in keys],
            "active_model": r[5] or "",
            "temperature": float(r[6]) if r[6] is not None else 0.2,
            "is_enabled": bool(r[7]),
            "is_custom": bool(r[8]),
            "description": r[9] or "",
            "get_key_url": r[10] or "",
            "metadata": meta,
            "updated_at": r[12]
        }

def save_provider_config(provider_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """Обновляет настройки провайдера."""
    norm_id = "gemini" if provider_id == "google" else provider_id
    existing = get_provider_config(norm_id)
    if not existing:
        raise ValueError(f"Provider '{provider_id}' not found")

    # Имя и адрес API встроенных провайдеров заданы в коде, меняются только у своих провайдеров
    name = str(data.get("name", existing["name"]) if existing.get("is_custom") else existing["name"]).strip()
    base_url = str(data.get("base_url", existing["base_url"]) if existing.get("is_custom") else existing["base_url"]).strip()
    
    raw_keys = data.get("api_keys")
    if raw_keys is not None:
        new_keys = _parse_keys_field(raw_keys)
    else:
        new_keys = existing["api_keys"]

    active_model = str(data.get("active_model", existing["active_model"])).strip()
    temperature = float(data.get("temperature", existing["temperature"]))
    temperature = max(0.0, min(1.0, temperature))
    is_enabled = bool(data.get("is_enabled", existing["is_enabled"]))
    description = str(data.get("description", existing["description"])).strip()
    get_key_url = str(data.get("get_key_url", existing["get_key_url"])).strip()

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE providers_config
            SET name = ?, base_url = ?, api_keys = ?, active_model = ?, temperature = ?,
                is_enabled = ?, description = ?, get_key_url = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (name, base_url, json.dumps(new_keys), active_model, temperature, int(is_enabled), description, get_key_url, norm_id))
        conn.commit()
        return get_provider_config(norm_id)

def create_custom_provider(data: Dict[str, Any]) -> Dict[str, Any]:
    """Создает новый пользовательский OpenAI-совместимый провайдер."""
    name = str(data.get("name", "Custom OpenAI")).strip()
    if not name:
        name = "Custom OpenAI"
        
    slug = re.sub(r'[^a-zA-Z0-9_]+', '', name.lower().replace(" ", "_"))[:16] or "openai"
    short_uid = uuid.uuid4().hex[:6]
    provider_id = f"custom_{slug}_{short_uid}"

    protocol = "openai"
    base_url = str(data.get("base_url", "http://localhost:11434/v1")).strip()
    
    raw_keys = data.get("api_keys", [])
    keys = _parse_keys_field(raw_keys)

    active_model = str(data.get("active_model", "")).strip()
    temperature = float(data.get("temperature", 0.2))
    temperature = max(0.0, min(1.0, temperature))
    is_enabled = bool(data.get("is_enabled", True))
    description = str(data.get("description", "Пользовательский OpenAI-совместимый провайдер")).strip()
    get_key_url = str(data.get("get_key_url", "")).strip()

    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO providers_config (
                id, name, protocol, base_url, api_keys, active_model, temperature, is_enabled, is_custom, description, get_key_url, metadata
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, '{}')
        """, (
            provider_id, name, protocol, base_url, json.dumps(keys),
            active_model, temperature, int(is_enabled), description, get_key_url
        ))
        conn.commit()
        return get_provider_config(provider_id)

def delete_custom_provider(provider_id: str) -> bool:
    """Удаляет пользовательский провайдер (системные удалять нельзя)."""
    with db_session() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT is_custom FROM providers_config WHERE id = ?", (provider_id,))
        row = cursor.fetchone()
        if not row:
            return False
        if not row[0]:
            raise ValueError("Cannot delete built-in system provider")

        cursor.execute("DELETE FROM providers_config WHERE id = ?", (provider_id,))
        cursor.execute("DELETE FROM provider_models WHERE provider = ?", (provider_id,))
        conn.commit()
        return True

