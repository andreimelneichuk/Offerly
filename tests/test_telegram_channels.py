"""Тесты подписки на Telegram-каналы: HTML-парсер t.me/s/, контакты, LLM-разбор, пайплайн, кэш резюме и API."""
import base64
import io
import json
import os
import secrets
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

import src.db.database as database
from src.api.app import app
from src.api.security import API_TOKEN
from src.clients.factory import client_class, get_platform, resume_config_key
from src.clients.llm import LLMAnalyzer
from src.clients.llm.parsers import _parse_tg_post
from src.clients.telegram import (
    TelegramChannelClient,
    extract_post_contacts,
    is_likely_non_vacancy_post,
    make_vacancy_id,
    merge_parsed_tg_post,
    parse_channel_page,
    parse_vacancy_id,
)
from src.core.contacts import contact_types, normalize_contacts
from src.pipeline.processing import prepare_telegram_vacancy
from src.pipeline.runner import load_candidate_resumes, run_pipeline


SAMPLE_CHANNEL_HTML = """<!DOCTYPE html>
<html>
<head>
  <meta property="og:title" content="Python Jobs Feed">
  <meta property="og:image" content="https://cdn.example.com/py.jpg">
  <link rel="prev" href="/s/python_jobs?before=4500">
</head>
<body>
  <div class="tgme_channel_info">
    <div class="tgme_channel_info_header_title"><span dir="auto">Python Jobs Feed</span></div>
    <i class="tgme_page_photo_image"><img src="https://cdn.example.com/py.jpg"></i>
  </div>
  <div class="tgme_channel_history">
    <div class="tgme_widget_message_wrap">
      <div class="tgme_widget_message" data-post="python_jobs/4501">
        <div class="tgme_widget_message_text js-message_text" dir="auto">
          <b>Senior Python Developer</b><br/>
          Компания: Acme AI<br/>
          ЗП: 350 000 - 450 000 руб<br/>
          Стек: Python, FastAPI, PostgreSQL, Docker.<br/>
          Откликнуться: <a href="https://t.me/anna_hr">Анне в личку</a> или <a href="https://forms.gle/abc123">заполнить анкету</a>.<br/>
          Подписывайтесь на наш канал @python_jobs и <a href="https://t.me/python_jobs/1">правила</a>!
        </div>
        <div class="tgme_widget_message_footer">
          <a class="tgme_widget_message_date" href="https://t.me/python_jobs/4501">
            <time datetime="2099-01-01T12:00:00+00:00">12:00</time>
          </a>
        </div>
      </div>
    </div>
    <div class="tgme_widget_message_wrap">
      <div class="tgme_widget_message" data-post="python_jobs/4502">
        <div class="tgme_widget_message_text js-message_text" dir="auto">
          #реклама Курс по дизайну со скидкой 50%, промокод DESIGN50, erid=2Vtzq123
        </div>
        <div class="tgme_widget_message_footer">
          <a class="tgme_widget_message_date" href="https://t.me/python_jobs/4502">
            <time datetime="2099-01-01T13:00:00+00:00">13:00</time>
          </a>
        </div>
      </div>
    </div>
  </div>
</body>
</html>"""


