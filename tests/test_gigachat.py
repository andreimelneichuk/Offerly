"""GigaChat: обмен Authorization key на Access token, кеш токена на 30 минут, повтор при 401,
неверный ключ и проверка TLS по сертификату НУЦ Минцифры."""
import json
import os
import sys
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.clients.llm import ANALYSIS_TASK, GIGACHAT_CA_BUNDLE, GIGACHAT_OAUTH_URL, KeyCallError, LLMAnalyzer

AUTH_KEY = "YXV0aC1rZXktZm9yLXRlc3Rz"
CFG = {"id": "gigachat", "name": "GigaChat", "protocol": "gigachat", "base_url": "https://api.giga.chat/v1"}


def oauth_response(token, expires_in_sec=1800, status_code=200, text=""):
    resp = MagicMock(status_code=status_code, text=text, headers={})
    resp.json.return_value = {"access_token": token, "expires_at": int((time.time() + expires_in_sec) * 1000)}
    return resp


def chat_response(status_code=200, content="{}", text=""):
    resp = MagicMock(status_code=status_code, text=text, headers={})
    resp.json.return_value = {"choices": [{"message": {"content": content}}]}
    return resp


class GigaChatTests(unittest.TestCase):
    def setUp(self):
        LLMAnalyzer._gigachat_tokens.clear()
        self.llm = LLMAnalyzer()

    def test_ca_bundle_exists(self):
        self.assertTrue(os.path.isfile(GIGACHAT_CA_BUNDLE))

    def test_token_exchanged_once_and_cached(self):
        with patch("src.clients.llm.requests.post", side_effect=[oauth_response("tok-1"), chat_response(), chat_response()]) as post:
            self.llm._send(CFG, AUTH_KEY, "GigaChat-2-Pro", "привет", ANALYSIS_TASK)
            self.llm._send(CFG, AUTH_KEY, "GigaChat-2-Pro", "привет", ANALYSIS_TASK)
        oauth_call, chat_call = post.call_args_list[0], post.call_args_list[1]
        self.assertEqual(oauth_call.args[0], GIGACHAT_OAUTH_URL)
        self.assertEqual(oauth_call.kwargs["headers"]["Authorization"], f"Basic {AUTH_KEY}")
        self.assertEqual(oauth_call.kwargs["data"], {"scope": "GIGACHAT_API_PERS"})
        self.assertEqual(chat_call.args[0], "https://api.giga.chat/v1/chat/completions")
        self.assertEqual(chat_call.kwargs["headers"]["Authorization"], "Bearer tok-1")
        self.assertNotIn("response_format", chat_call.kwargs["json"])
        self.assertEqual(chat_call.kwargs["json"]["function_call"], {"name": "submit_result"})
        self.assertNotIn("$defs", json.dumps(chat_call.kwargs["json"]["functions"]))
        self.assertEqual(chat_call.kwargs["verify"], GIGACHAT_CA_BUNDLE)
        self.assertEqual(post.call_count, 3)  # второй запрос взял токен из кеша

    def test_token_refreshed_before_expiry(self):
        LLMAnalyzer._gigachat_tokens[AUTH_KEY] = ("old", time.time() + 30)
        with patch("src.clients.llm.requests.post", side_effect=[oauth_response("new"), chat_response()]) as post:
            self.llm._send(CFG, AUTH_KEY, "GigaChat-2-Pro", "привет", ANALYSIS_TASK)
        self.assertEqual(post.call_args_list[1].kwargs["headers"]["Authorization"], "Bearer new")

    def test_401_on_chat_gets_new_token_and_retries(self):
        LLMAnalyzer._gigachat_tokens[AUTH_KEY] = ("revoked", time.time() + 1000)
        side = [chat_response(401, text="Unauthorized"), oauth_response("fresh"), chat_response(content='{"a": 1}')]
        with patch("src.clients.llm.requests.post", side_effect=side) as post:
            text = self.llm._send(CFG, AUTH_KEY, "GigaChat-2-Pro", "привет", ANALYSIS_TASK)
        self.assertEqual(text, '{"a": 1}')
        self.assertEqual(post.call_args_list[2].kwargs["headers"]["Authorization"], "Bearer fresh")

    def test_function_call_arguments_returned_as_json(self):
        resp = MagicMock(status_code=200)
        resp.json.return_value = {"choices": [{"message": {"content": "", "function_call": {
            "name": "submit_result", "arguments": {"lines": [{"target_id": "exp:1:1", "new_text": "x"}]}}}}]}
        LLMAnalyzer._gigachat_tokens[AUTH_KEY] = ("tok", time.time() + 1000)
        with patch("src.clients.llm.requests.post", return_value=resp):
            text = self.llm._send(CFG, AUTH_KEY, "GigaChat-2", "привет", ANALYSIS_TASK)
        self.assertEqual(json.loads(text)["lines"][0]["target_id"], "exp:1:1")

    def test_undecodable_key_is_auth_error(self):
        bad = oauth_response("", status_code=400, text='{"code":4,"message":"Can\'t decode \'Authorization\' header"}')
        with patch("src.clients.llm.requests.post", return_value=bad):
            with self.assertRaises(KeyCallError) as ctx:
                LLMAnalyzer._gigachat_token("not-a-key")
        self.assertEqual(ctx.exception.kind, "auth")

    def test_basic_prefix_in_pasted_key_is_stripped(self):
        with patch("src.clients.llm.requests.post", return_value=oauth_response("t")) as post:
            LLMAnalyzer._gigachat_token(f"Basic {AUTH_KEY}")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], f"Basic {AUTH_KEY}")


if __name__ == "__main__":
    unittest.main()
