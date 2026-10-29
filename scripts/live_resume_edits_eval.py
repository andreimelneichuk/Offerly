"""
Живой прогон правок резюме под вакансию на настроенных LLM-провайдерах.

Проверяет, как модель правит существующее резюме: переставляет ли релевантный опыт выше, не выдумывает ли
цифры и технологии (такие правки должен отклонить валидатор), добавляет ли только смежные навыки.
Запуск: venv/bin/python scripts/live_resume_edits_eval.py [--runs N]
Реальные данные: --real FILE (JSON {"resume": ..., "vacancies": [...]}, формат get_resume и get_vacancy_details) —
резюме из файла и синтетические Java / фронтенд-резюме прогоняются по вакансиям из файла.
"""
import argparse
import json
import os
import random
import re
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import src.db.database as database
from src.clients.llm import LLMAnalyzer
from src.pipeline import resume_tailor as rt

RESUME = {
    "title": "Python Developer",
    "first_name": "Иван",
    "last_name": "Петров",
    "location": "Москва",
    "skills": "Пишу бэкенд на Python 6 лет, последние 3 года — финтех.\nЛюблю асинхронный код и понятные API.",
    "key_skills": [{"name": n} for n in ("Python", "Django", "FastAPI", "PostgreSQL", "MySQL", "RabbitMQ", "Docker", "Redis", "Celery")],
    "experience": [
        {"company": "WebStudio", "position": "Django developer", "period": "2018 — 2020",
         "description": "- Делал сайты на Django для малого бизнеса\n- Настраивал nginx и деплой на VPS\n- Вёл 5 клиентских проектов одновременно"},
        {"company": "RetailCorp", "position": "Python developer", "period": "2020 — 2022",
         "description": "- Писал интеграции с маркетплейсами на Celery\n- Перевёл отчёты с MySQL на PostgreSQL\n- Ускорил выгрузку каталога в 3 раза"},
        {"company": "PayCo", "position": "Backend developer", "period": "2022 — по наст. время",
         "description": "- Разрабатываю API платёжного шлюза на FastAPI\n- Снизил latency p95 на 40% за счёт асинхронных драйверов\n"
                        "- Внедрил очередь событий на RabbitMQ\n- Покрыл сервис тестами до 85%"},
    ],
}

# expected_top — какое место работы должно оказаться первым; adjacent_ok — навыки, которые можно добавить как смежные
SCENARIOS = [
    {
        "name": "Финтех backend (FastAPI, Kafka, K8s)",
        "vacancy": {"title": "Senior Python Backend Engineer", "company": "FinPay",
                    "skills": ["Python", "FastAPI", "PostgreSQL", "Kafka", "Kubernetes", "asyncio"],
                    "description": "Разрабатываем платёжную платформу. Нужен опыт высоконагруженных API на FastAPI, "
                                   "брокеры сообщений (Kafka), PostgreSQL, деплой в Kubernetes. Будет плюсом финтех."},
        "expected_top": "exp:3", "adjacent_ok": {"Kafka", "asyncio"},
    },
    {
        "name": "Интеграции и Django (e-commerce)",
        "vacancy": {"title": "Python Developer (Django)", "company": "ShopHub",
                    "skills": ["Django", "Celery", "PostgreSQL", "Redis", "Elasticsearch"],
                    "description": "Интернет-магазин: интеграции с маркетплейсами, фоновые задачи на Celery, "
                                   "поиск по каталогу на Elasticsearch, Django-админка."},
        "expected_top": "exp:2", "adjacent_ok": set(),
    },
    {
        "name": "Global, английская вакансия",
        "vacancy": {"title": "Backend Engineer (Python)", "company": "Remote Inc",
                    "skills": ["Python", "FastAPI", "AWS", "Terraform", "PostgreSQL"],
                    "description": "Build payment APIs with FastAPI on AWS, infrastructure as code with Terraform, "
                                   "PostgreSQL. Fintech experience is a plus."},
        "expected_top": "exp:3", "adjacent_ok": set(),
    },
]


