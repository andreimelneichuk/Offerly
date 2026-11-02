"""Раскрытие скрытых контактов Hirify при сканировании: только когда нужно и без срыва скана."""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.clients.hirify import HirifyAuthError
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
        self.client.reveal_contacts.assert_called_once_with("hirify_1")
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

    def test_stops_when_attempts_run_out(self):
        self.client.reveal_contacts.return_value = {**REVEALED, "remaining_attempts": 0}
        item = listing()
        self.revealer.reveal_into("hirify_1", item)
        self.revealer.reveal_into("hirify_2", listing())
        self.assertTrue(json.loads(item["contacts"])["revealed"])
        self.client.reveal_contacts.assert_called_once()


if __name__ == "__main__":
    unittest.main()
