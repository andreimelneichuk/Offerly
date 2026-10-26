"""Клиент Hirify: публичная лента, детали, сессия из cookie, разделение вакансий по площадке."""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.db.database as database
from src.clients.factory import client_class
from src.clients.hirify import HirifyClient


def list_item(vid, **overrides):
    item = {
        "id": vid, "title": "Backend Engineer", "slug": f"{vid}-backend-engineer",
        "company_title": "Acme", "created_at": "2999-01-01T10:00:00.000000Z",
        "salary": {"min": 3000, "max": 5000, "currency": "USD", "salary_period": "month"},
        "is_archived": False, "is_scam": False, "is_potential_scam": False,
        "next_page_url": None,
    }
    item.update(overrides)
    return item


def response(status=200, data=None):
    r = MagicMock(status_code=status)
    r.json.return_value = data
    return r


class HirifyClientTests(unittest.TestCase):
    def setUp(self):
        self.client = HirifyClient(session_cookies=[])
        self.client.REQUEST_DELAY_SEC = 0
        # Настройки площадки не берём из общей базы: её состояние зависит от порядка тестов
        config = patch.object(database, "get_config_value", return_value=None)
        config.start()
        self.addCleanup(config.stop)

    def test_list_item_maps_fields_and_hides_employer(self):
        vac = self.client._vacancy_list_item(list_item(7, company_title="%hirify_global%"))
        self.assertEqual(vac["id"], "hirify_7")
        self.assertEqual(vac["company"], "Не указано")
        self.assertEqual(vac["alternate_url"], "https://hirify.me/jobs/7-backend-engineer")
        self.assertEqual(vac["salary"], "3000–5000 USD в мес.")

    def test_search_skips_flagged_and_old_vacancies(self):
        page = {"data": [
            list_item(1),
            list_item(2, is_scam=True),
            list_item(3, is_archived=True),
            list_item(4, created_at="2000-01-01T00:00:00Z"),
        ], "next_page_url": None}
        with patch.object(self.client, "_get_json", return_value=page):
            found = self.client.search_vacancies(period_days=3, max_pages=1)
        self.assertEqual([v["id"] for v in found], ["hirify_1"])

    def test_search_stops_on_empty_page(self):
        with patch.object(self.client, "_get_json", side_effect=[
            {"data": [list_item(1)], "next_page_url": "x"}, {"data": [], "next_page_url": None},
        ]) as get_json:
            self.client.search_vacancies(period_days=None, max_pages=5)
        self.assertEqual(get_json.call_count, 2)

    def test_details_map_text_and_apply_channel(self):
        detail = {
            "id": 7, "title": "Backend Engineer", "slug": "7-backend-engineer",
            "company_title": "Acme", "text": "<p>Python &amp; <b>FastAPI</b></p>",
            "main_stack": ["Python", "FastAPI"], "salary": None, "grades": [{"name": "senior"}],
            "work_type": "fulltime", "work_format": ["remote"], "allowed_locations": ["turkey"],
            "can_apply_directly": True, "application_channel": "platform", "contacts_type": [],
            "has_applied": False,
        }
        with patch.object(self.client, "_get_json", return_value=detail):
            info = self.client.get_vacancy_details("hirify_7")
        self.assertEqual(info["id"], "hirify_7")
        self.assertIn("Python & FastAPI", info["description"])
        self.assertEqual(info["skills"], ["Python", "FastAPI"])
        self.assertTrue(info["can_apply_directly"])
        self.assertEqual(info["salary"], "Не указана")

    def test_details_empty_on_error(self):
        with patch.object(self.client, "_get_json", side_effect=RuntimeError("404")):
            self.assertEqual(self.client.get_vacancy_details("hirify_7"), {})

    def test_apply_dry_run_and_unavailable(self):
        self.assertEqual(self.client.apply_to_vacancy("hirify_7", "", "", dry_run=True), (True, "DRY_RUN"))
        ok, message = self.client.apply_to_vacancy("hirify_7", "", "letter")
        self.assertFalse(ok)
        self.assertIn("не подключён", message)

    def test_session_probe_401_means_logged_out(self):
        self.client._cookies = [{"name": "XSRF-TOKEN", "value": "x", "domain": "hirify.me"}]
        with patch.object(self.client, "_request", return_value=response(401)):
            self.assertEqual(self.client.check_session_and_get_info(), (False, None))

    def test_session_probe_200_returns_user(self):
        self.client._cookies = [{"name": "XSRF-TOKEN", "value": "x", "domain": "hirify.me"}]
        with patch.object(self.client, "_request", return_value=response(200, {"user": {"id": 5, "name": "Анна"}})):
            ok, info = self.client.check_session_and_get_info()
        self.assertTrue(ok)
        self.assertEqual(info["first_name"], "Анна")
        self.assertEqual(info["platform"], "hirify")

    def test_no_cookies_means_no_request(self):
        with patch.object(self.client, "_request") as request:
            self.assertEqual(self.client.check_session_and_get_info(), (False, None))
        request.assert_not_called()

    def test_feed_is_crawled_once_for_all_queries_and_resumes(self):
        page = {"data": [list_item(1)], "next_page_url": None}
        with patch.object(self.client, "_get_json", return_value=page) as get_json, \
             patch.object(HirifyClient, "selected_specializations", return_value=[]), \
             patch.object(HirifyClient, "selected_sources", return_value=[]), \
             patch.object(HirifyClient, "source_modes", return_value={}):
            self.client.get_recommended_vacancies("r1", period_days=3, max_pages=1)
            self.client.search_vacancies("python", period_days=3, max_pages=1)
            found = self.client.search_vacancies("go", period_days=3, max_pages=1)
        self.assertEqual(get_json.call_count, 1)
        self.assertEqual([v["id"] for v in found], ["hirify_1"])

    def test_every_profile_is_a_resume(self):
        account = {"name": "Анна Ли", "profiles": [
            {"id": 1, "title": "Draft", "status": "draft"},
            {"id": 2, "title": "Backend", "status": "completed", "skills": [{"name": "Python"}]},
        ]}
        with patch.object(self.client, "_fetch_profile", return_value=account):
            resumes = self.client.get_my_resumes()
            self.assertEqual([r["id"] for r in resumes], ["hirify_profile_2", "hirify_profile_1"])
            self.assertEqual(self.client.get_resume("hirify_profile_1")["title"], "Draft")
            # Старый общий id и неизвестный id — основная (заполненная) анкета
            self.assertEqual(self.client.get_resume("hirify_profile")["title"], "Backend")


class HirifyPlatformTests(unittest.TestCase):
    def test_factory_returns_hirify_client(self):
        self.assertIs(client_class("hirify"), HirifyClient)

    def test_vacancy_platform_by_prefix(self):
        self.assertEqual(database.vacancy_platform("hirify_7"), "hirify")
        self.assertEqual(database.vacancy_platform("habr_7"), "habr")
        self.assertEqual(database.vacancy_platform("12345"), "hh")

    def test_platform_filter_clause(self):
        where, params = database._filter_clause(None, "hirify")
        self.assertIn("LIKE ?", where)
        self.assertEqual(params, ["hirify\\_%"])
        where, params = database._filter_clause(None, "hh")
        self.assertEqual(params, ["habr\\_%", "hirify\\_%"])


if __name__ == "__main__":
    unittest.main()
