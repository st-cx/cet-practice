"""Exercise revision saves and backup merges without a real student's database."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest

from test_backend_regressions import asgi_request, db, WORK_PATH


class WritingRevisionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=WORK_PATH)
        self.addCleanup(directory.cleanup)
        db.DB_PATH = Path(directory.name) / "revision.sqlite3"
        db.init_db()
        with closing(db.connect()) as conn:
            for pid, (paper, exam) in enumerate([("cet4-2024-12-1","cet4"),("2024-12-1","cet6"),
                                                  ("2024-kaoyan-1","kaoyan"),("2024-kaoyan-2","kaoyan")], 1):
                conn.execute("INSERT INTO papers(id,paper_key,year,month,set_no,exam_type,has_writing,has_translation) "
                             "VALUES(?,?,2024,12,1,?,1,1)", (pid,paper,exam))
                for n, kind, group in ((46,"translation","main"),(51,"essay","part_a"),(52,"essay","part_b")):
                    section = "writing" if kind=="essay" else kind
                    uid = f"{paper}:{section}:{n}"
                    conn.execute("INSERT INTO questions(uid,paper_id,paper_key,section,q_no,q_index,qtype,group_key,stem,answer) "
                                 "VALUES(?,?,?,?,?,?,?,?,?,?)", (uid,pid,paper,section,n,n,kind,group,f"Prompt {n}",
                                                               "sentence reference" if pid==3 and n==46 else None))
                    content = {"prompt":f"Prompt {n}", "source_paragraphs":[{"text":"(46) Original sentence." if pid==3 else "One paragraph."}],
                               "reference_translation":"Whole passage translation" if kind=="translation" else "",
                               "model_essay":f"Model {n}" if kind=="essay" else ""}
                    conn.execute("INSERT INTO section_materials(paper_id,section,group_key,content_json) VALUES(?,?,?,?)",
                                 (pid,section,group,json.dumps(content)))
            conn.commit()

    def request(self, method, path, body=None, expected=200):
        code, _, raw = asyncio.run(asgi_request(method,path,body))
        self.assertEqual(code, expected, raw[:400])
        return json.loads(raw)

    def attempt(self,paper,n,submit=True):
        uid = f"{paper}:{'translation' if n==46 else 'writing'}:{n}"
        sid = self.request("POST","/api/sessions/redo",{"uids":[uid]})["session_id"]
        path = f"/api/sessions/{sid}"
        self.request("PUT",path,{"answers":{uid:"My first version."}})
        if submit:self.request("POST",path+"/submit")
        return sid,uid,path+"/writing-revision/"+uid

    def test_corresponding_reference_for_cet_and_both_kaoyan_papers(self):
        for paper,n,reference in (("cet4-2024-12-1",52,"Model 52"),("2024-12-1",51,"Model 51"),
                                   ("2024-kaoyan-1",46,"sentence reference"),("2024-kaoyan-1",52,"Model 52"),
                                   ("2024-kaoyan-2",46,"Whole passage translation")):
            with self.subTest(paper=paper,n=n):
                _,_,path=self.attempt(paper,n)
                data=self.request("GET",path)
                self.assertEqual(data["original"],"My first version.")
                self.assertEqual(data["reference"],reference)
                self.assertIsNone(data["saved"])

    def test_persistence_optimistic_edits_restore_and_current_paper_lock(self):
        paper="cet4-2024-12-1"
        sid,uid,path=self.attempt(paper,52,submit=False)
        self.request("GET",path,expected=409)
        self.request("POST",f"/api/sessions/{sid}/submit")
        comparison=self.request("GET",path)
        body={"session_key":comparison["session_key"],"text":"Revised example.","reason":"Add evidence."}
        first=self.request("PUT",path,body)
        self.assertEqual(self.request("PUT",path,body),first)
        earlier=self.request("GET","/api/backup/export")
        self.request("PUT",path,{**body,"text":"Another edit."},expected=409)
        second=self.request("PUT",path,{**body,"text":"Another edit.","expected_at":first["updated_at"]})
        self.request("POST","/api/backup/import?merge=true",{"data":earlier})
        self.assertEqual(self.request("GET",path)["saved"],second)
        self.assertEqual(self.request("GET",path)["original"],"My first version.")
        self.request("POST","/api/backup/import?merge=false",{"data":earlier})
        self.assertEqual(self.request("GET",path)["saved"],first)
        old=self.request("GET","/api/backup/export")
        for row in old["sessions"]:row.pop("writing_revisions_json", None)
        self.request("POST","/api/backup/import?merge=true",{"data":old})
        self.assertEqual(self.request("GET",path)["saved"],first)
        self.request("GET",path.replace(uid,paper+":writing:51"),expected=404)
        strict=self.request("POST","/api/sessions/section-test",{"paper_key":paper,"sections":["writing"],"strict_minutes":3})
        self.request("GET",path,expected=409);self.request("PUT",path,body,expected=409)
        self.request("POST",f"/api/sessions/{strict['session_id']}/submit")
        self.assertEqual(self.request("GET",path)["saved"],first)
        self.request("POST","/api/backup/import?merge=false",{"data":old})
        self.assertIsNone(self.request("GET",path)["saved"])

    def test_history_protects_shared_answers_and_keeps_disjoint_scopes_accessible(self):
        paper = "2024-kaoyan-1"
        uids = [f"{paper}:reading1:{n}" for n in (21, 26)]
        with closing(db.connect()) as conn:
            for uid, n, group in zip(uids, (21, 26), ("text_1", "text_2")):
                conn.execute("INSERT INTO questions(uid,paper_id,paper_key,section,q_no,q_index,qtype,group_key,stem,answer) "
                             "VALUES(?,3,?,'reading1',?,?,'choice',?,'Question','A')", (uid,paper,n,n,group))
                conn.execute("INSERT INTO section_materials(paper_id,section,group_key,content_json) VALUES(3,'reading1',?,?)",
                             (group,json.dumps({"passage": group})))
            conn.commit()
        def redo(scope):
            sid = self.request("POST","/api/sessions/redo",{"uids": scope})["session_id"]
            url = f"/api/sessions/{sid}"
            self.request("POST", url + "/submit")
            return url
        both = redo(["2024-kaoyan-2:writing:51", uids[0]])
        adjacent = redo([uids[1]])
        elsewhere = redo(["2024-12-1:writing:51"])
        strict = self.request("POST","/api/sessions/section-test",{"paper_key":paper,"sections":["reading1"],
                               "reading_groups":["text_1"],"strict_minutes":3})
        active = f"/api/sessions/{strict['session_id']}"
        self.assertNotIn("answer", self.request("GET",active)["questions"][0])
        for method, suffix in (("GET",""),("GET","/result"),("POST","/submit")):
            self.request(method,both+suffix,expected=409)
            self.request(method,adjacent+suffix)
            self.request(method,elsewhere+suffix)
        clean = self.request("GET",adjacent)
        self.assertNotIn("text_1", clean["sections"]["reading1"])
        self.assertIn("text_2", clean["sections"]["reading1"])
        self.assertNotIn(paper, clean.get("pdfs_by_paper", {}))
        self.request("POST",active+"/submit")
        for url in (active, both):
            self.request("GET",url)
            self.assertEqual(self.request("GET",url+"/result")["detail"][uids[0]]["answer"], "A")


if __name__=="__main__":
    unittest.main()
