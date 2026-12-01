"""Build per-question evidence from the reader's own PDFs and the reviewed location catalogue."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

from ielts_reading_layout import extract, write

SCRIPTS = Path(__file__).resolve().parent
# These three groups use TRUE/FALSE on the supplied question pages, YES/NO in the printed key.
MIXED_INSTRUCTIONS = {
    "cambridge-09-test-1": range(21, 27),
    "cambridge-09-test-2": range(32, 38),
    "cambridge-09-test-3": range(1, 9),
}


def text_signature(lines):
    words = re.findall(r"[a-z0-9]+", " ".join(line["t"] for line in lines).lower())
    return sha256(" ".join(words).encode()).hexdigest()[:24]


def key_signature(rows):
    values = [(r["number"], r["source_answer"], r.get("group", "")) for r in rows]
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def evidence(ref, spec, pages):
    page, first, last = re.fullmatch(r"(\d+):(\d+)(?:-(\d+))?", ref).groups()
    lines = pages[page]
    region = lines[int(first)-1:int(last or first)]
    # The page geometry was reviewed against this exact PDF. A different OCR version
    # may split a line or spell it differently. Do not substitute unrelated text.
    if text_signature(region) != spec["fingerprint"]:
        region = [line for line in lines if inside_region(line["b"], spec["boxes"])]
    return {"page":int(page), "quote":" ".join(line["t"] for line in region), "boxes":spec["boxes"]}


def inside_region(box, boxes):
    x, y = (box[0]+box[2])/2, (box[1]+box[3])/2
    return any(left <= x <= right and top <= y <= bottom for left,top,right,bottom in boxes)


def build(engine, cache, out, align_judgments=False):
    catalog_file = engine/"materials_catalog.json"
    before = catalog_file.read_bytes()
    catalog = json.loads(before.decode("utf-8-sig"))
    known = json.loads((SCRIPTS/"ielts_reading_map.json").read_text("utf8"))["books"]
    counts = {"papers":0, "questions":0, "references":0, "new_answer_forms":0}
    for material in catalog["materials"]:
        mid = material["id"]
        if not re.fullmatch(r"cambridge-\d+-test-\d+", mid):
            continue
        edition = SCRIPTS/"ielts_reading_notes"/(mid+".json")
        if not edition.is_file():
            continue
        notes = json.loads(edition.read_text("utf8"))
        local = json.loads((cache/(mid+".json")).read_text("utf8"))
        digest = local["sha256"]
        if notes["pdf_sha256"] != digest or digest not in known:
            raise ValueError(f"{mid} 的 PDF 版本与逐题校订版不同")
        section = material["sections"]["reading"]
        if key_signature(section["answers"]) != notes["key_sha256"]:
            raise ValueError(f"{mid} 的题号或答案来源与校订版不同")
        if set(notes["questions"]) != {str(n) for n in range(1, 41)}:
            raise ValueError(f"{mid} 需要完整的 40 题解析")
        physical = section["source_pages"]
        positions = local["pages"]
        texts = {str(p):" ".join(line["t"] for line in positions[str(p)]) for p in physical}
        starts = known[digest]["starts"][material["test"]-1]
        locations = {ref:evidence(ref,spec,positions) for ref,spec in notes["locations"].items()}
        questions = {}
        for q in section["answers"]:
            number = q["number"]
            no = str(number)
            passage = 0 if number <= 13 else 1 if number <= 26 else 2
            last = starts[passage+1]-1 if passage < 2 else physical[-1]
            if mid == "cambridge-09-test-4" and passage == 0:
                last += 1  # The end of passage one shares a page with the following section.
            pages = [p for p in physical if starts[passage] <= p <= last]
            note = notes["questions"][no]
            refs = [locations[ref] for ref in note["refs"]]
            if not refs or any(ref["page"] not in pages or not ref["boxes"] for ref in refs):
                raise ValueError(f"{mid} 第 {no} 题的依据超出本篇")
            item = {"passage":passage+1,"pages":pages,"anchor":{
                "kind":"checked","page":refs[0]["page"],"quote":refs[0]["quote"],
                "reason":note["reason"],"trap":note["trap"],"refs":refs}}
            if q.get("group"):
                item["group"] = q["group"]
                item["option"] = q["source_answer"]
            if number in MIXED_INSTRUCTIONS.get(mid, ()):
                item["format_note"] = "本地题面使用 TRUE / FALSE，书末答案使用 YES / NO。两处的肯定、否定分别对应，NOT GIVEN 相同。"
                alternate = {"YES":"TRUE","NO":"FALSE"}.get(q["source_answer"])
                if align_judgments and alternate and alternate not in q["accepted"]:
                    q["accepted"].append(alternate)
                    counts["new_answer_forms"] += 1
            questions[no] = item
            counts["references"] += len(refs)
        write(out/(mid+".json"), {"format":2,"material":mid,"sha256":digest,"texts":texts,"questions":questions})
        counts["papers"] += 1
        counts["questions"] += len(questions)
    if counts["new_answer_forms"]:
        if catalog_file.read_bytes() != before:
            raise RuntimeError("判分目录在生成期间已更新，请重新运行")
        backup = catalog_file.with_name(catalog_file.name+".before-reading-formats")
        if not backup.exists():
            with backup.open("xb") as handle:
                handle.write(before)
        write(catalog_file, catalog)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", required=True, type=Path)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--tesseract", default=shutil.which("tesseract"))
    parser.add_argument("--align-judgments", action="store_true", help="同时校准本地题面与书末答案格式不同的三组新作答")
    args = parser.parse_args()
    if args.align_judgments and not args.output:
        parser.error("--align-judgments 需要同时指定 --output")
    extract(args.engine, args.cache, args.tesseract)
    if args.output:
        print(build(args.engine, args.cache, args.output, args.align_judgments))
