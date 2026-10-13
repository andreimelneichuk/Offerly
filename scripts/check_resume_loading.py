"""Живая проверка загрузки резюме с hh.ru через профиль браузера приложения.

Проверяет сессию, получает список резюме и загружает каждое так же, как это делает пайплайн
перед автовыбором. Печатает время и объём извлечённых данных, без персональных данных.
Код выхода 1, если какое-то резюме не загрузилось.

Запуск (приложение должно быть закрыто — профиль браузера один):
    venv/bin/python scripts/check_resume_loading.py
"""
import logging
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from src.clients.browser import HHBrowserClient
from src.pipeline.runner import load_candidate_resumes


def main() -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    client = HHBrowserClient()
    client.start(headless=True)
    try:
        logged_in, _ = client.check_session_and_get_info()
        if not logged_in:
            print("Сессия hh.ru не активна — войдите через приложение и повторите.")
            return 1

        started = time.monotonic()
        listed = client.get_my_resumes()
        print(f"Список резюме: {len(listed)} шт. за {time.monotonic() - started:.1f} с")

        failed = 0
        for r in listed:
            started = time.monotonic()
            data = client.get_resume(r["id"])
            took = time.monotonic() - started
            if not data:
                failed += 1
                print(f"  FAIL {r['id']} «{r['title']}» за {took:.1f} с")
                continue
            print(f"  OK   {r['id']} «{r['title']}» за {took:.1f} с: должность «{data.get('title')}», "
                  f"навыков {len(data.get('key_skills') or [])}, мест работы {len(data.get('experience') or [])}, "
                  f"текст {len(data.get('raw_text') or '')} симв.")

        # Как в пайплайне (из кеша, без повторной загрузки)
        candidates = load_candidate_resumes(client, "all")
        print(f"В автовыбор попадёт: {len(candidates)} из {len(listed)}")
        return 1 if failed or len(candidates) != len(listed) else 0
    finally:
        client.stop()


if __name__ == "__main__":
    sys.exit(main())
