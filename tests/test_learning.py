"""Regression coverage for real attempt history -> study queue -> timed retest."""
from datetime import date, timedelta
import json
from pathlib import Path
import sqlite3
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from app.learning import recall_step, study_state


class Learning(unittest.TestCase):
    def test_early_answers_do_not_skip_intervals(self):
        day = date(2026,2,20)
        step = recall_step(None,"wrong",False,day)
        self.assertEqual(step,(0,day))
        step = recall_step(step,"correct",False,day)
        self.assertEqual(step,(1,day+timedelta(days=1)))
        self.assertEqual(recall_step(step,"correct",False,day),step)
        step = recall_step(step,"correct",False,day+timedelta(days=1))
        self.assertEqual(step,(2,day+timedelta(days=4)))
        step = recall_step(step,"correct",False,day+timedelta(days=4))
        self.assertEqual(step,(3,day+timedelta(days=11)))
        self.assertEqual(recall_step(step,"correct",False,day+timedelta(days=11)),(4,None))
        self.assertEqual(recall_step(step,"correct",True,day+timedelta(days=5)),(0,day+timedelta(days=5)))

    def test_live_history_peeks_tracks_locks_and_unchanged_original_attempts(self):
        conn = sqlite3.connect(":memory:")
        self.addCleanup(conn.close)
        conn.row_factory = sqlite3.Row
        conn.executescript("""
          CREATE TABLE papers(id INTEGER PRIMARY KEY,paper_key,exam_type,year,month,set_no,audio_path);
          CREATE TABLE questions(id INTEGER PRIMARY KEY,uid,paper_id,section,group_key,answer,q_index);
          CREATE TABLE sessions(id INTEGER PRIMARY KEY,paper_id,mode,scope_json,strict_limit_sec,updated_at,started_at,
                                submitted_at,answers_json,revealed_uids,result_json,writing_revisions_json);
          INSERT INTO papers VALUES (1,'2025-kaoyan-1','kaoyan',2025,0,1,NULL),(2,'2025-kaoyan-2','kaoyan',2025,0,2,NULL);
          INSERT INTO questions VALUES (1,'r1',1,'reading1','p1','A',1),(2,'r2',1,'reading1','p1','A',2),
                 (3,'r3',1,'reading1','p2','B',3),(4,'essay',1,'writing','p3',NULL,1),(5,'en2',2,'reading1','p1','B',1);
        """)
        day = date(2026,2,20)
        record = {"r1":{"kind":"objective","verdict":"wrong"},"r2":{"kind":"objective","verdict":"correct"},
                  "essay":{"kind":"subjective","text":"draft one"}}
        conn.execute("INSERT INTO sessions VALUES(1,1,'full','[]',NULL,NULL,?,?, '{}',?,?,'{}')",
                     (str(day),str(day),json.dumps(["r2"]),json.dumps({"detail":record})))
        def state(track):
            return study_state(conn,"kaoyan",track,5,lambda _:False,day)
        result,tasks = state("one")
        self.assertEqual(set(tasks["recall"]),{"r1","r2"})
        self.assertEqual(tasks["transfer"],["r3"])
        self.assertEqual(result["week"][-1],{"day":str(day),"independent":1,"assisted":1})
        self.assertEqual(result["writing"]["uid"],"essay")
        other,other_tasks=state("two")
        self.assertEqual(other["due"],0)
        self.assertEqual(other_tasks["transfer"],["en2"])
        conn.execute("INSERT INTO sessions VALUES(2,1,'section_test','[]',60,NULL,?,NULL,'{}','[]',NULL,'{}')",(str(day),))
        locked,tasks=state("one")
        self.assertTrue(locked["active"]["strict"])
        self.assertEqual(tasks["recall"],[])
        self.assertIsNone(locked["writing"])
        self.assertEqual(tasks["transfer"],[])
        self.assertEqual(json.loads(conn.execute("SELECT result_json FROM sessions WHERE id=1").fetchone()[0])["detail"],record)


if __name__=="__main__":
    unittest.main()
