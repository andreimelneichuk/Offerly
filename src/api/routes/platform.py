"""Выбор площадки (hh.ru / Хабр Карьера) и вход в Хабр Карьеру."""
import logging
import time
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import src.api.state as state
from src.clients.factory import PLATFORMS, PLATFORM_CONFIG_KEY, get_platform
from src.clients.habr import (
    HabrCareerClient, SESSION_CONFIG_KEY, REMOTE_ONLY_CONFIG_KEY, normalize_cookie
)
from src.clients.hirify import HirifyClient, SESSION_CONFIG_KEY as HIRIFY_SESSION_CONFIG_KEY
from src.db import database

logger = logging.getLogger("PlatformRoutes")
router = APIRouter(tags=["Platform"])


class PlatformPayload(BaseModel):
    platform: str


class HabrSessionPayload(BaseModel):
    cookie: str


class HabrOptionsPayload(BaseModel):
    remote_only: bool


def _reset_login_cache():
    """Статус входа относится к конкретной площадке — при смене площадки проверяем заново."""
    state.cached_login_status = False
    state.cached_user_info = None
    state.last_login_check_time = 0.0
    HabrCareerClient._profile_cache = None
    HirifyClient._profile_cache = None


@router.get("/api/platform")
def get_platform_info():
    """Текущая площадка, список доступных и настройки Хабр Карьеры."""
    return {
        "platform": get_platform(),
        "platforms": [{"id": pid, "title": meta["title"]} for pid, meta in PLATFORMS.items()],
        "habr": {
            "session_saved": bool(database.get_config_value(SESSION_CONFIG_KEY)),
            "remote_only": (database.get_config_value(REMOTE_ONLY_CONFIG_KEY) or "1").lower() in ("1", "true", "yes"),
        },
        "hirify": {
            "session_saved": bool(database.get_config_value(HIRIFY_SESSION_CONFIG_KEY)),
        },
        "telegram": {
            "channels_count": len(database.list_tg_channels(enabled_only=True)),
        },
    }


@router.post("/api/platform")
def set_platform(payload: PlatformPayload):
    """Переключает площадку. Недоступно, пока идёт сканирование."""
    platform = payload.platform.lower()
    if platform not in PLATFORMS:
        raise HTTPException(status_code=400, detail=f"Неизвестная площадка: {payload.platform}")
    if state.pipeline_status.get("is_running"):
        raise HTTPException(status_code=409, detail="Идёт сканирование — переключение площадки недоступно.")
    if state.login_browser_active:
        raise HTTPException(status_code=409, detail="Открыто окно входа — завершите вход и закройте его.")
    database.set_config_value(PLATFORM_CONFIG_KEY, platform)
    _reset_login_cache()
    logger.info(f"Активная площадка: {platform}")
    return {"status": "ok", "platform": platform}


@router.post("/api/habr/session")
def save_habr_session(payload: HabrSessionPayload):
    """Сохраняет cookie _career_session (если вход через окно браузера неудобен) и проверяет её."""
    cookie = normalize_cookie(payload.cookie)
    if len(cookie) < 40:
        raise HTTPException(status_code=400, detail="Не похоже на значение cookie _career_session.")
    client = HabrCareerClient(session_cookie=cookie)
    try:
        ok, user = client.check_session_and_get_info(attempts=2)
    finally:
        client.stop()
    if not ok:
        raise HTTPException(status_code=401, detail="Хабр Карьера не приняла cookie — войдите и скопируйте заново.")
    database.set_config_value(SESSION_CONFIG_KEY, cookie)
    state.cached_login_status = get_platform() == "habr"
    state.cached_user_info = user if state.cached_login_status else None
    state.last_login_check_time = time.time()
    HabrCareerClient._profile_cache = None
    return {"status": "ok", "user": user}


@router.delete("/api/habr/session")
def clear_habr_session():
    database.set_config_value(SESSION_CONFIG_KEY, "")
    if get_platform() == "habr":
        _reset_login_cache()
    return {"status": "ok"}


@router.delete("/api/hirify/session")
def clear_hirify_session():
    """Выход из Hirify: сохранённые cookie удаляются, при активной площадке проверка входа начинается заново."""
    database.set_config_value(HIRIFY_SESSION_CONFIG_KEY, "")
    if get_platform() == "hirify":
        _reset_login_cache()
    return {"status": "ok"}


@router.get("/api/hirify/specializations")
def get_hirify_specializations():
    """Дерево специализаций Hirify для фильтра и отмеченные коды. Публичный справочник, вход не нужен."""
    try:
        tree = HirifyClient().get_specialization_tree()
    except Exception as e:
        logger.warning(f"Не удалось загрузить дерево специализаций Hirify: {e}")
        raise HTTPException(status_code=502, detail="Hirify не отдала список специализаций")
    return {"tree": tree, "selected": HirifyClient.selected_specializations()}


@router.post("/api/habr/options")
def set_habr_options(payload: HabrOptionsPayload):
    database.set_config_value(REMOTE_ONLY_CONFIG_KEY, "1" if payload.remote_only else "0")
    return {"status": "ok", "remote_only": payload.remote_only}
