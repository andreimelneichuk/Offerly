# Hirify: фильтры по источникам + резюме под вакансию

Статус: дизайн, кода нет. Привязка к текущему коду указана в каждом разделе.

## Решения после ревью (2026-10-28)

- Начинаем с фильтра источников, реализация после апрува UI-прототипа.
- Правка резюме — только для внешних источников (`telegram`, `ru_global`, `global`, `ru`), где отклик уходит не через Hirify/hh. Для `hh` и `hirify` блока нет.
- Модель не пишет резюме с нуля: она выдаёт **список правок к существующему** (заменить строку, переставить блок, добавить навык). Схема `TailoredResume` из раздела 2.4 заменяется на `ResumeEdits` (см. ниже).
- Смежные навыки: можно добавить недостающий навык, если в резюме есть близкий (Kafka ← RabbitMQ). Такой навык помечается в UI отдельно и требует `adjacent_to` — id существующего навыка.
- Кнопка «Сгенерировать резюме» — только внутри модалки вакансии (секция «Резюме под вакансию»), в списке её нет. До генерации секция показывает одну кнопку, после — покрытие, правки и действия.
- После реализации — отдельный набор тестов на качество правок: перестановки блоков, отсутствие выдуманных фактов, корректность смежных навыков.

```python
class ResumeEdit(BaseModel):
    op: Literal["replace", "move", "add_skill"]
    target_id: str                 # exp:2:b1 / block:experience:2 / skills
    new_text: Optional[str]        # для replace
    position: Optional[int]        # для move
    skill: Optional[str]           # для add_skill
    adjacent_to: Optional[str]     # skill:rabbitmq — обязательно для add_skill
    reason: str

class ResumeEdits(BaseModel):
    edits: List[ResumeEdit]
    coverage: List[RequirementCoverage]
```

Применяет правки код (`apply_edits()`), а не модель: исходное резюме → список правок → итог. Отклонённые валидатором правки показываются в UI.

---

## 0. Что уже есть

| Что | Где |
|---|---|
| Режимы источников `off / eval / apply` (что вообще качать из ленты) | `src/clients/hirify.py` — `SOURCES_CONFIG_KEY`, `source_modes()`, `_crawl_feed()` |
| Модалка настроек источников | `static/index.js` ~2768 (`#sources-grid`, `/api/sources`) |
| Колонка `source` в `processed_vacancies`, бейдж источника на карточке | `src/db/database.py:371`, `getSourceBadgeHtml()` |
| Фильтр списка — только по статусу (`stat-filter-btn`) | `GET /api/jobs?status=…`, `_filter_clause()` |
| Генерация письма через LLM | `LLMAnalyzer.generate_cover_letter()`, `COVER_LETTER_TASK` |
| Анкета Hirify → текст резюме | `HirifyClient.get_resume()` |

Значит: **«фильтр источников» в настройках = что скачивать**, а не хватает **фильтра просмотра** уже обработанных вакансий. Это два разных слоя, их не смешиваем.

---

## Часть 1. Фильтры по источникам

### 1.1 Как выглядит на фронте

```
┌──────────────────────────────────────────────────────────────────────┐
│ [Все 412] [Подходят 57] [Отклик 23] [Игнор 290] [Ошибки 3]   ← статус │
├──────────────────────────────────────────────────────────────────────┤
│ Источник:  (●Все) (HeadHunter 180) (Hirify 95) (Telegram 120)        │
│            (Global 17)                                   ← чипы, multi│
│            ⓘ Ru-global выключен в настройках — новые не скачиваются  │
├──────────────────────────────────────────────────────────────────────┤
│ ▢ Python Backend · Acme · 300k ₽ · [HeadHunter]           87%        │
│ ▢ ML Engineer    · Foo  · $5k    · [Telegram]             74%        │
└──────────────────────────────────────────────────────────────────────┘
```

- Ряд чипов показывается только на платформе Hirify (класс `only-hirify`, по аналогии с `only-hh`).
- Чипы — мультивыбор; «Все» сбрасывает. Счётчик на чипе учитывает текущий статус-фильтр (чтобы `Подходят + Telegram` показывал реальное число).
- Чипы строятся из фактических значений `source` в БД, а не из `ALL_SOURCE_KEYS` — пустые не рисуем.
- Если источник в настройках `off`, но в БД есть старые вакансии — чип есть, с подсказкой ⓘ.
- Выбор хранится в `localStorage` (`hirify.sourceFilter`) и в URL-hash, чтобы переживал перезагрузку.

### 1.2 Бэкенд