class TelegramParserAndContactsTests(unittest.TestCase):
    def test_normalize_channel_handle(self):
        self.assertEqual(database.normalize_channel_handle("@Python_Jobs"), "python_jobs")
        self.assertEqual(database.normalize_channel_handle("https://t.me/s/python_jobs?before=10"), "python_jobs")
        self.assertEqual(database.normalize_channel_handle("https://t.me/young_june/42"), "young_june")
        with self.assertRaises(ValueError):
            database.normalize_channel_handle("https://t.me/+AbCdEf123")
        with self.assertRaises(ValueError):
            database.normalize_channel_handle("https://t.me/joinchat/AAAA")

    def test_parse_channel_page_and_anchor_links(self):
        parsed = parse_channel_page(SAMPLE_CHANNEL_HTML, expected_channel="python_jobs")
        self.assertEqual(parsed["title"], "Python Jobs Feed")
        self.assertEqual(parsed["avatar_url"], "https://cdn.example.com/py.jpg")
        self.assertEqual(parsed["before_cursor"], 4500)
        self.assertEqual(len(parsed["posts"]), 2)

        first = parsed["posts"][0]
        self.assertEqual(first["msg_id"], 4501)
        self.assertIn("https://forms.gle/abc123", first["text"])
        self.assertIn("https://t.me/anna_hr", first["text"])
        urls = [l["url"] for l in first["links"]]
        self.assertIn("https://t.me/anna_hr", urls)
        self.assertIn("https://forms.gle/abc123", urls)

    def test_extract_post_contacts_excludes_own_channel(self):
        parsed = parse_channel_page(SAMPLE_CHANNEL_HTML, expected_channel="python_jobs")
        post = parsed["posts"][0]
        contacts = extract_post_contacts(post["text"], post["links"], own_channel="python_jobs")
        tg_vals = [c["value"] for c in contacts["telegram"]]
        self.assertEqual(tg_vals, ["@anna_hr"])
        self.assertNotIn("@python_jobs", tg_vals)
        link_urls = [c["url"] for c in contacts["links"]]
        self.assertEqual(link_urls, ["https://forms.gle/abc123"])
        self.assertFalse(contacts["hidden"])

        # Ссылка вида t.me/hr_user?text=... попадает в telegram, а не дублируется в links
        prefill = extract_post_contacts("Писать сюда: https://t.me/hr_kate?text=Hello", own_channel="python_vakansii_jobs")
        self.assertEqual([c["value"] for c in prefill["telegram"]], ["@hr_kate"])
        self.assertEqual(prefill["links"], [])

    def test_non_vacancy_prefilter(self):
        self.assertIsNotNone(is_likely_non_vacancy_post("Короткий пост"))
        self.assertIsNotNone(is_likely_non_vacancy_post("#реклама Лучший VPN для работы, промокод TEST erid=1234567890"))
        self.assertIsNotNone(is_likely_non_vacancy_post("#ищуработу Python разработчик с опытом 3 года, рассмотрю предложения"))
        self.assertIsNone(is_likely_non_vacancy_post("Вакансия: Python Backend Engineer в команду финтеха, зп 300к, отклик @hr_dev"))

    def test_telegram_contacts_never_marked_hidden(self):
        norm = normalize_contacts({"telegram": [], "emails": [], "links": [], "phones": [], "channel_username": "@dev"}, "tg:@dev")
        self.assertFalse(norm["hidden"])
        self.assertEqual(contact_types(json.dumps(norm), "tg:@dev"), ["none"])

    def test_vacancy_id_roundtrip(self):
        vid = make_vacancy_id("python_jobs", 4501)
        self.assertEqual(vid, "tg_python_jobs__4501")
        self.assertEqual(parse_vacancy_id(vid), ("python_jobs", 4501))


class TelegramPipelineAndAPITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        self.orig_db = database.DB_PATH
        database.DB_PATH = self.tmp.name
        database.init_db()
        self.client = TestClient(app, base_url="http://127.0.0.1")
        self.client.headers.update({"X-App-Token": API_TOKEN})

    def tearDown(self):
        database.DB_PATH = self.orig_db
        try:
            os.unlink(self.tmp.name)
        except OSError:
            pass

    def test_parse_tg_post_loose_json_and_merge(self):
        raw_llm = """```json
        {
          "is_vacancy": true,
          "post_kind": "vacancy",
          "title": "Senior Python Developer",
          "company": "Acme AI",
          "salary": "350 000 - 450 000 руб",
          "skills": "Python, FastAPI, PostgreSQL",
          "apply_channels": [
            {"kind": "telegram", "target": "@anna_hr", "label": "HR Анна", "instruction": "Приложить GitHub", "is_primary": true},
            {"kind": "form", "target": "https://forms.gle/abc123", "label": "Google-форма", "instruction": "", "is_primary": false}
          ],
          "apply_advice": "Написать HR Анне (@anna_hr) и приложить GitHub"
        }
        ```"""
        parsed = _parse_tg_post(raw_llm)
        self.assertTrue(parsed.is_vacancy)
        self.assertEqual(parsed.skills, ["Python", "FastAPI", "PostgreSQL"])
        details = merge_parsed_tg_post(
            {"id": "tg_python_jobs__4501", "title": "Old", "company": "@python_jobs", "contacts": {"post_url": "https://t.me/python_jobs/4501"}},
            parsed,
        )
        self.assertEqual(details["title"], "Senior Python Developer")
        self.assertEqual(details["company"], "Acme AI")
        self.assertEqual(details["contacts"]["apply_advice"], "Написать HR Анне (@anna_hr) и приложить GitHub")
        self.assertEqual(len(details["contacts"]["apply_channels"]), 2)
        self.assertEqual(details["contacts"]["telegram"][0]["value"], "@anna_hr")

    def test_resume_caching_shared_with_telegram_client(self):
        from src.clients.browser import HHBrowserClient
        self.assertEqual(HHBrowserClient.PLATFORM, "hh")
        fake_hh = MagicMock(spec=HHBrowserClient)
        fake_hh.PLATFORM = HHBrowserClient.PLATFORM
        fake_hh.get_my_resumes.return_value = [{"id": "res_1", "title": "Python Backend"}]
        fake_hh.get_resume.return_value = {
            "title": "Python Backend",
            "first_name": "Иван",
            "skills": "Python, FastAPI, PostgreSQL",
            "experience": [],
        }
        loaded = load_candidate_resumes(fake_hh, "all")
        self.assertEqual(len(loaded), 1)

        tg_client = TelegramChannelClient()
        tg_resumes = tg_client.get_my_resumes()
        self.assertEqual(len(tg_resumes), 1)
        self.assertIn("hh.ru", tg_resumes[0]["title"])
        full = tg_client.get_resume("res_1")
        self.assertEqual(full["title"], "Python Backend")

    def test_channels_api_and_platform_switch(self):
        r = self.client.post("/api/platform", json={"platform": "telegram"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get_platform(), "telegram")
        self.assertIs(client_class(), TelegramChannelClient)
        self.assertEqual(resume_config_key(), "telegram_resume_id")

        with patch.object(TelegramChannelClient, "_get") as mock_get:
            mock_get.return_value = MagicMock(status_code=200, text=SAMPLE_CHANNEL_HTML)
            add_resp = self.client.post("/api/telegram/channels", json={"channel": "@python_jobs"})
            self.assertEqual(add_resp.status_code, 200)
            data = add_resp.json()
            self.assertEqual(len(data["added"]), 1)
            self.assertEqual(data["added"][0]["id"], "python_jobs")
            self.assertEqual(data["added"][0]["title"], "Python Jobs Feed")

        list_resp = self.client.get("/api/telegram/channels")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(len(list_resp.json()["channels"]), 1)

        # /api/status должен сразу отражать 1 активный канал без залипания на cached_user_info
        status_1 = self.client.get("/api/status").json()
        self.assertTrue(status_1["authorized"])
        self.assertEqual(status_1["user"]["active_channels"], 1)
        self.assertIn("1 актив", status_1["user"]["first_name"])

        patch_resp = self.client.patch("/api/telegram/channels/python_jobs", json={"is_enabled": False})
        self.assertEqual(patch_resp.status_code, 200)
        self.assertFalse(patch_resp.json()["channels"][0]["is_enabled"])
        self.assertEqual(self.client.get("/api/status").json()["user"]["active_channels"], 0)

        del_resp = self.client.delete("/api/telegram/channels/python_jobs")
        self.assertEqual(del_resp.status_code, 200)
        self.assertEqual(del_resp.json()["channels"], [])
        self.assertEqual(self.client.get("/api/status").json()["user"]["active_channels"], 0)

        # Запуск сканирования без активных каналов даёт понятную ошибку и не оставляет блокировку
        with patch("src.clients.llm.LLMAnalyzer.has_configured_providers", return_value=True):
            search_resp = self.client.post("/api/search")
            self.assertEqual(search_resp.status_code, 200)
            self.assertEqual(search_resp.json()["status"], "error")
            self.assertIn("Telegram-канал", search_resp.json()["message"])
            import src.api.state as state
            self.assertFalse(state.pipeline_status["is_running"])

    def test_manual_resume_and_quick_apply_and_tailor(self):
        self.client.post("/api/platform", json={"platform": "telegram"})
        res_resp = self.client.post("/api/telegram/resumes", json={
            "title": "Python AI Engineer",
            "text": "Опыт 4 года: Python, FastAPI, PostgreSQL, Docker, LLM, RAG, микросервисы.",
        })
        self.assertEqual(res_resp.status_code, 200)
        rid = res_resp.json()["id"]
        self.assertTrue(rid.startswith("tg_manual_"))

        # Разбор поста через /api/quick-apply со ссылкой на конкретный пост t.me/python_jobs/4501
        with patch.object(LLMAnalyzer, "has_configured_providers", return_value=True), \
             patch.object(TelegramChannelClient, "_get", return_value=MagicMock(status_code=200, text=SAMPLE_CHANNEL_HTML)), \
             patch.object(LLMAnalyzer, "parse_telegram_post") as mock_parse, \
             patch.object(LLMAnalyzer, "analyze_vacancy") as mock_analyze:
            mock_parse.return_value = _parse_tg_post(json.dumps({
                "is_vacancy": True,
                "title": "Senior Python Developer",
                "company": "Acme AI",
                "salary": "350 000 - 450 000 руб",
                "skills": ["Python", "FastAPI"],
                "apply_channels": [{"kind": "telegram", "target": "@anna_hr", "label": "HR Анна", "is_primary": True}],
                "apply_advice": "Написать @anna_hr в Telegram",
            }))
            from src.clients.llm.schemas import EvaluationScores, VacancyAnalysis
            mock_analyze.return_value = VacancyAnalysis(
                reasoning="Отличное совпадение стека",
                scores=EvaluationScores(stack_score=28, experience_score=22, grade_score=18, domain_score=12, format_score=10),
                match_score=90,
                is_match=True,
                cover_letter="Привет! Имею 4 года опыта с Python и FastAPI.",
                selected_resume_id=rid,
                selected_resume_title="Python AI Engineer",
            )
            qa_resp = self.client.post("/api/quick-apply", json={"url_or_id": "https://t.me/python_jobs/4501"})
            self.assertEqual(qa_resp.status_code, 200, qa_resp.text)
            qa_data = qa_resp.json()
            self.assertEqual(qa_data["status"], "manual")
            self.assertEqual(qa_data["vacancy_id"], "tg_python_jobs__4501")
            self.assertEqual(qa_data["contacts"]["apply_advice"], "Написать @anna_hr в Telegram")

        # Список вакансий и фильтр по контакту telegram
        jobs_resp = self.client.get("/api/jobs?status=all&contact_filter=telegram")
        self.assertEqual(jobs_resp.status_code, 200)
        jobs = jobs_resp.json()["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["id"], "tg_python_jobs__4501")
        self.assertIn("telegram", jobs[0]["contact_types"])
        self.assertIn("telegram", jobs_resp.json()["contact_counts"])

        # Подгонка резюме разрешена и для Telegram-вакансий
        with patch("src.pipeline.resume_tailor.tailor_with_ai", return_value=None):
            tailor_resp = self.client.post("/api/vacancies/tg_python_jobs__4501/tailored-resume", json={"skip_questions": True})
            self.assertEqual(tailor_resp.status_code, 200, tailor_resp.text)
            self.assertIn("Python AI Engineer", tailor_resp.json()["markdown"])

    def test_pipeline_skips_non_vacancy_and_saves_matched(self):
        database.set_config_value("platform", "telegram")
        database.upsert_tg_channel("python_jobs", title="Python Jobs Feed", url="https://t.me/python_jobs")
        database.save_cached_resume(
            "tg_manual_1", "manual", "Python Dev", {"title": "Python Dev", "skills": "Python, FastAPI"},
            "Python, FastAPI, PostgreSQL", is_manual=True
        )
        # Добавляем два поста без слова #реклама, но второй будет отсеян LLM как не-вакансия (статья)
        html = SAMPLE_CHANNEL_HTML.replace("#реклама Курс по дизайну со скидкой 50%, промокод DESIGN50, erid=2Vtzq123",
                                           "Подборка лучших статей по архитектуре микросервисов и паттернам проектирования за ноябрь 2026 года. Читайте в нашем блоге!")
        with patch.object(TelegramChannelClient, "_get", return_value=MagicMock(status_code=200, text=html)), \
             patch.object(LLMAnalyzer, "parse_telegram_post") as mock_parse, \
             patch.object(LLMAnalyzer, "analyze_vacancy") as mock_analyze:
            from src.clients.llm.schemas import EvaluationScores, TelegramApplyChannel, TelegramPostAnalysis, VacancyAnalysis
            def fake_parse(raw_text, **kwargs):
                if "Senior Python Developer" in raw_text:
                    return TelegramPostAnalysis(
                        is_vacancy=True,
                        title="Senior Python Developer",
                        company="Acme AI",
                        apply_channels=[TelegramApplyChannel(kind="telegram", target="@anna_hr", label="HR Анна", is_primary=True)],
                        apply_advice="Написать @anna_hr",
                    )
                return TelegramPostAnalysis(is_vacancy=False, post_kind="news", non_vacancy_reason="Статья в блоге")

            mock_parse.side_effect = fake_parse
            mock_analyze.return_value = VacancyAnalysis(
                reasoning="Подходит",
                scores=EvaluationScores(stack_score=28, experience_score=22, grade_score=18, domain_score=12, format_score=10),
                match_score=90,
                is_match=True,
                cover_letter="Здравствуйте!",
                selected_resume_id="tg_manual_1",
                selected_resume_title="Python Dev",
            )
            res = run_pipeline(queries=[], threshold=75, dry_run=False, limit_applications=5, limit_processed=10)
            self.assertEqual(res["status"], "success")
            self.assertEqual(res["stats"]["processed"], 1)
            self.assertEqual(res["stats"]["matched"], 1)
            self.assertEqual(res["stats"]["ignored"], 1)

            vac = database.get_vacancy("tg_python_jobs__4501")
            self.assertIsNotNone(vac)
            self.assertEqual(vac["status"], "new")
            saved_contacts = json.loads(vac["contacts"])
            self.assertEqual(saved_contacts["apply_advice"], "Написать @anna_hr")

            skipped = database.get_vacancy("tg_python_jobs__4502")
            self.assertEqual(skipped["status"], "ignored")
            self.assertIn("Статья", skipped["analysis_reason"])

            ch = database.get_tg_channel("python_jobs")
            self.assertEqual(ch["vacancies_matched"], 1)

    def test_upload_resume_files_and_delete_cached_resume(self):
        # 1. Markdown-файл с заголовком # Title (save=False — только парсинг для предпросмотра)
        md_bytes = "# Senior Python AI Engineer\nОпыт 4 года: Python, FastAPI, LangGraph, RAG, PostgreSQL, Docker.".encode("utf-8")
        parse_resp = self.client.post("/api/telegram/resumes/upload", json={
            "filename": "my_cv.md",
            "content_base64": base64.b64encode(md_bytes).decode("ascii"),
            "save": False,
        })
        self.assertEqual(parse_resp.status_code, 200, parse_resp.text)
        self.assertEqual(parse_resp.json()["title"], "Senior Python AI Engineer")
        self.assertIn("FastAPI", parse_resp.json()["text"])
        self.assertEqual(database.get_cached_resumes(), [])

        # 2. DOCX-файл с save=True сохраняется в cached_resumes
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body>'
                '<w:p><w:r><w:t>Backend Engineer</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Python, FastAPI, Kafka, PostgreSQL, Kubernetes — 4 года продакшена.</w:t></w:r></w:p>'
                '</w:body></w:document>',
            )
        docx_b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        up_resp = self.client.post("/api/telegram/resumes/upload", json={
            "filename": "Python_Backend_CV.docx",
            "content_base64": docx_b64,
            "save": True,
        })
        self.assertEqual(up_resp.status_code, 200, up_resp.text)
        up_data = up_resp.json()
        self.assertTrue(up_data["id"].startswith("tg_manual_"))
        self.assertEqual(up_data["title"], "Python Backend CV")
        self.assertIn("Kafka", up_data["text"])

        # 3. Загруженное резюме + кэшированное с hh.ru можно удалить через DELETE /api/telegram/resumes/{id}
        database.save_cached_resume("hh_cached_99", "hh", "HH Python Dev", {"title": "HH Python Dev"}, "Python, Django", is_manual=False)
        all_before = self.client.get("/api/telegram/resumes").json()["resumes"]
        self.assertEqual(len(all_before), 2)

        del_hh = self.client.delete("/api/telegram/resumes/hh_cached_99")
        self.assertEqual(del_hh.status_code, 200)
        self.assertEqual(len(del_hh.json()["resumes"]), 1)

        del_manual = self.client.delete(f"/api/telegram/resumes/{up_data['id']}")
        self.assertEqual(del_manual.status_code, 200)
        self.assertEqual(del_manual.json()["resumes"], [])

        # 4. Неподдерживаемое расширение отклоняется с 400
        bad_resp = self.client.post("/api/telegram/resumes/upload", json={
            "filename": "resume.exe",
            "content_base64": base64.b64encode(b"A" * 50).decode("ascii"),
            "save": True,
        })
        self.assertEqual(bad_resp.status_code, 400)


if __name__ == "__main__":
    unittest.main()
