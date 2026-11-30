"""Клиент Хабр Карьеры.

У Хабр Карьеры нет публичного API для соискателей (документированный API — для работодателей),
поэтому клиент работает с тем же JSON, что и сайт: ``/api/frontend/*`` и SSR-состоянием страниц.
Авторизация — по cookie ``_career_session`` (сохраняется в app_config).

Поверхность методов совпадает с ``HHBrowserClient``, поэтому пайплайн и роуты работают с любым из них.
"""
import base64
import html as html_lib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from src.clients.base import StopRequestedError, sleep_interruptible
from src.core.paths import get_app_data_dir
from src.db import database

logger = logging.getLogger("HabrClient")

SESSION_CONFIG_KEY = "habr_session_cookie"
REMOTE_ONLY_CONFIG_KEY = "habr_remote_only"
COOKIE_NAME = "_career_session"


class HabrAuthError(RuntimeError):
    """Сессия Хабр Карьеры отсутствует или истекла."""


def _strip_html(raw: str) -> str:
    text = re.sub(r"<(br|/p|/li|/h\d|/div)\s*/?>", "\n", raw or "", flags=re.I)
    text = re.sub(r"<li[^>]*>", "• ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_lib.unescape(text).replace("\xa0", " ")
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def _parse_iso(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def normalize_cookie(raw: str) -> str:
    """Принимает значение куки целиком, «name=value» или строку Cookie и возвращает значение _career_session."""
    raw = (raw or "").strip().strip(";")
    match = re.search(rf"{COOKIE_NAME}=([^;\s]+)", raw)
    return match.group(1) if match else raw


class HabrCareerClient:
    PLATFORM = "habr"
    BASE_URL = "https://career.habr.com"
    ID_PREFIX = "habr_"
    PROFILE_RESUME_ID = "habr_profile"
    USER_AGENT = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    )
    REQUEST_DELAY_SEC = 0.4
    REQUEST_TIMEOUT_SEC = 20
    PAGE_SIZE = 25
    MAX_PROFILE_SKILL_QUERIES = 8
    SUITABLE_MAX_PAGES = 20

    _lock = threading.RLock()
    _busy = False
    _profile_cache: Optional[Dict[str, Any]] = None

    @classmethod
    def is_busy(cls) -> bool:
        return cls._busy

    def __init__(self, session_cookie: Optional[str] = None):
        self._cookie = normalize_cookie(session_cookie or database.get_config_value(SESSION_CONFIG_KEY) or "")
        self._http: Optional[requests.Session] = None
        self._last_request = 0.0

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
            http.headers.update({"User-Agent": self.USER_AGENT, "Accept-Language": "ru,en;q=0.8"})
            if self._cookie:
                http.cookies.set(COOKIE_NAME, self._cookie, domain="career.habr.com", path="/")
            self._http = http
        return self._http

    RETRY_ATTEMPTS = 3
    RETRY_BACKOFF_SEC = (0.5, 1.5)
    RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

    def set_should_stop(self, should_stop) -> None:
        self._should_stop = should_stop

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        is_get = method.upper() == "GET"
        attempts = self.RETRY_ATTEMPTS if is_get else 1
        url = path if path.startswith("http") else f"{self.BASE_URL}{path}"
        kwargs.setdefault("timeout", self.REQUEST_TIMEOUT_SEC)
        stop_fn = getattr(self, "_should_stop", None)

        last_exc = None
        for attempt in range(attempts):
            if stop_fn and stop_fn():
                raise StopRequestedError("Запрос к Хабр Карьере прерван пользователем")
            with self._lock:
                wait = self.REQUEST_DELAY_SEC - (time.time() - self._last_request)
                if wait > 0 and sleep_interruptible(wait, stop_fn):
                    raise StopRequestedError("Ожидание Хабр Карьеры прервано пользователем")
                try:
                    resp = self._session().request(method, url, **kwargs)
                    self._last_request = time.time()
                except (requests.Timeout, requests.ConnectionError) as e:
                    self._last_request = time.time()
                    last_exc = e
                    if attempt + 1 >= attempts:
                        raise
                    delay = self.RETRY_BACKOFF_SEC[min(attempt, len(self.RETRY_BACKOFF_SEC) - 1)]
                    logger.warning(f"Сетевой сбой Хабр Карьеры ({e}), повтор через {delay}с ({attempt + 1}/{attempts})...")
                    if sleep_interruptible(delay, stop_fn):
                        raise StopRequestedError("Повтор запроса Хабр Карьеры прерван пользователем")
                    continue
            if is_get and resp.status_code in self.RETRY_STATUS_CODES and attempt + 1 < attempts:
                delay = self.RETRY_BACKOFF_SEC[min(attempt, len(self.RETRY_BACKOFF_SEC) - 1)]
                logger.warning(f"Хабр Карьера вернула {resp.status_code} для {path}, повтор через {delay}с ({attempt + 1}/{attempts})...")
                if sleep_interruptible(delay, stop_fn):
                    raise StopRequestedError("Повтор запроса Хабр Карьеры прерван пользователем")
                continue
            return resp
        raise last_exc

    def _get_json(self, path: str, params: Dict[str, Any] = None) -> Dict[str, Any]:
        resp = self._request("GET", path, params=params, headers={"Accept": "application/json"})
        if resp.status_code != 200:
            raise RuntimeError(f"Хабр Карьера вернула {resp.status_code} для {path}")
        return resp.json()

    # ---- парсинг страниц --------------------------------------------------------------------

    @staticmethod
    def _ssr_state(page_html: str) -> Dict[str, Any]:
        match = re.search(r'data-ssr-state="true">(.*?)</script>', page_html, re.S)
        if not match:
            return {}
        raw = match.group(1)
        for candidate in (raw, html_lib.unescape(raw)):
            try:
                return json.loads(candidate)
            except ValueError:
                continue
        return {}

    @staticmethod
    def _csrf_token(page_html: str) -> Optional[str]:
        match = re.search(r'<meta name="csrf-token" content="([^"]+)"', page_html)
        return html_lib.unescape(match.group(1)) if match else None

    def _get_page(self, path: str) -> Tuple[Optional[str], int]:
        resp = self._request("GET", path, allow_redirects=True)
        if "/users/sign_in" in resp.url or "/login" in resp.url:
            return None, 401
        return resp.text, resp.status_code

    @staticmethod
    def _error_message(resp: requests.Response) -> str:
        """Текст ошибки из JSON-ответа API: сайт показывает его пользователю как есть (data.message / errors)."""
        try:
            data = resp.json()
        except ValueError:
            return ""
        if not isinstance(data, dict):
            return ""
        parts = []
        for source in (data, data.get("data") if isinstance(data.get("data"), dict) else {}):
            message = source.get("message") or source.get("error")
            if isinstance(message, str) and message.strip():
                parts.append(message.strip())
            errors = source.get("errors")
            if isinstance(errors, dict):
                for value in errors.values():
                    items = value if isinstance(value, list) else [value]
                    parts.extend(str(i).strip() for i in items if str(i).strip())
            elif isinstance(errors, list):
                parts.extend(str(i).strip() for i in errors if str(i).strip())
        return "; ".join(dict.fromkeys(_strip_html(p) for p in parts))[:300]

    @classmethod
    def _bare_id(cls, vacancy_id: str) -> str:
        return str(vacancy_id).replace(cls.ID_PREFIX, "", 1)

    # ---- сессия ----------------------------------------------------------------------------

    def check_session_and_get_info(self, attempts: int = 2) -> Tuple[bool, Optional[Dict[str, Any]]]:
        if not self._cookie:
            return False, None
        for _ in range(max(1, attempts)):
            try:
                page, status = self._get_page("/profile/personal/edit")
            except requests.RequestException as e:
                logger.warning(f"Не удалось проверить сессию Хабр Карьеры: {e}")
                continue
            if status == 401 or page is None:
                return False, None
            if status != 200:
                continue
            fields = self._personal_form_fields(page)
            first, last = fields.get("user[first_name]", ""), fields.get("user[last_name]", "")
            login = fields.get("user[login]", "")
            if not login:
                return False, None
            return True, {
                "first_name": first or login,
                "last_name": last,
                "middle_name": fields.get("user[middle_name]", ""),
                "email": "",
                "avatar": self._read_user_avatar(page),
                "login": login,
                "platform": self.PLATFORM,
            }
        return False, None

    def _read_user_avatar(self, page_html: str) -> Optional[str]:
        """Аватар из шапки страницы профиля в виде data-URI (как у hh: фронтенд принимает только data:image/)."""
        match = re.search(r'<img[^>]*class="user_panel__avatar-image"[^>]*src="([^"]+)"', page_html) or \
            re.search(r'<img[^>]*src="([^"]+)"[^>]*class="user_panel__avatar-image"', page_html)
        if not match:
            return None
        url = html_lib.unescape(match.group(1))
        if url.startswith("/"):
            url = f"{self.BASE_URL}{url}"
        try:
            resp = self._request("GET", url, timeout=10)
        except requests.RequestException as e:
            logger.debug(f"Не удалось скачать аватар Хабр Карьеры: {e}")
            return None
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip()
        if resp.status_code != 200 or not content_type.startswith("image/"):
            return None
        return f"data:{content_type};base64,{base64.b64encode(resp.content).decode()}"

    def is_logged_in(self) -> bool:
        return self.check_session_and_get_info()[0]

    @staticmethod
    def _personal_form_fields(page_html: str) -> Dict[str, str]:
        form = re.search(r'<form[^>]*js-personal-form.*?</form>', page_html, re.S)
        if not form:
            return {}
        fields: Dict[str, str] = {}
        for tag in re.finditer(r'<input\b[^>]*>', form.group(0)):
            t = tag.group(0)
            name = re.search(r'name="([^"]+)"', t)
            value = re.search(r'value="([^"]*)"', t)
            if not name or 'type="file"' in t:
                continue
            if 'type="radio"' in t and "checked" not in t:
                continue
            fields[name.group(1)] = html_lib.unescape(value.group(1)) if value else ""
        about = re.search(r'<textarea[^>]*name="user\[about\]"[^>]*>(.*?)</textarea>', form.group(0), re.S)
        if about:
            fields["user[about]"] = html_lib.unescape(about.group(1))
        return fields

    def open_login_browser(self):
        """Открывает окно входа на Хабр Карьеру и сохраняет сессию, как только вход выполнен.

        Окно закрывается само после успешного входа. Если окно закрыли раньше — ничего не сохраняется.
        """
        from playwright.sync_api import sync_playwright

        profile_dir = os.path.join(get_app_data_dir(), "habr_session")
        os.makedirs(profile_dir, exist_ok=True)
        HabrCareerClient._busy = True
        try:
            with sync_playwright() as pw:
                context = self._launch_login_context(pw, profile_dir)
                try:
                    page = context.pages[0] if context.pages else context.new_page()
                    try:
                        page.goto(f"{self.BASE_URL}/users/auth/tmid", wait_until="domcontentloaded", timeout=20000)
                    except Exception as e:
                        logger.warning(f"Навигация на страницу входа Хабра: {e}")
                    logger.info("Окно входа на Хабр Карьеру открыто. Войдите в аккаунт — окно закроется само.")
                    while context.pages and not page.is_closed():
                        cookie = next((c["value"] for c in context.cookies(self.BASE_URL) if c["name"] == COOKIE_NAME), None)
                        if cookie and self._probe_cookie(cookie):
                            database.set_config_value(SESSION_CONFIG_KEY, cookie)
                            self._cookie = cookie
                            self.stop()
                            logger.info("Сессия Хабр Карьеры сохранена.")
                            return
                        time.sleep(2)
                finally:
                    context.close()
        finally:
            HabrCareerClient._busy = False

    @staticmethod
    def _launch_login_context(pw, profile_dir: str):
        """Окно входа: сначала установленный Google Chrome, затем Chromium из Playwright (как у клиента hh.ru)."""
        for channel in ("chrome", None):
            kwargs = {"headless": False, "args": ["--start-maximized"]}
            if channel:
                kwargs["channel"] = channel
            try:
                return pw.chromium.launch_persistent_context(profile_dir, **kwargs)
            except Exception as e:
                first_line = str(e).splitlines()[0] if str(e) else repr(e)
                logger.warning(f"Окно входа Хабра через {channel or 'bundled chromium'} не запустилось: {first_line}")
        raise RuntimeError(
            "Не удалось открыть браузер для входа: установите Google Chrome "
            "или выполните «playwright install chromium»."
        )

    def _probe_cookie(self, cookie: str) -> bool:
        probe = HabrCareerClient(session_cookie=cookie)
        try:
            return probe.check_session_and_get_info(attempts=1)[0]
        finally:
            probe.stop()

    # ---- резюме (на Хабре один профиль) ------------------------------------------------------

    def get_my_resumes(self) -> List[Dict[str, Any]]:
        profile = self.get_resume(self.PROFILE_RESUME_ID)
        if not profile:
            return []
        return [{
            "id": self.PROFILE_RESUME_ID,
            "title": profile.get("title") or "Профиль на Хабр Карьере",
            "updated_at": "Профиль Хабр Карьеры",
            "first_name": profile.get("first_name"),
            "last_name": profile.get("last_name"),
            "gender": profile.get("gender"),
        }]

    def get_applicant_profile(self) -> Dict[str, str]:
        profile = self.get_resume(self.PROFILE_RESUME_ID)
        return {
            "first_name": profile.get("first_name", ""),
            "last_name": profile.get("last_name", ""),
            "gender": profile.get("gender", ""),
        }

    def get_resume(self, resume_id: str = None) -> Dict[str, Any]:
        """Профиль целиком в формате, который понимает format_hh_resume_to_text. Id игнорируется: профиль один."""
        if HabrCareerClient._profile_cache:
            return HabrCareerClient._profile_cache
        try:
            personal, status = self._get_page("/profile/personal/edit")
            if personal is None or status != 200:
                return {}
            fields = self._personal_form_fields(personal)
            login = fields.get("user[login]", "")
            spec_html, _ = self._get_page("/profile/specialization")
            spec_state = self._ssr_state(spec_html or "")
            headline = ""
            if spec_html:
                m = re.search(r'<input[^>]*value="([^"]*)"[^>]*name="user\[resume_headline\]"', spec_html)
                headline = html_lib.unescape(m.group(1)) if m else ""
            exp_html, _ = self._get_page("/profile/experiences")
            experience = self._parse_experiences(exp_html or "")
            gender = fields.get("user[gender]", "")
            profile = {
                "title": headline or "Профиль на Хабр Карьере",
                "first_name": fields.get("user[first_name]", ""),
                "last_name": fields.get("user[last_name]", ""),
                "middle_name": fields.get("user[middle_name]", ""),
                "gender": {"male": "Мужской", "female": "Женский"}.get(gender, gender),
                "location": fields.get("location", ""),
                "skills": _strip_html(fields.get("user[about]", "")),
                "key_skills": [{"name": s.get("title")} for s in spec_state.get("selectedSkills", []) if s.get("title")],
                "experience": experience,
                "login": login,
            }
            HabrCareerClient._profile_cache = profile
            return profile
        except requests.RequestException as e:
            logger.error(f"Не удалось получить профиль Хабр Карьеры: {e}")
            return {}

    @staticmethod
    def _parse_experiences(page_html: str) -> List[Dict[str, str]]:
        """Места работы со страницы /profile/experiences (блоки .work_experience) как текст."""
        items = []
        for block in re.split(r'<div[^>]*class="work_experience\b[^"]*"[^>]*>', page_html)[1:]:
            text = _strip_html(block[:7000])
            text = re.sub(r"\s*(Редактировать|Удалить|Оценить)\s*", " ", text).strip()
            if len(text) > 40:
                items.append(text)
        return [{"company": "", "position": "", "description": t[:2500]} for t in items[:6]]

    # ---- поиск вакансий ----------------------------------------------------------------------

    def _vacancy_list_item(self, item: Dict[str, Any]) -> Dict[str, Any]:
        vid = str(item.get("id"))
        company = item.get("company") or {}
        published = _parse_iso((item.get("publishedDate") or {}).get("date"))
        return {
            "id": f"{self.ID_PREFIX}{vid}",
            "title": (item.get("title") or "").strip(),
            "company": (company.get("title") or "Не указано").strip(),
            "alternate_url": f"{self.BASE_URL}/vacancies/{vid}",
            "published_at": published,
            "created_at": published,
            "responses_count": None,
            "salary": ((item.get("salary") or {}).get("formatted") or "").strip() or None,
            "logo_url": (company.get("logo") or {}).get("src") or None,
        }

    def _search(self, query: Optional[str], period_days: Optional[int], max_pages: int, order_by: Optional[str],
                list_type: str = "all") -> List[Dict[str, Any]]:
        """Выдача /api/frontend/vacancies. list_type="suitable" — вкладка «Подходящие» с главной (без запроса)."""
        remote_only = (database.get_config_value(REMOTE_ONLY_CONFIG_KEY) or "1").lower() in ("1", "true", "yes")
        cutoff = datetime.now(timezone.utc) - timedelta(days=period_days) if period_days else None
        sort = "date" if order_by in ("publication_time", "date") else "relevance"
        found: Dict[str, Dict[str, Any]] = {}
        for page in range(1, max(1, max_pages) + 1):
            params = {"type": list_type, "sort": sort, "page": page}
            if query:
                params["q"] = query
            if remote_only:
                params["remote"] = "true"
            try:
                data = self._get_json("/api/frontend/vacancies", params)
            except (RuntimeError, requests.RequestException, ValueError) as e:
                logger.warning(f"Поиск на Хабр Карьере (стр. {page}) не удался: {e}")
                break
            items = data.get("list") or []
            fresh_on_page = 0
            for raw in items:
                vac = self._vacancy_list_item(raw)
                if cutoff and vac["published_at"] and vac["published_at"] < cutoff:
                    continue
                fresh_on_page += 1
                found[vac["id"]] = vac
            total_pages = (data.get("meta") or {}).get("totalPages") or 1
            if page >= total_pages or not items:
                break
            if sort == "date" and cutoff and not fresh_on_page:
                break  # выдача по дате: дальше только вакансии старше периода
        return list(found.values())

    def search_vacancies(self, query: str, area_id: str = "113", period_days: int = 3, max_pages: int = 2,
                         order_by: Optional[str] = None) -> List[Dict[str, Any]]:
        logger.info(f"Поиск на Хабр Карьере по запросу '{query}'...")
        vacancies = self._search(query, period_days, max_pages, order_by)
        logger.info(f"Найдено {len(vacancies)} вакансий по запросу '{query}'")
        return vacancies

    def get_recommended_vacancies(self, resume_id: str, area_id: str = "113", period_days: int = 3, max_pages: int = 3,
                                  order_by: Optional[str] = None) -> List[Dict[str, Any]]:
        """Рекомендации Хабра: вкладка «Подходящие» плюс поиск по заголовку профиля и главным навыкам.

        «Подходящие» небольшие (обычно до десятка страниц) и быстро исчерпываются, поэтому берём их целиком
        первыми, а следом добавляем выдачу по ключевым словам профиля. Раннер отсекает по периоду.
        """
        found = {v["id"]: v for v in self._search(None, period_days, self.SUITABLE_MAX_PAGES, order_by,
                                                   list_type="suitable")}
        logger.info(f"Хабр Карьера, «Подходящие»: {len(found)} вакансий (период {period_days or '∞'} дн.)")

        profile = self.get_resume(resume_id)
        skills = [s["name"] for s in profile.get("key_skills", [])]
        # Заголовок вида «Python Backend / LLM Engineer: агенты, RAG…» — ищем по части до двоеточия
        headline = (profile.get("title") or "").split(":")[0].strip()
        queries = []
        if headline and headline != "Профиль на Хабр Карьере":
            queries.append(headline)
        queries.extend(skills[:min(self.MAX_PROFILE_SKILL_QUERIES, max(3, max_pages))])
        suitable_count = len(found)
        for query in dict.fromkeys(queries):
            for vac in self._search(query, period_days, max(1, max_pages), order_by):
                found.setdefault(vac["id"], vac)
        logger.info(f"Хабр Карьера: по {len(queries)} запросам профиля добавлено {len(found) - suitable_count}, "
                    f"всего {len(found)}")
        return list(found.values())

    # ---- детали вакансии ---------------------------------------------------------------------

    def get_vacancy_details(self, vacancy_id: str) -> Dict[str, Any]:
        bare = self._bare_id(vacancy_id)
        try:
            page, status = self._get_page(f"/vacancies/{bare}")
        except requests.RequestException as e:
            logger.error(f"Не удалось получить вакансию {vacancy_id}: {e}")
            return {}
        if status != 200 or page is None:
            return {}
        state = self._ssr_state(page)
        vac = state.get("vacancy") or {}
        if not vac:
            return {}
        company_info = vac.get("company") or {}
        company = company_info.get("title") or "Не указано"
        salary = ((vac.get("salary") or {}).get("formatted") or "").strip() or "Не указана"
        locations = ", ".join(l.get("title", "") for l in (vac.get("locations") or []) if l.get("title"))
        response = (state.get("createResponse") or {}).get("response")
        employment = {"full_time": "Полная занятость", "part_time": "Частичная занятость"}.get(
            vac.get("employment"), vac.get("employment") or "Не указана")
        return {
            "id": vacancy_id,
            "title": (vac.get("title") or "").strip(),
            "company": company,
            "description": _strip_html(vac.get("description") or ""),
            "skills": [s.get("title") for s in (vac.get("skills") or []) if s.get("title")],
            "salary": salary,
            "logo_url": (company_info.get("logo") or {}).get("src") or None,
            "experience": vac.get("qualification") or "Не указан",
            "employment": employment,
            "schedule": "Удалённая работа" if vac.get("remoteWork") else "Не указан",
            "location": locations or "Не указана",
            "alternate_url": f"{self.BASE_URL}/vacancies/{bare}",
            "already_applied": bool(response and response.get("id")),
            "responses_left": (state.get("createResponse") or {}).get("responsesLeft"),
        }

    def get_vacancy_questions(self, vacancy_id: str) -> List[Dict[str, Any]]:
        """Вопросов работодателя на Хабр Карьере нет."""
        return []

    # ---- отклик ----------------------------------------------------------------------------

    def apply_to_vacancy(self, vacancy_id: str, resume_title_or_id: str, cover_letter: str,
                         answers: Dict[str, Any] = None, dry_run: bool = False) -> Tuple[bool, str]:
        """Отклик в два шага, как делает сайт: создание отклика, затем сопроводительное письмо."""
        bare = self._bare_id(vacancy_id)
        if dry_run:
            return True, "DRY_RUN"
        try:
            page, status = self._get_page(f"/vacancies/{bare}")
            if page is None or status == 401:
                return False, "Сессия Хабр Карьеры не активна — войдите заново"
            if status != 200:
                return False, f"Страница вакансии недоступна ({status})"
            state = self._ssr_state(page)
            create = state.get("createResponse") or {}
            if (create.get("response") or {}).get("id"):
                return True, "ALREADY_APPLIED"
            vac = state.get("vacancy") or {}
            if (vac.get("archived")):
                return False, "Вакансия в архиве"
            left = create.get("responsesLeft")
            if left is not None and left <= 0:
                return False, "Закончился лимит откликов на Хабр Карьере"
            token = self._csrf_token(page)
            headers = {
                "X-CSRF-Token": token or "",
                "X-Requested-With": "XMLHttpRequest",
                "Accept": "application/json",
                "Referer": f"{self.BASE_URL}/vacancies/{bare}",
            }
            created = self._request("POST", f"/api/frontend/vacancies/{bare}/responses", headers=headers, files={"_": (None, "")})
            if created.status_code != 200:
                reason = self._error_message(created)
                logger.warning(f"Хабр Карьера отклонила отклик на {vacancy_id} ({created.status_code}): "
                               f"{reason or created.text[:300]}")
                suffix = f": {reason}" if reason else ""
                return False, f"Хабр Карьера отклонила отклик ({created.status_code}){suffix}"
            response = (created.json() or {}).get("response") or {}
            response_id = response.get("id")
            if not response_id:
                # Некоторые ответы не содержат отклик — перечитываем состояние страницы
                again, _ = self._get_page(f"/vacancies/{bare}")
                response_id = ((self._ssr_state(again or "").get("createResponse") or {}).get("response") or {}).get("id")
            if cover_letter and response_id:
                patched = None
                for attempt in range(2):
                    try:
                        patched = self._request(
                            "PATCH", f"/api/frontend/vacancies/{bare}/responses/{response_id}",
                            headers=headers, files={"body": (None, cover_letter)})
                        if patched.status_code == 200:
                            break
                    except requests.RequestException as patch_err:
                        logger.warning(f"Сбой прикрепления письма на Хабр Карьере ({patch_err}), попытка {attempt + 1}/2")
                    if attempt == 0:
                        time.sleep(0.5)
                if not patched or patched.status_code != 200:
                    return True, "Отклик создан, но сопроводительное не сохранилось"
            return True, ""
        except (requests.RequestException, ValueError) as e:
            logger.error(f"Ошибка отклика на вакансию {vacancy_id}: {e}")
            return False, f"Ошибка сети: {e}"
