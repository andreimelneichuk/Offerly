import os
import sys
import unittest
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.pipeline import resume_tailor as rt

RESUME = {
    "title": "Python Developer",
    "first_name": "Иван",
    "last_name": "Петров",
    "skills": "Пишу бэкенд на Python 5 лет.\nЛюблю асинхронщину.",
    "key_skills": [{"name": "Python"}, {"name": "Django"}, {"name": "PostgreSQL"}, {"name": "RabbitMQ"}],
    "experience": [
        {"company": "WebStudio", "position": "Django developer", "period": "2018 — 2021",
         "description": "- Делал сайты на Django\n- Настраивал nginx"},
        {"company": "PayCo", "position": "Backend developer", "period": "2021 — по наст. время",
         "description": "- Разрабатывал API сервиса платежей на FastAPI\n- Снизил latency на 40%"},
    ],
}
VACANCY = {"title": "Python Backend", "description": "Нужен опыт с FastAPI, Kafka и Kubernetes.",
           "skills": ["FastAPI", "PostgreSQL", "Kafka", "Kubernetes"]}


class TestResumeTailor(unittest.TestCase):
    def setUp(self):
        self.doc = rt.build_document(RESUME)

    def apply(self, *edits):
        return rt.apply_edits(self.doc, list(edits), VACANCY)

    def test_document_ids(self):
        prompt = rt.document_for_prompt(self.doc)
        for marker in ("[headline]", "[summary:1]", "[exp:2]", "[exp:2:2] Снизил latency на 40%"):
            self.assertIn(marker, prompt)

    def test_replace_keeps_facts(self):
        doc, applied, rejected = self.apply(
            {"op": "replace", "target_id": "exp:2:1", "new_text": "Разрабатывал платёжный API на FastAPI"})
        self.assertEqual(len(applied), 1)
        self.assertEqual(applied[0]["old_text"], "Разрабатывал API сервиса платежей на FastAPI")
        self.assertIn("- Разрабатывал платёжный API на FastAPI", rt.render_markdown(doc))

    def test_replace_rejects_invented_number_and_tech(self):
        _, applied, rejected = self.apply(
            {"op": "replace", "target_id": "exp:2:2", "new_text": "Снизил latency на 70%"},
            {"op": "replace", "target_id": "exp:1:1", "new_text": "Делал сайты на Django и Kubernetes"},
            {"op": "replace", "target_id": "exp:9:1", "new_text": "что-то"})
        self.assertEqual(applied, [])
        reasons = [r["reject_reason"] for r in rejected]
        self.assertIn("число 70 не встречается в исходной строке", reasons)
        self.assertIn("«Kubernetes» нет в этом месте работы", reasons)
        self.assertIn("строки с таким id нет", reasons)

    def test_replace_checks_facts_of_the_line_itself(self):
        _, applied, rejected = self.apply(
            {"op": "replace", "target_id": "exp:2:1", "new_text": "Разрабатывал API платежей на FastAPI и Django"},
            {"op": "replace", "target_id": "exp:1:1", "new_text": "Делал сайты для малого бизнеса"},
            {"op": "replace", "target_id": "headline", "new_text": "Senior Python Developer"},
            {"op": "replace", "target_id": "summary:2", "new_text": "Люблю асинхронщину, что соответствует вакансии."})
        self.assertEqual(applied, [])
        self.assertEqual([r["reject_reason"] for r in rejected], [
            "«Django» нет в этом месте работы", "из строки пропал «Django»",
            "«Senior» нет в резюме", "новые слова, которых нет в резюме: соответствует, вакансии"])

    def test_replace_keeps_numbers_and_no_embellishment(self):
        _, applied, rejected = self.apply(
            {"op": "replace", "target_id": "exp:2:2", "new_text": "Снизил задержки"},
            {"op": "replace", "target_id": "exp:2:1", "new_text": "Разрабатывал высоконагруженный отказоустойчивый API на FastAPI"})
        self.assertEqual(applied, [])
        self.assertEqual([r["reject_reason"] for r in rejected],
                         ["из строки пропало число 40", "новые слова, которых нет в резюме: высоконагруженный, отказоустойчивый"])

    def test_replace_rejects_words_absent_from_resume(self):
        _, applied, rejected = self.apply(
            {"op": "replace", "target_id": "exp:1:1", "new_text": "Делал сайты на Django с применением ООП"},
            {"op": "replace", "target_id": "exp:1:2", "new_text": "Настраивал nginx, оптимизировал производительность"},
            {"op": "replace", "target_id": "exp:2:1", "new_text": "Разработка API сервиса платежей на FastAPI"})
        self.assertEqual([r["reject_reason"] for r in rejected],
                         ["«ООП» нет в резюме", "новые слова, которых нет в резюме: оптимизировал, производительность"])
        self.assertEqual([e["target_id"] for e in applied], ["exp:2:1"])

    def test_experience_raised_only_by_vacancy_stack(self):
        _, applied, rejected = rt.apply_edits(self.doc, [{"op": "move", "target_id": "exp:2", "position": 1}],
                                              {"skills": ["PHP", "Symfony"]})
        self.assertEqual(rejected[0]["reject_reason"],
                         "в «Backend developer — PayCo» нет требований вакансии — выше «Django developer — WebStudio» не ставится")
        # по разбору модели: требования «есть» со ссылкой на строки места работы — работает без совпадения слов
        reqs = [{"requirement": "Платёжные системы", "status": "есть", "evidence": "exp:2:1"}]
        _, applied, _ = rt.apply_edits(self.doc, [{"op": "move", "target_id": "exp:2", "position": 1}], {"skills": []}, reqs)
        self.assertEqual(len(applied), 1)
        # опустить место работы — то же, что поднять соседнее
        _, _, rejected = rt.apply_edits(self.doc, [{"op": "move", "target_id": "exp:1", "position": 2}],
                                        {"skills": ["PHP", "Symfony"]})
        self.assertEqual(len(rejected), 1)
        _, applied, _ = rt.apply_edits(self.doc, [{"op": "move", "target_id": "exp:2", "position": 1}], VACANCY)
        self.assertEqual(len(applied), 1)

    def test_replace_may_use_tech_from_same_job(self):
        resume = {**RESUME, "experience": [{"company": "PayCo", "position": "Dev", "period": "2021",
                                            "description": "- Платёжный API\n- Очередь на Kafka"}]}
        doc = rt.build_document(resume)
        _, applied, rejected = rt.apply_edits(doc, [{"op": "replace", "target_id": "exp:1:1", "new_text": "Платёжный API, Kafka"}], VACANCY)
        self.assertEqual((len(applied), rejected), (1, []))

    def test_pipeline_analysis_then_rewrite(self):
        rewrite_calls = []

        class FakeAnalyzer:
            def analyze_resume_fit(self, doc, vacancy, facts=""):
                return ([{"requirement": "Брокер Kafka", "status": "близко", "evidence": "RabbitMQ", "add_skill": "Kafka"},
                         {"requirement": "Kubernetes", "status": "нет", "evidence": ""},
                         {"requirement": "FastAPI", "status": "есть", "evidence": "exp:2:1", "where": "exp:2"}],
                        [{"target_id": "exp:2:2", "parts": [2]}, {"target_id": "nope", "parts": [2]}, {"target_id": "exp:2:1", "parts": [1]}],
                        "Fake", "m")

            def rewrite_resume_lines(self, items):
                rewrite_calls.append(items)
                return [{"target_id": "exp:2:2", "new_text": "Снизил latency на 70%"}]

        out = rt.tailor_with_ai(self.doc, VACANCY, FakeAnalyzer())
        self.assertEqual([i["target_id"] for i in rewrite_calls[0]], ["exp:2:2"])  # вакансия во второй запрос не идёт
        self.assertEqual(rewrite_calls[0][0]["phrase"], "40%")  # фраза собрана кодом из частей строки
        self.assertEqual([(e["op"], e.get("target_id") or e.get("skill")) for e in out["applied"]],
                         [("move", "exp:2"), ("add_skill", "Kafka")])
        self.assertIn("число 70", out["rejected"][0]["reject_reason"])

    def test_add_skill_from_new_text(self):
        _, applied, _ = self.apply({"op": "add_skill", "target_id": "skills", "new_text": "Kafka", "adjacent_to": "RabbitMQ"})
        self.assertEqual(applied[0]["skill"], "Kafka")

    def test_move_blocks_and_sections(self):
        doc, applied, _ = self.apply({"op": "move", "target_id": "exp:2", "position": 1},
                                     {"op": "move", "target_id": "skills", "position": 1})
        self.assertEqual(len(applied), 2)
        md = rt.render_markdown(doc)
        self.assertLess(md.index("## Навыки"), md.index("## О себе"))
        self.assertLess(md.index("PayCo"), md.index("WebStudio"))

    def test_adjacent_skill(self):
        doc, applied, rejected = self.apply(
            {"op": "add_skill", "skill": "Kafka", "adjacent_to": "RabbitMQ"},
            {"op": "add_skill", "skill": "Kubernetes", "adjacent_to": "Docker"},
            {"op": "add_skill", "skill": "Django", "adjacent_to": "Python"})
        self.assertEqual([e["skill"] for e in applied], ["Kafka"])
        self.assertEqual([r["reject_reason"] for r in rejected], ["в резюме нет близкого навыка «Docker»"])
        cov = {c["requirement"]: c["status"] for c in rt.coverage(self.doc, applied, VACANCY)}
        self.assertEqual(cov, {"FastAPI": "ok", "PostgreSQL": "ok", "Kafka": "adjacent", "Kubernetes": "missing"})

    def test_heuristic_moves_relevant_experience_up(self):
        edits = rt.heuristic_edits(self.doc, VACANCY)
        self.assertEqual(edits[0]["target_id"], "exp:2")
        self.assertEqual(edits[0]["position"], 1)

    def test_original_document_untouched(self):
        before = rt.document_hash(self.doc)
        self.apply({"op": "move", "target_id": "exp:2", "position": 1})
        self.assertEqual(rt.document_hash(self.doc), before)


    def test_move_by_where_field(self):
        reqs = [{"requirement": "Веб-API", "status": "есть", "evidence": "FastAPI", "where": "exp:2"}]
        _, applied, rejected = rt.apply_edits(self.doc, [{"op": "move", "target_id": "exp:2", "position": 1}], VACANCY, reqs)
        self.assertEqual(rejected, [])
        self.assertEqual(len(applied), 1)

    def test_long_close_skill_is_not_added(self):
        reqs = [{"requirement": "Разработка высокопроизводительных распределённых систем", "status": "близко", "evidence": "FastAPI"}]
        self.assertEqual(rt.skills_from_requirements(reqs), [])