```
GET /api/jobs?status=matched&sources=hh,telegram&limit=50&offset=0
→ { jobs: [...], stats: {...}, source_counts: { "hh": 180, "telegram": 120, ... } }
```

Изменения:
1. `get_jobs(..., sources: str = "")` — парсим в список, валидируем по `ALL_SOURCE_KEYS`.
2. `_filter_clause(status, platform, sources)` → добавляет `AND source IN (?,?)`.
3. `database.get_source_counts(status, platform)` → `SELECT source, COUNT(*) … GROUP BY source`.
4. Нормализация: в `source` сейчас могут лежать и `ru-global`, и `ru_global` (см. дубли в `SOURCE_META` на фронте). Одноразовая миграция `UPDATE processed_vacancies SET source='ru_global' WHERE source='ru-global'` + запись всегда через `ORIGIN_KEYS`.
5. Индекс `CREATE INDEX IF NOT EXISTS idx_pv_platform_source ON processed_vacancies(platform, source)`.

```mermaid
sequenceDiagram
    participant UI as index.js
    participant API as /api/jobs
    participant DB as SQLite
    UI->>API: status=matched&sources=hh,telegram
    API->>API: validate sources ⊂ ALL_SOURCE_KEYS
    API->>DB: SELECT … WHERE status AND platform AND source IN (…)
    API->>DB: SELECT source, COUNT(*) … GROUP BY source
    DB-->>API: rows, counts
    API-->>UI: {jobs, stats, source_counts}
    UI->>UI: render chips + list
```

### 1.3 Опционально: пресет «только откликаемые»

Чип-тумблер «Можно откликнуться» = `source IN APPLYABLE_SOURCES` (`hh`, `hirify`). Дешёвый и полезный — остальные источники (Telegram и т.п.) только для просмотра/контактов.

LLM в этой части не участвует.

---

## Часть 2. Генерация резюме под вакансию

### 2.1 Принцип

**Не выдумывать.** LLM только *переупорядочивает, переформулирует и выделяет* то, что есть в анкете Hirify (`get_resume()`) и в сохранённых ответах пользователя. Новые факты (компании, годы, технологии, цифры) запрещены и проверяются кодом после генерации.

### 2.2 Пользовательский сценарий (фронт)

В модалке вакансии (`.vm-actions`) появляется кнопка **«Резюме под вакансию»** рядом с «Сгенерировать письмо».

```
┌─ Вакансия: Python Backend · Acme ─────────────────────────────────────┐
│ [Анализ] [Письмо] [Резюме под вакансию ●]                ← вкладки    │
├───────────────────────────────────────────────────────────────────────┤
│ База: [Профиль Hirify: Python Developer ▾]   [↻ Сгенерировать]        │
│                                                                       │
│ ┌ Покрытие требований ──────────────────────────────────────────────┐ │
│ │ ✔ FastAPI    ✔ PostgreSQL   ✔ Docker   ✖ Kafka   ✖ K8s           │ │
│ │ 6/8 требований подтверждено опытом                                │ │
│ └───────────────────────────────────────────────────────────────────┘ │
│                                                                       │
│ ┌ Превью (редактируемое) ───────────┐ ┌ Что изменено ───────────────┐ │
│ │ ## Python Backend Developer       │ │ • Заголовок под вакансию     │ │
│ │ Summary: 5 лет backend…           │ │ • Опыт в Foo поднят выше     │ │
│ │ ## Навыки                         │ │ • 3 буллета переписаны       │ │
│ │ FastAPI, PostgreSQL, Docker…      │ │ ⚠ «Kafka» — нет в анкете,    │ │
│ │ ## Опыт                           │ │   не добавлено               │ │
│ │ **Foo** — Senior … 2021–н.в.      │ │                              │ │
│ │ - Сократил latency API на 40%…    │ │                              │ │
│ └───────────────────────────────────┘ └──────────────────────────────┘ │
│                                                                       │
│ [Скачать PDF] [Скачать .md] [Копировать]  [Сохранить черновик]        │
└───────────────────────────────────────────────────────────────────────┘
```

- Превью — markdown-редактор (textarea + рендер), правки сохраняются как черновик, как сейчас письмо (`save-draft`).
- Правая колонка — diff на уровне смысла, а не текста: что поднято, что переписано, какие требования отклонены как непокрытые. Это главное средство доверия.
- Пункты, где LLM попыталась добавить отсутствующий факт и валидатор его вырезал, показываются ⚠.

### 2.3 Бэкенд

**API**

