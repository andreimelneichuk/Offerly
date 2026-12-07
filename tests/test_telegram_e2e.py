"""Сквозной браузерный E2E-тест Telegram-площадки: переключение таба, модалка каналов, карточка и блок «Куда откликнуться»."""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import uvicorn
from playwright.sync_api import expect, sync_playwright

import src.api.state as state
from src.api.app import app
from src.clients.llm import LLMAnalyzer
from src.clients.telegram import TelegramChannelClient
from src.db import database

SAMPLE_CHANNEL_HTML = """<!DOCTYPE html>
<html>
<head><meta property="og:title" content="Python Jobs Feed"></head>
<body>
  <div class="tgme_channel_info">
    <div class="tgme_channel_info_header_title"><span dir="auto">Python Jobs Feed</span></div>
  </div>
  <div class="tgme_channel_history">
    <div class="tgme_widget_message_wrap">
      <div class="tgme_widget_message" data-post="python_jobs/777">
        <div class="tgme_widget_message_text js-message_text" dir="auto">
          <b>Python Backend Engineer</b><br/>
          Отклик: <a href="https://t.me/hr_kate">@hr_kate</a>
        </div>
        <div class="tgme_widget_message_footer">
          <a class="tgme_widget_message_date" href="https://t.me/python_jobs/777">
            <time datetime="2099-01-01T12:00:00+00:00">12:00</time>
          </a>
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


@unittest.skipIf(os.environ.get("SKIP_BROWSER_TESTS"), "SKIP_BROWSER_TESTS установлен")
class TelegramE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(cls.tmp.name, "tg_e2e.db")
        cls.addClassCleanup(setattr, database, "DB_PATH", cls.old_db)
        database.init_db()
        database.set_config_value("platform", "telegram")

        # Вакансия с советом «Куда откликнуться» и двумя каналами связи
        contacts_1 = {
            "telegram": [{"value": "@anna_hr", "url": "https://t.me/anna_hr"}],
            "links": [{"value": "forms.gle", "url": "https://forms.gle/testform"}],
            "emails": [],
            "phones": [],
            "apply_advice": "Написать рекрутеру @anna_hr в Telegram и приложить CV с желаемой вилкой",
            "apply_channels": [
                {
                    "kind": "telegram",
                    "target": "@anna_hr",
                    "url": "https://t.me/anna_hr",
                    "label": "Рекрутер Анна в Telegram",
                    "instruction": "Указать желаемую вилку и приложить PDF",
                    "is_primary": True,
                },
                {
                    "kind": "form",
                    "target": "https://forms.gle/testform",
                    "url": "https://forms.gle/testform",
                    "label": "Анкета Google Forms",
                    "instruction": "",
                    "is_primary": False,
                },
            ],
            "post_url": "https://t.me/python_jobs/4501",
            "channel_username": "@python_jobs",
        }
        # Вакансия без контактов
        contacts_2 = {
            "telegram": [],
            "links": [],
            "emails": [],
            "phones": [],
            "apply_advice": "Контакт для отклика в посте не указан — проверьте оригинальный пост",
            "apply_channels": [],
            "post_url": "https://t.me/young_june/12",
            "channel_username": "@young_june",
        }
        database.save_vacancy(
            "tg_python_jobs__4501", "Senior Python Developer", "Acme AI", "new", 91,
            analysis_reason="Отличный стек: Python + FastAPI",
            cover_letter="Привет! Готов обсудить задачи по FastAPI.",
            salary="350 000 ₽",
            source="tg:@python_jobs",
            contacts=json.dumps(contacts_1, ensure_ascii=False),
        )
        database.save_vacancy(
            "tg_young_june__12", "Junior Backend Dev", "Beta Co", "new", 82,
            analysis_reason="Хорошее совпадение",
            cover_letter="Здравствуйте!",
            source="tg:@young_june",
            contacts=json.dumps(contacts_2, ensure_ascii=False),
        )

        state.cached_login_status = False
        state.cached_user_info = None
        state.last_login_check_time = 0.0

        cls.patches = [
            patch.object(TelegramChannelClient, "_get", return_value=MagicMock(status_code=200, text=SAMPLE_CHANNEL_HTML)),
            patch("src.api.routes.vacancies.webbrowser.open", return_value=True),
            patch.object(LLMAnalyzer, "get_provider_status", return_value={"status": "active", "label": "Готов", "color": "green"}),
        ]
        started = []
        for p in cls.patches:
            started.append(p.start())
            cls.addClassCleanup(p.stop)
        cls.opened = started[1]

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        threading.Thread(target=cls.server.run, daemon=True).start()
        cls.addClassCleanup(setattr, cls.server, "should_exit", True)
        while not cls.server.started:
            time.sleep(0.05)

        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        try:
            cls.browser = cls.pw.chromium.launch(headless=True)
        except Exception:
            cls.browser = cls.pw.chromium.launch(channel="chrome", headless=True)
        cls.addClassCleanup(cls.browser.close)
        ctx = cls.browser.new_context(viewport={"width": 1280, "height": 850}, permissions=["clipboard-read", "clipboard-write"])
        cls.page = ctx.new_page()
        cls.page.goto(f"http://127.0.0.1:{port}")
        cls.page.wait_for_selector(".vacancy-card[data-id='tg_python_jobs__4501']")

    def setUp(self):
        self.page.evaluate("""
            document.getElementById('vacancy-modal')?.classList.add('hide');
            document.getElementById('tg-channels-modal')?.classList.add('hide');
        """)

    def test_1_cards_show_channel_badge_and_contact_types(self):
        card1 = self.page.locator(".vacancy-card[data-id='tg_python_jobs__4501']")
        badges1 = [t.strip() for t in card1.locator(".source-tag").all_inner_texts()]
        self.assertIn("@python_jobs", badges1)
        self.assertIn("Telegram", badges1)
        self.assertIn("Ссылка", badges1)

        card2 = self.page.locator(".vacancy-card[data-id='tg_young_june__12']")
        badges2 = [t.strip() for t in card2.locator(".source-tag").all_inner_texts()]
        self.assertIn("@young_june", badges2)
        self.assertIn("Контакт недоступен", badges2)

    def test_2_modal_shows_apply_guide_and_opens_contact(self):
        self.page.locator(".vacancy-card[data-id='tg_python_jobs__4501']").click()
        expect(self.page.locator("#vacancy-modal")).to_be_visible()

        guide = self.page.locator("#modal-tg-guide")
        expect(guide).to_be_visible()
        expect(self.page.locator("#modal-tg-advice")).to_contain_text("@anna_hr")
        expect(guide.locator(".tg-guide-ch-btn")).to_have_count(2)
        expect(guide.locator(".tg-guide-ch-btn.primary")).to_contain_text("Рекрутер Анна в Telegram")

        # Клик по каналу отклика в блоке «Куда откликнуться» копирует письмо и открывает ссылку
        with self.page.expect_response(lambda r: "/api/open-url" in r.url):
            guide.locator(".tg-guide-ch-btn.primary").click()
        self.opened.assert_called_with("https://t.me/anna_hr")
        self.assertEqual(self.page.evaluate("navigator.clipboard.readText()"), "Привет! Готов обсудить задачи по FastAPI.")

        # Отмечаем как отправленный через основную кнопку
        apply_btn = self.page.locator("#modal-apply-btn")
        expect(apply_btn).to_contain_text("Написать")
        apply_btn.click()
        expect(apply_btn).to_contain_text("Отметить как отправленный")
        with self.page.expect_response(lambda r: "mark-applied" in r.url):
            apply_btn.click()
        expect(self.page.locator("#vacancy-modal")).to_be_hidden()
        self.assertEqual(database.get_vacancy("tg_python_jobs__4501")["status"], "applied")

    def test_3_channels_modal_adds_and_removes_channel(self):
        # На Telegram кнопка Dry Run и верхний бейдж скрыты, а кнопка сканирования отключена без каналов
        expect(self.page.locator("#dryrun-toggle")).to_be_hidden()
        expect(self.page.locator("#dryrun-badge")).to_be_hidden()
        expect(self.page.locator("#start-scan-btn")).to_be_disabled()
        expect(self.page.locator("#user-fullname")).to_have_text("Добавьте каналы")

        # Клик по верхнему чипу TG также открывает модалку каналов
        self.page.locator("#user-info").click()
        expect(self.page.locator("#tg-channels-modal")).to_be_visible()

        self.page.locator("#tg-channel-input").fill("@python_jobs")
        with self.page.expect_response(lambda r: "/api/telegram/channels" in r.url and r.request.method == "POST"):
            self.page.locator("#tg-channel-add-btn").click()

        row = self.page.locator(".tg-ch-row[data-cid='python_jobs']")
        expect(row).to_be_visible()
        expect(row).to_contain_text("Python Jobs Feed")
        expect(self.page.locator("#tg-channels-summary")).to_have_text("1 актив.")
        # После добавления канала шапка обновляется и кнопка запуска становится активной
        expect(self.page.locator("#user-fullname")).to_have_text("Каналы: 1 актив.")
        expect(self.page.locator("#start-scan-btn")).to_be_enabled()

        with self.page.expect_response(lambda r: "/api/telegram/channels/python_jobs" in r.url and r.request.method == "DELETE"):
            row.locator(".tg-ch-del").click()
        expect(self.page.locator("#tg-channels-summary")).to_have_text("Не добавлены")
        expect(self.page.locator("#start-scan-btn")).to_be_disabled()

    def test_4_settings_resume_tab_upload_and_delete(self):
        database.save_cached_resume("hh_res_1", "hh", "HH Backend", {"title": "HH Backend"}, "Python, FastAPI, Postgres", is_manual=False)

        self.page.locator("#open-system-settings-btn").click()
        expect(self.page.locator("#system-settings-modal")).to_be_visible()
        self.page.locator('#settings-tabs button[data-tab="resume"]').click()

        list_box = self.page.locator("#sys-cached-resumes-list")
        expect(list_box.locator(".tg-manual-item[data-res-id='hh_res_1']")).to_be_visible()

        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as tf:
            tf.write("# ML Platform Engineer\nОпыт 3 года: Python, LangChain, vLLM, FastAPI, Docker, PostgreSQL.")
            md_path = tf.name
        try:
            with self.page.expect_response(lambda r: "/api/telegram/resumes/upload" in r.url and r.request.method == "POST"):
                self.page.locator("#sys-resume-file-input").set_input_files(md_path)
        finally:
            os.unlink(md_path)

        expect(list_box.locator(".tg-manual-item")).to_have_count(2)
        expect(list_box).to_contain_text("ML Platform Engineer")
        expect(self.page.locator("#resume-select")).to_contain_text("ML Platform Engineer")

        with self.page.expect_response(lambda r: "/api/telegram/resumes/hh_res_1" in r.url and r.request.method == "DELETE"):
            list_box.locator(".tg-manual-item[data-res-id='hh_res_1'] [data-del-res]").click()
        expect(list_box.locator(".tg-manual-item[data-res-id='hh_res_1']")).to_be_hidden()
        expect(list_box.locator(".tg-manual-item")).to_have_count(1)

        self.page.locator("#system-settings-close-btn").click()
        expect(self.page.locator("#system-settings-modal")).to_be_hidden()


if __name__ == "__main__":
    unittest.main()
