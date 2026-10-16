"""Зарплата и логотип компании: разбор выдачи hh.ru и сохранение в БД без потери при переоценке."""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.db.database as database
from src.clients.browser import HHBrowserClient, format_hh_compensation, pick_hh_logo
from src.pipeline.processing import listing_info

TEST_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_salary_db.db")
NBSP = " "


class HHCompensationTests(unittest.TestCase):
    def test_range_with_net_flag(self):
        self.assertEqual(
            format_hh_compensation({"from": 20000, "to": 40000, "currencyCode": "RUR", "gross": True, "mode": "MONTH"}),
            f"20{NBSP}000 – 40{NBSP}000 ₽ до вычета налогов")

    def test_open_ranges_and_modes(self):
        self.assertEqual(format_hh_compensation({"from": 100000, "currencyCode": "RUR", "gross": False}),
                         f"от 100{NBSP}000 ₽ на руки")
        self.assertEqual(format_hh_compensation({"to": 3000, "currencyCode": "USD"}), f"до 3{NBSP}000 $")
        self.assertEqual(format_hh_compensation({"from": 500, "currencyCode": "RUR", "mode": "HOUR"}),
                         "от 500 ₽ в час")

    def test_missing_compensation(self):
        self.assertIsNone(format_hh_compensation({"noCompensation": {}}))
        self.assertIsNone(format_hh_compensation(None))
        self.assertIsNone(format_hh_compensation({"currencyCode": "RUR"}))

    def test_logo_from_serp_and_vacancy_page_shapes(self):
        serp = {"logo": [{"@type": "ORIGINAL", "@url": "/employer-logo-original/1.png"},
                         {"@type": "searchResultsPage", "@url": "/employer-logo/2.png"}]}
        page = [{"type": "ORIGINAL", "url": "/employer-logo-original/1.png"},
                {"type": "small", "url": "https://img.hhcdn.ru/employer-logo/3.png"}]
        self.assertEqual(pick_hh_logo(serp), "https://hh.ru/employer-logo/2.png")
        self.assertEqual(pick_hh_logo(page), "https://img.hhcdn.ru/employer-logo/3.png")
        self.assertIsNone(pick_hh_logo(None))

    def test_serp_state_carries_salary_and_logo(self):
        state = {"vacancySearchResult": {"vacancies": [{
            "vacancyId": 7, "name": "Python", "company": {"name": "Лоция", "logos": {"logo": [
                {"@type": "small", "@url": "/employer-logo/9.png"}]}},
            "compensation": {"from": 150000, "currencyCode": "RUR", "gross": False},
        }]}}
        vac = HHBrowserClient.parse_serp_state(state)[0]
        self.assertEqual(vac["salary"], f"от 150{NBSP}000 ₽ на руки")
        self.assertEqual(vac["logo_url"], "https://hh.ru/employer-logo/9.png")


class SalaryPersistenceTests(unittest.TestCase):
    def setUp(self):
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)
        self._db = patch.object(database, "DB_PATH", TEST_DB_PATH)
        self._db.start()
        database.init_db()

    def tearDown(self):
        self._db.stop()
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(TEST_DB_PATH + suffix):
                os.remove(TEST_DB_PATH + suffix)

    def _row(self, vacancy_id):
        return database.get_vacancy(vacancy_id)

    def test_salary_and_logo_survive_resave_without_them(self):
        database.save_vacancy("1", "Dev", "Co", "new", salary=" от 100 000  ₽ ", logo_url="https://hh.ru/l.png")
        database.save_vacancy("1", "Dev", "Co", "applied", match_score=90)
        row = self._row("1")
        self.assertEqual(row["status"], "applied")
        self.assertEqual(row["salary"], "от 100 000 ₽")
        self.assertEqual(row["logo_url"], "https://hh.ru/l.png")

    def test_placeholder_salary_is_not_stored(self):
        database.save_vacancy("2", "Dev", "Co", "new", salary="Не указана")
        self.assertIsNone(self._row("2")["salary"])

    def test_listing_info_prefers_details_then_serp(self):
        self.assertEqual(listing_info({"salary": "Не указана"}, {"salary": "до 1 $", "logo_url": "u"}),
                         {"salary": "до 1 $", "logo_url": "u"})
        self.assertEqual(listing_info({"salary": "от 5 ₽", "logo_url": "d"}, {"salary": "до 1 $"}),
                         {"salary": "от 5 ₽", "logo_url": "d"})


if __name__ == "__main__":
    unittest.main()
