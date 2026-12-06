"""Клиент Hirify: публичная лента, детали, сессия из cookie, разделение вакансий по площадке."""
import json
import os
import secrets
import sys
import tempfile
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
            "company_title": "Acme", "text": "<p>Python &amp; <b>FastAPI</b>. Писать @acme_hr или jobs@acme.com</p>",
            "main_stack": ["Python", "FastAPI"], "salary": None, "grades": [{"name": "senior"}],
            "work_type": "fulltime", "work_format": ["remote"], "allowed_locations": ["turkey"],
            "can_apply_directly": True, "application_channel": "platform", "contacts_type": [],
            "source_secondary": "telegram",
            "has_applied": False,
        }
        with patch.object(self.client, "_get_json", return_value=detail):
            info = self.client.get_vacancy_details("hirify_7")
        self.assertEqual(info["id"], "hirify_7")
        self.assertIn("Python & FastAPI", info["description"])
        self.assertEqual(info["skills"], ["Python", "FastAPI"])
        self.assertEqual(info["source"], "telegram")
        self.assertEqual(info["source_title"], "Telegram")
        # Telegram не поддерживает автоотклик даже при can_apply_directly = True
        self.assertFalse(info["can_apply"])
        self.assertEqual(info["contacts"]["telegram"][0]["value"], "@acme_hr")
        self.assertEqual(info["contacts"]["emails"][0]["value"], "jobs@acme.com")
        self.assertEqual(info["salary"], "Не указана")

    def test_only_hh_and_hirify_sources_are_applyable(self):
        from src.clients import hirify
        flags = hirify.apply_flags({"source_secondary": "hh", "can_apply_directly": True})
        self.assertEqual(flags["source"], "hh")
        self.assertTrue(flags["can_apply"])
        self.assertTrue(hirify.apply_flags({"source_secondary": "hirify_recruiter", "can_apply_directly": True})["can_apply"])
        self.assertFalse(hirify.apply_flags({"source_secondary": "hirify_recruiter", "can_apply_directly": False})["can_apply"])
        self.assertFalse(hirify.apply_flags({"source_secondary": "telegram", "can_apply_directly": True})["can_apply"])

    def test_apply_flags_casts_can_apply_directly_to_bool(self):
        from src.clients.hirify import apply_flags
        self.assertIs(apply_flags({"source_secondary": "hh", "can_apply_directly": None})["can_apply_directly"], False)
        self.assertIs(apply_flags({"source_secondary": "hh"})["can_apply_directly"], True)

    def test_details_expose_can_apply_in_contacts(self):
        detail = {"id": 8, "title": "Dev", "text": "Пишите @acme_hr", "source_secondary": "hh",
                  "can_apply_directly": None}
        with patch.object(self.client, "_get_json", return_value=detail):
            info = self.client.get_vacancy_details("hirify_8")
        self.assertIs(info["can_apply_directly"], False)
        self.assertFalse(info["contacts"]["can_apply"])
        self.assertNotIn("telegrams", info["contacts"])

    def test_contacts_parser_marks_hidden_placeholder(self):
        from src.clients.hirify import parse_hirify_contacts
        self.assertTrue(parse_hirify_contacts("Контакты<br />- Telegram: %contact_placeholder%")["hidden"])
        self.assertFalse(parse_hirify_contacts("Пишите @acme_hr")["hidden"])

    def test_reveal_skips_premium_when_only_free_allowed(self):
        from src.clients.hirify import HirifyPremiumVacancy
        client = HirifyClient(session_cookies=[])
        with patch.object(client, "_get_json", return_value={"id": 1, "slug": "1-a", "premium": True}), \
                patch.object(client, "_request") as request:
            with self.assertRaises(HirifyPremiumVacancy):
                client.reveal_contacts("hirify_1", allow_premium=False)
        request.assert_not_called()

    def test_reveal_reports_exhausted_limit(self):
        from src.clients.hirify import HirifyLimitError
        client = HirifyClient(session_cookies=[])
        resp = MagicMock(status_code=403)
        resp.json.return_value = {"message": "No free attempts remaining.", "available_attempts": 0}
        with patch.object(client, "_get_json", return_value={"id": 1, "slug": "1-a", "premium": True}), \
                patch.object(client, "_request", return_value=resp):
            with self.assertRaises(HirifyLimitError):
                client.reveal_contacts("hirify_1")

    def test_merge_revealed_contacts(self):
        from src.clients.hirify import merge_revealed_contacts
        merged = merge_revealed_contacts({"hidden": True, "telegram": [], "emails": [], "links": []}, [
            {"type": "telegram", "value": "polinaindevworld"},
            {"type": "email", "value": "hr@acme.io"},
            {"type": "link", "value": "https://forms.gle/x"},
            {"type": "telegram", "value": "@polinaindevworld"},
        ])
        self.assertEqual(merged["telegram"], [{"value": "@polinaindevworld", "url": "https://t.me/polinaindevworld"}])
        self.assertEqual(merged["emails"][0]["url"], "mailto:hr@acme.io")
        self.assertEqual(merged["links"][0]["value"], "forms.gle")
        self.assertFalse(merged["hidden"])
        self.assertEqual(merged["primary_snippet"], "@polinaindevworld")

    def test_merge_revealed_contacts_keeps_phone_and_bare_url(self):
        from src.clients.hirify import merge_revealed_contacts
        merged = merge_revealed_contacts({"hidden": True}, [
            {"type": "phone", "value": "+7 (999) 123-45-67"},
            {"type": "url", "value": "geekjob.ru/vacancy/1"},
        ])
        self.assertEqual(merged["phones"], [{"value": "+7 (999) 123-45-67", "url": "tel:+79991234567"}])
        self.assertEqual(merged["links"], [{"value": "geekjob.ru", "url": "https://geekjob.ru/vacancy/1"}])
        self.assertEqual(merged["primary_snippet"], "geekjob.ru")

    def test_merge_classifies_by_value_not_by_declared_type(self):
        from src.clients.hirify import merge_revealed_contacts
        merged = merge_revealed_contacts({}, [
            {"type": "telegram", "value": "https://geekjob.ru/v/1"},
            {"type": "url", "value": "+7 999 123-45-67"},
            {"type": "phone", "value": "https://t.me/hr_bob, +7 900 111-22-33"},
        ])
        self.assertEqual([x["url"] for x in merged["links"]], ["https://geekjob.ru/v/1"])
        self.assertEqual([x["url"] for x in merged["phones"]], ["tel:+79991234567", "tel:+79001112233"])
        self.assertEqual(merged["telegram"][0]["value"], "@hr_bob")

    def test_text_parser_finds_phone_but_not_salary_or_url_digits(self):
        from src.clients.hirify import parse_hirify_contacts
        found = parse_hirify_contacts("Звоните +7 (999) 123-45-67. Оклад 150 000 - 200 000, 2024-2026, https://x.ru/vacancy/89991234567")
        self.assertEqual([x["url"] for x in found["phones"]], ["tel:+79991234567"])
        self.assertEqual(parse_hirify_contacts("Оклад 8000000000 руб")["phones"], [])

    def test_refresh_stored_contacts_fixes_stale_can_apply(self):
        from src.clients.hirify import refresh_stored_contacts
        stale = json.dumps({"can_apply": False, "can_apply_directly": True})
        self.assertTrue(json.loads(refresh_stored_contacts(stale, "hirify"))["can_apply"])
        self.assertFalse(json.loads(refresh_stored_contacts(stale, "telegram"))["can_apply"])
        self.assertTrue(json.loads(refresh_stored_contacts(None, "telegram"))["hidden"])

    def test_refresh_stored_contacts_allows_second_reveal_of_lost_phone(self):
        from src.clients.hirify import refresh_stored_contacts
        lost = {"revealed": True, "hidden": False, "telegram": [], "emails": [], "links": []}
        self.assertTrue(json.loads(refresh_stored_contacts(json.dumps(lost), "telegram"))["hidden"])
        # Новое раскрытие без контактов (phones уже есть) не должно зацикливаться
        self.assertFalse(json.loads(refresh_stored_contacts(json.dumps({**lost, "phones": []}), "telegram"))["hidden"])

    def test_contact_types_never_revealed_is_hidden_and_empty_reveal_is_none(self):
        from src.core.contacts import contact_types
        self.assertEqual(contact_types(json.dumps({"telegram": [], "links": []}), "global"), ["hidden"])
        self.assertEqual(contact_types(None, "global"), ["hidden"])
        self.assertEqual(contact_types(json.dumps({"revealed": True, "phones": [], "links": []}), "global"), ["none"])
        self.assertEqual(contact_types(json.dumps({"can_apply_directly": True}), "hirify"), ["direct"])

    def test_reveal_contacts_posts_by_slug(self):
        detail = {"id": 9, "slug": "9-python-dev", "text": "Telegram: %contact_placeholder%", "source_secondary": "telegram"}
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"contacts": [{"type": "telegram", "value": "hr_bob"}], "remaining_attempts": 3}
        with patch.object(self.client, "_get_json", return_value=detail), \
                patch.object(self.client, "_request", return_value=resp) as req:
            contacts = self.client.reveal_contacts("hirify_9")
        req.assert_called_once()
        self.assertEqual(req.call_args.args[:2], ("POST", "/api/vacancies/9-python-dev/contacts"))
        self.assertEqual(contacts["telegram"][0]["value"], "@hr_bob")
        self.assertEqual(contacts["remaining_attempts"], 3)
        self.assertFalse(contacts["can_apply"])

    def test_reveal_contacts_raises_on_refusal(self):
        resp = MagicMock(status_code=403)
        resp.json.return_value = {"message": "Лимит исчерпан"}
        with patch.object(self.client, "_get_json", return_value={"slug": "9-x"}), \
                patch.object(self.client, "_request", return_value=resp):
            with self.assertRaisesRegex(RuntimeError, "Лимит исчерпан"):
                self.client.reveal_contacts("hirify_9")

    def test_contacts_parser_ignores_decorators(self):
        from src.clients.hirify import parse_hirify_contacts
        parsed = parse_hirify_contacts("Stack: @pytest.fixture, @dataclasses.field и @functools_wraps.cache")
        self.assertEqual(parsed["telegram"], [])

    def test_contacts_parser_skips_image_links(self):
        from src.clients.hirify import parse_hirify_contacts
        parsed = parse_hirify_contacts("Лого https://cdn.x.com/logo.png и https://cdn.x.com/a.JPG?v=2, анкета https://forms.gle/abc).")
        self.assertEqual([l["url"] for l in parsed["links"]], ["https://forms.gle/abc"])

    def test_contacts_parser_telegram_email_links(self):
        from src.clients.hirify import parse_hirify_contacts
        text = "Резюме присылать @lead_recruiter или t.me/lead_recruiter, на почту hr@tech.io. Анкета: https://forms.gle/xyz"
        parsed = parse_hirify_contacts(text)
        self.assertEqual(len(parsed["telegram"]), 1)
        self.assertEqual(parsed["telegram"][0]["value"], "@lead_recruiter")
        self.assertEqual(parsed["emails"][0]["value"], "hr@tech.io")
        self.assertEqual(parsed["links"][0]["value"], "forms.gle")
        self.assertEqual(parsed["primary_snippet"], "@lead_recruiter")

    def test_details_empty_on_error(self):
        with patch.object(self.client, "_get_json", side_effect=RuntimeError("404")):
            self.assertEqual(self.client.get_vacancy_details("hirify_7"), {})

    def _with_profile(self):
        HirifyClient._profile_cache = {"profiles": [{"id": 81831, "profile_id": 1, "title": "LLM", "status": "completed"}]}
        self.addCleanup(setattr, HirifyClient, "_profile_cache", None)

    def test_apply_dry_run_sends_nothing(self):
        with patch.object(self.client, "_request") as request:
            self.assertEqual(self.client.apply_to_vacancy("hirify_7", "", "", dry_run=True), (True, "DRY_RUN"))
        request.assert_not_called()

    def test_apply_posts_application_with_profile_slot_and_letter(self):
        self._with_profile()
        with patch.object(self.client, "_request", return_value=response(201, {"data": {"id": 5}})) as request:
            self.assertEqual(self.client.apply_to_vacancy("hirify_7", "hirify_profile_81831", "letter"), (True, ""))
        method, url = request.call_args.args
        self.assertEqual((method, url), ("POST", "/api/user/applications"))
        self.assertEqual(request.call_args.kwargs["json"],
                         {"vacancy_id": 7, "profile_id": 1, "cover_letter": "letter", "source": "direct"})

    def test_apply_already_applied_and_errors(self):
        self._with_profile()
        with patch.object(self.client, "_request", return_value=response(422, {"message": "You have already applied"})):
            self.assertEqual(self.client.apply_to_vacancy("hirify_7", "hirify_profile_81831", ""), (True, "ALREADY_APPLIED"))
        with patch.object(self.client, "_request", return_value=response(422, {"errors": {"vacancy_id": ["Вакансия закрыта"]}})):
            self.assertEqual(self.client.apply_to_vacancy("hirify_7", "hirify_profile_81831", ""), (False, "Вакансия закрыта"))
        with patch.object(self.client, "_request", return_value=response(401)):
            ok, message = self.client.apply_to_vacancy("hirify_7", "hirify_profile_81831", "")
        self.assertFalse(ok)
        self.assertIn("Сессия", message)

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
    def setUp(self):
        self._orig_db = database.DB_PATH
        self._test_db = os.path.join(tempfile.gettempdir(), f"test_hirify_{secrets.token_hex(4)}.db")
        database.DB_PATH = self._test_db
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self._orig_db
        if os.path.exists(self._test_db):
            try:
                os.remove(self._test_db)
            except OSError:
                pass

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
        self.assertEqual(params, ["habr\\_%", "hirify\\_%", "tg\\_%"])

    def test_database_stores_and_returns_source_and_contacts(self):
        vid = "hirify_test_db_1"
        database.save_vacancy(
            vacancy_id=vid,
            title="Senior Python",
            company="Startup",
            status="new",
            source="telegram",
            contacts=json.dumps({"telegram": ["@recruiter"], "primary_snippet": "@recruiter"}),
        )
        row = database.get_vacancy(vid)
        self.assertEqual(row["source"], "telegram")
        self.assertIn("@recruiter", row["contacts"])

        items = database.get_processed_paginated(limit=10, offset=0, platform="hirify")
        found = next((item for item in items if item[0] == vid), None)
        self.assertIsNotNone(found)
        self.assertEqual(found[16], "telegram")  # source
        self.assertIn("@recruiter", found[17])  # contacts


