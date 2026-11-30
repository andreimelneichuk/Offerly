"""Тесты отказоустойчивости и понятных сообщений об ошибках (БД, LLM, hh.ru, Хабр, Hirify, фоновые задачи)."""
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import requests
from fastapi.testclient import TestClient

from src.api.app import app
from src.api.routes.auth import run_login_browser_task
from src.api.routes.pipeline import run_pipeline_task
from src.api.security import API_TOKEN, TOKEN_HEADER
import src.api.state as state
from src.clients.base import CaptchaRequiredError, SessionExpiredError, StopRequestedError, sleep_interruptible
from src.clients.browser import HHBrowserClient
from src.clients.habr import HabrCareerClient
from src.clients.hirify import HirifyClient
from src.clients.llm import LLMAnalyzer, QuotaExceededError, VacancyAnalysis
from src.core.errors import classify_error_category, describe_vacancy_error
from src.db import database
from src.db.connection import db_session, format_db_error
from src.pipeline.runner import CONSECUTIVE_FETCH_ERROR_LIMIT, run_pipeline


def _mock_http_response(status_code=200, json_data=None, text=""):
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = text
    resp.json.return_value = json_data if json_data is not None else {}
    return resp


class DatabaseResilienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self.tmp.name, "resilience.db")
        database.init_db()
        self.client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN}, raise_server_exceptions=False)

    def tearDown(self):
        database.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_db_session_rolls_back_and_closes_on_exception(self):
        fake_conn = MagicMock()
        with patch("src.db.connection._connect", return_value=fake_conn):
            with self.assertRaises(RuntimeError):
                with db_session() as conn:
                    self.assertIs(conn, fake_conn)
                    raise RuntimeError("boom")
        fake_conn.rollback.assert_called_once()
        fake_conn.close.assert_called_once()

    def test_format_db_error_produces_clear_russian_messages(self):
        cases = [
            (sqlite3.OperationalError("database is locked"), 503, "занята"),
            (sqlite3.OperationalError("attempt to write a readonly database"), 500, "прав на запись"),
            (sqlite3.OperationalError("database or disk is full"), 507, "места на диске"),
            (sqlite3.DatabaseError("database disk image is malformed"), 500, "повреждён"),
            (sqlite3.OperationalError("some internal sqlite error"), 500, "локальной базы данных"),
        ]
        for err, expected_code, expected_word in cases:
            code, msg = format_db_error(err)
            self.assertEqual(code, expected_code)
            self.assertIn(expected_word, msg.lower())
            self.assertNotIn("sqlite", msg.lower())

    def test_api_returns_503_with_russian_message_when_db_locked(self):
        with patch.object(database, "get_processed_paginated", side_effect=sqlite3.OperationalError("database is locked")):
            res = self.client.get("/api/jobs")
        self.assertEqual(res.status_code, 503)
        data = res.json()
        self.assertIn("занята", data["detail"].lower())
        self.assertEqual(data["detail"], data["message"])


class LLMResilienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self.tmp.name, "llm_resilience.db")
        database.init_db()
        LLMAnalyzer._key_statuses.clear()

    def tearDown(self):
        database.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_generate_cover_letter_raises_quota_error_when_providers_fail(self):
        analyzer = LLMAnalyzer()
        with patch.object(analyzer, "_run_task", side_effect=QuotaExceededError("Mistral AI недоступен: перегрузка сервера (503).")):
            with self.assertRaises(QuotaExceededError) as ctx:
                analyzer.generate_cover_letter("Python developer", {"title": "Backend", "company": "Acme"})
        self.assertIn("Mistral AI", str(ctx.exception))

    def test_generate_cover_letter_uses_mock_only_when_no_providers_configured(self):
        analyzer = LLMAnalyzer()
        with patch.object(analyzer, "_run_task", return_value=None):
            letter = analyzer.generate_cover_letter("Python developer", {"title": "Backend", "company": "Acme"})
        self.assertIn("Backend", letter)

    def test_runner_preserves_real_llm_error_instead_of_hardcoded_gemini(self):
        fake_client = MagicMock()
        fake_client.is_logged_in.return_value = True
        fake_client.get_my_resumes.return_value = [{"id": "r1", "title": "Python Dev"}]
        fake_client.get_resume.return_value = {"title": "Python Dev", "skills": "Python", "key_skills": [], "experience": []}
        fake_client.get_recommended_vacancies.return_value = [{"id": "101", "title": "Backend", "company": "Acme"}]
        fake_client.get_vacancy_details.return_value = {"id": "101", "title": "Backend", "company": "Acme", "description": "Python", "skills": ["Python"]}

        with patch("src.pipeline.runner.create_client", return_value=fake_client), \
             patch.object(LLMAnalyzer, "analyze_vacancy", side_effect=QuotaExceededError("Mistral AI недоступен: невалидный ключ.")):
            result = run_pipeline(queries=[], area_id="113", threshold=70, resume_id="r1", dry_run=True,
                                  stop_condition="processed", limit_processed=5)

        self.assertEqual(result["status"], "error")
        self.assertIn("Mistral AI", result["error"])
        self.assertNotIn("Gemini", result["error"])
        saved = database.get_vacancy("101")
        self.assertIsNotNone(saved)
        self.assertEqual(saved["status"], "failed")
        self.assertIn("Mistral AI", saved["analysis_reason"])


class PlatformIntegratorsResilienceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self.tmp.name, "platform_resilience.db")
        database.init_db()

    def tearDown(self):
        database.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_hh_captcha_and_login_redirect_detection(self):
        page = MagicMock()
        page.url = "https://hh.ru/account/captcha?backurl=..."
        page.title.return_value = "Подтвердите, что вы не робот"
        page.query_selector.return_value = None
        with self.assertRaises(CaptchaRequiredError) as ctx:
            HHBrowserClient._check_page_blockers(page)
        self.assertIn("капч", str(ctx.exception).lower())

        page.url = "https://hh.ru/account/login?backurl=%2Fvacancy%2F1"
        page.title.return_value = "Вход в личный кабинет"
        with self.assertRaises(SessionExpiredError) as ctx2:
            HHBrowserClient._check_page_blockers(page, check_login=True)
        self.assertIn("сессия", str(ctx2.exception).lower())

    def test_habr_get_retries_on_503_and_timeout_but_post_never_retries(self):
        client = HabrCareerClient()
        client.REQUEST_DELAY_SEC = 0
        client.RETRY_BACKOFF_SEC = (0, 0)
        http = MagicMock()
        http.request.side_effect = [
            requests.Timeout("read timed out"),
            _mock_http_response(503),
            _mock_http_response(200, {"ok": True}),
        ]
        client._http = http
        resp = client._request("GET", "/api/frontend/vacancies")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(http.request.call_count, 3)

        http.reset_mock()
        http.request.side_effect = [_mock_http_response(503)]
        resp_post = client._request("POST", "/api/frontend/vacancies/1/responses")
        self.assertEqual(resp_post.status_code, 503)
        self.assertEqual(http.request.call_count, 1)

    def test_hirify_get_retries_on_502_and_connection_error_but_post_never_retries(self):
        client = HirifyClient()
        client.REQUEST_DELAY_SEC = 0
        client.RETRY_BACKOFF_SEC = (0, 0)
        http = MagicMock()
        http.request.side_effect = [
            requests.ConnectionError("reset by peer"),
            _mock_http_response(502),
            _mock_http_response(200, {"data": []}),
        ]
        client._http = http
        resp = client._request("GET", "/vacancies")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(http.request.call_count, 3)

        http.reset_mock()
        http.request.side_effect = [_mock_http_response(502)]
        resp_post = client._request("POST", "/user/applications")
        self.assertEqual(resp_post.status_code, 502)
        self.assertEqual(http.request.call_count, 1)

    def test_runner_stops_on_consecutive_empty_vacancy_details(self):
        fake_client = MagicMock()
        fake_client.is_logged_in.return_value = True
        fake_client.get_my_resumes.return_value = [{"id": "r1", "title": "Python Dev"}]
        fake_client.get_resume.return_value = {"title": "Python Dev", "skills": "Python", "key_skills": [], "experience": []}
        fake_client.get_recommended_vacancies.return_value = [
            {"id": str(200 + i), "title": f"Job {i}", "company": "Acme"}
            for i in range(CONSECUTIVE_FETCH_ERROR_LIMIT + 3)
        ]
        fake_client.get_vacancy_details.return_value = {}

        with patch("src.pipeline.runner.create_client", return_value=fake_client):
            result = run_pipeline(queries=[], area_id="113", threshold=70, resume_id="r1", dry_run=True,
                                  stop_condition="processed", limit_processed=10)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["reason"], "platform_unavailable")
        self.assertEqual(result["stats"]["processed"], 0)
        self.assertEqual(fake_client.get_vacancy_details.call_count, CONSECUTIVE_FETCH_ERROR_LIMIT)

    def test_runner_stops_immediately_on_mid_scan_session_expiry_during_apply(self):
        fake_client = MagicMock()
        fake_client.is_logged_in.return_value = True
        fake_client.get_my_resumes.return_value = [{"id": "r1", "title": "Python Dev"}]
        fake_client.get_resume.return_value = {"title": "Python Dev", "skills": "Python", "key_skills": [], "experience": []}
        fake_client.get_recommended_vacancies.return_value = [
            {"id": "301", "title": "Job 1", "company": "Acme"},
            {"id": "302", "title": "Job 2", "company": "Acme"},
        ]
        fake_client.get_vacancy_details.return_value = {"id": "301", "title": "Job 1", "company": "Acme", "description": "Python", "skills": ["Python"]}
        fake_client.get_vacancy_questions.return_value = []
        fake_client.apply_to_vacancy.return_value = (False, "Сессия Hirify истекла — войдите заново")

        analysis = VacancyAnalysis(reasoning="ok", match_score=90, is_match=True, cover_letter="Hi")
        with patch("src.pipeline.runner.create_client", return_value=fake_client), \
             patch.object(LLMAnalyzer, "analyze_vacancy", return_value=analysis):
            result = run_pipeline(queries=[], area_id="113", threshold=70, resume_id="r1", dry_run=False,
                                  stop_condition="processed", limit_processed=10)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["reason"], "not_logged_in")
        self.assertEqual(fake_client.get_vacancy_details.call_count, 1)

    def test_runner_stops_immediately_on_captcha(self):
        fake_client = MagicMock()
        fake_client.is_logged_in.return_value = True
        fake_client.get_my_resumes.return_value = [{"id": "r1", "title": "Python Dev"}]
        fake_client.get_resume.return_value = {"title": "Python Dev", "skills": "Python", "key_skills": [], "experience": []}
        fake_client.get_recommended_vacancies.return_value = [{"id": "401", "title": "Job 1", "company": "Acme"}]
        fake_client.get_vacancy_details.side_effect = CaptchaRequiredError("hh.ru запросил проверку (капчу).")

        with patch("src.pipeline.runner.create_client", return_value=fake_client):
            result = run_pipeline(queries=[], area_id="113", threshold=70, resume_id="r1", dry_run=True)

        self.assertEqual(result["status"], "error")
        self.assertEqual(result["reason"], "captcha")
        self.assertIn("капч", result["error"].lower())


