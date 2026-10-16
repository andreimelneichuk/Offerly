import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from unittest.mock import MagicMock, patch
from fastapi.testclient import TestClient

import src.db.database as database
from src.api.app import app
from src.api.security import API_TOKEN, TOKEN_HEADER
from src.clients.browser import HHBrowserClient
from src.clients.llm import VacancyAnalysis
from src.pipeline.runner import freshness_tiers, select_tier_vacancies, run_pipeline

TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_freshness_db.db")

MSK = timezone(timedelta(hours=3))
NOW = datetime.now(timezone.utc)


def vac(vid, age_hours, raised=False):
    created = NOW - timedelta(hours=age_hours)
    return {
        "id": vid, "title": f"Vacancy {vid}", "company": "Co",
        "created_at": created,
        "published_at": NOW if raised else created,
    }


class TestSerpStateParsing(unittest.TestCase):
    def test_parses_both_time_formats(self):
        state = {"vacancySearchResult": {"vacancies": [
            {"vacancyId": 101, "name": " Python Dev ", "company": {"visibleName": "Атом"},
             "publicationTime": {"@timestamp": 1791474030, "$": "2026-10-08T18:40:30.566+03:00"},
             "creationTime": "2026-09-08T18:44:35.832+03:00", "responsesCount": 4},
            {"vacancyId": 102, "name": "Go Dev", "company": {"name": "Co"},
             "publicationTime": {"$": "2026-10-08T10:00:00+03:00"},
             "creationTime": {"$": "2026-10-08T10:00:00+03:00"}},
        ]}}
        result = HHBrowserClient.parse_serp_state(state)
        self.assertEqual([v["id"] for v in result], ["101", "102"])
        self.assertEqual(result[0]["title"], "Python Dev")
        self.assertEqual(result[0]["company"], "Атом")
        self.assertEqual(result[0]["created_at"], datetime(2026, 9, 8, 18, 44, 35, 832000, tzinfo=MSK))
        self.assertEqual(result[0]["published_at"], datetime(2026, 10, 8, 18, 40, 30, 566000, tzinfo=MSK))
        self.assertEqual(result[0]["responses_count"], 4)
        self.assertEqual(result[1]["company"], "Co")
        self.assertEqual(result[1]["created_at"], datetime(2026, 10, 8, 10, 0, tzinfo=MSK))

    def test_missing_state_returns_none(self):
        self.assertIsNone(HHBrowserClient.parse_serp_state({}))
        self.assertIsNone(HHBrowserClient.parse_serp_state({"vacancySearchResult": {}}))


class TestTierSelection(unittest.TestCase):
    def test_tiers_are_capped_by_max_days(self):
        self.assertEqual(freshness_tiers(1), [1])
        self.assertEqual(freshness_tiers(7), [1, 3, 7])
        self.assertEqual(freshness_tiers(30), [1, 3, 7, 30])

    def test_raised_vacancy_counted_by_creation_date(self):
        found = {v["id"]: v for v in [vac("fresh", 2), vac("raised", 24 * 20, raised=True), vac("two_days", 48)]}
        tier1 = select_tier_vacancies(found, 1, set(), NOW)
        self.assertEqual([v["id"] for v in tier1], ["fresh"])
        tier3 = select_tier_vacancies(found, 3, {"fresh"}, NOW)
        self.assertEqual([v["id"] for v in tier3], ["two_days"])
        self.assertEqual(select_tier_vacancies(found, 7, {"fresh", "two_days"}, NOW), [])

    def test_sorted_newest_first_and_undated_last(self):
        undated = {"id": "undated", "title": "t", "company": "c"}
        found = {"old": vac("old", 20), "undated": undated, "new": vac("new", 1)}
        self.assertEqual([v["id"] for v in select_tier_vacancies(found, 1, set(), NOW)], ["new", "old", "undated"])


