"""Сквозная проверка контактов Hirify: браузер → API → разбор → база → карточка, фильтр и окно вакансии.

Сеть подменена на уровне HirifyClient: ответы повторяют реальные (type не всегда совпадает со значением).
"""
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

from src.api.app import app
from src.clients.hirify import HirifyClient
from src.db import database

REVEALS = {
    "11": [{"type": "phone", "value": "+7 (999) 123-45-67"}],
    # type врёт: под telegram лежит ссылка, под url — телефон
    "12": [{"type": "telegram", "value": "https://geekjob.ru/v/1"}, {"type": "url", "value": "+7 900 111-22-33"}],
    "13": [],
}
# id, источник, контакты в базе
VACANCIES = [
    ("hirify_11", "telegram", {"hidden": True, "telegram": [], "emails": [], "links": []}),
    ("hirify_12", "telegram", {"telegram": [], "emails": [], "links": []}),  # заглушки в тексте нет, контакт есть
    ("hirify_13", "global", {"hidden": True}),
    ("hirify_14", "hirify", {"can_apply": False, "can_apply_directly": True}),  # устаревший can_apply
    ("hirify_15", "telegram", {"telegram": [{"value": "@hr_bob", "url": "https://t.me/hr_bob"}]}),
    ("hirify_16", "ru", {"links": [{"value": "forms.gle", "url": "https://forms.gle/x"}], "phones": []}),
    ("hirify_17", "global", {"revealed": True, "phones": [], "telegram": [], "emails": [], "links": []}),
]


def fake_request(self, method, url, **kwargs):
    slug = url.rstrip("/").split("/")[-2 if url.endswith("/contacts") else -1].split("-")[0]
    resp = MagicMock(status_code=401)
    if url.endswith("/contacts") and method == "POST":
        resp.status_code = 200
        resp.json.return_value = {"contacts": REVEALS[slug], "remaining_attempts": 5}
    return resp


def fake_get_json(self, path, params=None):
    if "/api/vacancies/" not in path:
        return {"data": []}
    vid = path.rsplit("/", 1)[-1]
    return {"id": int(vid), "slug": f"{vid}-job", "text": "Описание", "source_secondary": "telegram"}


