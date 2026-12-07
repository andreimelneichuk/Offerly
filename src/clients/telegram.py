"""Клиент Telegram-каналов с вакансиями (через публичный веб-просмотр t.me/s/<channel>).

Не требует авторизации Telegram, api_id/api_hash или MTProto-сессии:
- Парсит посты публичных каналов (текст, дату публикации, скрытые анкорные ссылки <a href="...">);
- Извлекает контакты рекрутеров и ссылки для отклика, исключая ссылку на сам канал;
- Поддерживает поиск по ключевым словам, фильтр по свежести и быстрый разбор отдельного поста t.me/channel/123.
- Для оценки вакансий использует кэшированные резюме с других площадок, ручные резюме в БД и локальный resume.md.
"""
import html as html_lib
import logging
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from src.clients.base import StopRequestedError, sleep_interruptible
from src.clients.habr import _parse_iso
from src.clients.hirify import IGNORED_TG_WORDS, IMAGE_EXT_RE, TEXT_PHONE_RE
from src.core.contacts import CONTACT_KEYS
from src.db import database

logger = logging.getLogger("TelegramClient")

ID_PREFIX = "tg_"
POST_ID_SEP = "__"
MAX_PAGES_PER_CHANNEL = 4
MIN_POST_LENGTH = 60

# Ссылки внутри постов, которые не являются контактами для отклика
_SKIP_TG_HANDLES = IGNORED_TG_WORDS | {"telegram", "share", "joinchat", "s", "iv", "proxy", "socks", "addstickers"}
_KNOWN_FORM_DOMAINS = ("forms.gle", "docs.google.com/forms", "airtable.com", "notion.site", "notion.so",
                       "typeform.com", "tally.so", "huntflow", "potok.io", "greenhouse.io", "lever.co",
                       "hh.ru", "career.habr.com", "hirify.me", "superjob.ru", "rabota.ru", "geekjob.ru")

_AD_STRONG_RE = re.compile(r"(?:#реклама\b|\berid\s*[:=]|на\s+правах\s+рекламы|промокод\b)", re.I)
_RESUME_POST_RE = re.compile(r"(?:#ищуработу\b|#ищу_работу\b|#резюме\b|\bищу\s+работу\b)", re.I)
_HIRING_HINT_RE = re.compile(
    r"(?:ваканси|ищем\s+в\s+команд|открыта\s+позиц|требуется|обязанности|требования|условия|вилка|з/п|зарплат|отклик|hiring|we\s+are\s+looking|salary)",
    re.I,
)

# Подборка проверенных публичных IT-каналов с вакансиями (поддерживающих t.me/s/)
PRESET_CHANNELS: List[Dict[str, str]] = [
    {"id": "python_vakansii_jobs", "title": "Python Jobs | Вакансии", "category": "Python / Backend"},
    {"id": "habr_career", "title": "Хабр Карьера", "category": "IT Вакансии"},
    {"id": "getitrussia", "title": "Get IT", "category": "Middle / Senior"},
    {"id": "young_june", "title": "Young & Junior", "category": "Junior / Middle"},
    {"id": "datasciencejobs", "title": "Data Science Jobs", "category": "Data / ML"},
    {"id": "devops_jobs_feed", "title": "DevOps Jobs", "category": "DevOps / SRE"},
    {"id": "frontend_jobs_vakansii", "title": "Frontend Jobs", "category": "Frontend"},
    {"id": "javascript_jobs_feed", "title": "JavaScript Jobs", "category": "JS / TS"},
    {"id": "YotolabQA", "title": "QA Вакансии", "category": "QA"},
    {"id": "forallqa", "title": "Job for QA", "category": "QA"},
]


def make_vacancy_id(channel_id: str, msg_id: int) -> str:
    return f"{ID_PREFIX}{channel_id.lower()}{POST_ID_SEP}{int(msg_id)}"


def parse_vacancy_id(vacancy_id: str) -> Optional[Tuple[str, int]]:
    """tg_<channel>__<msg_id> -> (channel, msg_id) или None."""
    raw = str(vacancy_id or "").strip()
    if not raw.startswith(ID_PREFIX):
        return None
    rest = raw[len(ID_PREFIX):]
    if POST_ID_SEP not in rest:
        return None
    channel, msg_str = rest.rsplit(POST_ID_SEP, 1)
    if not channel or not msg_str.isdigit():
        return None
    return channel.lower(), int(msg_str)


def post_url(channel_id: str, msg_id: int) -> str:
    return f"https://t.me/{channel_id.lower()}/{int(msg_id)}"


