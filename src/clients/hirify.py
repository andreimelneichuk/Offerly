"""Клиент Hirify (hirify.me).

Список и карточки вакансий отдаёт публичный JSON ``api.hirify.me/api/*`` без авторизации.
Вход — через окно браузера: сессия Laravel Sanctum хранится в cookie, поэтому сохраняем
все cookie домена hirify.me целиком (имя сессионной cookie заранее неизвестно).

Отклик (``can_apply_directly=true``) — ``POST /api/user/applications``, как кнопка «Откликнуться» на сайте.
"""
import html
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.clients.base import StopRequestedError, sleep_interruptible
from src.clients.habr import _parse_iso, _strip_html
from src.core.contacts import APPLY_SUPPORTED, APPLYABLE_SOURCES, refresh_stored_contacts  # noqa: F401
from src.core.paths import get_app_data_dir
from src.db import database

logger = logging.getLogger("HirifyClient")

SESSION_CONFIG_KEY = "hirify_session_cookies"
# Коды специализаций через запятую (фильтр specializations у API ленты); пусто — вся лента
SPECIALIZATIONS_CONFIG_KEY = "hirify_specializations"
# Источники ленты: в базе «ключ:режим» через запятую, режим — off / eval / apply
SOURCES_CONFIG_KEY = "search_sources"
ALL_SOURCE_KEYS = {"hh", "telegram", "ru_global", "global", "ru", "hirify"}
SOURCE_MODES = ("off", "eval", "apply")
DEFAULT_SOURCE_MODES = {"hh": "apply", "hirify": "apply", "telegram": "off", "ru_global": "off", "global": "off", "ru": "off"}
# Значение source_secondary в карточке вакансии → ключ источника в настройках
ORIGIN_KEYS = {"hh": "hh", "telegram": "telegram", "ru-global": "ru_global", "global": "global", "ru": "ru", "hirify_recruiter": "hirify"}
SOURCE_TITLES = {
    "hh": "HeadHunter",
    "telegram": "Telegram",
    "ru_global": "Ru-global",
    "global": "Global",
    "ru": "Российские",
    "hirify": "Hirify",
}
CONTACT_KEYS = ("telegram", "emails", "links", "phones")
# В тексте — только номера в явном формате (+7…, 8…, +код страны), иначе ловятся зарплаты и годы
TEXT_PHONE_RE = re.compile(r'(?<![\w+/.-])(?:(?:\+7|8)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}|\+[1-9]\d{9,13})(?![\d-])')
BARE_PHONE_RE = re.compile(r'\+?\d[\d\s()\-]{5,19}')
BARE_DOMAIN_RE = re.compile(r'[\w-]+(?:\.[\w-]+)*\.[a-zA-Z]{2,}(?:/\S*)?')
IMAGE_EXT_RE = re.compile(r'\.(png|jpe?g|gif|svg|webp|ico|bmp)(?:[?#].*)?$', re.I)
COOKIE_DOMAINS = ("hirify.me", "api.hirify.me")
# Вакансии без работодателя и со скам-признаками не показываем
EXCLUDED_FLAGS = ("is_archived", "is_scam", "is_potential_scam")

IGNORED_TG_WORDS = {
    "context", "param", "return", "returns", "author", "decorator", "staticmethod",
    "classmethod", "type", "pytest", "override", "gmail", "mail", "yandex", "here",
    "channel", "all", "everyone", "media", "2x", "3x", "rub", "usd", "eur",
    "property", "dataclass", "abstractmethod", "router", "fixture", "validator",
    "task", "model", "deprecated", "final", "abstract", "field", "schema",
    "endpoint", "route", "require", "required", "see", "example", "patch", "mock"
}


def apply_flags(item: Dict[str, Any]) -> Dict[str, Any]:
    """Источник вакансии и возможность прямого отклика — единственное место, где это решается."""
    source_key = ORIGIN_KEYS.get(item.get("source_secondary")) or "hirify"
    can_apply_directly = bool(item.get("can_apply_directly", source_key == "hh"))
    return {
        "source": source_key,
        "source_key": source_key,
        "source_title": SOURCE_TITLES.get(source_key, source_key),
        "can_apply_directly": can_apply_directly,
        "can_apply": APPLY_SUPPORTED and source_key in APPLYABLE_SOURCES and can_apply_directly,
    }