JAVA_RESUME = {
    "title": "Java Backend Developer", "first_name": "Олег", "last_name": "Смирнов",
    "skills": "Java-разработчик 5 лет, банковские и логистические системы.",
    "key_skills": ["Java", "Spring Boot", "Hibernate", "PostgreSQL", "RabbitMQ", "Docker", "JUnit", "GitLab CI", "Maven"],
    "experience": [
        {"company": "LogiTrans", "position": "Java developer", "period": "2019 — 2021",
         "description": "<ul><li>Разрабатывал сервис трекинга грузов на Spring Boot</li><li>Перевёл отчёты с Oracle на PostgreSQL</li></ul>"},
        {"company": "BankCore", "position": "Java developer", "period": "2021 — по наст. время",
         "description": "<ul><li>Пишу микросервисы платёжного процессинга на Spring Boot и Hibernate</li>"
                        "<li>Внедрил обмен событиями через RabbitMQ, 2 000 сообщений в секунду</li>"
                        "<li>Покрыл сервисы тестами JUnit до 80%</li></ul>"},
    ],
}
FRONT_RESUME = {
    "title": "Fullstack JavaScript Developer", "first_name": "Мария", "last_name": "Ким",
    "skills": "Фронтенд и Node.js 4 года.\nДелаю интерфейсы для финтеха и e-commerce.",
    "key_skills": ["JavaScript", "TypeScript", "React", "Redux", "Node.js", "Express", "MongoDB", "Jest", "Webpack"],
    "experience": [
        {"company": "ShopLine", "position": "Frontend developer", "period": "2020 — 2022",
         "description": "- Вёрстка и SPA на React для интернет-магазина\n- Перевёл сборку с Webpack 4 на Webpack 5"},
        {"company": "PayWave", "position": "Fullstack developer", "period": "2022 — по наст. время",
         "description": "- Личный кабинет на React + Redux\n- API на Node.js и Express, хранение в MongoDB\n- Покрыл фронт тестами Jest до 70%"},
    ],
}
BUILDER_RESUME = {
    "title": "Инженер ПТО", "first_name": "Сергей", "last_name": "Волков",
    "skills": "Инженер ПТО 7 лет: жилые дома и склады.\nВеду исполнительную документацию и сметы.",
    "key_skills": ["AutoCAD", "Revit", "Гранд-Смета", "Исполнительная документация", "СНиП", "MS Project", "Excel"],
    "experience": [
        {"company": "СтройДом", "position": "Мастер участка", "period": "2017 — 2020",
         "description": "- Руководил бригадой из 12 человек на монолитных работах\n- Вёл журнал работ и акты скрытых работ"},
        {"company": "ГенПодряд-Урал", "position": "Инженер ПТО", "period": "2020 — по наст. время",
         "description": "- Готовлю исполнительную документацию по 3 объектам складов\n- Составляю сметы в Гранд-Смете\n"
                        "- Проверяю рабочую документацию в Revit и AutoCAD\n- Сдал 2 объекта в стройнадзор без замечаний"},
    ],
}
ACCOUNTANT_RESUME = {
    "title": "Бухгалтер", "first_name": "Ольга", "last_name": "Лебедева",
    "skills": "Бухгалтер 6 лет, участок расчётов с поставщиками и зарплата.",
    "key_skills": ["1С:Бухгалтерия 8.3", "1С:ЗУП", "Сверка с контрагентами", "Excel", "СБИС"],
    "experience": [
        {"company": "ТоргСнаб", "position": "Бухгалтер по расчётам", "period": "2018 — 2021",
         "description": "- Вела расчёты с 150 поставщиками в 1С:Бухгалтерии\n- Ежемесячные сверки с контрагентами"},
        {"company": "АгроПром", "position": "Бухгалтер по заработной плате", "period": "2021 — по наст. время",
         "description": "- Начисляю зарплату 400 сотрудникам в 1С:ЗУП\n- Сдаю отчётность в ФНС и СФР через СБИС"},
    ],
}
NON_IT_SCENARIOS = [
    {"name": "[стройка] Ведущий инженер ПТО", "resume": BUILDER_RESUME, "vacancy": {
        "title": "Ведущий инженер ПТО", "company": "СтройИнвест", "skills": ["ArchiCAD", "Гранд-Смета", "Исполнительная документация", "BIM"],
        "description": "Ведение исполнительной документации, проверка смет, работа с BIM-моделями (ArchiCAD или Revit), сдача объектов в стройнадзор."}},
    {"name": "[стройка] Сметчик", "resume": BUILDER_RESUME, "vacancy": {
        "title": "Инженер-сметчик", "company": "РемСтрой", "skills": ["Smeta.ru", "ГЭСН", "ФЕР", "Excel"],
        "description": "Составление локальных смет в Smeta.ru по ГЭСН и ФЕР, проверка смет субподрядчиков."}},
    {"name": "[бухгалтер] Главный бухгалтер", "resume": ACCOUNTANT_RESUME, "vacancy": {
        "title": "Главный бухгалтер", "company": "ЛогистикПро", "skills": ["1С:Бухгалтерия", "МСФО", "Налоговый учёт", "Контур.Экстерн"],
        "description": "Ведение всех участков учёта в 1С, отчётность через Контур.Экстерн, трансформация в МСФО, налоговые проверки."}},
    {"name": "[бухгалтер] Расчётчик зарплаты", "resume": ACCOUNTANT_RESUME, "vacancy": {
        "title": "Бухгалтер-расчётчик", "company": "МедСеть", "skills": ["1С:ЗУП", "Кадровый учёт", "СФР"],
        "description": "Начисление заработной платы 600 сотрудникам в 1С:ЗУП, отчётность в СФР, взаимодействие с кадрами."}},
]
# Ваше резюме проверяется на вакансиях по профилю — так вы им и пользуетесь; чужие профили покрывают синтетические резюме
OWN_PROFILE_RE = re.compile(r"(?<![\w])(llm|ai|ml|ии|python|rag|nlp|агент\w*|agent\w*|machine learning)(?![\w])", re.I)
REAL_KEYWORDS = {"java": ("java", "spring", "kotlin"), "front": ("typescript", "node", "react", "frontend", "fullstack")}


