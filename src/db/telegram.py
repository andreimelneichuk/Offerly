"""Репозиторий подписок на Telegram-каналы и кэшированных/пользовательских резюме."""
import json
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from .connection import db_session

_TG_CHANNEL_URL_RE = re.compile(
    r"^(?:https?://)?(?:t|telegram)\.me/(?:s/)?([^/?#\s]+)",
    re.IGNORECASE,
)
_TG_USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{3,63}$")


def normalize_channel_handle(raw: str) -> str:
    """Извлекает нормализованный username публичного Telegram-канала из @handle или ссылки.

    Бросает ValueError при невалидном формате или invite-ссылке.
    """
    value = (raw or "").strip()
    if not value:
        raise ValueError("Укажите @username или ссылку на Telegram-канал")

    if re.search(r"(?:t|telegram)\.me/(?:\+|joinchat/)", value, re.I) or value.startswith("+"):
        raise ValueError("Приватные каналы по invite-ссылке не поддерживаются — добавьте публичный @username канала")

    m = _TG_CHANNEL_URL_RE.match(value)
    if m:
        handle = m.group(1)
    else:
        handle = value.lstrip("@").split("/")[0].split("?")[0].split("#")[0]

    handle = handle.strip().lower()
    if not _TG_USERNAME_RE.match(handle):
        raise ValueError(f"Некорректный адрес Telegram-канала: {raw!r}")
    return handle


def _row_to_channel(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["id"],
        "title": row["title"] or f"@{row['id']}",
        "url": row["url"] or f"https://t.me/{row['id']}",
        "avatar_url": row["avatar_url"] or "",
        "is_enabled": bool(row["is_enabled"]),
        "last_post_id": int(row["last_post_id"] or 0),
        "last_scanned_at": row["last_scanned_at"] or "",
        "posts_found": int(row["posts_found"] or 0),
        "vacancies_matched": int(row["vacancies_matched"] or 0),
        "last_error": row["last_error"] or "",
        "created_at": row["created_at"] or "",
    }


def list_tg_channels(enabled_only: bool = False) -> List[Dict[str, Any]]:
    """Список подписанных Telegram-каналов."""
    with db_session() as conn:
        query = "SELECT * FROM telegram_channels"
        if enabled_only:
            query += " WHERE is_enabled = 1"
        query += " ORDER BY is_enabled DESC, created_at ASC"
        rows = conn.execute(query).fetchall()
        return [_row_to_channel(r) for r in rows]


def get_tg_channel(channel_id: str) -> Optional[Dict[str, Any]]:
    cid = normalize_channel_handle(channel_id)
    with db_session() as conn:
        row = conn.execute("SELECT * FROM telegram_channels WHERE id = ?", (cid,)).fetchone()
        return _row_to_channel(row) if row else None


def upsert_tg_channel(
    channel_id: str,
    title: str = "",
    url: str = "",
    avatar_url: str = "",
    is_enabled: bool = True,
    last_error: str = "",
) -> Dict[str, Any]:
    """Добавляет или обновляет подписку на Telegram-канал."""
    cid = normalize_channel_handle(channel_id)
    clean_url = (url or f"https://t.me/{cid}").strip()
    clean_title = (title or f"@{cid}").strip()
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM telegram_channels WHERE id = ?", (cid,)).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE telegram_channels
                SET title = COALESCE(NULLIF(?, ''), title),
                    url = COALESCE(NULLIF(?, ''), url),
                    avatar_url = CASE WHEN ? != '' THEN ? ELSE avatar_url END,
                    is_enabled = ?,
                    last_error = ?
                WHERE id = ?
                """,
                (clean_title, clean_url, avatar_url or "", avatar_url or "", int(bool(is_enabled)), last_error or "", cid),
            )
        else:
            conn.execute(
                """
                INSERT INTO telegram_channels (id, title, url, avatar_url, is_enabled, last_error)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cid, clean_title, clean_url, avatar_url or "", int(bool(is_enabled)), last_error or ""),
            )
        conn.commit()
        row = conn.execute("SELECT * FROM telegram_channels WHERE id = ?", (cid,)).fetchone()
        return _row_to_channel(row)