class _TgChannelHTMLParser(HTMLParser):
    """Извлекает метаданные канала, посты (текст, анкорные ссылки, дату) и курсор пагинации `before`."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.og_title = ""
        self.header_title_parts: List[str] = []
        self.channel_avatar = ""
        self.has_channel_info = False
        self.has_preview_disabled_hint = False
        self.before_cursor: Optional[int] = None
        self.posts: List[Dict[str, Any]] = []

        self._in_title_wrap = False
        self._title_depth = 0
        self._in_avatar_wrap = False
        self._avatar_depth = 0
        self._in_extra = False
        self._extra_depth = 0
        self._extra_buf: List[str] = []

        self._cur_post: Optional[Dict[str, Any]] = None
        self._msg_depth = 0
        self._in_text = False
        self._text_depth = 0
        self._text_parts: List[str] = []
        self._cur_link_href: Optional[str] = None
        self._cur_link_text: List[str] = []

    @staticmethod
    def _has_class(attrs_dict: Dict[str, str], cls_name: str) -> bool:
        return cls_name in (attrs_dict.get("class") or "").split()

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]):
        ad = {k: (v or "") for k, v in attrs}

        if tag == "meta":
            prop = ad.get("property", "")
            if prop == "og:title" and not self.og_title and ad.get("content"):
                self.og_title = ad["content"].strip()
            elif prop == "og:image" and not self.channel_avatar and ad.get("content"):
                self.channel_avatar = ad["content"].strip()
            return

        if tag == "link" and ad.get("rel") == "prev":
            href = ad.get("href", "")
            m = re.search(r"[?&]before=(\d+)", href)
            if m:
                val = int(m.group(1))
                self.before_cursor = min(self.before_cursor, val) if self.before_cursor else val

        if tag == "a" and self._has_class(ad, "tme_messages_more"):
            b = ad.get("data-before") or ""
            if b.isdigit():
                val = int(b)
                self.before_cursor = min(self.before_cursor, val) if self.before_cursor else val

        if self._has_class(ad, "tgme_channel_info"):
            self.has_channel_info = True
        if self._has_class(ad, "tgme_channel_info_header_title"):
            self._in_title_wrap = True
            self._title_depth = 0
        elif self._in_title_wrap:
            self._title_depth += 1

        if self._has_class(ad, "tgme_page_photo_image"):
            self._in_avatar_wrap = True
            self._avatar_depth = 0
        elif self._in_avatar_wrap:
            self._avatar_depth += 1
        if tag == "img" and self._in_avatar_wrap and ad.get("src"):
            self.channel_avatar = ad["src"].strip()

        if self._has_class(ad, "tgme_page_extra") or self._has_class(ad, "tgme_page_description"):
            self._in_extra = True
            self._extra_depth = 0
            self._extra_buf = []
        elif self._in_extra:
            self._extra_depth += 1

        # Начало поста
        if self._cur_post is None and self._has_class(ad, "tgme_widget_message") and ad.get("data-post"):
            data_post = ad["data-post"].strip()
            if "/" in data_post:
                ch, mid = data_post.rsplit("/", 1)
                if mid.isdigit():
                    self._cur_post = {
                        "channel": ch.lower(),
                        "msg_id": int(mid),
                        "text": "",
                        "links": [],
                        "published_at": None,
                    }
                    self._msg_depth = 1
                    return

        if self._cur_post is not None:
            self._msg_depth += 1
            if not self._in_text and self._has_class(ad, "tgme_widget_message_text"):
                self._in_text = True
                self._text_depth = 1
                self._text_parts = []
            elif self._in_text:
                self._text_depth += 1
                if tag == "br":
                    self._text_parts.append("\n")
                elif tag == "a" and ad.get("href"):
                    self._cur_link_href = html_lib.unescape(ad["href"]).strip()
                    self._cur_link_text = []
            if tag == "time" and ad.get("datetime") and self._cur_post["published_at"] is None:
                self._cur_post["published_at"] = _parse_iso(ad["datetime"])

    def handle_endtag(self, tag: str):
        if self._in_title_wrap:
            if self._title_depth == 0:
                self._in_title_wrap = False
            else:
                self._title_depth -= 1

        if self._in_avatar_wrap:
            if self._avatar_depth == 0:
                self._in_avatar_wrap = False
            else:
                self._avatar_depth -= 1

        if self._in_extra:
            if self._extra_depth == 0:
                self._in_extra = False
                joined = "".join(self._extra_buf).lower()
                if "preview channel" in joined or "if you have telegram" in joined:
                    self.has_preview_disabled_hint = True
            else:
                self._extra_depth -= 1

        if self._cur_post is not None:
            if self._in_text:
                if tag == "a" and self._cur_link_href is not None:
                    anchor = re.sub(r"\s+", " ", "".join(self._cur_link_text)).strip()
                    href = self._cur_link_href
                    if href and not any(x["url"] == href for x in self._cur_post["links"]):
                        self._cur_post["links"].append({"anchor": anchor, "url": href})
                    # Если в анкоре не видна сама ссылка (например «откликнуться тут»), дописываем URL в текст
                    tg_handle = href.rstrip("/").rsplit("/", 1)[-1].lower() if "t.me/" in href.lower() else ""
                    anchor_has_handle = bool(tg_handle and f"@{tg_handle}" in anchor.lower())
                    if href.startswith(("http://", "https://", "mailto:")) and href not in anchor and not anchor_has_handle:
                        self._text_parts.append(href if not anchor else f" ({href})")
                    self._cur_link_href = None
                    self._cur_link_text = []
                self._text_depth -= 1
                if self._text_depth == 0:
                    self._in_text = False
                    raw_text = "".join(self._text_parts)
                    raw_text = re.sub(r"[ \t]+\n", "\n", raw_text)
                    raw_text = re.sub(r"\n{3,}", "\n\n", raw_text).strip()
                    self._cur_post["text"] = raw_text

            self._msg_depth -= 1
            if self._msg_depth == 0:
                if self._cur_post["text"]:
                    self.posts.append(self._cur_post)
                self._cur_post = None

    def handle_data(self, data: str):
        if self._in_title_wrap and data:
            self.header_title_parts.append(data)
        if self._in_extra and data:
            self._extra_buf.append(data)
        if self._in_text and data:
            if self._cur_link_href is not None:
                self._cur_link_text.append(data)
            self._text_parts.append(data)


def parse_channel_page(html_text: str, expected_channel: str = "") -> Dict[str, Any]:
    """Разбирает HTML страницы t.me/s/<channel> в структуру с метаданными канала и постами."""
    parser = _TgChannelHTMLParser()
    parser.feed(html_text or "")
    parser.close()

    header_title = re.sub(r"\s+", " ", "".join(parser.header_title_parts)).strip()
    og_title = re.sub(r"\s+", " ", parser.og_title or "").strip()
    if og_title.startswith("Telegram: Contact @"):
        og_title = ""
    title = header_title or og_title
    return {
        "title": title or (f"@{expected_channel}" if expected_channel else ""),
        "avatar_url": parser.channel_avatar,
        "has_channel_info": parser.has_channel_info,
        "preview_disabled": parser.has_preview_disabled_hint and not parser.posts and not parser.has_channel_info,
        "before_cursor": parser.before_cursor,
        "posts": parser.posts,
    }


def extract_post_contacts(
    text: str,
    html_links: Optional[List[Dict[str, str]]] = None,
    own_channel: Optional[str] = None,
) -> Dict[str, Any]:
    """Извлекает контакты для отклика из текста поста и анкорных ссылок, отсекая сам канал."""
    own_low = (own_channel or "").lstrip("@").strip().lower()
    combined = html_lib.unescape(text or "")
    for link in html_links or []:
        u = str((link or {}).get("url") or "").strip()
        if u and u not in combined:
            combined += f"\n{u}"

    tgs: List[Dict[str, str]] = []
    seen_tg = set()

    def _add_tg(handle: str):
        h = handle.lstrip("@").strip()
        hl = h.lower()
        if not h or hl == own_low or hl in _SKIP_TG_HANDLES or hl.endswith("channel"):
            return
        if hl not in seen_tg:
            seen_tg.add(hl)
            tgs.append({"value": f"@{h}", "url": f"https://t.me/{h}"})

    # Сначала проверяем явные URL t.me/username (в т.ч. скрытые в анкорах); ссылки на конкретные посты t.me/ch/123 не берём
    for m in re.finditer(r"(?:https?://)?t(?:elegram)?\.me/(?!s/|joinchat/|share/|\+)([a-zA-Z0-9_]{4,32})(?![a-zA-Z0-9_]|/\d)", combined, re.I):
        _add_tg(m.group(1))
    # Затем @username в тексте
    for m in re.finditer(r"(?<![\w.-])@([a-zA-Z][a-zA-Z0-9_]{3,31})(?![\w]|\.[a-zA-Z0-9])", combined):
        _add_tg(m.group(1))

    emails: List[Dict[str, str]] = []
    seen_em = set()
    for em in re.findall(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,7}\b", combined):
        if IMAGE_EXT_RE.search(em):
            continue
        el = em.lower()
        if el not in seen_em:
            seen_em.add(el)
            emails.append({"value": em, "url": f"mailto:{em}"})

    links: List[Dict[str, str]] = []
    seen_links = set()
    for raw_url in re.findall(r"https?://[^\s<>\"\'\)\]]+", combined):
        clean_url = raw_url.rstrip(".,;:!?")
        if IMAGE_EXT_RE.search(clean_url):
            continue
        parsed = urllib.parse.urlparse(clean_url)
        host = parsed.netloc.lower()
        if not host:
            continue
        # Ссылки на t.me/username уже попали в telegram; ссылки на сам пост (t.me/channel/123) или канал отбрасываем
        if host in ("t.me", "telegram.me", "www.t.me"):
            path_parts = [p for p in parsed.path.split("/") if p]
            if not path_parts:
                continue
            if path_parts[0].lower() in ("s", "joinchat", "share") or path_parts[0].startswith("+"):
                continue
            if own_low and path_parts[0].lower() == own_low:
                continue
            # Ссылки на личку t.me/user или t.me/user?text=... не дублируем во внешние ссылки; ?start=... оставляем для ботов
            if len(path_parts) == 1 and (not parsed.query or parsed.query.lower().startswith("text=")):
                continue
        if clean_url not in seen_links:
            seen_links.add(clean_url)
            links.append({"value": host.removeprefix("www."), "url": clean_url})

    # Сортируем ссылки так, чтобы формы/ATS/вакансионные площадки были первыми
    links.sort(key=lambda item: (0 if any(dom in item["url"].lower() for dom in _KNOWN_FORM_DOMAINS) else 1))

    phones: List[Dict[str, str]] = []
    seen_ph = set()
    for ph in TEXT_PHONE_RE.findall(re.sub(r"https?://\S+", " ", combined)):
        url = "tel:" + re.sub(r"[^\d+]", "", ph)
        if url not in seen_ph:
            seen_ph.add(url)
            phones.append({"value": ph.strip(), "url": url})

    primary = next((b[0]["value"] for b in (tgs, emails, links, phones) if b), "")
    return {
        "hidden": False,
        "can_apply": False,
        "can_apply_directly": False,
        "telegram": tgs,
        "emails": emails,
        "links": links,
        "phones": phones,
        "primary_snippet": primary,
    }


def is_likely_non_vacancy_post(text: str) -> Optional[str]:
    """Быстрый детерминированный префильтр до вызова LLM.

    Возвращает причину пропуска или None, если пост нужно отправить на разбор.
    """
    clean = (text or "").strip()
    if len(clean) < MIN_POST_LENGTH:
        return "Слишком короткий пост для вакансии"
    if _AD_STRONG_RE.search(clean) and not _HIRING_HINT_RE.search(clean):
        return "Рекламный пост"
    if _RESUME_POST_RE.search(clean) and not re.search(r"(?:ищем\s+в\s+команд|открыта\s+ваканси|требуется\s+специалист)", clean, re.I):
        return "Пост соискателя (#ищуработу / #резюме)"
    return None


def _preview_title(text: str, channel: str) -> str:
    """Короткий заголовок поста до разбора LLM (первая осмысленная строка)."""
    for line in (text or "").splitlines():
        s = re.sub(r"^[#\s•*\-—👉🔥🚀⚡💼📌]+", "", line).strip()
        if len(s) >= 4:
            return s[:100] + ("…" if len(s) > 100 else "")
    return f"Пост из @{channel}"


def _matches_queries(text: str, queries: List[str]) -> bool:
    clean_q = [q.strip().lower() for q in (queries or []) if q and q.strip()]
    if not clean_q:
        return True
    low = (text or "").lower()
    return any(q in low for q in clean_q)


class TelegramChannelClient:
    """Клиент для сбора и разбора вакансий из публичных Telegram-каналов."""

    PLATFORM = "telegram"
    ID_PREFIX = ID_PREFIX
    USER_AGENT = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
    REQUEST_DELAY_SEC = 0.6
    REQUEST_TIMEOUT_SEC = 20
    RETRY_ATTEMPTS = 2
    RETRY_BACKOFF_SEC = (0.7,)

    _lock = threading.RLock()
    _busy = False

    @classmethod
    def is_busy(cls) -> bool:
        return cls._busy

    def __init__(self):
        self._http: Optional[requests.Session] = None
        self._last_request = 0.0
        self._should_stop: Optional[Callable[[], bool]] = None
        self._feed_cache: Dict[Tuple[Optional[int], int], List[Dict[str, Any]]] = {}
        self._post_cache: Dict[str, Dict[str, Any]] = {}

    def set_should_stop(self, should_stop: Optional[Callable[[], bool]]) -> None:
        self._should_stop = should_stop

    def start(self, headless: bool = True, args: Optional[List[str]] = None):
        self._session()

    def stop(self):
        if self._http:
            self._http.close()
            self._http = None

    def _session(self) -> requests.Session:
        if not self._http:
            s = requests.Session()
            s.headers.update({
                "User-Agent": self.USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru,en;q=0.9",
            })
            self._http = s
        return self._http

    def _get(self, url: str) -> requests.Response:
        stop_fn = self._should_stop
        last_exc: Optional[Exception] = None
        for attempt in range(self.RETRY_ATTEMPTS):
            if stop_fn and stop_fn():
                raise StopRequestedError("Загрузка Telegram-канала остановлена пользователем")
            with self._lock:
                wait = self.REQUEST_DELAY_SEC - (time.time() - self._last_request)
                if wait > 0 and sleep_interruptible(wait, stop_fn):
                    raise StopRequestedError("Ожидание запроса к Telegram остановлено")
                try:
                    resp = self._session().get(url, timeout=self.REQUEST_TIMEOUT_SEC, allow_redirects=True)
                    self._last_request = time.time()
                    return resp
                except (requests.Timeout, requests.ConnectionError) as e:
                    self._last_request = time.time()
                    last_exc = e
                    if attempt + 1 >= self.RETRY_ATTEMPTS:
                        raise
                    delay = self.RETRY_BACKOFF_SEC[min(attempt, len(self.RETRY_BACKOFF_SEC) - 1)]
                    if sleep_interruptible(delay, stop_fn):
                        raise StopRequestedError("Повтор запроса к Telegram остановлен")
        raise last_exc or RuntimeError("Ошибка запроса к Telegram")

    # ---- каналы и валидация ------------------------------------------------------------------

    def validate_and_fetch_channel(self, handle_or_url: str) -> Dict[str, Any]:
        """Проверяет публичность канала на t.me/s/<channel> и возвращает его метаданные."""
        channel_id = database.normalize_channel_handle(handle_or_url)
        url = f"https://t.me/s/{channel_id}"
        try:
            resp = self._get(url)
        except requests.RequestException as e:
            raise RuntimeError(f"Не удалось подключиться к Telegram (t.me): {e}")
        if resp.status_code == 404:
            raise ValueError(f"Канал @{channel_id} не найден")
        if resp.status_code != 200:
            raise RuntimeError(f"Telegram вернул HTTP {resp.status_code} для @{channel_id}")

        parsed = parse_channel_page(resp.text, expected_channel=channel_id)
        if not parsed["posts"] and not parsed["has_channel_info"]:
            if parsed["preview_disabled"] or "/s/" not in str(resp.url):
                raise ValueError(f"У @{channel_id} отключён публичный веб-просмотр (t.me/s/) или это группа/чат")
            raise ValueError(f"Канал @{channel_id} недоступен публично или не является каналом")
        return {
            "id": channel_id,
            "title": parsed["title"] or f"@{channel_id}",
            "url": f"https://t.me/{channel_id}",
            "avatar_url": parsed["avatar_url"],
            "posts_preview_count": len(parsed["posts"]),
        }

    # ---- статус / авторизация (без логина в ТГ) ----------------------------------------------

    def open_login_browser(self):
        return None

    def check_session_and_get_info(self, attempts: int = 1) -> Tuple[bool, Optional[Dict[str, Any]]]:
        channels = database.list_tg_channels(enabled_only=True)
        all_channels = database.list_tg_channels(enabled_only=False)
        count = len(channels)
        label = f"Каналы: {count} актив." if count else ("Добавьте каналы" if not all_channels else "Нет активных каналов")
        return True, {
            "first_name": label,
            "last_name": "",
            "middle_name": "",
            "email": "",
            "avatar": None,
            "login": "telegram",
            "platform": self.PLATFORM,
            "active_channels": count,
            "total_channels": len(all_channels),
        }

    def is_logged_in(self) -> bool:
        return True

    # ---- резюме (из кэша других площадок, ручных резюме или локального файла) ----------------

    def get_my_resumes(self) -> List[Dict[str, Any]]:
        cached = database.get_cached_resumes()
        seen = set()
        out: List[Dict[str, Any]] = []
        platform_labels = {"hh": "hh.ru", "habr": "Хабр", "hirify": "Hirify", "manual": "Своё"}
        for r in cached:
            rid = r["id"]
            if rid in seen:
                continue
            seen.add(rid)
            pf_label = platform_labels.get(r["platform"], r["platform"])
            out.append({
                "id": rid,
                "title": f"{r['title']} ({pf_label})",
                "raw_title": r["title"],
                "platform": r["platform"],
                "is_manual": r["is_manual"],
                "text_len": len(r.get("text") or ""),
                "updated_at": r["updated_at"],
            })
        return out

    def get_applicant_profile(self) -> Dict[str, str]:
        for r in database.get_cached_resumes():
            data = r.get("data") or {}
            if data.get("first_name") or data.get("last_name") or data.get("gender"):
                return {
                    "first_name": str(data.get("first_name") or ""),
                    "last_name": str(data.get("last_name") or ""),
                    "gender": str(data.get("gender") or ""),
                }
        return {"first_name": "", "last_name": "", "gender": ""}

    def get_resume(self, resume_id: str = None, full: bool = False) -> Dict[str, Any]:
        cached = database.get_cached_resumes()
        target = None
        if resume_id:
            target = next((r for r in cached if r["id"] == resume_id), None)
        if not target and cached:
            target = cached[0]
        if not target:
            return {}
        data = dict(target.get("data") or {})
        if data:
            data.setdefault("title", target["title"])
            if not data.get("raw_text") and not data.get("experience"):
                data["raw_text"] = target["text"]
            return data
        return {
            "title": target["title"],
            "skills": target["text"],
            "raw_text": target["text"],
        }

    # ---- сбор постов каналов ----------------------------------------------------------------

    def _crawl_channel(
        self,
        channel: Dict[str, Any],
        cutoff: Optional[datetime],
        max_pages: int,
    ) -> List[Dict[str, Any]]:
        cid = channel["id"]
        collected: List[Dict[str, Any]] = []
        seen_msg_ids = set()
        before: Optional[int] = None
        max_msg_id = int(channel.get("last_post_id") or 0)
        page_title = channel.get("title") or f"@{cid}"
        page_avatar = channel.get("avatar_url") or ""

        for _ in range(max(1, min(max_pages, MAX_PAGES_PER_CHANNEL))):
            if self._should_stop and self._should_stop():
                raise StopRequestedError("Сканирование Telegram остановлено пользователем")
            url = f"https://t.me/s/{cid}" + (f"?before={before}" if before else "")
            try:
                resp = self._get(url)
            except StopRequestedError:
                raise
            except requests.RequestException as e:
                database.update_tg_channel_scan_state(cid, last_error=f"Ошибка сети: {e}")
                break

            if resp.status_code != 200:
                database.update_tg_channel_scan_state(cid, last_error=f"HTTP {resp.status_code}")
                break

            parsed = parse_channel_page(resp.text, expected_channel=cid)
            if not parsed["posts"] and not parsed["has_channel_info"]:
                msg = "Канал недоступен публично (t.me/s/)" if parsed["preview_disabled"] else "Посты не найдены"
                database.update_tg_channel_scan_state(cid, last_error=msg)
                break

            if parsed["title"]:
                page_title = parsed["title"]
            if parsed["avatar_url"]:
                page_avatar = parsed["avatar_url"]

            hit_cutoff = False
            for post in parsed["posts"]:
                mid = post["msg_id"]
                if mid in seen_msg_ids:
                    continue
                seen_msg_ids.add(mid)
                if mid > max_msg_id:
                    max_msg_id = mid
                pub = post.get("published_at")
                if cutoff and pub and pub < cutoff:
                    hit_cutoff = True
                    continue
                post["channel_title"] = page_title
                post["channel_avatar"] = page_avatar
                collected.append(post)

            next_before = parsed.get("before_cursor")
            if hit_cutoff or not next_before or next_before == before:
                break
            before = next_before

        if collected or page_title:
            database.update_tg_channel_scan_state(
                cid,
                title=page_title,
                avatar_url=page_avatar,
                last_post_id=max_msg_id,
                posts_found=len(collected),
                last_error="",
            )
        return collected

    def _to_vacancy_item(self, post: Dict[str, Any]) -> Dict[str, Any]:
        cid = post["channel"]
        mid = post["msg_id"]
        vid = make_vacancy_id(cid, mid)
        contacts = extract_post_contacts(post["text"], post.get("links"), own_channel=cid)
        contacts["post_url"] = post_url(cid, mid)
        contacts["channel_username"] = f"@{cid}"
        contacts["channel_title"] = post.get("channel_title") or f"@{cid}"
        pub = post.get("published_at")
        item = {
            "id": vid,
            "title": _preview_title(post["text"], cid),
            "company": post.get("channel_title") or f"@{cid}",
            "alternate_url": post_url(cid, mid),
            "published_at": pub,
            "created_at": pub,
            "responses_count": None,
            "salary": None,
            "logo_url": post.get("channel_avatar") or None,
            "source": f"tg:@{cid}",
            "source_title": f"@{cid}",
            "can_apply": False,
            "can_apply_directly": False,
            "contacts": contacts,
            "raw_text": post["text"],
            "html_links": post.get("links") or [],
            "channel_id": cid,
            "msg_id": mid,
        }
        self._post_cache[vid] = item
        return item

    def _collect_enabled_channels(self, period_days: Optional[int], max_pages: int) -> List[Dict[str, Any]]:
        key = (period_days, max_pages)
        if key in self._feed_cache:
            return list(self._feed_cache[key])
        channels = database.list_tg_channels(enabled_only=True)
        if not channels:
            return []
        cutoff = datetime.now(timezone.utc) - timedelta(days=period_days) if period_days else None
        all_items: List[Dict[str, Any]] = []
        for ch in channels:
            if self._should_stop and self._should_stop():
                break
            posts = self._crawl_channel(ch, cutoff=cutoff, max_pages=max_pages)
            for post in posts:
                if is_likely_non_vacancy_post(post["text"]) is not None:
                    continue
                all_items.append(self._to_vacancy_item(post))
        # Свежие посты выше
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        all_items.sort(key=lambda v: v.get("published_at") or oldest, reverse=True)
        self._feed_cache[key] = all_items
        return list(all_items)

    def search_vacancies(
        self,
        query: str = "",
        area_id: str = "",
        period_days: int = 3,
        max_pages: int = 2,
        order_by: Optional[str] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> List[Dict[str, Any]]:
        items = self._collect_enabled_channels(period_days, max_pages)
        if not (query or "").strip():
            return items
        return [v for v in items if _matches_queries(v.get("raw_text", ""), [query])]

    def get_recommended_vacancies(
        self,
        resume_id: str = "",
        area_id: str = "",
        period_days: int = 3,
        max_pages: int = 3,
        order_by: Optional[str] = None,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> List[Dict[str, Any]]:
        return self._collect_enabled_channels(period_days, max_pages)

    # ---- детали поста / быстрый отклик по ссылке t.me/channel/123 ---------------------------

    def get_vacancy_details(self, vacancy_id: str) -> Dict[str, Any]:
        cached = self._post_cache.get(vacancy_id)
        if not cached:
            parsed_id = parse_vacancy_id(vacancy_id)
            if not parsed_id:
                return {}
            cid, mid = parsed_id
            post = self._fetch_single_post(cid, mid)
            if not post:
                return {}
            cached = self._to_vacancy_item(post)

        return {
            "id": vacancy_id,
            "title": cached["title"],
            "company": cached["company"],
            "description": cached["raw_text"],
            "skills": [],
            "salary": cached.get("salary") or "Не указана",
            "logo_url": cached.get("logo_url"),
            "experience": "Не указан",
            "employment": "Не указана",
            "schedule": "Не указан",
            "location": "Не указана",
            "alternate_url": cached["alternate_url"],
            "already_applied": False,
            "can_apply": False,
            "can_apply_directly": False,
            "source": cached["source"],
            "source_title": cached["source_title"],
            "contacts": cached["contacts"],
            "html_links": cached.get("html_links") or [],
            "channel_id": cached.get("channel_id"),
            "msg_id": cached.get("msg_id"),
        }

    def _fetch_single_post(self, channel_id: str, msg_id: int) -> Optional[Dict[str, Any]]:
        """Загружает один пост канала по channel_id и msg_id через t.me/s/."""
        for url in (
            f"https://t.me/s/{channel_id}/{msg_id}",
            f"https://t.me/s/{channel_id}?before={msg_id + 1}",
        ):
            try:
                resp = self._get(url)
            except requests.RequestException as e:
                logger.warning(f"Не удалось загрузить пост {channel_id}/{msg_id}: {e}")
                continue
            if resp.status_code != 200:
                continue
            parsed = parse_channel_page(resp.text, expected_channel=channel_id)
            for post in parsed["posts"]:
                if post["msg_id"] == msg_id:
                    post["channel_title"] = parsed["title"] or f"@{channel_id}"
                    post["channel_avatar"] = parsed["avatar_url"]
                    return post
        return None

    def get_vacancy_questions(self, vacancy_id: str) -> List[Dict[str, Any]]:
        return []

    def apply_to_vacancy(
        self,
        vacancy_id: str,
        resume_title_or_id: str,
        cover_letter: str,
        answers: Optional[Dict[str, Any]] = None,
        dry_run: bool = False,
    ) -> Tuple[bool, str]:
        return False, "Прямой отклик через Telegram API не поддерживается — используйте найденные контакты."


def _channel_to_contact_entry(ch: Any) -> Optional[Tuple[str, Dict[str, str], Dict[str, Any]]]:
    """Преобразует TelegramApplyChannel в (bucket_key, contact_entry, normalized_channel)."""
    kind = (getattr(ch, "kind", None) or (ch.get("kind") if isinstance(ch, dict) else "") or "link").lower()
    target = (getattr(ch, "target", None) or (ch.get("target") if isinstance(ch, dict) else "") or "").strip()
    label = (getattr(ch, "label", None) or (ch.get("label") if isinstance(ch, dict) else "") or "").strip()
    instruction = (getattr(ch, "instruction", None) or (ch.get("instruction") if isinstance(ch, dict) else "") or "").strip()
    is_primary = bool(getattr(ch, "is_primary", None) if not isinstance(ch, dict) else ch.get("is_primary"))
    if not target:
        return None

    if kind in ("telegram", "bot"):
        if target.startswith(("http://", "https://")):
            url = target
            m = re.search(r"t(?:elegram)?\.me/([a-zA-Z0-9_]+)", target, re.I)
            val = f"@{m.group(1)}" if m else target
        else:
            handle = target.lstrip("@")
            val = f"@{handle}"
            url = f"https://t.me/{handle}"
        bucket = "telegram"
        entry = {"value": val, "url": url}
    elif kind == "email":
        em = target.removeprefix("mailto:").strip()
        bucket = "emails"
        entry = {"value": em, "url": f"mailto:{em}"}
    elif kind == "phone":
        ph = target.removeprefix("tel:").strip()
        bucket = "phones"
        entry = {"value": ph, "url": "tel:" + re.sub(r"[^\d+]", "", ph)}
    else:
        url = target if target.startswith(("http://", "https://")) else f"https://{target}"
        host = urllib.parse.urlparse(url).netloc.removeprefix("www.") or url
        bucket = "links"
        entry = {"value": label or host, "url": url}

    normalized = {
        "kind": kind,
        "target": entry["value"] if bucket in ("telegram", "emails", "phones") else entry["url"],
        "url": entry["url"],
        "label": label or entry["value"],
        "instruction": instruction,
        "is_primary": is_primary,
    }
    return bucket, entry, normalized


def merge_parsed_tg_post(details: Dict[str, Any], parsed: Any) -> Dict[str, Any]:
    """Обогащает карточку ТГ-вакансии структурированными полями и проверенными каналами отклика."""
    merged = dict(details)
    if getattr(parsed, "title", ""):
        merged["title"] = parsed.title
    if getattr(parsed, "company", "") and parsed.company.lower() != "не указано":
        merged["company"] = parsed.company
    if getattr(parsed, "salary", "") and parsed.salary.lower() not in ("не указана", "не указано"):
        merged["salary"] = parsed.salary
    if getattr(parsed, "experience", ""):
        merged["experience"] = parsed.experience
    if getattr(parsed, "employment", ""):
        merged["employment"] = parsed.employment
    if getattr(parsed, "schedule", ""):
        merged["schedule"] = parsed.schedule
    if getattr(parsed, "location", ""):
        merged["location"] = parsed.location
    if getattr(parsed, "skills", None):
        merged["skills"] = list(parsed.skills)

    base_contacts = dict(merged.get("contacts") or {})
    buckets: Dict[str, List[Dict[str, str]]] = {k: [] for k in CONTACT_KEYS}
    apply_channels: List[Dict[str, Any]] = []
    seen_urls = set()

    for raw_ch in getattr(parsed, "apply_channels", None) or []:
        converted = _channel_to_contact_entry(raw_ch)
        if not converted:
            continue
        bucket, entry, norm_ch = converted
        if entry["url"] not in seen_urls:
            seen_urls.add(entry["url"])
            buckets[bucket].append(entry)
        apply_channels.append(norm_ch)

    # Если LLM не вернул каналы (или вернул пусто), используем детерминированный разбор из текста/анкоров
    if not apply_channels:
        for k in CONTACT_KEYS:
            buckets[k] = list(base_contacts.get(k) or [])
        for k, kind in (("telegram", "telegram"), ("emails", "email"), ("links", "link"), ("phones", "phone")):
            for c in buckets[k]:
                apply_channels.append({
                    "kind": kind,
                    "target": c.get("value") if kind != "link" else c.get("url"),
                    "url": c.get("url", ""),
                    "label": c.get("value", ""),
                    "instruction": "",
                    "is_primary": not apply_channels,
                })

    # Главный канал ставим первым, чтобы на кнопках он был приоритетным
    apply_channels.sort(key=lambda c: not bool(c.get("is_primary")))
    primary_snippet = next((buckets[k][0]["value"] for k in CONTACT_KEYS if buckets[k]), "")
    advice = (getattr(parsed, "apply_advice", "") or "").strip()
    if not advice:
        if apply_channels:
            top = apply_channels[0]
            advice = f"Откликнуться: {top['label']} ({top['target']})"
        else:
            advice = "Контакт для отклика в посте не найден — проверьте оригинальный пост"

    contacts_out = {
        **base_contacts,
        **buckets,
        "hidden": False,
        "can_apply": False,
        "can_apply_directly": False,
        "primary_snippet": primary_snippet,
        "apply_advice": advice,
        "apply_channels": apply_channels,
        "post_kind": getattr(parsed, "post_kind", "vacancy") or "vacancy",
    }
    merged["contacts"] = contacts_out
    return merged