class TestReplaceFacts(unittest.TestCase):
    def test_lost_abbreviation_and_latin_plural(self):
        line = {"text": "Сдаю отчётность в ФНС и СФР через СБИС", "heading": False}
        reason = rt._check_replace({"new_text": "Сдаю отчётность в ФНС через СБИС"}, line, [])
        self.assertIn("СФР", reason)
        self.assertIn("embedding", rt._stems("embeddings"))

    def test_word_forms_are_not_new_or_lost_terms(self):
        line = {"text": "Ежедневно работаю с AI coding-агентами и заменил NLI на логистическую регрессию", "heading": False}
        new = "AI coding-агенты и логистическая регрессия вместо NLI: ежедневно работаю, заменил"
        self.assertIsNone(rt._check_replace({"new_text": new}, line, ["логистическая регрессия"]))

    def test_direction_swap_rejected(self):
        line = {"text": "Перевёл отчёты с Oracle на PostgreSQL", "heading": False}
        self.assertIn("перевёрнут", rt._check_replace({"new_text": "Перевёл отчёты с PostgreSQL на Oracle"}, line, []))
        self.assertIsNone(rt._check_replace({"new_text": "PostgreSQL: перевод отчётов с Oracle"}, line, []))


    def test_skill_list_lines_are_not_rewritten(self):
        self.assertTrue(rt.SKILL_LIST_RE.match("LLM и агенты: LangChain, LangGraph, MCP, OpenAI API"))
        self.assertFalse(rt.SKILL_LIST_RE.match("Гибридный RAG: Hit@5 с ~40% до ~60% на наборе из 1 000 запросов"))

    def test_punctuation_only_rewrite_is_not_an_edit(self):
        line = {"text": "Разработал AI-агентов. Внедрил RAG", "heading": False}
        self.assertEqual(rt._check_replace({"new_text": "Разработал AI-агентов; внедрил RAG"}, line, []), "текст не изменился")