| Метод | Назначение |
|---|---|
| `POST /api/vacancies/{id}/tailored-resume` body `{base_resume_id?, force?}` | генерация (кэш, если уже есть и `force=false`) |
| `GET  /api/vacancies/{id}/tailored-resume` | получить сохранённое |
| `PUT  /api/vacancies/{id}/tailored-resume` body `{markdown}` | сохранить ручные правки |
| `GET  /api/vacancies/{id}/tailored-resume.pdf` | экспорт |

**Хранение** — новая таблица, а не колонка в `processed_vacancies` (там уже 18 колонок, и версий может быть несколько):

```sql
CREATE TABLE IF NOT EXISTS tailored_resumes (
    vacancy_id      TEXT NOT NULL,
    base_resume_id  TEXT NOT NULL,
    base_hash       TEXT NOT NULL,   -- sha1 исходной анкеты: сменилась анкета → кэш невалиден
    data_json       TEXT NOT NULL,   -- структурированный ответ LLM (TailoredResume)
    markdown        TEXT NOT NULL,   -- текущий текст (после ручных правок)
    edited          INTEGER DEFAULT 0,
    provider        TEXT, model TEXT,
    created_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (vacancy_id, base_resume_id)
);
```

**Компоненты**

```mermaid
flowchart LR
    subgraph API["src/api/routes/vacancies.py"]
        EP["POST /tailored-resume"]
    end
    subgraph Svc["src/pipeline/resume_tailor.py (новый)"]
        B["build_source_facts()"]
        V["validate_against_facts()"]
        R["render_markdown() / render_pdf()"]
    end
    subgraph LLM["src/clients/llm.py"]
        T["LLMAnalyzer.tailor_resume()<br/>TAILOR_RESUME_TASK"]
    end
    HC["HirifyClient.get_resume()<br/>+ raw profile"]
    VD["HirifyClient.get_vacancy_details()"]
    DB[("tailored_resumes")]

    EP --> HC & VD
    HC --> B
    B --> T
    VD --> T
    T --> V --> R --> DB
    EP --> DB
```

Детали:
- `get_resume()` сейчас обрезает опыт до 6 мест и 2500 символов и склеивает навыки в текст. Для резюме нужна **структура**, поэтому добавить `HirifyClient.get_resume_structured()` (или флаг `raw=True`), который отдаёт experiences / skills / educations / languages как есть, с id каждого пункта.
- `build_source_facts()` превращает анкету в список «фактов» с id: `exp:2`, `exp:2:b1` (буллет), `skill:fastapi`. LLM ссылается на эти id — так проверяется происхождение каждой строки.
- Генерация синхронная в `run_in_clean_thread`, как письмо; ~10–30 с, на фронте спиннер.
- PDF: HTML-шаблон → `playwright` (уже в зависимостях, `page.pdf()`), без новых библиотек.

### 2.4 LLM

Новая задача по тому же паттерну, что `COVER_LETTER_TASK`:

```python
class TailoredBullet(BaseModel):
    text: str
    source_ids: List[str]          # из каких фактов анкеты взято — обязательно ≥1

class TailoredExperience(BaseModel):
    source_id: str                 # exp:N — место работы из анкеты
    bullets: List[TailoredBullet]  # 2–5 штук, отсортированы по релевантности
    relevance: int                 # 0–100, для порядка

class RequirementCoverage(BaseModel):
    requirement: str               # из вакансии
    covered: bool
    evidence_ids: List[str]

class TailoredResume(BaseModel):
    headline: str                  # заголовок под вакансию
    summary: str                   # 2–3 предложения
    skills: List[str]              # только из skill:* анкеты, порядок по вакансии
    experiences: List[TailoredExperience]
    coverage: List[RequirementCoverage]
    changes: List[str]             # человекочитаемо «что сделано»
```

**Пайплайн вызова**

```mermaid
flowchart TD
    A["Анкета Hirify (структура)"] --> F["build_source_facts()<br/>факты с id"]
    Vac["Вакансия: title, description, skills"] --> P
    F --> P["Промпт TAILOR_RESUME_TASK"]
    P --> L["_run_task()<br/>те же провайдеры/fallback/ключи"]
    L -->|JSON TailoredResume| VAL{"validate_against_facts()"}
    VAL -->|"source_id не существует"| DROP["выкинуть пункт<br/>+ warning в changes"]
    VAL -->|"skill не из анкеты"| DROP
    VAL -->|"в тексте число/технология,<br/>которых нет в фактах"| DROP
    VAL -->|ok| MD["render_markdown()"]
    DROP --> MD
    L -->|"квота / сбой"| MOCK["_mock_tailor():<br/>сортировка опыта и навыков<br/>по пересечению со skills вакансии"]
    MOCK --> MD
    MD --> SAVE[("tailored_resumes")]
```

**Промпт (суть)**

