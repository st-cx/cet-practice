import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import refresh_ielts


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