class TestFreshFirstPipeline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db_path = database.DB_PATH
        database.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        database.init_db()
        cls.client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN})

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        database.DB_PATH = cls._old_db_path

    def setUp(self):
        conn = database._connect()
        try:
            conn.execute("DELETE FROM processed_vacancies")
            conn.commit()
        finally:
            conn.close()

    def _run(self, serp_by_period, **kwargs):
        browser = MagicMock()
        browser.is_logged_in.return_value = True
        browser.get_resume.return_value = {"title": "Python Dev", "total_experience": "3 года"}
        browser.get_recommended_vacancies.side_effect = (
            lambda resume_id, area_id, period_days, max_pages, order_by: list(serp_by_period[period_days])
        )
        browser.get_vacancy_details.side_effect = lambda vid: {"title": vid, "company": "Co"}
        analyzer = MagicMock()
        analyzer.analyze_vacancy.return_value = VacancyAnalysis(
            match_score=90, is_match=True, reasoning="ok", cover_letter="Письмо"
        )
        kwargs.setdefault("freshness_mode", "fresh_first")
        with patch("src.pipeline.runner.create_client", return_value=browser), \
             patch("src.pipeline.runner.LLMAnalyzer", return_value=analyzer):
            result = run_pipeline(queries=[], area_id="113", threshold=80, resume_id="r1", dry_run=True,
                                  stop_condition="applications", limit_processed=100, **kwargs)
        processed = [c.args[0] for c in browser.get_vacancy_details.call_args_list]
        return result, processed, browser

    def test_fresh_first_then_widens_until_limit(self):
        serp = {
            1: [vac("d1_old", 20), vac("d1_new", 1), vac("raised", 24 * 20, raised=True)],
            3: [vac("d1_new", 1), vac("d1_old", 20), vac("d3", 50), vac("raised", 24 * 20, raised=True)],
            7: [vac("d7", 24 * 5)],
        }
        result, processed, browser = self._run(serp, limit_applications=3, freshness_max_days=7)
        self.assertEqual(processed, ["d1_new", "d1_old", "d3"])
        self.assertEqual(result["stats"]["stopped_reason"], "limit_applications")
        self.assertEqual(result["stats"]["tiers_reached"], 3)
        self.assertEqual(result["stats"]["searched"], 4)
        periods = [c.kwargs["period_days"] for c in browser.get_recommended_vacancies.call_args_list]
        self.assertEqual(periods, [1, 3])
        self.assertTrue(all(c.kwargs["order_by"] == "publication_time"
                            for c in browser.get_recommended_vacancies.call_args_list))

    def test_regular_mode_widens_search_until_limit(self):
        serp = {
            3: [vac("a", 2), vac("b", 30)],
            7: [vac("a", 2), vac("b", 30), vac("c", 24 * 5)],
            30: [vac("a", 2), vac("c", 24 * 5), vac("d", 24 * 20), vac("e", 24 * 25)],
        }
        result, processed, browser = self._run(serp, limit_applications=4, freshness_mode="off")
        self.assertEqual(processed, ["a", "b", "c", "d"])
        self.assertEqual(result["stats"]["stopped_reason"], "limit_applications")
        periods = [c.kwargs["period_days"] for c in browser.get_recommended_vacancies.call_args_list]
        self.assertEqual(periods, [3, 7, 30])
        pages = [c.kwargs["max_pages"] for c in browser.get_recommended_vacancies.call_args_list]
        self.assertEqual(pages, sorted(pages))

    def test_regular_mode_single_pass_without_limits(self):
        serp = {3: [vac("a", 2)], 7: [vac("b", 24 * 5)], 30: [vac("c", 24 * 20)]}
        result, processed, browser = self._run(serp, limit_applications=0, freshness_mode="off")
        self.assertEqual(processed, ["a"])
        self.assertEqual(browser.get_recommended_vacancies.call_count, 1)

    def test_stops_at_max_depth_and_drops_older_raised(self):
        serp = {
            1: [vac("a", 2), vac("raised", 24 * 20, raised=True)],
            3: [vac("a", 2), vac("raised", 24 * 20, raised=True)],
        }
        result, processed, browser = self._run(serp, limit_applications=50, freshness_max_days=3)
        self.assertEqual(processed, ["a"])
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["stats"]["tiers_reached"], 3)
        self.assertNotIn("stopped_reason", result["stats"])

    def test_settings_roundtrip_and_validation(self):
        base = {"queries": [], "area_id": "113", "threshold": 75, "resume_id": "r1", "dry_run": True}
        self.client.post("/api/settings", json={**base, "freshness_mode": "fresh_first", "freshness_max_days": 30})
        data = self.client.get("/api/settings").json()
        self.assertEqual(data["freshness_mode"], "fresh_first")
        self.assertEqual(data["freshness_max_days"], 30)

        # Неизвестные значения игнорируются, сохранённые не затираются
        self.client.post("/api/settings", json={**base, "freshness_mode": "bogus", "freshness_max_days": 5})
        data = self.client.get("/api/settings").json()
        self.assertEqual(data["freshness_mode"], "fresh_first")
        self.assertEqual(data["freshness_max_days"], 30)

        self.client.post("/api/settings", json={**base, "freshness_mode": "off"})
        self.assertEqual(self.client.get("/api/settings").json()["freshness_mode"], "off")


if __name__ == "__main__":
    unittest.main()
