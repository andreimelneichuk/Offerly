"""Статусы LLM-провайдеров и выбор ключей: срок лимита 429 по retryDelay, повтор при 503,
одинаковая обработка ошибок для анализа, вопросов и писем, основной провайдер."""
import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import src.db.database as database
from src.api.app import app
from src.api.security import API_TOKEN, TOKEN_HEADER
from src.clients.llm import ANALYSIS_TASK, LLMAnalyzer, QuotaExceededError

TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_provider_status_db.db")

GEMINI_DAILY_429 = (
    "429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'details': [{'@type': 'type.googleapis.com/google.rpc.QuotaFailure', "
    "'violations': [{'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier', 'quotaValue': '20'}]}, "
    "{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '67478s'}]}}"
)
GEMINI_503 = "503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand.'}}"

VALID_ANALYSIS_JSON = (
    '{"reasoning": "ok", "scores": {"stack_score": 25, "experience_score": 20, "grade_score": 15, '
    '"domain_score": 10, "format_score": 10}, "match_score": 80, "is_match": true, "cover_letter": "Письмо"}'
)


def reset_statuses():
    LLMAnalyzer._key_statuses.clear()
    LLMAnalyzer._key_cursor.clear()


def http_response(status_code, content=None, text=""):
    resp = MagicMock(status_code=status_code, text=text, headers={})
    resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    return resp


class KeyStateTests(unittest.TestCase):
    def setUp(self):
        reset_statuses()

    def test_daily_quota_lasts_until_retry_delay(self):
        now = time.time()
        st = {"status": "error", "reason": "rate_limit_or_quota", "detail": GEMINI_DAILY_429, "last_checked": now - 120}
        state, retry_at = LLMAnalyzer.key_state(st, now)
        self.assertEqual(state, "rate_limited")
        self.assertAlmostEqual(retry_at, now - 120 + 67478, delta=1)
        self.assertEqual(LLMAnalyzer.key_state(st, now + 67478)[0], "ok")

    def test_rate_limit_without_hint_expires_after_default(self):
        now = time.time()
        st = {"status": "error", "reason": "rate_limit_or_quota", "detail": "429 Too Many Requests", "last_checked": now}
        self.assertEqual(LLMAnalyzer.key_state(st, now + 30)[0], "rate_limited")
        self.assertEqual(LLMAnalyzer.key_state(st, now + LLMAnalyzer.RATE_LIMIT_DEFAULT_SEC + 1)[0], "ok")

    def test_provider_status_stays_rate_limited_for_daily_quota(self):
        LLMAnalyzer.record_key_status("g1", "error", reason="rate_limit_or_quota", detail=GEMINI_DAILY_429, provider_id="gemini")
        LLMAnalyzer._key_statuses["g1"]["last_checked"] -= 300  # через 5 минут после 429
        info = LLMAnalyzer.get_provider_status("gemini", ["g1"])
        self.assertEqual(info["status"], "rate_limited")
        self.assertEqual(info["available_keys_count"], 0)
        self.assertTrue(info["label"].startswith("Лимит исчерпан до "))
        self.assertGreater(info["retry_at"], time.time() + 3600)

    def test_partial_limit_reports_real_available_count(self):
        LLMAnalyzer.record_key_status("m1", "error", reason="rate_limit_or_quota", detail="429", provider_id="mistral")
        info = LLMAnalyzer.get_provider_status("mistral", ["m1", "m2"])
        self.assertEqual(info["status"], "active")
        self.assertEqual(info["available_keys_count"], 1)
        self.assertEqual(info["rate_limited_keys_count"], 1)


class AnalyzerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        database.DB_PATH = TEST_DB_PATH
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)
        database.init_db()

    @classmethod
    def tearDownClass(cls):
        if os.path.exists(TEST_DB_PATH):
            os.remove(TEST_DB_PATH)

    def setUp(self):
        database.DB_PATH = TEST_DB_PATH
        reset_statuses()
        database.set_system_setting("primary_provider", "gemini")
        database.set_system_setting("fallback_enabled", "true")
        self.analyzer = LLMAnalyzer(gemini_api_keys=["g1"], mistral_api_keys=["m1", "m2"])
        self.client = MagicMock()
        self.analyzer._gemini_clients = {"g1": self.client}
        self.analyzer.OVERLOAD_BACKOFF_SEC = 0
        self.vacancy = {"title": "Python Dev", "company": "Co"}
        self.gemini_cfg = next(p for p in self.analyzer._get_execution_providers() if p["id"] == "gemini")

    def test_overloaded_gemini_is_retried_on_same_key(self):
        ok = MagicMock(text=VALID_ANALYSIS_JSON)
        self.client.models.generate_content.side_effect = [Exception(GEMINI_503), Exception(GEMINI_503), ok]
        result = self.analyzer.analyze_vacancy("resume", self.vacancy, threshold=50)
        self.assertEqual(result.match_score, 80)
        self.assertEqual(result.analyzed_by_provider, self.gemini_cfg["name"])
        self.assertEqual(self.client.models.generate_content.call_count, 3)

    def test_persistent_overload_is_reported_as_overload_not_quota(self):
        self.client.models.generate_content.side_effect = Exception(GEMINI_503)
        with self.assertRaises(QuotaExceededError) as ctx:
            self.analyzer._complete(self.gemini_cfg, "gemini-3.6-flash", "prompt", ANALYSIS_TASK)
        self.assertIn("503", str(ctx.exception))
        self.assertNotIn("429", str(ctx.exception))
        self.assertEqual(self.client.models.generate_content.call_count, self.analyzer.OVERLOAD_RETRIES + 1)

    def test_rate_limited_key_is_not_requested_again_until_retry_at(self):
        self.client.models.generate_content.side_effect = Exception(GEMINI_DAILY_429)
        with self.assertRaises(QuotaExceededError):
            self.analyzer._complete(self.gemini_cfg, "gemini-3.6-flash", "prompt", ANALYSIS_TASK)
        self.assertEqual(self.client.models.generate_content.call_count, 1)
        self.assertGreater(LLMAnalyzer._key_statuses["g1"]["retry_at"], time.time() + 3600)

        with self.assertRaises(QuotaExceededError) as ctx:
            self.analyzer._complete(self.gemini_cfg, "gemini-3.6-flash", "prompt", ANALYSIS_TASK)
        self.assertEqual(self.client.models.generate_content.call_count, 1)  # запрос не отправлялся
        self.assertIn("под лимитом", str(ctx.exception))

    def test_invalid_key_skipped_but_network_error_retried(self):
        LLMAnalyzer.record_key_status("m1", "error", reason="invalid_api_key", provider_id="mistral")
        LLMAnalyzer.record_key_status("m2", "error", reason="network_error", provider_id="mistral")
        mistral_cfg = next(p for p in self.analyzer._get_execution_providers() if p["id"] == "mistral")
        with patch("src.clients.llm.requests.post", return_value=http_response(200, VALID_ANALYSIS_JSON)) as post:
            self.analyzer._complete(mistral_cfg, "open-mistral-nemo", "prompt", ANALYSIS_TASK)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer m2")
        self.assertTrue(post.call_args.args[0].startswith("https://api.mistral.ai/v1/"))

    def test_mistral_with_all_keys_limited_falls_through_to_next_provider(self):
        database.set_system_setting("primary_provider", "mistral")
        for k in ("m1", "m2"):
            LLMAnalyzer.record_key_status(k, "error", reason="rate_limit_or_quota", detail="429", provider_id="mistral")
        self.client.models.generate_content.return_value = MagicMock(text=VALID_ANALYSIS_JSON)
        with patch("src.clients.llm.requests.post") as post:
            result = self.analyzer.analyze_vacancy("resume", self.vacancy, threshold=50)
        post.assert_not_called()  # Mistral под лимитом — запросы не отправлялись
        self.assertEqual(result.analyzed_by_provider, self.gemini_cfg["name"])

    def test_questions_and_cover_letter_share_rate_limit_and_overload_handling(self):
        questions = [{"id": "q1", "text": "Опыт с Python?", "type": "text"}]
        answers_json = '{"answers": [{"id": "q1", "question_text": "Опыт с Python?", "answer": "5 лет", "confidence": 95, "requires_user_input": false, "reasoning": "резюме"}]}'
        # Вопросы: Gemini отдаёт 503, потом 429 — ключ откладывается, ответ даёт Mistral
        self.client.models.generate_content.side_effect = [Exception(GEMINI_503)] * (self.analyzer.OVERLOAD_RETRIES + 1)
        with patch("src.clients.llm.requests.post", side_effect=[http_response(429, text="rate limit"), http_response(200, answers_json)]):
            result = self.analyzer.answer_questions("resume", self.vacancy, questions, user_saved_answers=[{"key": "x", "answer": "y"}])
        self.assertEqual(result.answers[0].answer, "5 лет")
        self.assertTrue(result.all_confident)
        self.assertEqual(LLMAnalyzer.key_state(LLMAnalyzer._key_statuses["m1"])[0], "rate_limited")

        # Письмо: Gemini под лимитом 429, m1 отложен — запрос уходит только на m2
        self.client.models.generate_content.side_effect = Exception(GEMINI_DAILY_429)
        with patch("src.clients.llm.requests.post", return_value=http_response(200, '{"cover_letter": "Здравствуйте! Письмо."}')) as post:
            letter = self.analyzer.generate_cover_letter("resume", self.vacancy)
        self.assertTrue(letter.startswith("Здравствуйте! Письмо."))
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer m2")

    def test_probe_key_records_status_and_retry_time(self):
        self.client.models.generate_content.side_effect = Exception(GEMINI_DAILY_429)
        status, reason, _, _ = self.analyzer.probe_key(self.gemini_cfg, "g1")
        self.assertEqual((status, reason), ("error", "rate_limit_or_quota"))
        self.assertEqual(LLMAnalyzer.get_provider_status("gemini", ["g1"])["status"], "rate_limited")

    def test_legacy_primary_provider_values_are_migrated_to_provider_id(self):
        database.set_system_setting("primary_provider", "openai")
        database.set_config_value("openai_provider_preset", "openrouter")
        database.init_db()
        self.assertEqual(database.get_primary_provider(), "openrouter")
        database.set_system_setting("primary_provider", "google")
        database.init_db()
        self.assertEqual(database.get_primary_provider(), "gemini")

    def test_api_marks_primary_and_provider_toggle_persists_it(self):
        client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN})
        database.set_system_setting("primary_provider", "gemini")
        primary = [p["id"] for p in client.get("/api/providers").json()["providers"] if p["is_primary"]]
        self.assertEqual(primary, ["gemini"])

        self.assertEqual(client.post("/api/providers/mistral", json={"is_primary": True}).status_code, 200)
        self.assertEqual(database.get_system_setting("primary_provider"), "mistral")
        self.assertEqual(self.analyzer._get_execution_providers()[0]["id"], "mistral")
        self.assertTrue(client.get("/api/providers/mistral").json()["is_primary"])

        # Основной провайдер из окна настроек сохраняется одним запросом как id провайдера
        self.assertEqual(client.post("/api/system-settings", json={"primary_provider": "groq"}).status_code, 200)
        self.assertEqual(client.get("/api/system-settings").json()["primary_provider"], "groq")
        self.assertEqual(client.post("/api/system-settings", json={"primary_provider": "openai"}).status_code, 400)
        # Частичное сохранение (только промпт) не сбрасывает основного провайдера
        client.post("/api/system-settings", json={"cover_letter_postfix": "P.S."})
        self.assertEqual(database.get_primary_provider(), "groq")


if __name__ == "__main__":
    unittest.main()
