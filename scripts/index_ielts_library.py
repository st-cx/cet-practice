"""Build a private index for personally supplied Cambridge books, audio and an optional IELTS engine."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

import pymupdf


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def readable_audio(path):
    if path.stat().st_size < 16000:
        return False
    if not shutil.which("ffprobe"):
        return False
    try:
        result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                 "stream=codec_name:format=duration", "-of", "json", str(path)],
                                capture_output=True, timeout=18, check=True)
        info = json.loads(result.stdout)
        return bool(info["streams"][0]["codec_name"]) and float(info["format"]["duration"]) > 60
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        return False


def browser_audio(path, output):
    if path.suffix.lower() != ".wma" or not shutil.which("ffmpeg"):
        return path
    folder = output / "media"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (digest(path) + ".m4a")
    if target.exists() and readable_audio(target):
        return target
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".m4a", delete=False) as handle:
        temp = Path(handle.name)
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(path), "-vn", "-c:a", "aac",
                        "-b:a", "64k", "-movflags", "+faststart", str(temp)], check=True, timeout=120)
        if readable_audio(temp):
            temp.replace(target)
            return target
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        temp.unlink(missing_ok=True)
    return path


def build(books, engine, layouts, audio_directory, output):
    catalog = read(engine / "materials_catalog.json") if engine else {"materials": [], "assets": {}}
    audit = read(engine / "material_audit.json") if engine else {}
    checked_books = {s["book"]: s["sha256"] for s in audit.get("sources", [])}
    checked_audio = {a["asset"]: a for a in audit.get("audio_checks", [])}
    materials = {m["id"]: m for m in catalog["materials"]}
    files, volumes = {}, []
    tracks = {}
    for path in audio_directory.rglob("*"):
        match = re.fullmatch(r"IELTS\s*0*(\d+)[-_ ]+Test\s*(\d+)[-_ ]+(?:Part|Section)\s*(\d+)", path.stem, re.I)
        if match and path.is_file() and path.suffix.lower() in {".mp3", ".m4a", ".wma", ".wav", ".ogg"}:
            key = tuple(map(int, match.groups()))
            tracks.setdefault(key, []).append(path)
    with ThreadPoolExecutor(4) as pool:
        candidates = [v[0] for v in tracks.values() if len(v) == 1]
        playable = dict(zip(candidates, pool.map(readable_audio, candidates)))

    def register(key, path):
        path = path.resolve()
        for label, root in (("books", books), ("engine", engine), ("audio", audio_directory), ("cache", output / "media")):
            if root and path.is_relative_to(root) and path.is_file():
                files[key] = {"root": label, "path": path.relative_to(root).as_posix()}
                return key
        raise ValueError(f"资料位于配置目录之外或已移走: {path.name}")

    def exam_assets(material, pdf, page_count):
        sections, pages = material["sections"], {}
        if not material["verified"] or not {"listening", "reading", "w1", "w2", "speaking"} <= sections.keys():
            return None
        for key in ("listening", "reading", "w1", "w2", "speaking"):
            section = sections[key]
            asset = catalog["assets"][section["question_asset"]]
            nums = asset["pages"]
            if not section["verified"] or Path(asset["path"]).resolve() != pdf or not nums or not all(1 <= n <= page_count for n in nums):
                return None
            pages[key] = nums[0]
            if key in {"listening", "reading"}:
                answer = catalog["assets"][section["answer_asset"]]
                if len(section["answers"]) != 40 or Path(answer["path"]).resolve() != pdf or not all(1 <= n <= page_count for n in answer["pages"]):
                    return None
                pages[key + "_key"] = answer["pages"][0]
        listening = sections["listening"]
        transcript = catalog["assets"][listening["transcript_asset"]]
        if not transcript["pages"] or Path(transcript["path"]).resolve() != pdf or not all(1 <= n <= page_count for n in transcript["pages"]):
            return None
        pages["transcript"] = transcript["pages"][0]
        parts = []
        for i, aid in enumerate(listening["audio_assets"], 1):
            entry = catalog["assets"][aid]
            record = checked_audio.get(aid, {})
            path = (engine / entry["path"]).resolve()
            if (entry["part"] != i or not record.get("excerpt_identity_verified") or not path.is_file()
                    or path.stat().st_size != record.get("bytes")):
                return None
            parts.append(register(aid, path))
        return (pages, parts) if len(parts) == 4 else None

    for pdf in sorted(books.glob("*.pdf")):
        match = re.fullmatch(r"Cambridge[_ -]IELTS[_ -]0*(\d+)", pdf.stem, re.I)
        if not match:
            continue
        book = int(match[1])
        sha = digest(pdf)
        with pymupdf.open(pdf) as doc:
            page_count = len(doc)
        layout = layouts.get(sha, {})
        volume_id = "book-" + str(book)
        volume = {"book": book, "file": register(volume_id, pdf), "pages": page_count, "tests": [],
                  "note": layout.get("note", ""), "audio": []}
        numbers = sorted({n for b, n, _ in tracks if b == book} | {m["test"] for m in materials.values() if m["book"] == book}
                         | {int(n) for n in layout.get("tests", {})})
        for number in numbers:
            mid = f"cambridge-{book:02}-test-{number}"
            parts = []
            for part in range(1, 5):
                entries = tracks.get((book, number, part), [])
                if len(entries) == 1:
                    path = browser_audio(entries[0], output) if playable[entries[0]] else entries[0]
                    key = register(f"{mid}-part-{part}", path)
                    parts.append({"part": part, "id": key, "format": path.suffix[1:].lower(),
                                  "probed": playable[entries[0]]})
            material = materials.get(mid)
            checked = exam_assets(material, pdf.resolve(), page_count) if material and checked_books.get(book) == sha else None
            if checked:
                pages, audio_ids = checked
                parts = [{"part": i, "id": key, "format": Path(files[key]["path"]).suffix[1:], "probed": True}
                         for i, key in enumerate(audio_ids, 1)]
                volume["tests"].append({"id": mid, "test": number, "type": "graded", "role": material["role"], "sections": pages})
            elif str(number) in layout.get("tests", {}):
                names = ["listening", "reading", "w1", "w2", "speaking", "listening_key", "reading_key"]
                values = layout["tests"][str(number)]
                if not (len(names) == len(values) and values == sorted(values) and all(0 < n <= page_count for n in values)):
                    raise ValueError(f"页码索引无效: {mid}")
                complete_audio = len(parts) == 4 and all(p["probed"] for p in parts)
                volume["tests"].append({"id": mid, "test": number, "type": "paper" if complete_audio else "pages",
                                        "role": "training", "sections": dict(zip(names, values))})
            if parts:
                volume["audio"].append({"test": number, "parts": parts})
        volumes.append(volume)
    return {"books": volumes, "files": files}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--books", type=Path, required=True)
    p.add_argument("--audio", type=Path, help="Default: the 音频 subfolder of --books")
    p.add_argument("--engine", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    result = build(args.books.resolve(), args.engine and args.engine.resolve(),
                   read(Path(__file__).with_name("ielts_page_index.json")), (args.audio or args.books / "音频").resolve(),
                   args.output.resolve())
    args.output.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=args.output, mode="w", encoding="utf-8", delete=False) as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(args.output / "library.json")
    print("Books:", len(result["books"]), "sets:", {kind: sum(t["type"] == kind for b in result["books"] for t in b["tests"])
          for kind in ("graded", "paper", "pages")}, "assets:", len(result["files"]))