class BackgroundTasksResilienceTests(unittest.TestCase):
    def setUp(self):
        state.release_pipeline()
        state.cached_login_status = True
        state.cached_user_info = {"name": "Test"}
        state.login_browser_active = False
        state.login_error = None

    def tearDown(self):
        state.release_pipeline()
        state.login_browser_active = False
        state.login_error = None

    def test_run_pipeline_task_resets_login_cache_on_not_logged_in(self):
        state.try_claim_pipeline()
        with patch("src.api.routes.pipeline.run_pipeline", return_value={
            "status": "error",
            "reason": "not_logged_in",
            "message": "Сессия Хабр Карьера истекла — войдите заново.",
            "stats": {"processed": 1},
        }):
            run_pipeline_task([], "113", 75, "", True)

        snap = state.pipeline_snapshot()
        self.assertFalse(snap["is_running"])
        self.assertEqual(snap["last_status"], "error")
        self.assertIn("Сессия", snap["last_error"])
        self.assertFalse(state.cached_login_status)
        self.assertIsNone(state.cached_user_info)

    def test_run_pipeline_task_translates_sqlite_error(self):
        state.try_claim_pipeline()
        with patch("src.api.routes.pipeline.run_pipeline", side_effect=sqlite3.OperationalError("database is locked")):
            run_pipeline_task([], "113", 75, "", True)

        snap = state.pipeline_snapshot()
        self.assertFalse(snap["is_running"])
        self.assertEqual(snap["last_status"], "error")
        self.assertIn("занята", snap["last_error"].lower())

    def test_run_login_browser_task_captures_error_and_releases_flag(self):
        fake_client = MagicMock()
        fake_client.open_login_browser.side_effect = RuntimeError("Chrome не найден на компьютере")
        with patch("src.api.routes.auth.create_client", return_value=fake_client):
            run_login_browser_task()

        self.assertFalse(state.login_browser_active)
        self.assertEqual(state.login_error, "Chrome не найден на компьютере")


class ErrorCategoriesAndNoProviderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self.tmp.name, "err_cats.db")
        database.init_db()
        database.set_config_value("platform", "hh")
        state.release_pipeline()
        self.client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN})

    def tearDown(self):
        state.release_pipeline()
        database.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_classify_error_categories_and_summaries(self):
        self.assertEqual(classify_error_category("Mistral AI недоступен: исчерпана квота (429)", 0), "llm")
        self.assertEqual(classify_error_category("Отклик не отправлен — кнопка не найдена\n\nХороший стек", 88), "apply")
        self.assertEqual(classify_error_category("Сессия hh.ru истекла — войдите заново", 0), "session")
        self.assertEqual(classify_error_category("Резюме не найдено в профиле HH для отклика", 82), "resume")
        self.assertEqual(classify_error_category("Неизвестный сбой", 0), "other")

        desc = describe_vacancy_error("Отклик не отправлен — вакансия в архиве\n\nПодробный разбор", 85)
        self.assertEqual(desc["category"], "apply")
        self.assertEqual(desc["label"], "Ошибка отклика")
        self.assertEqual(desc["action"], "retry_apply")
        self.assertEqual(desc["summary"], "вакансия в архиве")

    def test_jobs_api_returns_error_metadata_counts_and_filters_by_category(self):
        database.save_vacancy("1001", "Py Dev", "CoA", "failed", 0, analysis_reason="Ошибка ИИ: исчерпана квота (429)")
        database.save_vacancy("1002", "Go Dev", "CoB", "failed", 85, analysis_reason="Отклик не отправлен — форма недоступна")
        database.save_vacancy("1003", "ML Dev", "CoC", "failed", 0, analysis_reason="Сессия hh.ru истекла — войдите заново")

        all_failed = self.client.get("/api/jobs?status=failed").json()
        self.assertEqual(len(all_failed["jobs"]), 3)
        self.assertEqual(all_failed["error_counts"], {"llm": 1, "apply": 1, "session": 1})
        by_id = {j["id"]: j for j in all_failed["jobs"]}
        self.assertEqual(by_id["1001"]["error_category"], "llm")
        self.assertEqual(by_id["1002"]["error_category"], "apply")
        self.assertEqual(by_id["1002"]["error_action"], "retry_apply")
        self.assertEqual(by_id["1003"]["error_category"], "session")
        self.assertEqual(by_id["1003"]["error_action"], "login")

        only_llm = self.client.get("/api/jobs?status=failed&error_filter=llm").json()
        self.assertEqual([j["id"] for j in only_llm["jobs"]], ["1001"])

        only_apply = self.client.get("/api/jobs?status=failed&error_filter=apply").json()
        self.assertEqual([j["id"] for j in only_apply["jobs"]], ["1002"])

    def test_no_ai_provider_blocks_all_ai_endpoints_with_clear_russian_message(self):
        # В свежей БД нет настроенных ключей провайдеров
        database.save_vacancy("2001", "Py Dev", "CoA", "failed", 0, analysis_reason="Ошибка ИИ: 429")

        r_search = self.client.post("/api/search")
        self.assertEqual(r_search.status_code, 200)
        self.assertEqual(r_search.json()["status"], "error")
        self.assertEqual(r_search.json()["reason"], "no_ai_provider")
        self.assertIn("ИИ-провайдер", r_search.json()["message"])

        r_quick = self.client.post("/api/quick-apply", json={"url_or_id": "12345678"})
        self.assertEqual(r_quick.status_code, 400)
        self.assertIn("ИИ-провайдер", r_quick.json()["detail"])

        r_re = self.client.post("/api/reanalyze/2001")
        self.assertEqual(r_re.status_code, 400)
        self.assertIn("ИИ-провайдер", r_re.json()["detail"])

        r_re_all = self.client.post("/api/reanalyze-all-failed")
        self.assertEqual(r_re_all.status_code, 400)
        self.assertIn("ИИ-провайдер", r_re_all.json()["detail"])

        r_letter = self.client.post("/api/generate-cover-letter/2001")
        self.assertEqual(r_letter.status_code, 400)
        self.assertIn("ИИ-провайдер", r_letter.json()["detail"])

    def test_reanalyze_all_failed_supports_category_filter(self):
        database.save_provider_config("gemini", {"api_keys": ["test-key"], "is_enabled": True})
        database.save_vacancy("3001", "Py Dev", "CoA", "failed", 0, analysis_reason="Ошибка ИИ: 429")
        database.save_vacancy("3002", "Go Dev", "CoB", "failed", 85, analysis_reason="Отклик не отправлен — 500")

        with patch("src.api.routes.vacancies.BackgroundTasks.add_task") as add_task:
            res = self.client.post("/api/reanalyze-all-failed?category=llm")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["status"], "started")
        self.assertIn("1", res.json()["message"])
        add_task.assert_called_once()

    def test_analyze_vacancy_autogenerates_cover_letter_after_location_blocker_reset(self):
        from src.clients.llm import EvaluationScores
        analyzer = LLMAnalyzer()
        raw_analysis = VacancyAnalysis(
            reasoning="Стек отличный, но офис в Москве",
            scores=EvaluationScores(stack_score=28, experience_score=22, grade_score=18, domain_score=14, format_score=2),
            has_hard_blocker=True,
            blocker_reason="Офис в Москве без удалёнки",
            match_score=84,
            is_match=False,
            cover_letter="",
        )
        with patch.object(analyzer, "_run_task", return_value=(raw_analysis, {"id": "gemini", "name": "Gemini"}, "gemini-3.6-flash")), \
             patch.object(analyzer, "generate_cover_letter", return_value="Здравствуйте! Готов обсудить задачи.") as gen:
            res = analyzer.analyze_vacancy("Python 5 лет", {"title": "Python Dev", "company": "Acme"}, threshold=75)
        self.assertTrue(res.is_match)
        self.assertFalse(res.has_hard_blocker)
        self.assertEqual(res.cover_letter, "Здравствуйте! Готов обсудить задачи.")
        gen.assert_called_once()

    def test_decide_and_apply_force_autogenerates_empty_cover_letter(self):
        from src.pipeline.processing import decide_and_apply
        fake_client = MagicMock()
        fake_client.get_vacancy_questions.return_value = []
        fake_client.apply_to_vacancy.return_value = (True, "")
        fake_analyzer = MagicMock()
        fake_analyzer.generate_cover_letter.return_value = "Догенерированное письмо"
        analysis = VacancyAnalysis(reasoning="below threshold", match_score=60, is_match=False, cover_letter="")

        decision = decide_and_apply(
            fake_client, fake_analyzer, "555", {"title": "Py", "company": "Co"},
            analysis, [{"id": "r1", "title": "Py", "text": "Python"}],
            threshold=75, dry_run=False, force=True,
        )
        self.assertEqual(decision.status, "applied")
        self.assertEqual(decision.cover_letter, "Догенерированное письмо")
        fake_analyzer.generate_cover_letter.assert_called_once()
        self.assertEqual(fake_client.apply_to_vacancy.call_args.kwargs["cover_letter"], "Догенерированное письмо")

    def test_habr_apply_retries_cover_letter_patch_once(self):
        client = HabrCareerClient()
        client.REQUEST_DELAY_SEC = 0
        ssr_html = (
            '<html><head><meta name="csrf-token" content="tok"></head>'
            '<script type="application/json" data-ssr-state="true">'
            '{"vacancy":{"archived":false},"createResponse":{"responsesLeft":5}}</script></html>'
        )
        with patch.object(client, "_get_page", return_value=(ssr_html, 200)), \
             patch.object(client, "_request", side_effect=[
                 _mock_http_response(200, {"response": {"id": 42}}),
                 _mock_http_response(502),
                 _mock_http_response(200, {"ok": True}),
             ]) as req, \
             patch("src.clients.habr.time.sleep"):
            ok, msg = client.apply_to_vacancy("habr_123", "habr_profile", "Моё письмо")
        self.assertTrue(ok)
        self.assertEqual(msg, "")
        self.assertEqual(req.call_count, 3)

    def test_sleep_interruptible_wakes_immediately_on_stop_event(self):
        import threading, time
        state.try_claim_pipeline()
        t0 = time.monotonic()
        threading.Timer(0.05, state.request_stop).start()
        stopped = sleep_interruptible(5.0, state.is_stop_requested)
        elapsed = time.monotonic() - t0
        self.assertTrue(stopped)
        self.assertLess(elapsed, 0.5)

    def test_llm_analyzer_stops_immediately_without_trying_next_provider(self):
        database.save_provider_config("gemini", {"api_keys": ["k1", "k2"], "is_enabled": True})
        database.save_provider_config("mistral", {"api_keys": ["m1"], "is_enabled": True})
        stop_flag = False
        analyzer = LLMAnalyzer(should_stop=lambda: stop_flag)

        calls = []
        def fake_send(cfg, key, model, prompt, task=None, **kw):
            nonlocal stop_flag
            calls.append((cfg["id"], key))
            stop_flag = True
            from src.clients.llm import KeyCallError
            raise KeyCallError("unavailable", "503")

        with patch.object(analyzer, "_send", side_effect=fake_send):
            with self.assertRaises(StopRequestedError):
                analyzer.analyze_vacancy("Python", {"title": "Py", "company": "Co"})
        # Прервались после первого ключа первого провайдера, не перебирая k2 и mistral
        self.assertEqual(len(calls), 1)

    def test_habr_request_aborts_immediately_when_stop_requested(self):
        client = HabrCareerClient()
        client.set_should_stop(lambda: True)
        with self.assertRaises(StopRequestedError):
            client._request("GET", "/api/frontend/vacancies")


if __name__ == "__main__":
    unittest.main()