class TestResumeFacts(unittest.TestCase):
    """Уточняющие вопросы: о правдоподобном опыте спрашиваем, ответы становятся строками резюме словами кандидата."""

    def setUp(self):
        self.doc = rt.build_document(RESUME)
        self.reqs = [{"requirement": "Kubernetes", "status": "нет", "where": "exp:2",
                      "question": "Деплоили ли сервисы платежей в Kubernetes?"},
                     {"requirement": "Kafka", "status": "есть", "question": "Работали с Kafka?"},
                     {"requirement": "Go", "status": "нет", "question": ""}]

    def test_questions_skip_answered_and_present_requirements(self):
        questions = rt.pending_questions(self.doc, self.reqs, [])
        self.assertEqual(questions, [{"requirement": "Kubernetes", "question": "Деплоили ли сервисы платежей в Kubernetes?",
                                      "where": "exp:2"}])
        self.assertEqual(rt.pending_questions(self.doc, self.reqs, [{"requirement": "kubernetes", "has_experience": False}]), [])

    def test_answer_becomes_line_in_its_place_of_work(self):
        facts = [{"requirement": "Kubernetes", "answer": "да, сам писал манифесты для сервиса платежей",
                  "has_experience": True, "where_id": "exp:2"}]
        self.assertIn("[fact:1]", rt.facts_for_prompt(facts))

        class FakeAnalyzer:
            def phrase_resume_facts(self, items):
                return [{"target_id": "1", "new_text": "Kubernetes-манифесты для сервиса платежей"}]  # id без префикса

        reqs = [{"requirement": "Kubernetes", "status": "есть", "evidence": "fact:1"}]
        edits = rt.fact_edits(self.doc, reqs, facts, FakeAnalyzer())
        result, applied, rejected = rt.apply_edits(self.doc, edits, VACANCY, reqs)
        self.assertEqual(([e["op"] for e in applied], rejected), (["add_line", "add_skill"], []))
        block = rt._section(result, "experience")["blocks"][1]
        self.assertEqual(block["lines"][-1], {"id": "fact:1", "text": "Kubernetes-манифесты для сервиса платежей", "heading": False})
        self.assertIn("Kubernetes", rt._section(result, "skills")["skills"])
        self.assertEqual(rt.coverage(result, applied, VACANCY, reqs)[0]["evidence"], "Kubernetes-манифесты для сервиса платежей")

    def test_answer_line_cannot_add_facts(self):
        edit = {"op": "add_line", "target_id": "exp:2", "answer": "да, деплоил в кубер",
                "new_text": "Деплой 12 сервисов в Kubernetes"}
        _, applied, rejected = rt.apply_edits(self.doc, [edit], VACANCY)
        self.assertEqual(applied, [])
        self.assertIn("12", rejected[0]["reject_reason"])

    def test_without_ai_the_answer_is_used_verbatim(self):
        class Offline:
            def phrase_resume_facts(self, items):
                return None
        facts = [{"requirement": "Kubernetes", "answer": "Деплоил сервисы", "has_experience": True, "where_id": ""}]
        edits = rt.fact_edits(self.doc, [{"requirement": "Kubernetes", "status": "есть"}], facts, Offline())
        self.assertEqual((edits[0]["target_id"], edits[0]["new_text"]), ("summary", "Деплоил сервисы"))

    def test_summary_subsections_go_after_experience(self):
        resume = {**RESUME, "skills": "Пишу бэкенд.\nПроекты:\nБот для заказов\nОбразование:\nМГУ"}
        md = rt.render_markdown(rt.build_document(resume))
        self.assertLess(md.index("## О себе"), md.index("## Опыт работы"))
        self.assertLess(md.index("## Опыт работы"), md.index("## Проекты"))
        self.assertLess(md.index("## Проекты"), md.index("## Образование"))
        self.assertIn("- Бот для заказов", md)


