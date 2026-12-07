"""Роуты управления подписками на Telegram-каналы и пользовательскими/кэшированными резюме."""
import base64
import binascii
import hashlib
import logging
from typing import List, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.api import state
from src.clients.factory import get_platform
from src.clients.telegram import PRESET_CHANNELS, TelegramChannelClient
from src.core.resume_files import extract_resume_from_file
from src.db import database


def _invalidate_tg_status_cache() -> None:
    """Сбрасывает кэш шапки /api/status, если сейчас активна площадка Telegram."""
    if get_platform() == "telegram":
        state.last_login_check_time = 0.0
        state.cached_user_info = None

logger = logging.getLogger("TelegramRoutes")
router = APIRouter(tags=["Telegram"])


class AddChannelsPayload(BaseModel):
    channel: Optional[str] = None
    channels: Optional[List[str]] = None


class ToggleChannelPayload(BaseModel):
    is_enabled: bool


class ManualResumePayload(BaseModel):
    title: str
    text: str


class UploadResumePayload(BaseModel):
    filename: str
    content_base64: str
    title: Optional[str] = None
    save: bool = True


def _store_manual_resume(title: str, text: str, filename: str = "") -> str:
    clean_title = (title or "").strip() or "Моё резюме"
    clean_text = (text or "").strip()
    if len(clean_text) < 30:
        raise HTTPException(status_code=400, detail="Текст резюме слишком короткий — опишите стек и опыт (от 30 символов)")
    digest = hashlib.sha1(f"{clean_title}\n{clean_text[:200]}".encode("utf-8")).hexdigest()[:10]
    resume_id = f"tg_manual_{digest}"
    data = {"title": clean_title, "skills": clean_text, "raw_text": clean_text}
    if filename:
        data["source_file"] = filename
    database.save_cached_resume(
        resume_id=resume_id,
        platform="manual",
        title=clean_title,
        data=data,
        text=clean_text,
        is_manual=True,
    )
    return resume_id


@router.get("/api/telegram/channels")
def list_telegram_channels():
    """Список подписанных Telegram-каналов и подборка популярных IT-каналов."""
    subscribed = database.list_tg_channels()
    subscribed_ids = {c["id"] for c in subscribed}
    presets = [{**p, "added": p["id"] in subscribed_ids} for p in PRESET_CHANNELS]
    return {"channels": subscribed, "presets": presets}


@router.post("/api/telegram/channels")
def add_telegram_channels(payload: AddChannelsPayload):
    """Валидирует и добавляет один или несколько публичных Telegram-каналов."""
    raw_items: List[str] = []
    if payload.channel:
        raw_items.extend(part.strip() for part in payload.channel.replace("\n", ",").split(",") if part.strip())
    if payload.channels:
        for item in payload.channels:
            raw_items.extend(part.strip() for part in str(item).replace("\n", ",").split(",") if part.strip())

    if not raw_items:
        raise HTTPException(status_code=400, detail="Укажите @username или ссылку на Telegram-канал")

    client = TelegramChannelClient()
    added = []
    errors = []
    try:
        for raw in raw_items:
            try:
                meta = client.validate_and_fetch_channel(raw)
                saved = database.upsert_tg_channel(
                    meta["id"],
                    title=meta["title"],
                    url=meta["url"],
                    avatar_url=meta.get("avatar_url") or "",
                    is_enabled=True,
                    last_error="",
                )
                added.append(saved)
            except (ValueError, RuntimeError) as e:
                errors.append({"input": raw, "error": str(e)})
    finally:
        client.stop()

    if not added and errors:
        raise HTTPException(status_code=400, detail=errors[0]["error"])

    _invalidate_tg_status_cache()
    return {"status": "ok", "added": added, "errors": errors, "channels": database.list_tg_channels()}


@router.patch("/api/telegram/channels/{channel_id}")
def toggle_telegram_channel(channel_id: str, payload: ToggleChannelPayload):
    """Включает или выключает подписку на канал без удаления истории."""
    try:
        ok = database.set_tg_channel_enabled(channel_id, payload.is_enabled)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Канал не найден")
    _invalidate_tg_status_cache()
    return {"status": "ok", "channels": database.list_tg_channels()}


@router.delete("/api/telegram/channels/{channel_id}")
def delete_telegram_channel(channel_id: str):
    """Удаляет канал из подписок."""
    try:
        ok = database.delete_tg_channel(channel_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=404, detail="Канал не найден")
    _invalidate_tg_status_cache()
    return {"status": "ok", "channels": database.list_tg_channels()}


@router.get("/api/telegram/resumes")
def list_telegram_resumes():
    """Возвращает доступные резюме (кэшированные с площадок и добавленные вручную)."""
    return {"resumes": TelegramChannelClient().get_my_resumes()}


@router.post("/api/telegram/resumes")
def save_manual_resume(payload: ManualResumePayload):
    """Сохраняет текстовое резюме пользователя для оценки вакансий из Telegram."""
    resume_id = _store_manual_resume(payload.title, payload.text)
    return {"status": "ok", "id": resume_id, "resumes": TelegramChannelClient().get_my_resumes()}


@router.post("/api/telegram/resumes/upload")
def upload_resume_file(payload: UploadResumePayload):
    """Извлекает текст резюме из файла (.pdf, .docx, .md, .txt) и при save=True сохраняет его в БД."""
    b64 = (payload.content_base64 or "").strip()
    if "," in b64 and b64.lower().startswith("data:"):
        b64 = b64.split(",", 1)[1]
    try:
        raw_bytes = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="Некорректные данные файла (base64)")

    try:
        title, text = extract_resume_from_file(payload.filename, raw_bytes, explicit_title=payload.title)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not payload.save:
        return {"status": "ok", "title": title, "text": text}

    resume_id = _store_manual_resume(title, text, filename=payload.filename)
    return {"status": "ok", "id": resume_id, "title": title, "text": text, "resumes": TelegramChannelClient().get_my_resumes()}


@router.delete("/api/telegram/resumes/{resume_id}")
def delete_manual_resume(resume_id: str):
    """Удаляет добавленное вручную или закэшированное с площадки резюме."""
    if not database.delete_cached_resume(resume_id):
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    return {"status": "ok", "resumes": TelegramChannelClient().get_my_resumes()}
