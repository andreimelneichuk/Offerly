"""Клиент Хабр Карьеры: поиск с пагинацией, детали вакансии, отклик в два шага, выбор площадки."""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import src.db.database as database
from src.api.app import app
from src.api.security import API_TOKEN, TOKEN_HEADER
from src.clients.factory import create_client, get_platform
from src.clients.habr import HabrCareerClient, normalize_cookie

TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_habr_db.db")


def vacancy_item(vid, title="Python-разработчик"):
    return {
        "id": vid, "title": title, "href": f"/vacancies/{vid}",
        "company": {"title": "Лоция"}, "publishedDate": {"date": "2999-01-01T10:00:00+03:00"},
    }


def vacancy_page(vid, response_id=None, token="tok-123"):
    state = {
        "vacancy": {
            "id": vid, "title": "Python-разработчик", "company": {"title": "Лоция"},
            "description": "<p>FastAPI&nbsp;и <b>Kafka</b></p><ul><li>MCP</li></ul>",
            "skills": [{"title": "Python"}, {"title": "FastAPI"}], "salary": {"formatted": ""},
            "qualification": "Middle", "employment": "full_time", "remoteWork": True,
            "locations": [{"title": "Пермь"}], "quickResponseHref": "/api/frontend/quick_responses",
        },
        "createResponse": {"response": {"id": response_id} if response_id else None, "responsesLeft": 150},
    }
    return (f'<meta name="csrf-token" content="{token}" />'
            f'<script type="application/json" data-ssr-state="true">{json.dumps(state)}</script>')


def fake_http(routes):
    """Подменяет HTTP: routes — список (метод, подстрока пути, ответ). Записывает вызовы."""
    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        for m, part, resp in routes:
            if m == method and part in url:
                return resp(kwargs) if isinstance(resp, type(lambda: 0)) else resp
        raise AssertionError(f"Нет заглушки для {method} {url}")
    return calls, request


def response(status=200, text="", data=None, url="https://career.habr.com/x"):
    r = MagicMock(status_code=status, text=text, url=url)
    r.json.return_value = data
    return r