- system: «Ты карьерный консультант. Переупорядочиваешь и переформулируешь резюме под вакансию. Используешь ТОЛЬКО факты из списка FACTS. Каждый буллет обязан ссылаться на id фактов. Не добавляй технологий, компаний, дат, цифр, которых нет в FACTS. JSON строго по схеме.»
- user: блок `FACTS` (id → текст), блок `VACANCY`, правила:
  1. headline — роль из вакансии, если она согласуется с опытом; иначе ближайшая из анкеты;
  2. skills — пересечение с вакансией первыми, остальное после, нерелевантное можно опустить;
  3. буллеты — формула «действие → инструмент → результат», результат только если он есть в факте;
  4. coverage — по каждому требованию вакансии `covered=false`, если доказательства нет. Честно.
- Язык — язык вакансии (ru/en), определяем по описанию; Global-вакансии → английское резюме.

**Контроль качества (код, не LLM)**

| Проверка | Как |
|---|---|
| Ссылки на факты | все `source_ids` ∈ известных id |
| Навыки | нормализованный `skills` ⊂ навыки анкеты ∪ упомянутые в текстах опыта |
| Числа | каждое число в буллете встречается в его исходных фактах |
| Технологии | токены из словаря технологий (можно взять `vacancy.skills`), которых нет в фактах → пункт вырезается |
| Длина | ≤ 2 страниц: лимит буллетов и символов |

Стоимость: один вызов на вакансию по запросу пользователя, не в фоновом пайплайне. Автогенерацию в `runner.py` для `matched` можно добавить позже флагом в настройках.

### 2.5 Отклик с адаптированным резюме

Сейчас `apply_to_vacancy()` шлёт `profile_id` существующей анкеты. Варианты:

| Вариант | Плюсы | Минусы |
|---|---|---|
| **A. Только экспорт (PDF/MD) + вставка ключевых пунктов в письмо** | работает сразу, без новых API Hirify | рекрутер видит базовую анкету |
| B. Создать/обновить анкету через API Hirify | рекрутер видит адаптированную версию | эндпоинт не исследован; риск плодить анкеты/портить основную |

Рекомендация: стартовать с **A**. B — отдельное исследование эндпоинтов `/api/profile*` (как делали для `/api/user/applications`).

В A письмо получает доступ к результату: `generate_cover_letter()` принимает опциональный `tailored: TailoredResume` и берёт 1–2 буллета с наибольшей релевантностью как «фактуру» (пункт 2 текущего промпта письма).

---

## 3. Общая схема

```mermaid
flowchart TB
    subgraph Front["static/index.js"]
        Chips["Чипы источников"]
        List["Список вакансий"]
        Modal["Модалка вакансии<br/>вкладка «Резюме под вакансию»"]
    end
    subgraph Back["FastAPI"]
        Jobs["GET /api/jobs?sources="]
        TR["/api/vacancies/{id}/tailored-resume"]
        CL["/api/generate-cover-letter/{id}"]
    end
    subgraph Core
        Tailor["resume_tailor.py"]
        LLMA["LLMAnalyzer<br/>tailor_resume / generate_cover_letter"]
        HC["HirifyClient"]
    end
    DB[("SQLite<br/>processed_vacancies<br/>tailored_resumes")]

    Chips --> Jobs --> DB
    Jobs --> List
    List --> Modal
    Modal --> TR --> Tailor
    Tailor --> HC
    Tailor --> LLMA
    Tailor --> DB
    Modal --> CL --> LLMA
    CL -. "использует tailored, если есть" .-> DB
```

## 4. Порядок работ

1. Фильтр источников: миграция `source`, `sources=` в `/api/jobs`, `source_counts`, чипы. (~0.5 дня, тесты в `test_backend.py`)
2. `get_resume_structured()` + `build_source_facts()` + тест на реальной анкете (`scripts/check_resume_loading.py`).
3. `TailoredResume` + `TAILOR_RESUME_TASK` + валидатор + mock; прогон через `scripts/live_llm_quality_eval.py`.
4. Таблица, эндпоинты, вкладка в модалке, экспорт MD → PDF.
5. Связка с письмом.
6. (исследование) вариант B — загрузка анкеты в Hirify.

## 5. Открытые вопросы

- Нужен ли фильтр источников и на платформе hh (там источник всегда один) — предлагаю нет.
- Хранить ли несколько версий резюме на вакансию или только последнюю — в схеме одна на пару (вакансия, базовая анкета).
- Резюме — только для Hirify или сразу и для hh/Habr? Модуль `resume_tailor` от платформы не зависит, нужен только `get_resume_structured()` у каждого клиента.
