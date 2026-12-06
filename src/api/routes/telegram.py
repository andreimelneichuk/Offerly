"""Роуты управления подписками на Telegram-каналы и пользовательскими/кэшированными резюме."""
import hashlib
import logging
from typing import List, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from src.clients.telegram import PRESET_CHANNELS, TelegramChannelClient
from src.db import database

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
    return {"status": "ok", "channels": database.list_tg_channels()}


@router.get("/api/telegram/resumes")
def list_telegram_resumes():
    """Возвращает доступные резюме (кэшированные с площадок и добавленные вручную)."""
    return {"resumes": TelegramChannelClient().get_my_resumes()}


@router.post("/api/telegram/resumes")
def save_manual_resume(payload: ManualResumePayload):
    """Сохраняет текстовое резюме пользователя для оценки вакансий из Telegram."""
    title = (payload.title or "").strip() or "Моё резюме"
    text = (payload.text or "").strip()
    if len(text) < 30:
        raise HTTPException(status_code=400, detail="Текст резюме слишком короткий — опишите стек и опыт (от 30 символов)")
    digest = hashlib.sha1(f"{title}\n{text[:200]}".encode("utf-8")).hexdigest()[:10]
    resume_id = f"tg_manual_{digest}"
    database.save_cached_resume(
        resume_id=resume_id,
        platform="manual",
        title=title,
        data={"title": title, "skills": text, "raw_text": text},
        text=text,
        is_manual=True,
    )
    return {"status": "ok", "id": resume_id, "resumes": TelegramChannelClient().get_my_resumes()}


@router.delete("/api/telegram/resumes/{resume_id}")
def delete_manual_resume(resume_id: str):
    if not resume_id.startswith("tg_manual_"):
        raise HTTPException(status_code=400, detail="Удалить можно только добавленное вручную резюме")
    if not database.delete_cached_resume(resume_id):
        raise HTTPException(status_code=404, detail="Резюме не найдено")
    return {"status": "ok", "resumes": TelegramChannelClient().get_my_resumes()}
