import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.api.app import app
from src.api.security import API_TOKEN, TOKEN_HEADER
from src.db import database


class TriageAndResumeDirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        db_path = patch.object(database, "DB_PATH", os.path.join(self.tmp.name, "t.db"))
        db_path.start()
        self.addCleanup(db_path.stop)
        database.init_db()
        for vid, status in (("1", "new"), ("2", "needs_answers"), ("3", "applied"), ("4", "ignored")):
            database.save_vacancy(vid, f"Job {vid}", "Acme", status, match_score=80)
        self.client = TestClient(app, base_url="http://127.0.0.1", headers={TOKEN_HEADER: API_TOKEN})

    def triage(self, vid, action):
        return self.client.post(f"/api/vacancies/{vid}/triage", json={"action": action})

    def jobs(self, status):
        return self.client.get(f"/api/jobs?status={status}").json()

    def test_defer_stays_unsent_but_goes_last(self):
        self.assertEqual(self.triage("2", "defer").json()["vacancy_status"], "deferred")
        data = self.jobs("unsent")
        self.assertEqual({j["id"] for j in data["jobs"]}, {"1", "2"})
        self.assertEqual(data["jobs"][-1]["id"], "2")
        self.assertEqual(data["stats"]["unsent"], 2)
        self.assertIn("2", {j["id"] for j in self.jobs("matched")["jobs"]})

    def test_reject_moves_to_own_section_and_restores(self):
        self.triage("1", "reject")
        data = self.jobs("rejected")
        self.assertEqual([j["id"] for j in data["jobs"]], ["1"])
        self.assertEqual(data["stats"]["rejected"], 1)
        self.assertNotIn("1", {j["id"] for j in self.jobs("unsent")["jobs"]})
        self.assertNotIn("1", {j["id"] for j in self.jobs("ignored")["jobs"]})
        self.triage("1", "restore")
        self.assertEqual(database.get_vacancy("1")["status"], "new")

    def test_sent_vacancy_cannot_be_triaged(self):
        self.assertEqual(self.triage("3", "reject").status_code, 400)
        self.assertEqual(database.get_vacancy("3")["status"], "applied")

    def test_unknown_action_and_vacancy(self):
        self.assertEqual(self.triage("1", "drop").status_code, 400)
        self.assertEqual(self.triage("404", "defer").status_code, 404)

    def test_open_url_allows_only_safe_schemes(self):
        with patch("src.api.routes.vacancies.webbrowser.open", return_value=True) as opened:
            self.assertEqual(self.client.post("/api/open-url", json={"url": "https://geekjob.ru/x"}).status_code, 200)
            self.assertEqual(self.client.post("/api/open-url", json={"url": "file:///etc/passwd"}).status_code, 400)
            self.assertEqual(self.client.post("/api/open-url", json={"url": "javascript:alert(1)"}).status_code, 400)
        opened.assert_called_once_with("https://geekjob.ru/x")

    def test_resume_dir_setting_and_md_export(self):
        folder = os.path.join(self.tmp.name, "сохранённые", "резюме")
        self.assertEqual(self.client.post("/api/system-settings", json={"resume_save_dir": folder}).status_code, 200)
        self.assertEqual(self.client.get("/api/system-settings").json()["resume_save_dir"], folder)
        with patch.object(database, "get_tailored_resume", return_value={"markdown": "# Резюме"}):
            out = self.client.post("/api/vacancies/1/tailored-resume/md").json()
        self.assertTrue(out["path"].startswith(folder))
        with open(out["path"], encoding="utf-8") as f:
            self.assertEqual(f.read(), "# Резюме")

    def test_resume_dir_validation_and_default(self):
        self.assertEqual(self.client.post("/api/system-settings", json={"resume_save_dir": "relative/path"}).status_code, 400)
        self.client.post("/api/system-settings", json={"resume_save_dir": ""})
        self.assertEqual(self.client.get("/api/system-settings").json()["resume_save_dir"],
                         os.path.join(os.path.expanduser("~"), "Downloads"))

    def test_jobs_api_recomputes_stale_can_apply(self):
        database.save_vacancy("hirify_9", "ML", "Acme", "new", match_score=80, source="hirify",
                              contacts=json.dumps({"can_apply": False, "can_apply_directly": True}))
        with patch("src.api.routes.vacancies.get_platform", return_value="hirify"):
            jobs = self.jobs("all")["jobs"]
        self.assertTrue(json.loads(next(j for j in jobs if j["id"] == "hirify_9")["contacts"])["can_apply"])


if __name__ == "__main__":
    unittest.main()