class HirifyPipelineTests(unittest.TestCase):
    def test_decide_and_apply_marks_manual_when_unapplicable(self):
        from src.pipeline.processing import decide_and_apply
        from src.clients.llm import VacancyAnalysis

        analysis = VacancyAnalysis(
            match_score=90,
            reasoning="Отличный кандидат",
            stack_skills=["Python"],
            experience_matches=True,
            cover_letter="Привет! Откликаюсь."
        )
        details = {
            "id": "hirify_88",
            "title": "Backend Python",
            "company": "TG Startup",
            "source": "telegram",
            "source_title": "Telegram",
            "can_apply": False,
            "contacts": {"telegram": ["@lead_hr"], "primary_snippet": "@lead_hr"}
        }
        resumes = [{"id": "hirify_profile_1", "title": "Main Resume"}]

        # Even with dry_run=False, it should NOT apply and instead set status="new"
        with patch.object(HirifyClient, "apply_to_vacancy") as mock_apply:
            decision = decide_and_apply(
                hh_client=HirifyClient(session_cookies=[]),
                analyzer=MagicMock(),
                vacancy_id="hirify_88",
                details=details,
                analysis=analysis,
                candidate_resumes=resumes,
                threshold=70,
                dry_run=False
            )
            self.assertFalse(mock_apply.called)
            self.assertEqual(decision.status, "new")
            self.assertTrue(decision.is_eligible)

    def test_quick_apply_manual_status_returned(self):
        from fastapi.testclient import TestClient
        from src.api.app import create_app
        from src.api import security
        from src.clients.llm import VacancyAnalysis

        app = create_app()
        client = TestClient(app, base_url="http://127.0.0.1")
        headers = {security.TOKEN_HEADER: security.API_TOKEN}

        mock_analysis = VacancyAnalysis(
            match_score=95,
            reasoning="Отличный кандидат",
            cover_letter="Письмо...",
            stack_skills=["Python"],
            experience_matches=True
        )
        mock_details = {
            "id": "hirify_999",
            "title": "Telegram Python Dev",
            "company": "TG Corp",
            "source": "telegram",
            "source_title": "Telegram",
            "can_apply": False,
            "contacts": {"telegram": [{"value": "@tg_hr", "url": "https://t.me/tg_hr"}], "primary_snippet": "@tg_hr"},
            "description": "Писать @tg_hr"
        }

        with patch("src.api.routes.vacancies.create_client") as mock_cc, \
             patch("src.api.routes.vacancies.LLMAnalyzer") as mock_la, \
             patch("src.api.routes.vacancies.get_platform", return_value="hirify"), \
             patch("src.api.routes.vacancies.ensure_ai_provider_configured"), \
             patch("src.api.routes.vacancies.ensure_browser_available"):
            mock_cl = MagicMock()
            mock_cl.get_vacancy_details.return_value = mock_details
            mock_cl.get_my_resumes.return_value = [{"id": "hirify_profile_1", "title": "Resume"}]
            mock_cc.return_value = mock_cl

            mock_analyzer = MagicMock()
            mock_analyzer.analyze_vacancy.return_value = mock_analysis
            mock_la.return_value = mock_analyzer

            resp = client.post("/api/quick-apply", json={"url_or_id": "https://hirify.me/jobs/999"}, headers=headers)
            self.assertEqual(resp.status_code, 200)
            data = resp.json()
            self.assertEqual(data.get("status"), "manual")
            self.assertIn("Прямой отклик не поддерживается для источника Telegram", data.get("message"))
            self.assertEqual(data.get("source"), "telegram")
            self.assertFalse(data.get("can_apply"))


if __name__ == "__main__":
    unittest.main()