@unittest.skipIf(os.environ.get("SKIP_BROWSER_TESTS"), "SKIP_BROWSER_TESTS установлен")
class ContactsE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.old_db = database.DB_PATH
        database.DB_PATH = os.path.join(cls.tmp.name, "e2e.db")
        cls.addClassCleanup(setattr, database, "DB_PATH", cls.old_db)
        database.init_db()
        database.set_config_value("platform", "hirify")
        for vid, source, contacts in VACANCIES:
            database.save_vacancy(vid, f"Job {vid}", "Acme", "new", 80, source=source, contacts=json.dumps(contacts))
        cls.patches = [patch.object(HirifyClient, "_request", fake_request),
                       patch.object(HirifyClient, "_get_json", fake_get_json),
                       patch("src.api.routes.vacancies.webbrowser.open", return_value=True)]
        started = []
        for p in cls.patches:
            started.append(p.start())
            cls.addClassCleanup(p.stop)
        cls.opened = started[2]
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
        cls.page.wait_for_selector(".vacancy-card[data-id='hirify_11']")

    def setUp(self):
        self.page.evaluate("document.getElementById('vacancy-modal').classList.add('hide')")

    def card(self, vid):
        return self.page.locator(f".vacancy-card[data-id='hirify_{vid}']")

    def badges(self, vid):
        return [t.strip() for t in self.card(vid).locator(".source-tag").all_inner_texts()]

    def open(self, vid):
        self.card(vid).click()
        expect(self.page.locator("#vacancy-modal")).to_be_visible()

    def reveal(self, vid):
        self.open(vid)
        apply_btn = self.page.locator("#modal-apply-btn")
        expect(apply_btn).to_contain_text("Показать контакт")
        with self.page.expect_response(lambda r: "reveal-contacts" in r.url):
            apply_btn.click()

    def chip(self, kind):
        return self.page.locator(f".contact-chip[data-type='{kind}']")

    def filter_ids(self, kind):
        self.chip(kind).click()
        self.page.wait_for_timeout(300)
        ids = sorted(c.get_attribute("data-id") for c in self.page.locator(".vacancy-card").all())
        self.chip(kind).click()
        self.page.wait_for_timeout(300)
        return ids

    def test_1_initial_types_from_stored_contacts(self):
        self.assertEqual(self.badges(11), ["Контакт скрыт"])
        self.assertEqual(self.badges(12), ["Контакт скрыт"])  # контакта не видно — но он может быть
        self.assertEqual(self.badges(14), ["Отклик на сайте"])
        self.assertEqual(self.badges(15), ["Telegram"])
        self.assertEqual(self.badges(16), ["Ссылка"])
        self.assertEqual(self.badges(17), ["Контакт недоступен"])

    def test_2_stale_direct_vacancy_offers_apply(self):
        self.open(14)
        expect(self.page.locator("#modal-apply-btn")).to_have_text("Откликнуться сейчас")

    def test_3_unavailable_contact_is_stated(self):
        self.open(17)
        expect(self.page.locator("#modal-vacancy-meta")).to_contain_text("Недоступен")
        self.setUp()
        self.assertEqual(self.filter_ids("none"), ["hirify_17"])

    def test_4_reveal_phone(self):
        self.reveal(11)
        apply_btn = self.page.locator("#modal-apply-btn")
        expect(apply_btn).to_contain_text("Скопировать телефон")
        expect(self.page.locator("#modal-vacancy-meta")).to_contain_text("+7 (999) 123-45-67")
        apply_btn.click()
        expect(apply_btn).to_contain_text("Отметить как отправленный")
        self.assertEqual(self.page.evaluate("navigator.clipboard.readText()"), "+7 (999) 123-45-67")
        self.setUp()
        expect(self.card(11).locator(".source-tag")).to_have_text("Телефон")

    def test_5_reveal_classifies_by_value_not_declared_type(self):
        self.reveal(12)
        self.setUp()
        expect(self.card(12).locator(".source-tag")).to_have_count(2)
        self.assertEqual(self.badges(12), ["Ссылка", "Телефон"])
        self.assertIn("hirify_12", self.filter_ids("link"))
        self.assertIn("hirify_12", self.filter_ids("phone"))

    def test_6_empty_reveal_says_unavailable(self):
        self.reveal(13)
        expect(self.page.locator(".toast").last).to_contain_text("Контакт недоступен")
        expect(self.page.locator("#modal-vacancy-meta")).to_contain_text("Недоступен")
        self.setUp()
        expect(self.card(13).locator(".source-tag")).to_have_text("Контакт недоступен")

    def test_7_link_opens_in_system_browser_then_marks_sent(self):
        self.open(16)
        apply_btn = self.page.locator("#modal-apply-btn")
        expect(apply_btn).to_contain_text("Открыть анкету")
        apply_btn.click()
        expect(apply_btn).to_contain_text("Отметить как отправленный")
        self.opened.assert_called_with("https://forms.gle/x")
        apply_btn.click()
        expect(self.page.locator("#vacancy-modal")).to_be_hidden()
        self.assertEqual(database.get_vacancy("hirify_16")["status"], "applied")

    def test_8_counts_match_filters(self):
        self.page.reload()
        self.page.wait_for_selector(".vacancy-card[data-id='hirify_11']")
        for kind in ("direct", "telegram", "link", "phone", "hidden", "none"):
            if self.chip(kind).count():
                shown = int(self.chip(kind).locator(".n").inner_text())
                self.assertEqual(shown, len(self.filter_ids(kind)), kind)


if __name__ == "__main__":
    unittest.main()