class HabrClientTests(unittest.TestCase):
    def setUp(self):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)
        self._db = patch.object(database, "DB_PATH", TEST_DB_PATH)
        self._db.start()
        database.init_db()
        HabrCareerClient._profile_cache = None
        self.client = HabrCareerClient(session_cookie="c" * 60)
        self.client.REQUEST_DELAY_SEC = 0

    def tearDown(self):
        self.client.stop()
        self._db.stop()
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def _patch_http(self, routes):
        calls, request = fake_http(routes)
        self.client._request = request
        return calls

    def test_normalize_cookie_accepts_header_forms(self):
        self.assertEqual(normalize_cookie("_career_session=abc%2Fdef; other=1"), "abc%2Fdef")
        self.assertEqual(normalize_cookie("abc%2Fdef"), "abc%2Fdef")

    def test_search_paginates_prefixes_ids_and_filters_by_age(self):
        pages = {1: {"list": [vacancy_item(1), vacancy_item(2)], "meta": {"totalPages": 2}},
                 2: {"list": [vacancy_item(3)], "meta": {"totalPages": 2}}}
        old = vacancy_item(9); old["publishedDate"] = {"date": "2000-01-01T00:00:00+03:00"}
        pages[2]["list"].append(old)
        calls = self._patch_http([("GET", "/api/frontend/vacancies", lambda kw: response(data=pages[kw["params"]["page"]]))])
        found = self.client.search_vacancies("python", period_days=30, max_pages=5)
        self.assertEqual([v["id"] for v in found], ["habr_1", "habr_2", "habr_3"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][2]["params"]["remote"], "true")

    def test_recommended_takes_whole_suitable_tab_without_query(self):
        HabrCareerClient._profile_cache = {"title": "Профиль на Хабр Карьере", "key_skills": []}
        pages = {1: {"list": [vacancy_item(1), vacancy_item(2)], "meta": {"totalPages": 2}},
                 2: {"list": [vacancy_item(3)], "meta": {"totalPages": 2}}}
        calls = self._patch_http([("GET", "/api/frontend/vacancies", lambda kw: response(data=pages[kw["params"]["page"]]))])
        found = self.client.get_recommended_vacancies("habr_profile", period_days=3, max_pages=1)
        self.assertEqual(sorted(v["id"] for v in found), ["habr_1", "habr_2", "habr_3"])
        self.assertEqual(len(calls), 2)  # обе страницы, хотя max_pages=1
        self.assertTrue(all(c[2]["params"]["type"] == "suitable" and "q" not in c[2]["params"] for c in calls))

    def test_recommended_falls_back_to_profile_skills_when_suitable_empty(self):
        HabrCareerClient._profile_cache = {"title": "Python Developer: LLM", "key_skills": [{"name": "FastAPI"}]}
        calls = self._patch_http([("GET", "/api/frontend/vacancies", lambda kw: response(data=(
            {"list": [], "meta": {"totalPages": 1}} if kw["params"]["type"] == "suitable"
            else {"list": [vacancy_item(7)], "meta": {"totalPages": 1}})))])
        found = self.client.get_recommended_vacancies("habr_profile", period_days=3, max_pages=1)
        self.assertEqual([v["id"] for v in found], ["habr_7"])
        self.assertEqual([c[2]["params"].get("q") for c in calls[1:]], ["Python Developer", "FastAPI"])

    def test_recommended_adds_profile_keyword_search_after_suitable(self):
        HabrCareerClient._profile_cache = {"title": "Python Developer: LLM", "key_skills": [{"name": "FastAPI"}]}
        calls = self._patch_http([("GET", "/api/frontend/vacancies", lambda kw: response(data=(
            {"list": [vacancy_item(1)], "meta": {"totalPages": 1}} if kw["params"]["type"] == "suitable"
            else {"list": [vacancy_item(1), vacancy_item(7)], "meta": {"totalPages": 1}})))])
        found = self.client.get_recommended_vacancies("habr_profile", period_days=3, max_pages=1)
        self.assertEqual([v["id"] for v in found], ["habr_1", "habr_7"])
        self.assertEqual([c[2]["params"].get("q") for c in calls[1:]], ["Python Developer", "FastAPI"])

    def test_search_without_remote_filter_when_disabled(self):
        database.set_config_value("habr_remote_only", "0")
        calls = self._patch_http([("GET", "/api/frontend/vacancies", response(data={"list": [], "meta": {"totalPages": 1}}))])
        self.client.search_vacancies("python")
        self.assertNotIn("remote", calls[0][2]["params"])

    def test_vacancy_details_maps_fields_for_llm(self):
        self._patch_http([("GET", "/vacancies/42", response(text=vacancy_page(42)))])
        details = self.client.get_vacancy_details("habr_42")
        self.assertEqual(details["title"], "Python-разработчик")
        self.assertEqual(details["company"], "Лоция")
        self.assertEqual(details["skills"], ["Python", "FastAPI"])
        self.assertIn("• MCP", details["description"])
        self.assertEqual(details["schedule"], "Удалённая работа")
        self.assertFalse(details["already_applied"])

    def test_search_reads_salary_and_company_logo(self):
        item = vacancy_item(5)
        item["salary"] = {"from": 200000, "to": None, "currency": "rur", "formatted": "от 200 000 ₽"}
        item["company"]["logo"] = {"src": "https://habrastorage.org/logo.png"}
        self._patch_http([("GET", "/api/frontend/vacancies",
                           response(data={"list": [item, vacancy_item(6)], "meta": {"totalPages": 1}}))])
        found = {v["id"]: v for v in self.client.search_vacancies("python", period_days=30)}
        self.assertEqual(found["habr_5"]["salary"], "от 200 000 ₽")
        self.assertEqual(found["habr_5"]["logo_url"], "https://habrastorage.org/logo.png")
        self.assertIsNone(found["habr_6"]["salary"])
        self.assertIsNone(found["habr_6"]["logo_url"])

    def test_vacancy_details_salary_placeholder_and_logo(self):
        self._patch_http([("GET", "/vacancies/42", response(text=vacancy_page(42)))])
        details = self.client.get_vacancy_details("habr_42")
        self.assertEqual(details["salary"], "Не указана")
        self.assertIsNone(details["logo_url"])

    def test_session_check_reads_avatar_as_data_uri(self):
        page = ('<img alt="Ваш аватар" class="user_panel__avatar-image" src="https://habrastorage.org/a.jpg" />'
                '<form class="js-personal-form"><input name="user[login]" value="dev" />'
                '<input name="user[first_name]" value="Иван" /></form>')
        image = response(data=None)
        image.headers = {"content-type": "image/jpeg"}
        image.content = b"\xff\xd8jpeg"
        self._patch_http([("GET", "/profile/personal/edit", response(text=page, url="https://career.habr.com/profile/personal/edit")),
                          ("GET", "habrastorage.org/a.jpg", image)])
        ok, info = self.client.check_session_and_get_info(attempts=1)
        self.assertTrue(ok)
        self.assertEqual(info["first_name"], "Иван")
        self.assertTrue(info["avatar"].startswith("data:image/jpeg;base64,"))

    def test_vacancy_details_detects_existing_response(self):
        self._patch_http([("GET", "/vacancies/42", response(text=vacancy_page(42, response_id=7)))])
        self.assertTrue(self.client.get_vacancy_details("habr_42")["already_applied"])

    def test_apply_creates_response_then_saves_cover_letter(self):
        calls = self._patch_http([
            ("GET", "/vacancies/42", response(text=vacancy_page(42))),
            ("POST", "/vacancies/42/responses", response(data={"response": {"id": 555}})),
            ("PATCH", "/vacancies/42/responses/555", response(data={"response": {"id": 555}})),
        ])
        ok, msg = self.client.apply_to_vacancy("habr_42", "habr_profile", "Здравствуйте!")
        self.assertEqual((ok, msg), (True, ""))
        methods = [c[0] for c in calls]
        self.assertEqual(methods, ["GET", "POST", "PATCH"])
        self.assertEqual(calls[1][2]["headers"]["X-CSRF-Token"], "tok-123")
        self.assertEqual(calls[2][2]["files"]["body"][1], "Здравствуйте!")

    def test_apply_skips_when_already_responded(self):
        calls = self._patch_http([("GET", "/vacancies/42", response(text=vacancy_page(42, response_id=7)))])
        self.assertEqual(self.client.apply_to_vacancy("habr_42", "x", "Привет"), (True, "ALREADY_APPLIED"))
        self.assertEqual(len(calls), 1)

    def test_apply_dry_run_sends_nothing(self):
        calls = self._patch_http([])
        self.assertEqual(self.client.apply_to_vacancy("habr_42", "x", "Привет", dry_run=True), (True, "DRY_RUN"))
        self.assertEqual(calls, [])

    def test_apply_reports_logged_out_session(self):
        self._patch_http([("GET", "/vacancies/42", response(text="", url="https://career.habr.com/users/sign_in"))])
        ok, msg = self.client.apply_to_vacancy("habr_42", "x", "Привет")
        self.assertFalse(ok)
        self.assertIn("войдите", msg)

    def test_apply_respects_response_limit(self):
        page = vacancy_page(42).replace('"responsesLeft": 150', '"responsesLeft": 0')
        calls = self._patch_http([("GET", "/vacancies/42", response(text=page))])
        ok, msg = self.client.apply_to_vacancy("habr_42", "x", "Привет")
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)

    def test_apply_reports_habr_rejection_reason(self):
        self._patch_http([
            ("GET", "/vacancies/42", response(text=vacancy_page(42))),
            ("POST", "/vacancies/42/responses",
             response(status=400, data={"message": "Работодатель принимает отклики только от специалистов уровня Senior"})),
        ])
        ok, msg = self.client.apply_to_vacancy("habr_42", "habr_profile", "Привет")
        self.assertFalse(ok)
        self.assertIn("(400)", msg)
        self.assertIn("уровня Senior", msg)

    def test_no_employer_questions(self):
        self.assertEqual(self.client.get_vacancy_questions("habr_42"), [])


