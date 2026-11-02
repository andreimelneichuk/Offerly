"""Раскрытие скрытых контактов Hirify при сканировании: только когда нужно и без срыва скана."""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from src.api.app import app
from src.api.security import API_TOKEN, TOKEN_HEADER
from src.clients.hirify import HirifyAuthError, HirifyLimitError, HirifyPremiumVacancy
from src.pipeline.processing import ContactRevealer

HIDDEN = json.dumps({"hidden": True, "telegram": [], "links": []})
REVEALED = {"revealed": True, "phones": [{"value": "+7 999", "url": "tel:+7999"}], "remaining_attempts": 5}


def listing(contacts=HIDDEN, source="telegram"):
    return {"contacts": contacts, "source": source}


class ContactRevealerTests(unittest.TestCase):
    def setUp(self):
        self.client = MagicMock()
        self.client.reveal_contacts.return_value = dict(REVEALED)
        self.revealer = ContactRevealer(self.client)

    def test_hidden_contact_is_replaced_with_revealed(self):
        item = listing()
        self.revealer.reveal_into("hirify_1", item)
        self.client.reveal_contacts.assert_called_once_with("hirify_1", allow_premium=False)
        self.assertEqual(json.loads(item["contacts"])["phones"][0]["value"], "+7 999")

    def test_no_reveal_spent_when_contact_is_known_or_not_needed(self):
        known = json.dumps({"telegram": [{"value": "@hr", "url": "https://t.me/hr"}]})
        direct = json.dumps({"can_apply_directly": True})
        empty_reveal = json.dumps({"revealed": True, "phones": []})
        for contacts, source in ((known, "telegram"), (direct, "hirify"), (empty_reveal, "telegram")):
            self.revealer.reveal_into("hirify_1", listing(contacts, source))
        self.revealer.reveal_into("hh_1", listing())
        self.client.reveal_contacts.assert_not_called()

    def test_error_keeps_contact_hidden_and_stops_further_reveals(self):
        for error in (RuntimeError("Hirify вернула 429"), HirifyAuthError("Сессия истекла")):
            self.client.reveal_contacts.reset_mock()
            self.client.reveal_contacts.side_effect = error
            revealer = ContactRevealer(self.client)
            item = listing()
            revealer.reveal_into("hirify_1", item)
            revealer.reveal_into("hirify_2", listing())
            self.assertEqual(item["contacts"], HIDDEN)
            self.client.reveal_contacts.assert_called_once()

    def test_premium_vacancy_stays_hidden_and_free_ones_continue(self):
        self.client.reveal_contacts.side_effect = [HirifyPremiumVacancy("hirify_1"), dict(REVEALED)]
        paid, free = listing(), listing()
        self.revealer.reveal_into("hirify_1", paid)
        self.revealer.reveal_into("hirify_2", free)
        self.assertEqual(paid["contacts"], HIDDEN)
        self.assertTrue(json.loads(free["contacts"])["revealed"])


class RevealEndpointTests(unittest.TestCase):
    def test_exhausted_limit_is_reported_to_the_button(self):
        with patch("src.api.routes.vacancies.database.get_vacancy", return_value={"id": "hirify_1"}), \
                patch("src.api.routes.vacancies.HirifyClient._load_saved_cookies", return_value=[]), \
                patch("src.api.routes.vacancies.HirifyClient.reveal_contacts", side_effect=HirifyLimitError("Лимит")):
            resp = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN}).post("/api/vacancies/hirify_1/reveal-contacts")
        self.assertEqual((resp.status_code, resp.json()["detail"]), (429, "Лимит"))


if __name__ == "__main__":
    unittest.main()