class TestCoverage(unittest.TestCase):
    def test_coverage_comes_from_model_requirements(self):
        doc = rt.build_document(RESUME)
        reqs = [{"requirement": "ai agents", "status": "есть", "evidence": "AI-агенты"},
                {"requirement": "Kafka", "status": "близко", "evidence": "RabbitMQ", "add_skill": "Kafka"},
                {"requirement": "Go", "status": "частично", "why": "только pet-проект"},
                {"requirement": "Kubernetes", "status": "нет"}]
        out = rt.coverage(doc, [], VACANCY, reqs)
        # близко без добавленного навыка — показываем как частичное совпадение, не как смежный навык
        self.assertEqual([c["status"] for c in out], ["ok", "partial", "partial", "missing"])
        out = rt.coverage(doc, [{"op": "add_skill", "skill": "Kafka", "adjacent_to": "RabbitMQ"}], VACANCY, reqs)
        self.assertEqual((out[1]["status"], out[1]["adjacent_to"]), ("adjacent", "RabbitMQ"))
        line_id, line = next((k, v) for k, v in rt._all_lines(doc).items() if k.startswith("exp:"))
        ref = rt.coverage(doc, [], VACANCY, [{"requirement": "x", "status": "есть", "evidence": f"[{line_id}:1]"}])
        self.assertEqual(ref[0]["evidence"], rt.fragments(line["text"])[0])  # ссылка превращена в текст строки


