"""Reading subsets and mixed subjective exercises against a disposable copy of the exam seed."""
import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import unittest

from test_backend_regressions import SOURCE_DB, WORK_PATH, asgi_request, db


class ReadingPassages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original_db = db.DB_PATH
        db.DB_PATH = WORK_PATH / "passages.sqlite3"
        source = Path(os.environ.get("CET_TEST_SEED", SOURCE_DB)).resolve()
        with closing(sqlite3.connect(source.as_uri()+"?mode=ro", uri=True)) as original:
            with closing(sqlite3.connect(db.DB_PATH)) as dest:
                original.backup(dest)
        db.init_db()

    @classmethod
    def tearDownClass(cls):
        db.DB_PATH = cls.original_db

    def call(self, method, path, body=None, status=200):
        actual, _, content = asyncio.run(asgi_request(method, path, body))
        self.assertEqual(status, actual, content)
        return json.loads(content)

    def test_real_paper_groups_resume_grade_and_reopen(self):
        cases = (("1998-kaoyan-historical", "text_5", [27,28,29,30], 5),
                 ("2024-kaoyan-1", "text_2", [26,27,28,29,30], 5),
                 ("2024-kaoyan-2", "text_3", [31,32,33,34,35], 1))
        for key, passage, numbers, translations in cases:
            with self.subTest(key=key):
                payload = {"paper_key": key, "sections": ["reading1","translation"], "reading_groups": [passage]}
                sid = self.call("POST", "/api/sessions/section-test", payload)["session_id"]
                self.assertEqual(sid, self.call("POST", "/api/sessions/section-test", payload)["session_id"])
                path = f"/api/sessions/{sid}"
                state = self.call("GET", path)
                self.assertEqual(set(state["sections"]["reading1"]), {passage})
                qs = state["questions"]
                self.assertEqual([q["q_no"] for q in qs if q["section"] == "reading1"], numbers)
                self.assertEqual(len(qs), len(numbers) + translations)
                reader = next(q for q in qs if q["section"] == "reading1")
                subject = next(q for q in qs if q["section"] == "translation")
                with closing(db.connect()) as conn:
                    key_answer = conn.execute("SELECT answer FROM questions WHERE uid=?", (reader["uid"],)).fetchone()[0]
                self.call("PUT", path, {"answers": {reader["uid"]: key_answer, subject["uid"]: "我的译文"}})
                result = self.call("POST", path+"/submit")["result"]
                self.assertEqual(result["correct"], 1)
                self.assertEqual(result["unanswered"], len(numbers)-1)
                self.assertEqual(result["detail"][subject["uid"]], {"kind":"subjective","text":"我的译文"})
                self.assertNotIn("score", result)
                self.assertIn(sid, [h["id"] for h in self.call("GET", "/api/history")["history"]])
                again = self.call("POST", "/api/sessions/section-test", payload)
                self.assertNotEqual(again["session_id"], sid)
                self.assertEqual(self.call("GET", path)["session"]["result"], result)

    def test_invalid_or_empty_groups_never_expand_into_a_full_section(self):
        endpoint = "/api/sessions/section-test"
        body = {"paper_key":"2024-kaoyan-1","sections":["reading1"]}
        self.call("POST", endpoint, {**body,"reading_groups":["text_5"]}, 400)
        self.call("POST", endpoint, {**body,"reading_groups":[]}, 422)
        self.call("POST", endpoint, {**body,"sections":["writing"],"reading_groups":["text_1"]}, 400)
        sid = self.call("POST", endpoint, body)["session_id"]
        self.assertEqual(len(self.call("GET", f"/api/sessions/{sid}")["questions"]), 20)

    def test_strict_passage_does_not_reveal_before_submission(self):
        body = {"paper_key":"2024-kaoyan-1","sections":["reading1"],"reading_groups":["text_1"],"strict_minutes":10}
        sid = self.call("POST", "/api/sessions/section-test", body)["session_id"]
        path = f"/api/sessions/{sid}"
        state = self.call("GET", path)
        self.assertEqual(state["session"]["strict_test"]["limit_sec"], 600)
        self.assertEqual(set(state["sections"]["reading1"]), {"text_1"})
        self.call("POST", path+"/reveal", {"uid":state["questions"][0]["uid"]}, 409)


if __name__ == "__main__":
    unittest.main()
