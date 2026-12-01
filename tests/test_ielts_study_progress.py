import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ielts_study_progress import summarize


def work(id_, paper, task, status="submitted", **fields):
    return {"id":id_, "material_id":paper, "task":task, "status":status, **fields}


class StudyContinuity(unittest.TestCase):
    def test_shared_round_targets_the_missing_task_and_hides_previous_results(self):
        attempts = [work("old", "A", "reading"), work("draft", "A", "w1", "draft", content="private text")]
        round_id = "整卷 A / round-id"
        attempts.extend(work(task, "A", task, cycle_id=round_id) for task in ("listening","reading"))
        data = summarize(attempts, [{"id":"r","attempt_id":"old"}], set(), {}, "2026-12-01")
        self.assertEqual(data["locked_papers"], ["A"])
        self.assertEqual(data["recent"], [])
        self.assertEqual(data["reviews"], [])
        pending = next(r for r in data["drafts"] if r["action"]=="round")
        self.assertEqual((pending["task"],pending["done"]), ("w1",2))
        self.assertNotIn("private text", str(data))
        attempts.extend(work(task,"A",task,cycle_id=round_id) for task in ("w1","w2","speaking"))
        complete = summarize(attempts, [], set(), {}, "2026-12-01")
        self.assertFalse(complete["locked_papers"])
        self.assertEqual([r["action"] for r in complete["drafts"]], ["draft"])

    def test_exam_draft_locks_only_its_paper_and_reports_factual_progress(self):
        attempts = [
            work("1","a","reading", "draft",mode="diagnostic",answers={"1":"X","2":""}),
            work("2","a","listening"),
            work("3","b","speaking",recording_id="recording",status="draft"),
            work("4","b","reading",grading={"raw_score":0,"total":40,"details":["private answer"]}),
            work("5","b","w2",content="private essay"),
        ]
        reviews = [{"id":"later", "attempt_id":"4", "due_date":"2026-12-03", "evidence":"private evidence"},
                   {"id":"first", "attempt_id":"5", "due_date":"2026-12-01"},
                   {"id":"hidden", "attempt_id":"2"}, {"id":"done","attempt_id":"4","status":"transfer_verified"}]
        result = summarize(attempts, reviews, {"5"}, {"b":"Book B"}, "2026-12-01")
        self.assertEqual(result["drafts"][0]["answered"],1)
        self.assertTrue(result["drafts"][1]["recorded"])
        self.assertEqual([r["action"] for r in result["recent"]], ["result","feedback"])
        self.assertEqual(result["recent"][0]["score"],0)
        self.assertTrue(result["recent"][1]["feedback"])
        self.assertEqual([r["id"] for r in result["reviews"]], ["first","later"])
        self.assertNotIn("private", str(result))
        self.assertFalse(summarize([],[],set(),{},"2026-12-01")["recent"])


if __name__=="__main__":
    unittest.main()