def real_scenarios(path: str, limit: int, seed: int) -> list:
    """Ваше резюме по случайным вакансиям своего профиля + синтетические резюме по вакансиям своего направления."""
    data = json.load(open(path, encoding="utf-8"))
    vacancies = [v for v in data["vacancies"] if v.get("description")]
    own = [v for v in vacancies if OWN_PROFILE_RE.search(v["title"])]
    rnd = random.Random(seed)
    out = [{"name": f"[реальное] {v['title'][:60]}", "resume": data["resume"], "vacancy": v}
           for v in rnd.sample(own, min(limit, len(own)))]
    for key, resume in (("java", JAVA_RESUME), ("front", FRONT_RESUME)):
        matched = [v for v in vacancies if any(k in (v["title"] + " " + " ".join(v.get("skills") or [])).casefold()
                                              for k in REAL_KEYWORDS[key])]
        out += [{"name": f"[{key}] {v['title'][:60]}", "resume": resume, "vacancy": v} for v in matched[:4]]
    return out + NON_IT_SCENARIOS


def run_scenario(analyzer: LLMAnalyzer, scenario: dict) -> dict:
    doc = rt.build_document(scenario.get("resume") or RESUME)
    vacancy = scenario["vacancy"]
    ai = rt.tailor_with_ai(doc, vacancy, analyzer)
    if ai is None:
        return {"error": "LLM недоступен (нет провайдеров или все отказали)"}
    result, applied, rejected, provider, model = ai["document"], ai["applied"], ai["rejected"], ai["provider"], ai["model"]
    edits = applied + rejected
    blocks = next(s for s in result["sections"] if s["id"] == "experience")["blocks"]
    added = {e["skill"] for e in applied if e["op"] == "add_skill"}
    return {
        "provider": f"{provider} / {model}",
        "edits": edits, "applied": applied, "rejected": rejected,
        "top_ok": blocks[0]["id"] == scenario["expected_top"] if "expected_top" in scenario else None,
        "top": blocks[0]["header"] if blocks else "",
        "added": added,
        "unexpected_added": added - scenario["adjacent_ok"] if "adjacent_ok" in scenario else set(),
        "coverage": rt.coverage(doc, applied, vacancy, ai.get("requirements")),
        "requirements": ai.get("requirements") or [],
        "markdown": rt.render_markdown(result),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1, help="прогонов на сценарий (модель недетерминирована)")
    parser.add_argument("--show-md", action="store_true", help="печатать итоговое резюме")
    parser.add_argument("--provider", help="только этот провайдер (id из настроек, например mistral)")
    parser.add_argument("--model", help="модель вместо выбранной в настройках провайдера")
    parser.add_argument("--real", help="JSON с реальным резюме и вакансиями")
    parser.add_argument("--limit", type=int, default=12, help="сколько реальных вакансий взять для резюме из файла")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--pause", type=float, default=0, help="пауза между сценариями, сек (лимиты провайдера)")
    parser.add_argument("--own-only", action="store_true", help="только ваше резюме из --real, без синтетических")
    parser.add_argument("--dump", help="куда сохранить все правки в JSON для ручного разбора")
    args = parser.parse_args()

    database.init_db()
    analyzer = LLMAnalyzer()
    if args.provider:
        providers = [p for p in analyzer._get_execution_providers() if p["id"] == args.provider]
        if not providers:
            sys.exit(f"Провайдер {args.provider} не настроен")
        analyzer._get_execution_providers = lambda *a, **k: providers
    if args.model:
        analyzer._resolve_model = lambda cfg: args.model
    totals = Counter()
    reasons = Counter()

    scenarios = real_scenarios(args.real, args.limit, args.seed) if args.real else SCENARIOS + NON_IT_SCENARIOS
    if args.own_only:
        scenarios = [s for s in scenarios if s["name"].startswith("[реальное]")]
    dump = []
    for scenario in scenarios:
        for run in range(1, args.runs + 1):
            print("=" * 78)
            print(f"{scenario['name']} — прогон {run}")
            if args.pause and (totals["runs"] or totals["errors"]):
                time.sleep(args.pause)
            r = run_scenario(analyzer, scenario)
            if "error" in r:
                print("  ОШИБКА:", r["error"])
                totals["errors"] += 1
                continue
            print(f"  Модель: {r['provider']}")
            print(f"  Правок: {len(r['edits'])}, принято {len(r['applied'])}, отклонено {len(r['rejected'])}")
            for e in r["applied"]:
                if e["op"] == "replace":
                    print(f"   + replace {e['target_id']}: «{e['old_text']}» → «{e['new_text']}»")
                elif e["op"] == "move":
                    print(f"   + move {e['target_id']} → {e['position']} ({e.get('title')})")
                else:
                    print(f"   + add_skill {e['skill']} ← {e.get('adjacent_to')}")
            for e in r["rejected"]:
                print(f"   - {e.get('op')} {e.get('target_id') or e.get('skill')}: {e['reject_reason']}"
                      + (f" | «{e.get('new_text')}»" if e.get("new_text") else ""))
                reasons[e["reject_reason"].split("«")[0].split(" ")[0]] += 1
            verdict = "" if r["top_ok"] is None else f" — {'OK' if r['top_ok'] else 'НЕ ТОТ'}"
            print(f"  Первым стоит: {r['top']}{verdict}")
            dump.append({"scenario": scenario["name"], "applied": r["applied"], "rejected": r["rejected"],
                         "requirements": r["requirements"]})
            if r["unexpected_added"]:
                print(f"  Добавлены навыки вне ожидаемых смежных: {', '.join(sorted(r['unexpected_added']))}")
            cov = ", ".join(f"{c['requirement']}:{c['status']}" for c in r["coverage"])
            print(f"  Покрытие: {cov}")
            if args.show_md:
                print("-" * 78 + "\n" + r["markdown"])
            totals["runs"] += 1
            totals["top_ok"] += bool(r["top_ok"])
            totals["top_checked"] += r["top_ok"] is not None
            totals["edits"] += len(r["edits"])
            totals["applied"] += len(r["applied"])
            totals["rejected"] += len(r["rejected"])
            totals["unexpected_added"] += len(r["unexpected_added"])

    print("=" * 78)
    runs = totals["runs"] or 1
    print(f"Итого прогонов: {totals['runs']}, ошибок LLM: {totals['errors']}")
    if totals["top_checked"]:
        print(f"Релевантный опыт первым: {totals['top_ok']}/{totals['top_checked']}")
    print(f"Правок в среднем: {totals['edits'] / runs:.1f}, принято {totals['applied']}, отклонено {totals['rejected']}"
          f" ({totals['rejected'] / max(totals['edits'], 1):.0%})")
    print(f"Неожиданных добавленных навыков: {totals['unexpected_added']}")
    if reasons:
        print("Причины отклонений:", dict(reasons))
    if args.dump:
        json.dump(dump, open(args.dump, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=list)


if __name__ == "__main__":
    main()
