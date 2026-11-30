"""Загрузка резюме пользователя: список резюме, детали каждого резюме и сборка кандидатов для автовыбора.

Браузерные тесты поднимают локальный сервер, имитирующий hh.ru: на каждой странице есть «зависающий»
ресурс, поэтому событие load не наступает (как на живом hh.ru, где оно приходит через ~30 с).
"""
import os
import sys
import shutil
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import MagicMock, patch

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.clients.browser import HHBrowserClient
from src.pipeline.runner import load_candidate_resumes


def resume_id(i: int) -> str:
    return f"{i:02d}" + "ab" * 18 + "f1"


def resume_title(i: int) -> str:
    return f"Python Backend-разработчик #{i} (FastAPI, asyncio)"


class FakeHH:
    """Состояние фейкового hh.ru: число резюме, «нестабильные» резюме, отказ в доступе."""

    def __init__(self):
        self.count = 0
        self.flaky_once = set()   # первая загрузка страницы резюме дольше таймаута навигации
        self.denied = False       # вместо резюме — заглушка «доступ запрещён» (сессия истекла)
        self.hits = {}
        self.hang = threading.Event()
        self.lock = threading.Lock()

    def hit(self, rid: str) -> int:
        with self.lock:
            self.hits[rid] = self.hits.get(rid, 0) + 1
            return self.hits[rid]

    def list_page(self) -> str:
        cards = []
        for i in range(1, self.count + 1):
            rid = resume_id(i)
            cards.append(f'''
            <div data-qa="resume" data-qa-id="{rid}">
              <a data-qa="resume-card-link-{rid}" href="/resume/{rid}?hhtmFrom=resume_list">
                <span data-qa="resume-title">{resume_title(i)}</span>Обновлено 12 октября в 10:00
              </a>
              <a href="/resume/edit/{rid}/position">Редактировать</a>
              <a href="/applicant/resumes/view_history?resume={rid}">Просмотры 5</a>
              <a href="/search/vacancy?resume={rid}">Подходящие вакансии</a>
              <button>Поднять в поиске</button>
            </div>''')
        return f'<html><body><h1>Мои резюме</h1>{"".join(cards)}<img src="/hang.png"></body></html>'

    def resume_page(self, rid: str) -> str:
        i = int(rid[:2])
        return f'''<html><body>
          <h2 data-qa="resume-personal-name">Иван Петров</h2>
          <span data-qa="resume-personal-gender-age">Мужчина, 30 лет</span>
          <span data-qa="resume-personal-address">Москва, не готов к переезду</span>
          <h2 data-qa="resume-block-title-position">{resume_title(i)}</h2>
          <div data-qa="resume-block-skills-content">Маркер навыков RES{i:02d}</div>
          <span data-qa="bloko-tag__text">Python</span><span data-qa="bloko-tag__text">FastAPI</span>
          <div class="resume-block-item-gap">
            <div data-qa="resume-block-experience-position">Backend Engineer</div>
            <div data-qa="resume-block-experience-company">ООО Ромашка</div>
            <div data-qa="resume-block-experience-description">Разработка сервисов RES{i:02d}</div>
          </div>
          <img src="/hang.png">
        </body></html>'''


DENIED_PAGE = '''<html><body><div data-qa="resume-access-denied"><h1>Доступ к резюме ограничен</h1>
<a data-qa="resume-access-denied-signin-button" href="/account/login">Войти</a></div>
<img src="/hang.png"></body></html>'''


def make_handler(state: FakeHH):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _html(self, body: str):
            data = body.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/hang.png":
                state.hang.wait(60)  # ресурс не догружается — событие load не наступает
                return
            if path == "/applicant/resumes":
                return self._html(state.list_page())
            if path.startswith("/resume/"):
                rid = path[len("/resume/"):]
                n = state.hit(rid)
                if state.denied:
                    return self._html(DENIED_PAGE)
                if rid in state.flaky_once and n == 1:
                    time.sleep(3)  # дольше RESUME_NAV_TIMEOUT_MS в тестах
                try:
                    return self._html(state.resume_page(rid))
                except (BrokenPipeError, ConnectionResetError):
                    return
            self.send_response(404)
            self.end_headers()

    return Handler