def merge_revealed_contacts(contacts: Optional[Dict[str, Any]], revealed: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Добавляет раскрытые контакты к извлечённым из текста. Вид определяем по значению: поле type у Hirify врёт."""
    merged = dict(contacts or {})
    buckets = {key: list(merged.get(key) or []) for key in CONTACT_KEYS}
    for c in revealed or []:
        kind, value = (c.get("type") or "").lower(), (c.get("value") or "").strip()
        if not value:
            continue
        found = parse_hirify_contacts(value)
        if not any(found[key] for key in CONTACT_KEYS):
            found = _bare_contact(kind, value)
        for key in CONTACT_KEYS:
            known = {x["url"] for x in buckets[key]}
            buckets[key] += [entry for entry in found.get(key, []) if entry["url"] not in known]
    merged.update(buckets, hidden=False, revealed=True)
    merged["primary_snippet"] = next((buckets[key][0]["value"] for key in CONTACT_KEYS if buckets[key]), "")
    return merged


def _bare_contact(kind: str, value: str) -> Dict[str, List[Dict[str, str]]]:
    """Значение без явных признаков (домен без схемы, короткий номер, ник без @); ник берём только при type=telegram."""
    if BARE_DOMAIN_RE.fullmatch(value):
        url = f"https://{value}"
        return {"links": [{"value": urllib.parse.urlparse(url).netloc, "url": url}]}
    if BARE_PHONE_RE.fullmatch(value):
        return {"phones": [{"value": value, "url": "tel:" + re.sub(r"[^\d+]", "", value)}]}
    if kind == "telegram" and re.fullmatch(r"@?[a-zA-Z0-9_]{4,32}", value):
        handle = value.lstrip("@")
        return {"telegram": [{"value": f"@{handle}", "url": f"https://t.me/{handle}"}]}
    logger.warning(f"Не удалось разобрать контакт Hirify с type={kind!r}")
    return {}


def parse_hirify_contacts(text: str, extra_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Извлекает Telegram, Email и внешние ссылки для отклика из текста и полей вакансии."""
    extra = extra_data or {}
    combined = html.unescape(text or "")
    for field in ("contact", "contacts", "telegram", "email", "application_channel", "external_url", "url", "link"):
        val = str(extra.get(field) or "")
        if val:
            combined += f" {html.unescape(val)}"

    # 1. Telegram (@username, t.me/username)
    tgs = []
    tgs_url = re.findall(r'(?:https?://)?t(?:elegram)?\.me/(?!joinchat/|share/|\+)([a-zA-Z0-9_]{4,32})', combined, re.I)
    tgs_handle = re.findall(r'(?<![\w.-])@([a-zA-Z0-9_]{4,32})(?![\w]|\.[a-zA-Z0-9])', combined)
    for t in tgs_url + tgs_handle:
        tl = t.lower()
        if tl not in IGNORED_TG_WORDS and not tl.endswith("channel"):
            formatted = f"@{t}"
            if formatted not in [x["value"] for x in tgs]:
                tgs.append({"value": formatted, "url": f"https://t.me/{t}"})

    # 2. Email
    emails = []
    raw_emails = re.findall(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,7}\b', combined)
    for em in raw_emails:
        if not IMAGE_EXT_RE.search(em):
            if em not in [x["value"] for x in emails]:
                emails.append({"value": em, "url": f"mailto:{em}"})

    # 3. Внешние ссылки для отклика (forms, notion, ats)
    links = []
    all_links = re.findall(r'https?://[^\s<>\"\'\)]+', combined)
    for l in all_links:
        clean_l = l.rstrip(".,;:!?")
        if IMAGE_EXT_RE.search(clean_l):
            continue
        if not re.search(r'(?:t(?:elegram)?\.me|api\.hirify\.me|hirify\.me)', clean_l, re.I):
            domain_m = re.search(r'https?://([^/]+)', clean_l)
            domain = domain_m.group(1) if domain_m else clean_l
            if clean_l not in [x["url"] for x in links]:
                links.append({"value": domain, "url": clean_l})

    # 4. Телефоны: ссылки вырезаем, чтобы не принять за номер цифры из URL
    phones = []
    for ph in TEXT_PHONE_RE.findall(re.sub(r'https?://\S+', ' ', combined)):
        url = "tel:" + re.sub(r"[^\d+]", "", ph)
        if url not in [x["url"] for x in phones]:
            phones.append({"value": ph.strip(), "url": url})

    primary = next((b[0]["value"] for b in (tgs, emails, links, phones) if b), "")

    return {
        # Hirify прячет контакт за %contact_placeholder% — раскрывается отдельным запросом (reveal_contacts)
        "hidden": "%contact_placeholder%" in combined and not (tgs or emails or phones),
        "telegram": tgs,
        "emails": emails,
        "links": links,
        "phones": phones,
        "primary_snippet": primary,
    }


class HirifyAuthError(RuntimeError):
    """Сессия Hirify отсутствует или истекла."""


class HirifyLimitError(RuntimeError):
    """Бесплатные раскрытия контактов закончились."""


class HirifyPremiumVacancy(Exception):
    """Раскрытие расходует лимит, а вызывающий просил только бесплатные (premium=false)."""


class HirifyClient:
    PLATFORM = "hirify"
    BASE_URL = "https://api.hirify.me"
    SITE_URL = "https://hirify.me"
    ID_PREFIX = "hirify_"
    PROFILE_RESUME_ID = "hirify_profile"
    USER_AGENT = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
    # Лимит API — 60 запросов в минуту
    REQUEST_DELAY_SEC = 1.1
    REQUEST_TIMEOUT_SEC = 20
    LOGIN_POLL_SEC = 2
    LOGIN_TIMEOUT_SEC = 15 * 60

    _lock = threading.RLock()
    _busy = False
    _profile_cache: Optional[Dict[str, Any]] = None
    _tree_cache: Optional[Dict[str, Any]] = None

    @classmethod
    def is_busy(cls) -> bool:
        return cls._busy

    def __init__(self, session_cookies: Optional[List[Dict[str, str]]] = None):
        if session_cookies is None:
            session_cookies = self._load_saved_cookies()
        self._cookies = session_cookies
        self._http: Optional[requests.Session] = None
        self._last_request = 0.0
        # Лента одна на все запросы и резюме: в рамках клиента обходим её один раз на каждый набор параметров
        self._search_cache: Dict[Tuple, List[Dict[str, Any]]] = {}

    # ---- жизненный цикл ---------------------------------------------------------------------

    def start(self, headless: bool = True, args: List[str] = None):
        self._session()

    def stop(self):
        if self._http:
            self._http.close()
            self._http = None

    def _session(self) -> requests.Session:
        if not self._http:
            http = requests.Session()
            # Sanctum пускает запросы с сессией только с Origin/Referer сайта и заголовком XSRF, как фронтенд
            http.headers.update({
                "User-Agent": self.USER_AGENT, "Accept-Language": "ru,en;q=0.8",
                "Origin": self.SITE_URL, "Referer": f"{self.SITE_URL}/",
            })
            for cookie in self._cookies:
                # Точка в начале домена — cookie уходят и на hirify.me, и на api.hirify.me
                http.cookies.set(cookie["name"], cookie["value"], domain=f".{cookie.get('domain', 'hirify.me')}", path="/")
                if cookie["name"] == "XSRF-TOKEN":
                    http.headers["X-XSRF-TOKEN"] = urllib.parse.unquote(cookie["value"])
            self._http = http
        return self._http

    RETRY_ATTEMPTS = 3
    RETRY_BACKOFF_SEC = (0.5, 1.5)
    RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

    def set_should_stop(self, should_stop) -> None:
        self._should_stop = should_stop

    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        is_get = method.upper() == "GET"
        attempts = self.RETRY_ATTEMPTS if is_get else 1
        kwargs.setdefault("timeout", self.REQUEST_TIMEOUT_SEC)
        if not url.startswith("http"):
            url = f"{self.BASE_URL}{url}"
        stop_fn = getattr(self, "_should_stop", None)

        last_exc = None
        for attempt in range(attempts):
            if stop_fn and stop_fn():
                raise StopRequestedError("Запрос к Hirify прерван пользователем")
            with self._lock:
                wait = self.REQUEST_DELAY_SEC - (time.time() - self._last_request)
                if wait > 0 and sleep_interruptible(wait, stop_fn):
                    raise StopRequestedError("Ожидание Hirify прервано пользователем")
                try:
                    resp = self._session().request(method, url, **kwargs)
                    self._last_request = time.time()
                except (requests.Timeout, requests.ConnectionError) as e:
                    self._last_request = time.time()
                    last_exc = e
                    if attempt + 1 >= attempts:
                        raise
                    delay = self.RETRY_BACKOFF_SEC[min(attempt, len(self.RETRY_BACKOFF_SEC) - 1)]
                    logger.warning(f"Сетевой сбой Hirify ({e}), повтор через {delay}с ({attempt + 1}/{attempts})...")
                    if sleep_interruptible(delay, stop_fn):
                        raise StopRequestedError("Повтор запроса Hirify прерван пользователем")
                    continue
            if is_get and resp.status_code in self.RETRY_STATUS_CODES and attempt + 1 < attempts:
                delay = self.RETRY_BACKOFF_SEC[min(attempt, len(self.RETRY_BACKOFF_SEC) - 1)]
                logger.warning(f"Hirify вернула {resp.status_code} для {url}, повтор через {delay}с ({attempt + 1}/{attempts})...")
                if sleep_interruptible(delay, stop_fn):
                    raise StopRequestedError("Повтор запроса Hirify прерван пользователем")
                continue
            return resp
        raise last_exc

    def _get_json(self, path: str, params: Dict[str, Any] = None) -> Dict[str, Any]:
        resp = self._request("GET", path, params=params, headers={"Accept": "application/json"})
        if resp.status_code != 200:
            raise RuntimeError(f"Hirify вернула {resp.status_code} для {path}")
        return resp.json()

    # ---- сессия ----------------------------------------------------------------------------

    @staticmethod
    def _load_saved_cookies() -> List[Dict[str, str]]:
        raw = database.get_config_value(SESSION_CONFIG_KEY) or ""
        try:
            cookies = json.loads(raw) if raw else []
        except ValueError:
            return []
        return [c for c in cookies if isinstance(c, dict) and c.get("name") and c.get("value")]

    @property
    def has_cookies(self) -> bool:
        return bool(self._cookies)

    def check_session_and_get_info(self, attempts: int = 2) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """Проверка через /auth/user: 401 — сессии нет, 200 — вход выполнен."""
        if not self._cookies:
            return False, None
        for _ in range(max(1, attempts)):
            try:
                resp = self._request("GET", "/auth/user", headers={"Accept": "application/json"})
            except requests.RequestException as e:
                logger.warning(f"Не удалось проверить сессию Hirify: {e}")
                continue
            if resp.status_code == 401:
                return False, None
            if resp.status_code != 200:
                continue
            return True, self._user_info(resp.json())
        return False, None

    def _user_info(self, data: Any) -> Dict[str, Any]:
        """Имя и аватар из ответа /auth/user. Структуру ответа точно не знаем, поэтому берём то, что есть."""
        user = data.get("user", data) if isinstance(data, dict) else {}
        if not isinstance(user, dict):
            user = {}
        name = (user.get("name") or user.get("first_name") or user.get("email") or "").strip()
        return {
            "first_name": name or "Пользователь Hirify",
            "last_name": "",
            "middle_name": "",
            "email": user.get("email") or "",
            "avatar": None,
            "login": str(user.get("id") or ""),
            "platform": self.PLATFORM,
        }

    def is_logged_in(self) -> bool:
        return self.check_session_and_get_info()[0]

    def open_login_browser(self):
        """Окно входа на hirify.me. Все cookie домена сохраняются, как только сессия подтверждена через /auth/user.

        Вход выполняет владелец аккаунта в окне браузера. Пароль и код из письма сюда не попадают.
        """
        from playwright.sync_api import sync_playwright
        from src.clients.habr import HabrCareerClient

        profile_dir = os.path.join(get_app_data_dir(), "hirify_session")
        os.makedirs(profile_dir, exist_ok=True)
        HirifyClient._busy = True
        try:
            with sync_playwright() as pw:
                context = HabrCareerClient._launch_login_context(pw, profile_dir)
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    try:
                        page.goto(self.SITE_URL, wait_until="domcontentloaded", timeout=20000)
                    except Exception as e:
                        logger.warning(f"Навигация на hirify.me: {e}")
                    logger.info("Окно входа в Hirify открыто. Войдите в аккаунт — окно закроется само.")
                    deadline = time.time() + self.LOGIN_TIMEOUT_SEC
                    while context.pages and not page.is_closed() and time.time() < deadline:
                        cookies = self._collect_cookies(context)
                        if any(c["name"] == "XSRF-TOKEN" for c in cookies) and self._probe(cookies):
                            database.set_config_value(SESSION_CONFIG_KEY, json.dumps(cookies))
                            self._cookies = cookies
                            self.stop()
                            logger.info("Сессия Hirify сохранена.")
                            return
                        time.sleep(self.LOGIN_POLL_SEC)
                finally:
                    context.close()
        finally:
            HirifyClient._busy = False

    @staticmethod
    def _collect_cookies(context) -> List[Dict[str, str]]:
        return [
            {"name": c["name"], "value": c["value"], "domain": c["domain"].lstrip(".")}
            for c in context.cookies(f"https://{COOKIE_DOMAINS[0]}")
            + context.cookies(f"https://{COOKIE_DOMAINS[1]}")
        ]

    def _probe(self, cookies: List[Dict[str, str]]) -> bool:
        probe = HirifyClient(session_cookies=cookies)
        try:
            return probe.check_session_and_get_info(attempts=1)[0]
        finally:
            probe.stop()

    # ---- поиск вакансий ----------------------------------------------------------------------

    @staticmethod
    def _salary_text(salary: Optional[Dict[str, Any]]) -> Optional[str]:
        if not salary:
            return None
        low, high = salary.get("min"), salary.get("max")
        if low is None and high is None:
            return None
        amount = f"{low}–{high}" if low is not None and high is not None else str(low if low is not None else high)
        period = {"month": "в мес.", "year": "в год", "hour": "в час"}.get(salary.get("salary_period"), "")
        return " ".join(p for p in (amount, salary.get("currency"), period) if p)

    def _vacancy_list_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        published = _parse_iso(item.get("created_at"))
        company = (item.get("company_title") or "").strip()
        # %hirify_global% — компания скрыта, в интерфейсе показываем заглушку
        if not company or company == "%hirify_global%":
            company = "Не указано"
        flags = apply_flags(item)
        contacts = parse_hirify_contacts(item.get("text") or item.get("snippet") or "", item)
        contacts.update(can_apply=flags["can_apply"], can_apply_directly=flags["can_apply_directly"])
        return {
            "id": f"{self.ID_PREFIX}{item.get('id')}",
            "title": (item.get("title") or "").strip(),
            "company": company,
            "alternate_url": f"{self.SITE_URL}/jobs/{item.get('slug') or item.get('id')}",
            "published_at": published,
            "created_at": published,
            "responses_count": None,
            "salary": self._salary_text(item.get("salary")),
            "logo_url": None,
            **flags,
            "contacts": contacts,
        }

    def get_specialization_tree(self) -> Dict[str, Any]:
        """Дерево специализаций для выбора фильтра. Публичный справочник, кэшируется на процесс."""
        if HirifyClient._tree_cache is None:
            HirifyClient._tree_cache = self._get_json("/api/dictionary/specializations/tree")
        return HirifyClient._tree_cache

    @staticmethod
    def source_modes() -> Dict[str, str]:
        """Режим каждого источника. Не сохранённые в базе — по умолчанию."""
        modes = dict(DEFAULT_SOURCE_MODES)
        raw = database.get_config_value(SOURCES_CONFIG_KEY)
        if raw:
            for part in raw.split(","):
                key, _, mode = part.strip().partition(":")
                if key in ALL_SOURCE_KEYS and mode in SOURCE_MODES:
                    modes[key] = mode
        return modes

    @classmethod
    def selected_sources(cls) -> List[str]:
        """Источники для фильтра ленты — все, кроме выключенных. Если включены все — фильтр не передаём."""
        active = sorted(key for key, mode in cls.source_modes().items() if mode != "off")
        return [] if set(active) == ALL_SOURCE_KEYS else active

    @staticmethod
    def selected_specializations() -> List[str]:
        raw = database.get_config_value(SPECIALIZATIONS_CONFIG_KEY) or ""
        return [code.strip() for code in raw.split(",") if code.strip()]

    def _search(self, period_days: Optional[int], max_pages: int) -> List[Dict[str, Any]]:
        specializations = self.selected_specializations()
        sources = self.selected_sources()
        key = (period_days, max_pages, tuple(specializations), tuple(sources))
        if key not in self._search_cache:
            self._search_cache[key] = self._crawl_feed(period_days, max_pages, specializations, sources)
        return list(self._search_cache[key])

    def _crawl_feed(self, period_days: Optional[int], max_pages: int,
                    specializations: List[str], sources: List[str]) -> List[Dict[str, Any]]:
        cutoff = datetime.now(timezone.utc) - timedelta(days=period_days) if period_days else None
        found: Dict[str, Dict[str, Any]] = {}
        for page in range(1, max(1, max_pages) + 1):
            params: Dict[str, Any] = {"page": page}
            if specializations:
                params["specializations"] = ",".join(specializations)
            if sources:
                params["sources"] = ",".join(sources)
            try:
                data = self._get_json("/api/vacancies", params)
            except (RuntimeError, requests.RequestException, ValueError) as e:
                logger.warning(f"Поиск на Hirify (стр. {page}) не удался: {e}")
                break
            items = data.get("data") or []
            modes = self.source_modes()
            for raw in items:
                if any(raw.get(flag) for flag in EXCLUDED_FLAGS):
                    continue
                # Фильтр sources пропускает и вакансии с соседних источников; выключенный источник отбрасываем здесь
                if modes.get(ORIGIN_KEYS.get(raw.get("source_secondary")), "apply") == "off":
                    continue
                vac = self._vacancy_list_item(raw)
                if cutoff and vac["published_at"] and vac["published_at"] < cutoff:
                    continue
                found[vac["id"]] = vac
            if not data.get("next_page_url") or not items:
                break
        return list(found.values())

    def search_vacancies(self, query: str = None, area_id: str = None, period_days: int = 3, max_pages: int = 2,
                         order_by: Optional[str] = None) -> List[Dict[str, Any]]:
        """Параметр query API не фильтрует, поэтому поиск — это обход ленты с отсечкой по периоду."""
        logger.info(f"Поиск на Hirify (период {period_days or '∞'} дн., страниц до {max_pages})...")
        vacancies = self._search(period_days, max_pages)
        logger.info(f"Найдено {len(vacancies)} вакансий на Hirify")
        return vacancies

    def get_recommended_vacancies(self, resume_id: str, area_id: str = None, period_days: int = 3, max_pages: int = 3,
                                  order_by: Optional[str] = None) -> List[Dict[str, Any]]:
        """Персональной выдачи пока нет: используем общую ленту. Подбор по профилю — отдельная задача."""
        return self._search(period_days, max_pages)

    # ---- детали вакансии ---------------------------------------------------------------------

    @staticmethod
    def _bare_id(vacancy_id: str) -> str:
        return str(vacancy_id).replace(HirifyClient.ID_PREFIX, "", 1)

    def get_vacancy_details(self, vacancy_id: str) -> Dict[str, Any]:
        try:
            vac = self._get_json(f"/api/vacancies/{self._bare_id(vacancy_id)}")
        except (RuntimeError, requests.RequestException, ValueError) as e:
            logger.error(f"Не удалось получить вакансию {vacancy_id}: {e}")
            return {}
        if not vac or not vac.get("id"):
            return {}
        company = (vac.get("company_title") or "").strip()
        if not company or company == "%hirify_global%":
            company = "Не указано"
        locations = ", ".join(vac.get("allowed_locations") or []) or "Не указана"
        flags = apply_flags(vac)
        description = _strip_html(vac.get("text") or "")
        contacts = parse_hirify_contacts(vac.get("text") or description, vac)
        contacts.update(can_apply=flags["can_apply"], can_apply_directly=flags["can_apply_directly"])
        return {
            "id": vacancy_id,
            "title": (vac.get("title") or "").strip(),
            "company": company,
            "description": description,
            "skills": [s for s in (vac.get("main_stack") or []) if isinstance(s, str)],
            "salary": self._salary_text(vac.get("salary")) or "Не указана",
            "logo_url": None,
            "experience": ", ".join(g.get("name", "") for g in (vac.get("grades") or []) if isinstance(g, dict)) or "Не указан",
            "employment": vac.get("work_type") or "Не указана",
            "schedule": ", ".join(vac.get("work_format") or []) or "Не указан",
            "location": locations,
            "alternate_url": f"{self.SITE_URL}/jobs/{vac.get('slug') or self._bare_id(vacancy_id)}",
            "already_applied": bool(vac.get("has_applied")),
            "responses_left": None,
            **flags,
            "application_channel": vac.get("application_channel"),
            "contacts_type": vac.get("contacts_type") or [],
            "contacts": contacts,
            # eval — вакансию оцениваем, но не откликаемся (режим источника, с которого она пришла)
            "origin_mode": self.source_modes().get(ORIGIN_KEYS.get(vac.get("source_secondary")), "apply"),
        }

    def get_vacancy_questions(self, vacancy_id: str) -> List[Dict[str, Any]]:
        """Анкеты работодателя на Hirify не видны в публичном API."""
        return []

    # ---- отклик ----------------------------------------------------------------------------

    def apply_to_vacancy(self, vacancy_id: str, resume_title_or_id: str, cover_letter: str,
                         answers: Dict[str, Any] = None, dry_run: bool = False) -> Tuple[bool, str]:
        if dry_run:
            return True, "DRY_RUN"
        # Сайт передаёт в profile_id номер анкеты у пользователя (profile_id), а не её id
        profile = self._find_profile(self._fetch_profile(), resume_title_or_id)
        if profile.get("profile_id") is None:
            return False, "Анкета Hirify не найдена — войдите в Hirify заново"
        try:
            vacancy_id_num = int(self._bare_id(vacancy_id))
        except ValueError:
            return False, f"Некорректный id вакансии Hirify: {vacancy_id}"
        body = {"vacancy_id": vacancy_id_num, "profile_id": profile["profile_id"],
                "cover_letter": cover_letter or None, "source": "direct"}
        try:
            resp = self._request("POST", "/api/user/applications", json=body,
                                 headers={"Accept": "application/json"})
        except requests.RequestException as e:
            return False, f"Hirify недоступна: {e}"
        if resp.status_code in (401, 419):
            return False, "Сессия Hirify истекла — войдите заново"
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code in (200, 201):
            return True, ""
        message = self._error_message(data) or f"Hirify вернула {resp.status_code}"
        if "already applied" in message.lower():
            return True, "ALREADY_APPLIED"
        return False, message

    @staticmethod
    def _error_message(data: Any) -> str:
        """Первая ошибка валидации Laravel или общее сообщение — так же, как показывает сайт."""
        if not isinstance(data, dict):
            return ""
        for messages in (data.get("errors") or {}).values():
            if isinstance(messages, list) and messages:
                return str(messages[0])
        return str(data.get("message") or "")

    def reveal_contacts(self, vacancy_id: str, allow_premium: bool = True) -> Dict[str, Any]:
        """Раскрывает скрытый контакт вакансии, как кнопка «Показать контакты» на сайте.

        Hirify считает раскрытия (access_type, remaining_attempts) и отличает автоматизацию,
        поэтому вызываем по одной и в темпе _request. Лимит расходуют только вакансии с premium=true;
        с allow_premium=False на них поднимается HirifyPremiumVacancy без запроса на раскрытие.
        """
        vac = self._get_json(f"/api/vacancies/{self._bare_id(vacancy_id)}")
        vac = vac.get("data", vac) if isinstance(vac, dict) else {}
        if vac.get("premium") and not allow_premium:
            raise HirifyPremiumVacancy(vacancy_id)
        slug = vac.get("slug") or self._bare_id(vacancy_id)
        resp = self._request("POST", f"/api/vacancies/{slug}/contacts", headers={"Accept": "application/json"})
        if resp.status_code in (401, 419):
            raise HirifyAuthError("Сессия Hirify истекла — войдите заново")
        try:
            data = resp.json()
        except ValueError:
            data = {}
        if resp.status_code == 403 and data.get("available_attempts") == 0:
            raise HirifyLimitError("Бесплатные раскрытия контактов Hirify закончились")
        if resp.status_code != 200 or not isinstance(data.get("contacts"), list):
            raise RuntimeError(data.get("message") or f"Hirify вернула {resp.status_code} при раскрытии контакта")
        base = parse_hirify_contacts(vac.get("text") or "", vac)
        base.update(apply_flags(vac))
        contacts = merge_revealed_contacts(base, data["contacts"])
        contacts["remaining_attempts"] = data.get("remaining_attempts")
        return contacts

    # ---- резюме (профиль Hirify) ------------------------------------------------------------

    def _fetch_profile(self) -> Dict[str, Any]:
        """Ответ /api/profile: аккаунт с полем profiles — список анкет (резюме). Без входа отдаёт 401."""
        if HirifyClient._profile_cache is not None:
            return HirifyClient._profile_cache
        if not self._cookies:
            return {}
        try:
            resp = self._request("GET", "/api/profile", headers={"Accept": "application/json"})
        except requests.RequestException as e:
            logger.error(f"Не удалось получить профиль Hirify: {e}")
            return {}
        if resp.status_code != 200:
            return {}
        HirifyClient._profile_cache = resp.json() or {}
        return HirifyClient._profile_cache

    @staticmethod
    def _profiles(account: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Анкеты аккаунта: сначала заполненные, затем черновики."""
        profiles = [p for p in account.get("profiles") or [] if isinstance(p, dict)]
        return sorted(profiles, key=lambda p: p.get("status") != "completed")

    @classmethod
    def _main_profile(cls, account: Dict[str, Any]) -> Dict[str, Any]:
        return (cls._profiles(account) or [{}])[0]

    @classmethod
    def _profile_resume_id(cls, profile: Dict[str, Any]) -> str:
        return f"{cls.PROFILE_RESUME_ID}_{profile.get('id')}" if profile.get("id") is not None else cls.PROFILE_RESUME_ID

    @classmethod
    def _find_profile(cls, account: Dict[str, Any], resume_id: Optional[str]) -> Dict[str, Any]:
        """Анкета по id резюме; неизвестный или старый общий id — основная анкета."""
        for profile in cls._profiles(account):
            if cls._profile_resume_id(profile) == resume_id:
                return profile
        return cls._main_profile(account)

    @staticmethod
    def _names(items: Any) -> List[str]:
        return [i.get("name") or i.get("title") or "" for i in items or [] if isinstance(i, dict)]

    def get_my_resumes(self) -> List[Dict[str, Any]]:
        account = self._fetch_profile()
        return [{
            "id": self._profile_resume_id(profile),
            "title": profile.get("title") or "Профиль Hirify",
            "updated_at": "Профиль Hirify" if profile.get("status") == "completed" else "Черновик Hirify",
        } for profile in self._profiles(account)]

    def get_applicant_profile(self) -> Dict[str, str]:
        account = self._fetch_profile()
        first, _, last = (account.get("name") or "").partition(" ")
        gender = self._main_profile(account).get("gender") or ""
        return {
            "first_name": first,
            "last_name": last,
            "gender": {"male": "Мужской", "female": "Женский"}.get(gender, gender),
        }

    def get_resume(self, resume_id: str = None, full: bool = False) -> Dict[str, Any]:
        """Анкета в формате, который понимает format_hh_resume_to_text.

        Для промптов опыт урезается; full=True — анкета целиком (подгонка резюме под вакансию)."""
        account = self._fetch_profile()
        profile = self._find_profile(account, resume_id)
        if not profile:
            return {}
        first, _, last = (account.get("name") or "").partition(" ")
        gender = profile.get("gender") or ""
        # Подзаголовки разделяют части анкеты: иначе группы технологий и образование читаются как продолжение
        # последнего подраздела «О себе» (например, «Проектов»)
        skills_text = "\n".join(t for t in (profile.get("summary"),
                                             profile.get("skills_description") and "Технологии:\n" + profile["skills_description"]) if t)
        education = [
            f"{e.get('title') or ''} — {e.get('institution_name') or ''}".strip(" —")
            for e in profile.get("educations") or []
        ]
        languages = [l["language"] + (f" ({l['level']})" if l.get("level") not in (None, "", "None") else "")
                     for l in profile.get("languages") or [] if l.get("language")]
        if education:
            skills_text += "\nОбразование:\n" + "\n".join(education)
        if languages:
            skills_text += "\nЯзыки: " + ", ".join(languages)
        return {
            "title": profile.get("title") or "Профиль Hirify",
            "first_name": first,
            "last_name": last,
            "gender": {"male": "Мужской", "female": "Женский"}.get(gender, gender),
            "location": ", ".join(self._names(profile.get("cities")) or self._names(profile.get("regions"))),
            "skills": skills_text,
            "key_skills": [{"name": n} for n in self._names(profile.get("skills")) if n],
            "experience": [
                {
                    "company": e.get("company_name") or "",
                    "position": e.get("title") or "",
                    "description": (e.get("description") or "") if full else (e.get("description") or "")[:2500],
                    "period": " — ".join(x for x in (e.get("start_date"), e.get("end_date") or "по наст. время") if x),
                }
                for e in (profile.get("experiences") or [])[:None if full else 6]
            ],
        }