class TestFragments(unittest.TestCase):
    def test_line_split_into_numbered_parts(self):
        self.assertEqual(rt.fragments("Проверяю рабочую документацию в Revit и AutoCAD"),
                         ["Проверяю рабочую документацию", "в Revit", "и AutoCAD"])
        self.assertEqual(rt.fragments("Python"), ["Python"])
        doc = rt.build_document(RESUME)
        self.assertIn("[exp:2:2] {1} Снизил latency {2} на 40%", rt.document_for_prompt(doc, numbered=True))


class TestParseResumeAnalysis(unittest.TestCase):
    def test_small_model_quirks(self):
        from src.clients.llm import _parse_resume_analysis, _parse_resume_rewrite
        r = _parse_resume_analysis('Ответ: {"requirements": ["Python 5+ лет (есть)", {"requirement": "Kafka", "status": "близко"}], '
                                   '"highlights": [{"target_id": "[exp:1]:2", "parts": "{2}, {3}"}, "мусор"]} Надеюсь, помог!')
        self.assertEqual([(q.requirement, q.status) for q in r.requirements], [("Python 5+ лет", "есть"), ("Kafka", "близко")])
        self.assertEqual([(h.target_id, h.parts) for h in r.highlights], [("exp:1:2", [2, 3])])
        w = _parse_resume_rewrite('```json\n[{"target_id": "[summary]:1", "new_text": "x"}]\n```')
        self.assertEqual([(l.target_id, l.new_text) for l in w.lines], [("summary:1", "x")])


class TestHtmlResume(unittest.TestCase):
    def test_hirify_html_is_split_into_lines_and_headings(self):
        resume = {"title": "Dev", "skills": "Кратко о себе.<ul><li>Пункт &laquo;один&raquo;</li><li>Пункт два</li></ul>Проекты:<ul><li>AgentLab</li></ul>",
                  "experience": [{"company": "X", "position": "Dev", "period": "2024",
                                  "description": "Продукт.<br /><br /><strong>RAG</strong><ul><li>Собрал пайплайн</li></ul>"}]}
        doc = rt.build_document(resume)
        summary = [(l["text"], l["heading"]) for l in doc["sections"][0]["lines"]]
        self.assertEqual(summary, [("Кратко о себе.", False), ("Пункт «один»", False), ("Пункт два", False),
                                   ("Проекты", True), ("AgentLab", False)])
        exp = [(l["text"], l["heading"]) for l in rt._section(doc, "experience")["blocks"][0]["lines"]]
        self.assertEqual(exp, [("Продукт.", False), ("RAG", True), ("Собрал пайплайн", False)])
        md = rt.render_markdown(doc)
        self.assertIn("**RAG**\n- Собрал пайплайн", md)
        self.assertNotIn("<", md)


if __name__ == "__main__":
    unittest.main()


class TestResumePdf(unittest.TestCase):
    def test_markdown_to_html(self):
        from src.pipeline.resume_pdf import markdown_to_html
        html = markdown_to_html("# Иван\n## Опыт\n- **Python** <b>\n\nТекст", "Резюме")
        self.assertIn("<h1>Иван</h1>", html)
        self.assertIn("<li><strong>Python</strong> &lt;b&gt;</li>", html)
        self.assertIn("<p>Текст</p>", html)