def set_tg_channel_enabled(channel_id: str, enabled: bool) -> bool:
    cid = normalize_channel_handle(channel_id)
    with db_session() as conn:
        cur = conn.execute("UPDATE telegram_channels SET is_enabled = ? WHERE id = ?", (int(bool(enabled)), cid))
        conn.commit()
        return cur.rowcount > 0


def delete_tg_channel(channel_id: str) -> bool:
    cid = normalize_channel_handle(channel_id)
    with db_session() as conn:
        cur = conn.execute("DELETE FROM telegram_channels WHERE id = ?", (cid,))
        conn.commit()
        return cur.rowcount > 0


def update_tg_channel_scan_state(
    channel_id: str,
    *,
    title: Optional[str] = None,
    avatar_url: Optional[str] = None,
    last_post_id: Optional[int] = None,
    posts_found: Optional[int] = None,
    vacancies_matched_delta: int = 0,
    last_error: str = "",
) -> None:
    """Обновляет метаданные и статистику сканирования канала."""
    cid = normalize_channel_handle(channel_id)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        row = conn.execute("SELECT * FROM telegram_channels WHERE id = ?", (cid,)).fetchone()
        if not row:
            return
        new_last_id = max(int(row["last_post_id"] or 0), int(last_post_id or 0))
        new_posts = int(posts_found) if posts_found is not None else int(row["posts_found"] or 0)
        new_matched = int(row["vacancies_matched"] or 0) + int(vacancies_matched_delta or 0)
        conn.execute(
            """
            UPDATE telegram_channels
            SET title = CASE WHEN ? != '' THEN ? ELSE title END,
                avatar_url = CASE WHEN ? != '' THEN ? ELSE avatar_url END,
                last_post_id = ?,
                last_scanned_at = ?,
                posts_found = ?,
                vacancies_matched = ?,
                last_error = ?
            WHERE id = ?
            """,
            (
                (title or "").strip(), (title or "").strip(),
                (avatar_url or "").strip(), (avatar_url or "").strip(),
                new_last_id, now, new_posts, new_matched, last_error or "", cid,
            ),
        )
        conn.commit()


# ---- кэш и ручные резюме (для площадок без собственных резюме, напр. Telegram) ----

def save_cached_resume(
    resume_id: str,
    platform: str,
    title: str,
    data: Dict[str, Any],
    text: str,
    is_manual: bool = False,
) -> None:
    """Сохраняет снимок резюме с площадки или пользовательское текстовое резюме в БД."""
    if not resume_id or not (text or "").strip():
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_session() as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO cached_resumes (id, platform, title, data_json, text, is_manual, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(resume_id),
                (platform or "manual").strip(),
                (title or "Резюме").strip(),
                json.dumps(data or {}, ensure_ascii=False),
                text.strip(),
                int(bool(is_manual)),
                now,
            ),
        )
        conn.commit()


def get_cached_resumes(platform: Optional[str] = None) -> List[Dict[str, Any]]:
    """Возвращает сохранённые в БД резюме."""
    with db_session() as conn:
        if platform:
            rows = conn.execute(
                "SELECT * FROM cached_resumes WHERE platform = ? ORDER BY is_manual DESC, updated_at DESC",
                (platform,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM cached_resumes ORDER BY is_manual DESC, updated_at DESC"
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for r in rows:
            try:
                data = json.loads(r["data_json"] or "{}")
            except ValueError:
                data = {}
            out.append({
                "id": r["id"],
                "platform": r["platform"],
                "title": r["title"],
                "data": data if isinstance(data, dict) else {},
                "text": r["text"],
                "is_manual": bool(r["is_manual"]),
                "updated_at": r["updated_at"] or "",
            })
        return out


def get_cached_resume(resume_id: str) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM cached_resumes WHERE id = ?", (str(resume_id),)).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["data_json"] or "{}")
        except ValueError:
            data = {}
        return {
            "id": row["id"],
            "platform": row["platform"],
            "title": row["title"],
            "data": data if isinstance(data, dict) else {},
            "text": row["text"],
            "is_manual": bool(row["is_manual"]),
            "updated_at": row["updated_at"] or "",
        }


def delete_cached_resume(resume_id: str) -> bool:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM cached_resumes WHERE id = ?", (str(resume_id),))
        conn.commit()
        return cur.rowcount > 0
