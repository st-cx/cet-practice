import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from hashlib import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import refresh_ielts
import ielts_reading_review as reading
import index_ielts_reading as indexing


class ReadingEvidence(unittest.TestCase):
    def test_all_reviewed_questions_have_bounded_regions_and_distinct_teaching_notes(self):
        books = json.loads((indexing.SCRIPTS/"ielts_reading_map.json").read_text("utf8"))["books"]
        directory = indexing.SCRIPTS/"ielts_reading_notes"
        reasons, traps = set(), set()
        for book in (9,14,18):
            for test in range(1,5):
                mid = f"cambridge-{book:02}-test-{test}"
                notes = json.loads((directory/(mid+".json")).read_text("utf8"))
                self.assertIn(notes["pdf_sha256"], books)
                self.assertEqual(set(notes["questions"]), set(map(str,range(1,41))))
                for n, note in notes["questions"].items():
                    with self.subTest(material=mid, number=n):
                        self.assertTrue(note["refs"])
                        self.assertTrue(note["reason"] and note["trap"])
                        self.assertNotIn(note["reason"], reasons)
                        self.assertNotIn(note["trap"], traps)
                        reasons.add(note["reason"])
                        traps.add(note["trap"])
                        for ref in note["refs"]:
                            loc = notes["locations"][ref]
                            self.assertRegex(loc["fingerprint"], r"^[0-9a-f]{24}$")
                            self.assertTrue(loc["boxes"])
                            for left,top,right,bottom in loc["boxes"]:
                                self.assertTrue(0 <= left < right <= 1 and 0 <= top < bottom <= 1)
        self.assertEqual(len(reasons), 480)

    def test_changed_ocr_uses_verified_rectangles_in_the_correct_column(self):
        left = {"t":"the measured effect","b":[.10,.25,.40,.28]}
        right = {"t":"unrelated column","b":[.55,.25,.9,.28]}
        spec = {"fingerprint":indexing.text_signature([left]),"boxes":[left["b"]]}
        pages = {"7":[left,right]}
        self.assertEqual(indexing.evidence("7:1",spec,pages)["quote"], left["t"])
        pages["7"] = [right, {**left,"t":"the measur ed effect"}]
        result = indexing.evidence("7:1",spec,pages)
        self.assertEqual(result["quote"], "the measur ed effect")
        self.assertEqual(result["boxes"], [left["b"]])

    def test_a_different_pdf_cannot_inherit_page_highlights(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            file = root/"book.pdf"
            file.write_bytes(b"first edition")
            store = Mock(root=root)
            store.asset.return_value = ({},file)
            mid = "cambridge-09-test-1"
            directory = root/"assets/reading-evidence"
            directory.mkdir(parents=True)
            data = {"material":mid,"sha256":sha256(file.read_bytes()).hexdigest(),"questions":{}}
            (directory/(mid+".json")).write_text(json.dumps(data),encoding="utf8")
            self.assertEqual(reading.read_edition(store,mid,{"question_asset":"pdf"}), data)
            file.write_bytes(b"different edition")
            self.assertEqual(reading.read_edition(store,mid,{"question_asset":"pdf"}), {})

    def test_same_paper_remains_closed_until_the_whole_round_finishes(self):
        first = {"material_id":"a", "cycle_id":"整卷 A", "status":"submitted","task":"reading","id":"r"}
        other = {**first,"material_id":"b","cycle_id":"分项","id":"b"}
        records = [first,other]
        reviews = [{"attempt_id":"r"},{"attempt_id":"b"}]
        bootstrap = lambda: reading.visible_reviews({"attempts":records,"reviews":reviews.copy()})["reviews"]
        self.assertEqual(bootstrap(), [reviews[1]])
        records.extend({**first,"task":task,"id":task} for task in ("listening","w1","w2","speaking"))
        self.assertEqual(bootstrap(), reviews)
        records.append({**first,"id":"retake","cycle_id":"","mode":"exam","status":"draft"})
        self.assertEqual(bootstrap(), [reviews[1]])

    def test_judgment_and_word_limit_follow_the_actual_submission(self):
        self.assertIn("NOT GIVEN", reading.diagnosis({"accepted":["NOT GIVEN"],"answer":"FALSE"}))
        self.assertIn("超过", reading.diagnosis({"accepted":["a"],"answer":"a b","reason":"超过题目字数限制"}))
        self.assertIn("为空", reading.diagnosis({"accepted":["TRUE"],"answer":""}))


class SourceUpdates(unittest.TestCase):
    def test_shared_file_survives_failed_refresh_and_is_repaired_if_lost(self):
        url = "https://ielts.org/ielts-example.pdf"
        pdf = b"%PDF-1.7\nexample\n%%EOF"
        page = f'<html>IELTS <a href="{url}">Sample</a></html>'.encode()
        state = {"offline": False}

        def get(address, limit, cached=None):
            if state["offline"]:
                raise OSError("offline")
            if cached:
                return None, {}
            return (pdf if address == url else page), {"etag": '"fixture"'}

        with tempfile.TemporaryDirectory() as scratch, patch.object(refresh_ielts, "fetch", get):
            root = Path(scratch)
            get_index = lambda: json.loads((root / "official.json").read_text(encoding="utf8"))
            self.assertEqual(refresh_ielts.sync(root), 0)
            item, = get_index()["items"]
            self.assertEqual(len(item["sources"]), len(refresh_ielts.SOURCES))
            digest = item["sha256"]
            self.assertEqual(refresh_ielts.sync(root), 0)
            state["offline"] = True
            self.assertEqual(refresh_ielts.sync(root), 1)
            self.assertEqual(get_index()["items"][0]["sha256"], digest)
            path = root / "files" / (digest + ".pdf")
            self.assertEqual(path.read_bytes(), pdf)
            path.write_bytes(b"x" * len(pdf))
            state["offline"] = False
            self.assertEqual(refresh_ielts.sync(root), 0)
            self.assertEqual(path.read_bytes(), pdf)

    def test_only_publisher_files_and_valid_file_bodies_enter_the_cache(self):
        parser = refresh_ielts.Links("https://ielts.org/preparation")
        parser.feed('<a href="/cdn/ielts-a.pdf">Paper</a><a href="https://elsewhere.example/ielts-copy.zip">Copy</a>')
        self.assertEqual(parser.links, {"https://ielts.org/cdn/ielts-a.pdf": "Paper"})
        with self.assertRaises(ValueError): refresh_ielts.validate(b"<html>download blocked</html>", ".pdf")


if __name__ == "__main__":
    unittest.main()
