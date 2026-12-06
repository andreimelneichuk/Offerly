"""Построение промптов для оценки вакансий, ответов на вопросы, писем и подгонки резюме."""
import logging
import re
from typing import Any, Dict, List

from src.db import database

logger = logging.getLogger("LLMAnalyzer")


class PromptBuilderMixin:
    """Методы формирования промптов для всех сценариев LLMAnalyzer."""

    @staticmethod
    def _extract_candidate_meta(resume_text: str = "", resumes: List[Dict[str, Any]] = None, user_saved_answers: List[Dict[str, Any]] = None) -> Dict[str, str]:
        """Извлекает имя (first_name, full_name) и пол кандидата из резюме или ответов профиля."""
        from unittest.mock import MagicMock
        first_name = ""
        full_name = ""
        gender = ""

        # 1. Из структурированного списка резюме
        if resumes and isinstance(resumes, list):
            for r in resumes:
                if isinstance(r, dict):
                    f = r.get("first_name")
                    if f and not isinstance(f, MagicMock):
                        first_name = str(f).strip()
                    l = r.get("last_name")
                    if l and not isinstance(l, MagicMock):
                        full_name = f"{first_name} {str(l).strip()}".strip()
                    g = r.get("gender")
                    if g and not isinstance(g, MagicMock):
                        gender = str(g).strip()
                    if first_name or gender:
                        break

        # 2. Из текста резюме (по меткам ФИО: и Пол:)
        if resume_text and (not first_name or not gender):
            match_fio = re.search(r'ФИО:\s*([^\n]+)', resume_text)
            if match_fio and not first_name:
                fio = match_fio.group(1).strip()
                full_name = fio
                parts = fio.split()
                if parts:
                    first_name = parts[0]

            match_gender = re.search(r'Пол:\s*(Мужской|Женский|Мужчина|Женщина)', resume_text, re.IGNORECASE)
            if match_gender and not gender:
                g_raw = match_gender.group(1).lower()
                gender = "Женский" if "жен" in g_raw else "Мужской"

        # 3. Из ответов профиля (user_saved_answers или БД)
        if not first_name or not gender:
            answers = user_saved_answers
            if answers is None:
                try:
                    answers = database.get_user_profile_answers()
                except Exception:
                    answers = []
            if answers:
                for item in answers:
                    k = (item.get("key") or "").lower()
                    ans = str(item.get("answer") or "").strip()
                    if k in ("candidate_name", "first_name", "name") and ans and not first_name:
                        first_name = ans.split()[0]
                        full_name = ans
                    elif k in ("candidate_gender", "gender", "пол") and ans and not gender:
                        gender = "Женский" if "жен" in ans.lower() else "Мужской"

        return {
            "first_name": first_name,
            "full_name": full_name or first_name,
            "gender": gender
        }

    def _build_prompt(self, resume_text: str, vacancy: Dict[str, Any], match_threshold: int, resumes: List[Dict[str, Any]] = None) -> str:
        """Формирует промпт для анализа вакансии на основе системного шаблона из БД."""
        template = database.get_system_setting("system_prompt") or database.DEFAULT_SYSTEM_PROMPT
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        
        final_resume_text = str(resume_text or "")
        multi_resume_instructions = ""
        
        if resumes and len(resumes) > 1:
            res_blocks = []
            for idx, r in enumerate(resumes, 1):
                r_id = r.get("id", f"resume_{idx}")
                r_title = r.get("title", f"Резюме {idx}")
                r_text = r.get("text", "")
                res_blocks.append(f"=== [РЕЗЮМЕ #{idx}] ID: {r_id} | Должность: {r_title} ===\n{r_text}\n")
            
            final_resume_text = "\n".join(res_blocks)
            multi_resume_instructions = (
                "\n\nВНИМАНИЕ (КАНДИДАТ ИМЕЕТ НЕСКОЛЬКО РЕЗЮМЕ):\n"
                "1. Сравните требования вакансии со ВСЕМИ представленными выше резюме кандидата.\n"
                "2. Выберите ТОЛЬКО ТО резюме, которое РЕАЛЬНО соответствует технологическому стеку и специализации вакансии.\n"
                "3. КРИТИЧЕСКОЕ ПРАВИЛО: Если НИ ОДНО резюме кандидата НЕ соответствует ключевому стеку вакансии "
                "(например, вакансия требует C/C++, Linux Kernel, Embedded, Oracle PL/SQL, 1С, биоинформатику NGS, геймдев/видеодизайн, преподавание, "
                "а в резюме только Python Backend / Data Engineering / LLM / ML):\n"
                "   - НЕ ПЫТАЙТЕСЬ искусственно привязать неподходящее резюме!\n"
                "   - Обязательно укажите: stack_score: 0-5, match_score < 40, is_match: false, cover_letter: \"\"\n"
                "   - В reasoning напишите: 'Ни одно резюме не содержит требуемого стека'\n"
                "4. Если подходящее резюме найдено, укажите его точный ID в поле `selected_resume_id` и должность в `selected_resume_title`.\n"
                "5. Рассчитайте `match_score` (0-100) и `is_match` строго на основе выбранного резюме.\n"
                "6. Составьте `cover_letter`, опираясь ТОЛЬКО на факты, опыт и стек из выбранного резюме. Категорически запрещено выдумывать опыт, которого нет в резюме.\n"
                "7. В `reasoning` укажите, почему выбрано именно это резюме и как оно подходит."
            )
        elif resumes and len(resumes) == 1:
            if resumes[0].get("text"):
                final_resume_text = resumes[0].get("text")

        meta = self._extract_candidate_meta(final_resume_text, resumes)
        candidate_name = meta.get("first_name") or ""

        prompt = template
        if candidate_name:
            prompt = prompt.replace("{candidate_name}", candidate_name)
        else:
            # Если имя неизвестно, заменяем связку ", {candidate_name}" на пустую строку, чтобы осталось просто "С уважением"
            prompt = prompt.replace(", {candidate_name}", "").replace("{candidate_name}", "")

        replacements = {
            "{resume_text}": final_resume_text,
            "{resume}": final_resume_text,
            "{vacancy_title}": str(vacancy.get('title', '')),
            "{title}": str(vacancy.get('title', '')),
            "{company}": str(vacancy.get('company', '')),
            "{salary}": str(vacancy.get('salary', 'Не указана') or 'Не указана'),
            "{skills}": skills_str,
            "{description}": str(vacancy.get('description', '')),
            "{experience_required}": str(vacancy.get('experience', 'Не указан') or 'Не указан'),
            "{experience}": str(vacancy.get('experience', 'Не указан') or 'Не указан'),
            "{employment}": str(vacancy.get('employment', 'Не указана') or 'Не указана'),
            "{schedule}": str(vacancy.get('schedule', 'Не указан') or 'Не указан'),
            "{location}": str(vacancy.get('location', 'Не указана') or 'Не указана'),
            "{threshold}": str(match_threshold),
            "{match_threshold}": str(match_threshold)
        }
        for tag, val in replacements.items():
            prompt = prompt.replace(tag, val)
            
        if multi_resume_instructions:
            prompt += multi_resume_instructions
            
        return prompt


    def _build_questions_prompt(self, resume_text: str, vacancy: Dict[str, Any], questions: List[Dict[str, Any]], user_saved_answers: List[Dict[str, Any]] = None) -> str:
        """Формирует промпт для генерации ответов на вопросы работодателя."""
        faq_parts = []
        if user_saved_answers:
            for item in user_saved_answers:
                hint = item.get("question_hint") or item.get("key")
                ans = item.get("answer")
                if hint and ans:
                    faq_parts.append(f"- {hint}: {ans}")
        faq_text = "\n".join(faq_parts) if faq_parts else "Не задано"

        questions_formatted = []
        for i, q in enumerate(questions, 1):
            q_id = q.get("id", f"q_{i}")
            q_text = q.get("text", "")
            q_type = q.get("type", "text")
            options = q.get("options", [])
            opt_str = f" (Варианты выбора: {', '.join(options)})" if options else ""
            questions_formatted.append(f"{i}. [ID: {q_id}] [Тип: {q_type}] Вопрос: \"{q_text}\"{opt_str}")
        questions_str = "\n".join(questions_formatted)

        meta = self._extract_candidate_meta(resume_text, None, user_saved_answers)
        gender = meta.get("gender", "").lower()
        if "жен" in gender:
            gender_rule = (
                "1. ПОЛ КАНДИДАТА — ЖЕНСКИЙ: Все глаголы, местоимения и формулировки ответов формулируйте СТРОГО в женском роде "
                "(например: «разрабатывала», «настраивала», «применяла», «готова», «изучала»). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО "
                "использовать формы со скобками вроде «(а)» или слэшами («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = " строго в женском роде"
        elif "муж" in gender:
            gender_rule = (
                "1. ПОЛ КАНДИДАТА — МУЖСКОЙ: Все глаголы, местоимения и формулировки ответов формулируйте СТРОГО в мужском роде "
                "(например: «разрабатывал», «настраивал», «применял», «готов», «изучал»). КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО "
                "использовать формы со скобками вроде «(а)» или слэшами («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = " строго в мужском роде"
        else:
            gender_rule = (
                "1. СТИЛЬ ОТВЕТОВ: Формулируйте ответы от первого лица в естественном стиле, "
                "категорически избегая скобок вроде «(а)» и слэшей («разрабатывал(а)», «готов/а»)."
            )
            exp_gender_note = ""

        return f"""Вы — профессиональный карьерный ассистент кандидата. Ваша задача — подготовить точные, емкие и выверенные ответы на вопросы работодателя при отклике на вакансию на hh.ru.

РЕЗЮМЕ КАНДИДАТА:
{resume_text}

---
БАЗОВЫЕ ПРЕДПОЧТЕНИЯ И ПРОФИЛЬ КАНДИДАТА (FAQ):
{faq_text}

---
ВАКАНСИЯ:
Название: {vacancy.get('title', '')}
Компания: {vacancy.get('company', '')}
Зарплата: {vacancy.get('salary', 'Не указана')}
Описание:
{vacancy.get('description', '')[:2500]}

---
СПИСОК ВОПРОСОВ РАБОТОДАТЕЛЯ:
{questions_str}

---
ПРАВИЛА И ИНСТРУКЦИИ ДЛЯ ОТВЕТОВ:
{gender_rule}
2. ПРЕЗУМПЦИЯ ОТСУТСТВИЯ ОПЫТА: Если конкретная технология, инструмент, архитектурный паттерн или библиотека (например, Row-Level Security / RLS, Data Lineage, Data Contracts, SDF, Parquet-пайплайны, конкретная БД) ПРЯМО НЕ УКАЗАНЫ в резюме кандидата или в FAQ — КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО утверждать о наличии коммерческого опыта или применения в проде!
   - В вопросах с вариантами выбора (single_choice / multi_choice): выбирайте вариант об отсутствии опыта («Не использовал», «Слышал в теории, но на практике не применял», «Нет опыта», «Не работал»).
   - В открытых вопросах: честно укажите, что в коммерческих проектах с этой конкретной технологией пока не сталкивались, но готовы быстро освоить.
3. Используйте ТОЛЬКО достоверную информацию из резюме и базовых предпочтений кандидата. Не выдумывайте факты, которых нет.
4. Для вопросов о локации/городе/гражданстве: используйте город и страну из резюме или профиля кандидата.
5. Для вопросов об IT-аккредитации, тестовом задании, формате работы: опирайтесь на базовые предпочтения кандидата. Если в профиле указано «не критична» или «готов выполнить тестовое», формулируйте вежливый и четкий ответ.
6. Для открытых технических/опытных вопросов: кратко (1-3 емких предложения) опишите реальный опыт кандидата с релевантными технологиями{exp_gender_note}.
7. Для вопросов с вариантами выбора (single_choice / multi_choice): выберите наиболее подходящий точный вариант из предложенных.
8. Флаг `requires_user_input`:
   - Установите `requires_user_input = False` (confidence 85-100%), если ответ однозначно следует из резюме, базы ответов кандидата (FAQ) или стандартных правил вежливости.
   - Установите `requires_user_input = True` (confidence < 85%), ТОЛЬКО если вопрос требует индивидуального личного решения кандидата, которого нет ни в резюме, ни в профиле (например: «Готовы ли вы выйти в офис в другом городе с понедельника?», «Какой размер опциона вас интересует?»).
9. Поле `all_confident`:
   - Должно быть `True`, ТОЛЬКО ЕСЛИ по ВСЕМ вопросам confidence >= 85% и `requires_user_input = False` для каждого вопроса. Если хотя бы на один вопрос ИИ не уверен — установите `all_confident = False`.

Верните строго валидный JSON в следующем формате (без лишнего текста вокруг):
{{
  "answers": [
    {{
      "id": "ID_вопроса",
      "question_text": "Текст вопроса",
      "answer": "Сформулированный ответ",
      "confidence": 95,
      "requires_user_input": false,
      "reasoning": "Пояснение"
    }}
  ],
  "all_confident": true
}}"""


    def _build_cover_letter_prompt(self, resume_text: str, vacancy: Dict[str, Any], resumes: List[Dict[str, Any]] = None) -> str:
        """Формирует целевой промпт для генерации сопроводительного письма."""
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        
        final_resume_text = str(resume_text or "")
        multi_info = ""
        if resumes and len(resumes) > 1:
            res_blocks = []
            for idx, r in enumerate(resumes, 1):
                r_id = r.get("id", f"resume_{idx}")
                r_title = r.get("title", f"Резюме {idx}")
                r_text = r.get("text", "")
                res_blocks.append(f"=== [РЕЗЮМЕ #{idx}] ID: {r_id} | Должность: {r_title} ===\n{r_text}\n")
            final_resume_text = "\n".join(res_blocks)
            multi_info = "\nВыберите факты и стек из наиболее подходящего резюме кандидата."
        elif resumes and len(resumes) == 1:
            final_resume_text = resumes[0].get("text", "")

        meta = self._extract_candidate_meta(final_resume_text, resumes)
        candidate_name = meta.get("first_name") or ""
        sign_str = f"«С уважением, {candidate_name}»" if candidate_name else "«С уважением»"

        is_tg = str(vacancy.get("source") or "").startswith("tg:") or vacancy.get("platform") == "telegram"
        platform_note = "в личном сообщении рекрутеру в Telegram или письме" if is_tg else "на hh.ru"

        return f"""Напишите живое персонализированное сопроводительное письмо от имени кандидата {platform_note} (3–5 предложений, до 500 символов).

РЕЗЮМЕ:
{final_resume_text}
{multi_info}

ВАКАНСИЯ:
{vacancy.get('title', 'Вакансия')} | {vacancy.get('company', '')}
З/П: {vacancy.get('salary', 'Не указана')} | Опыт: {vacancy.get('experience', 'Не указан')} | Формат: {vacancy.get('employment', '')}, {vacancy.get('schedule', '')}, {vacancy.get('location', '')}
Навыки: {skills_str}
Описание:
{vacancy.get('description', '')}

ПРАВИЛА:
- СТРОГИЙ ЗАПРЕТ: НЕ писать название позиции («Откликаюсь на позицию...»), НЕ использовать штампы («мой опыт решает задачи», «прошу рассмотреть», «с интересом ознакомился»), НЕ писать название компании в лоб.
- СТРУКТУРА:
  1. Вход сразу в суть и инженерный вызов проекта (например: «Здравствуйте! Обратил внимание на задачу по оптимизации пайплайнов и снижению latency: как раз недавно переводил сервис на асинхронный стек...»).
  2. Фактура и инструмент из РЕЗЮМЕ (1–2 предложения с подтвержденным кейсом под задачу компании).
  3. Партнерское приглашение к диалогу («Буду рад созвониться и обсудить технические решения. {sign_str}»).
- ПОДПИСЬ: СТРОГО {sign_str} (НЕ писать «Кандидат»).
- ТОН: уверенный диалог сильного инженера с нанимающим тимлидом, только реальные факты из резюме.

Верните строго JSON в формате:
{{
  "cover_letter": "текст сопроводительного письма"
}}
"""


    def _build_resume_analysis_prompt(self, resume_doc: str, vacancy: Dict[str, Any], facts: str = "") -> str:
        skills_raw = vacancy.get('skills', [])
        skills_str = ', '.join(skills_raw) if isinstance(skills_raw, list) else str(skills_raw or '')
        return f"""Задача: дотянуть СУЩЕСТВУЮЩЕЕ резюме до этой вакансии, насколько это честно возможно, — без перегибов.
Дотянуть = показать работодателю в первую очередь то, что у кандидата уже есть и что важно вакансии, и назвать
равноценные замены нужных инструментов. Перегиб = приписать опыт, навык, масштаб или уровень, которого в резюме нет.
Сейчас только разбор: по нему код переставит места работы, добавит смежные навыки, а отдельный шаг вынесет
нужное в начало выбранных строк. Кандидат и вакансия могут быть из любой профессии.

РЕЗЮМЕ (в квадратных скобках — id строк и блоков; {{N}} — номера частей строки; строки **жирным** без id — подзаголовки):
{resume_doc}

ВАКАНСИЯ:
{vacancy.get('title', 'Вакансия')} | {vacancy.get('company', '')}
Ключевые навыки: {skills_str or '(не указаны — возьмите из описания)'}
Описание:
{(vacancy.get('description') or '')[:4000]}
{f"""
УТОЧНЕНИЯ КАНДИДАТА (ответы на прошлые вопросы; это правда о кандидате, хотя в резюме этого нет):
{facts}
""" if facts else ""}
1. requirements — до 12 требований вакансии. ОДНО требование = ОДИН навык, инструмент, обязанность или условие.
   Каждый навык из «Ключевых навыков» — отдельное требование, requirement — ровно как он написан в списке
   (по смыслу, а не по буквам: «ai agents» = «AI-агенты» в резюме — это "есть").
   Перечисления разбивайте: «Linux, cloud (AWS/GCP)» → «Linux», «AWS или GCP»; «ML: tree-based, transformers» →
   «tree-based модели», «transformers». Альтернативы из вакансии («LangGraph или AutoGen») — одно требование.
   Для каждого статус:
- "есть" — прямо видно в резюме. evidence — id строки или навык из резюме; where — id всех мест работы
  (exp:N через запятую), где это видно; нет такого места работы — пусто.
- "частично" — в резюме есть что-то родственное, но не это (другая часть области, тот же уровень без нужного
  инструмента, опыт без нужного масштаба). Ничего не добавляется. evidence — что есть.
- "близко" — только для конкретного инструмента (программа, библиотека, фреймворк, сервис, стандарт). Ответьте
  на вопрос: «Какой КОНКРЕТНЫЙ инструмент из резюме работодатель примет вместо требуемого, потому что он того
  же класса и решает ту же задачу?» evidence — название этого инструмента, буквально как в резюме (одно слово
  или название, не строка и не описание). Ответа нет — это "частично" или "нет".
  add_skill — требуемый инструмент из вакансии, ровно одно название.
  Проверка: «Revit → ArchiCAD», «СБИС → Контур.Экстерн», «RabbitMQ → Kafka» — близко.
  «PostgreSQL → AWS», «Langfuse → drift detection», «Python → tree-based модели», «агенты → MARL» — НЕ близко:
  другой класс задач; это "частично" или "нет".
  Стаж, масштаб, образование, языки, качества, предметная область, тип данных, обязанности — никогда не «близко»,
  даже если в резюме есть похожее: это "есть" или "частично".
- "нет" — в резюме ничего родственного; evidence пусто.
   Уточнение кандидата, подтверждающее требование, — это "есть", evidence — его id (fact:N). Уточнение
   «нет опыта» — статус по резюме, вопрос повторно не задавайте.
   question — для "нет" и "частично", когда по резюме такой опыт ПРАВДОПОДОБЕН, но не написан (смежная работа,
   те же задачи, тот же стек рядом): короткий конкретный вопрос кандидату, на который можно ответить фактом,
   например «Писали ли вы Helm-чарты для деплоя сервисов в Kubernetes? Где и что именно?». Если опыта по
   резюме быть не может или требование уже "есть" — пусто. Не больше 4 вопросов на всю вакансию.
   Не спрашивайте про стаж, образование, языки и уровень — это видно из резюме; только про конкретный опыт.

2. highlights — до 6 строк резюме (id вида summary:N или exp:N:M), где требование со статусом "есть" уже написано,
   но теряется среди второстепенного, и его стоит вынести вперёд. parts — номера частей {{N}} этой строки, где
   видно требование (обычно 1–2 номера), requirement — это требование из списка выше. Текст не пишите — только
   номера. Если нужное уже в части {{1}}, строку не берите. Нечего подсвечивать — пустой список.

Верните строго JSON:
{{"requirements": [{{"requirement": "...", "status": "есть|частично|близко|нет", "evidence": "...", "where": "exp:1", "why": "...", "add_skill": "...", "question": ""}}],
 "highlights": [{{"target_id": "exp:1:2", "parts": [3], "requirement": "..."}}]}}
"""

    def _build_resume_rewrite_prompt(self, items: List[Dict[str, str]]) -> str:
        blocks = "\n".join(f"[{i['target_id']}] {i['text']}\n   вынести вперёд: {i['phrase']}" for i in items)
        return f"""Переформулируйте каждую строку резюме так, чтобы указанное было в начале строки.
Начинайте с самого названия или сути, без предлога; строка должна читаться естественно, как в резюме.

{blocks}

Правила:
- ничего не выбрасывайте: каждая часть исходной строки остаётся, меняются только порядок и связки
  (в том числе начало строки — если оно уходит со своего места, поставьте его дальше);
- только слова и факты самой строки: все числа, названия, аббревиатуры остаются; новых чисел, инструментов,
  результатов и оценок («эксперт», «высоконагруженный») нет;
- можно переставить части, заменить глагол на существительное («Готовлю документацию» → «Подготовка документации»),
  убрать служебные слова; смысл и длина примерно те же;
- язык — язык строки.
Примеры: «Вёл закупки упаковки у 12 поставщиков, договоры в 1С», вынести «1С»
  → «1С: закупки упаковки у 12 поставщиков и договоры».
  «Перевёл учёт с бумаги на складскую систему», вынести «складскую систему»
  → «Складская система: перевод учёта с бумаги» — направление «с … на …» не менять.
Строку нельзя улучшить без новых слов — верните её как есть.

Верните строго JSON: {{"lines": [{{"target_id": "...", "new_text": "..."}}]}}
"""

    def _build_resume_facts_prompt(self, items: List[Dict[str, str]]) -> str:
        blocks = "\n".join(f"[{i['target_id']}] требование: {i['requirement']}\n   ответ кандидата: {i['answer']}" for i in items)
        return f"""Оформите каждый ответ кандидата как одну строку резюме (пункт в описании места работы).

{blocks}

Правила:
- только факты из ответа: все названия, числа и детали из него остаются; новых инструментов, чисел, результатов,
  масштаба и оценок («эксперт», «успешно») нет;
- уберите разговорное («да», «было дело», «немного»), начните с сути — действия или названия;
- если из ответа не следует, что опыт был, верните пустой new_text;
- язык — язык ответа, длина — одна строка.
Пример: требование «Helm», ответ «да, писал чарты для пары своих сервисов в гриндате»
  → «Helm-чарты для деплоя своих сервисов».

Верните строго JSON: {{"lines": [{{"target_id": "...", "new_text": "..."}}]}}
"""

    def _build_tg_post_prompt(
        self,
        raw_text: str,
        extracted_contacts: Dict[str, Any] = None,
        html_links: List[Dict[str, str]] = None,
        channel_name: str = "",
    ) -> str:
        """Формирует промпт для структурирования поста из Telegram-канала и определения каналов отклика."""
        links_lines = []
        for l in html_links or []:
            u = (l.get("url") or "").strip()
            a = (l.get("anchor") or "").strip()
            if u:
                links_lines.append(f"- {u}" + (f" (текст ссылки: «{a}»)" if a else ""))
        contacts_preview = []
        ext = extracted_contacts or {}
        for kind_key, label in (("telegram", "Telegram"), ("emails", "Email"), ("links", "Ссылки"), ("phones", "Телефоны")):
            vals = [c.get("url") or c.get("value") for c in (ext.get(kind_key) or []) if c]
            if vals:
                contacts_preview.append(f"{label}: {', '.join(vals)}")

        return f"""Разберите пост из Telegram-канала {channel_name or '(неизвестен)'} и определите:
1) является ли пост вакансией;
2) основные параметры вакансии;
3) КОНКРЕТНЫЕ каналы отклика — куда и как кандидату откликаться.

ТЕКСТ ПОСТА:
{(raw_text or '')[:4500]}

ИЗВЛЕЧЁННЫЕ ССЫЛКИ ИЗ РАЗМЕТКИ ПОСТА:
{chr(10).join(links_lines) if links_lines else '(нет скрытых ссылок)'}

НАЙДЕННЫЕ КОНТАКТЫ:
{chr(10).join(contacts_preview) if contacts_preview else '(не найдено)'}

ПРАВИЛА:
1. is_vacancy = true, если пост описывает одну вакансию или подборку/дайджест вакансий для найма.
   is_vacancy = false, если это реклама сервиса/курса, новость, статья, мем или резюме соискателя («ищу работу»).
   В post_kind укажите: vacancy | digest | resume_search | ad | news | other.
2. Извлеките: title (должность), company (компания или "Не указано"), salary (вилка или "Не указана"),
   experience (грейд/опыт или "Не указан"), employment (занятость или "Не указана"),
   schedule (удалёнка/гибрид/офис или "Не указан"), location (город/страна/часовой пояс или "Не указана"),
   skills (до 12 ключевых технологий/навыков).
3. apply_channels — ТОЛЬКО реальные способы отклика на вакансию!
   - ИСКЛЮЧИТЕ ссылку на сам канал {channel_name}, каналы партнёров, ссылки на сайт/продукт компании (если там нет формы отклика) и рекламные ссылки.
   - kind: telegram (личка рекрутера @user), bot (HR-бот), email, form (Google Forms / Notion / Airtable / Typeform / Huntflow / Potok / форма), hh (hh.ru), habr (career.habr.com), hirify (hirify.me), link (карьерная страница / ATS), phone.
   - target: точный @username, email или полный URL из поста.
   - label: короткая понятная подпись (например: «Рекрутер Анна в Telegram», «Google-форма отклика», «Вакансия на hh.ru»).
   - instruction: особые требования из поста («Указать в теме письма "Python"», «Приложить GitHub и зарплатные ожидания», «Кодовое слово: ...»). Если особых условий нет — пустая строка.
   - Пометьте один лучший/основной способ флагом is_primary = true.
4. apply_advice — одна чёткая фраза по-русски «куда откликнуться» (например: «Написать рекрутеру @anna_hr в Telegram и приложить CV с желаемой вилкой» или «Заполнить форму отклика (forms.gle/...)»). Если контактов в посте нет — честно напишите «Контакт для отклика в посте не указан — проверьте оригинальный пост».

Верните строго JSON:
{{
  "is_vacancy": true,
  "post_kind": "vacancy",
  "non_vacancy_reason": "",
  "title": "Python Backend Developer",
  "company": "Acme Corp",
  "salary": "250 000 – 350 000 ₽",
  "experience": "Middle, 2–4 года",
  "employment": "Полная занятость",
  "schedule": "Удалённо",
  "location": "РФ / Мир",
  "skills": ["Python", "FastAPI", "PostgreSQL"],
  "apply_channels": [
    {{
      "kind": "telegram",
      "target": "@anna_hr",
      "label": "Рекрутер Анна в Telegram",
      "instruction": "Приложить резюме и указать желаемую вилку",
      "is_primary": true
    }}
  ],
  "apply_advice": "Написать рекрутеру @anna_hr в Telegram и приложить резюме с ожиданиями по ЗП"
}}"""

