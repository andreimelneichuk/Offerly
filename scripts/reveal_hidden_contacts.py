"""Медленно раскрывает скрытые контакты Hirify по сохранённым вакансиям, начиная с самых подходящих.

Запуск: HH_DATA_DIR=<папка данных> venv/bin/python scripts/reveal_hidden_contacts.py [--limit N]
Прогресс хранится в самой базе, поэтому после остановки скрипт можно запустить снова.
"""
import argparse
import json
import logging
import os
import random
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.clients.hirify import HirifyAuthError, HirifyClient
from src.core.contacts import contact_types
from src.db import database

MIN_DELAY_SEC = 180
MAX_DELAY_SEC = 360
ERROR_DELAY_SEC = 900
MAX_ERRORS_IN_ROW = 3

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True)
logger = logging.getLogger("RevealHiddenContacts")


def next_hidden(skip: set):
    """Следующая вакансия со скрытым контактом: база читается заново, ведь контакт могли раскрыть в приложении."""
    conn = database._connect()
    try:
        rows = conn.execute(
            "SELECT id, source, contacts FROM processed_vacancies WHERE id LIKE ? ORDER BY match_score DESC, id",
            (f"{HirifyClient.ID_PREFIX}%",),
        ).fetchall()
    finally:
        conn.close()
    hidden = [r[0] for r in rows if r[0] not in skip and contact_types(r[2], r[1]) == ["hidden"]]
    return (hidden[0] if hidden else None), len(hidden)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="сколько вакансий раскрыть (0 — все)")
    args = parser.parse_args()

    client = HirifyClient()
    if not client.has_cookies():
        logger.error("Нет сессии Hirify — войдите в приложении и запустите скрипт снова.")
        return 1

    failed, done, errors_in_row = set(), 0, 0
    while True:
        vacancy_id, left = next_hidden(failed)
        if not vacancy_id or (args.limit and done >= args.limit):
            logger.info(f"Готово: раскрыто {done}, с ошибкой {len(failed)}, осталось скрытых {left}.")
            return 0
        try:
            contacts = client.reveal_contacts(vacancy_id)
        except HirifyAuthError as e:
            logger.error(f"Остановка: {e}. Раскрыто {done}, осталось {left}.")
            return 1
        except (RuntimeError, ValueError, requests.RequestException) as e:
            failed.add(vacancy_id)
            errors_in_row += 1
            logger.warning(f"{vacancy_id}: {e} (ошибок подряд: {errors_in_row})")
            if errors_in_row >= MAX_ERRORS_IN_ROW:
                logger.error(f"Остановка: {errors_in_row} ошибки подряд. Раскрыто {done}, осталось {left}.")
                return 1
            time.sleep(ERROR_DELAY_SEC)
            continue
        errors_in_row = 0
        database.update_vacancy_contacts(vacancy_id, json.dumps(contacts, ensure_ascii=False))
        done += 1
        remaining = contacts.get("remaining_attempts")
        found = contact_types(json.dumps(contacts), None)
        logger.info(f"{vacancy_id}: {','.join(found)}; раскрыто {done}, в очереди {left - 1}, попыток Hirify: {remaining}")
        if remaining == 0:
            logger.warning("Раскрытия Hirify закончились — запустите скрипт снова, когда они появятся.")
            return 0
        if left > 1 and not (args.limit and done >= args.limit):
            time.sleep(random.uniform(MIN_DELAY_SEC, MAX_DELAY_SEC))


if __name__ == "__main__":
    sys.exit(main())