@unittest.skipIf(os.environ.get("SKIP_BROWSER_TESTS"), "SKIP_BROWSER_TESTS установлен")
class BrowserResumeLoadingTests(unittest.TestCase):
    """Реальный Chrome против фейкового hh.ru."""

    @classmethod
    def setUpClass(cls):
        cls.state = FakeHH()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.state))
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.server.shutdown)
        cls.addClassCleanup(cls.state.hang.set)
        cls.profile_dir = tempfile.mkdtemp(prefix="hh_resume_test_profile_")
        cls.addClassCleanup(shutil.rmtree, cls.profile_dir, ignore_errors=True)
        cls.client = HHBrowserClient(user_data_dir=cls.profile_dir)
        cls.client.HH_BASE_URL = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.client.RESUME_NAV_TIMEOUT_MS = 1500
        cls.client.RESUME_READY_TIMEOUT_MS = 3000
        cls.client.RESUME_RETRY_DELAY_SEC = 0.1
        cls.client.RESUME_SETTLE_MS = 0
        cls.client.start(headless=True)
        cls.addClassCleanup(cls.client.stop)

    def setUp(self):
        HHBrowserClient._resumes_cache.clear()
        self.state.flaky_once = set()
        self.state.denied = False
        self.state.hits = {}

    def test_list_returns_all_resumes_with_titles(self):
        for n in (1, 3, 5, 10, 20):
            with self.subTest(resumes=n):
                self.state.count = n
                listed = self.client.get_my_resumes()
                self.assertEqual([r["id"] for r in listed], [resume_id(i) for i in range(1, n + 1)])
                self.assertEqual([r["title"] for r in listed], [resume_title(i) for i in range(1, n + 1)])

    def test_resume_page_parsed_although_load_event_never_fires(self):
        self.state.count = 1
        started = time.monotonic()
        data = self.client.get_resume(resume_id(1))
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(data["title"], resume_title(1))
        self.assertIn("RES01", data["skills"])
        self.assertEqual(data["first_name"], "Иван")
        self.assertEqual(len(data["experience"]), 1)
        self.assertIn("RES01", data["raw_text"])

    def test_slow_first_attempt_is_retried(self):
        rid = resume_id(2)
        self.state.flaky_once = {rid}
        data = self.client.get_resume(rid)
        self.assertEqual(data.get("title"), resume_title(2))
        self.assertEqual(self.state.hits[rid], 2)

    def test_access_denied_is_not_parsed_retried_or_cached(self):
        self.state.denied = True
        rid = resume_id(3)
        self.assertEqual(self.client.get_resume(rid), {})
        self.assertEqual(self.state.hits[rid], 1)
        self.assertNotIn(rid, HHBrowserClient._resumes_cache)

        self.state.denied = False
        self.assertEqual(self.client.get_resume(rid).get("title"), resume_title(3))

    def test_all_resumes_reach_analysis_even_with_flaky_pages(self):
        for n in (3, 5, 10, 20):
            with self.subTest(resumes=n):
                HHBrowserClient._resumes_cache.clear()
                self.state.hits = {}
                self.state.count = n
                # Каждое третье резюме открывается со второй попытки
                self.state.flaky_once = {resume_id(i) for i in range(1, n + 1, 3)}
                resumes = load_candidate_resumes(self.client, "all")
                self.assertEqual([r["id"] for r in resumes], [resume_id(i) for i in range(1, n + 1)])
                for i, r in enumerate(resumes, 1):
                    self.assertEqual(r["title"], resume_title(i))
                    self.assertIn(f"RES{i:02d}", r["text"])
                    self.assertNotIn(f"RES{i + 1:02d}", r["text"])


class LoadCandidateResumesTests(unittest.TestCase):
    """Сборка кандидатов без браузера."""

    def setUp(self):
        self.client = MagicMock()
        self.client.get_my_resumes.return_value = [
            {"id": "r1", "title": "LLM Engineer"},
            {"id": "r2", "title": "Python Backend"},
            {"id": "r3", "title": "Python + LLM"},
        ]

    def test_failed_resume_is_reported(self):
        self.client.get_resume.side_effect = lambda rid: {} if rid == "r2" else {"title": rid, "skills": f"skills {rid}"}
        with self.assertLogs("MainPipeline", level="ERROR") as logs:
            resumes = load_candidate_resumes(self.client, "all")
        self.assertEqual([r["id"] for r in resumes], ["r1", "r3"])
        self.assertIn("1 из 3", logs.output[0])
        self.assertIn("Python Backend (r2)", logs.output[0])

    def test_local_fallback_never_uses_all_as_resume_id(self):
        self.client.get_resume.return_value = {}
        with patch("src.pipeline.runner.load_resume_text", return_value="Локальный текст"):
            resumes = load_candidate_resumes(self.client, "all")
        self.assertEqual(resumes[0]["id"], "local")


if __name__ == "__main__":
    unittest.main()