class PlatformSwitchTests(unittest.TestCase):
    def setUp(self):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)
        self._db = patch.object(database, "DB_PATH", TEST_DB_PATH)
        self._db.start()
        database.init_db()
        self.http = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN})

    def tearDown(self):
        self._db.stop()
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def test_default_platform_is_hh_and_factory_follows_setting(self):
        self.assertEqual(get_platform(), "hh")
        self.assertEqual(type(create_client()).__name__, "HHBrowserClient")
        self.assertEqual(self.http.post("/api/platform", json={"platform": "habr"}).status_code, 200)
        self.assertEqual(get_platform(), "habr")
        self.assertIsInstance(create_client(), HabrCareerClient)
        self.assertEqual(self.http.get("/api/platform").json()["platform"], "habr")

    def test_unknown_platform_rejected(self):
        self.assertEqual(self.http.post("/api/platform", json={"platform": "superjob"}).status_code, 400)

    def test_cannot_switch_while_scanning(self):
        import src.api.state as state
        state.try_claim_pipeline()
        try:
            self.assertEqual(self.http.post("/api/platform", json={"platform": "habr"}).status_code, 409)
        finally:
            state.release_pipeline()

    def test_habr_session_is_validated_before_saving(self):
        with patch.object(HabrCareerClient, "check_session_and_get_info", return_value=(False, None)):
            r = self.http.post("/api/habr/session", json={"cookie": "x" * 80})
        self.assertEqual(r.status_code, 401)
        self.assertFalse(database.get_config_value("habr_session_cookie"))
        with patch.object(HabrCareerClient, "check_session_and_get_info", return_value=(True, {"login": "me"})):
            r = self.http.post("/api/habr/session", json={"cookie": "_career_session=" + "x" * 80})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(database.get_config_value("habr_session_cookie"), "x" * 80)

    def test_jobs_and_counts_follow_active_platform(self):
        database.save_vacancy("111", "hh вакансия", "Компания", "applied")
        database.save_vacancy("habr_42", "Хабр вакансия", "Лоция", "ignored")
        database.save_vacancy("habr_43", "Хабр вакансия 2", "Лоция", "failed")
        data = self.http.get("/api/jobs").json()
        self.assertEqual([j["id"] for j in data["jobs"]], ["111"])
        self.assertEqual(data["stats"]["total"], 1)
        self.http.post("/api/platform", json={"platform": "habr"})
        data = self.http.get("/api/jobs").json()
        self.assertEqual(sorted(j["id"] for j in data["jobs"]), ["habr_42", "habr_43"])
        self.assertEqual((data["stats"]["total"], data["stats"]["failed"]), (2, 1))

    def test_quick_apply_rejects_link_from_other_platform(self):
        r = self.http.post("/api/quick-apply", json={"url_or_id": "https://career.habr.com/vacancies/1000162512"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Хабр", r.json()["detail"])

    def test_habr_links_get_prefixed_ids(self):
        from src.api.routes.vacancies import extract_vacancy_id_from_url
        self.assertEqual(extract_vacancy_id_from_url("https://career.habr.com/vacancies/1000162512"), "habr_1000162512")
        self.assertEqual(extract_vacancy_id_from_url("https://hh.ru/vacancy/123456789"), "123456789")
        database.set_config_value("platform", "habr")
        self.assertEqual(extract_vacancy_id_from_url("1000162512"), "habr_1000162512")


if __name__ == "__main__":
    unittest.main()
