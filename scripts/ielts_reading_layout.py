"""Index positioned lines in a user's own Cambridge PDFs, including scanned pages."""
from concurrent.futures import ThreadPoolExecutor
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
    Path(stream.name).replace(path)


def positioned(texts, box, width, height):
    text = " ".join(" ".join(texts).split())
    if not text or "hujiang.com" in text or "沪江留学" in text or "本资料仅用于" in text or "打算申请出国留学" in text:
        return None
    if text.isdigit() and box[1] > height * .9:
        return None
    return {"t":text, "b":[round(max(0, min(1, x/d)),5) for x,d in zip(box,(width,height,width,height))]}


def lines_on_page(job):
    import pymupdf
    path, number, ocr = job
    with pymupdf.open(path) as pdf:
        page = pdf[number-1]
        sample = page.get_text(sort=True)
        prose = sum(bool(re.search(r"(?:[A-Za-z]+[ ,.-]{1,3}){5}", line)) for line in sample.splitlines())
        if prose >= 3:
            lines = []
            for block in page.get_text("dict", sort=True, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                for line in block.get("lines", []):
                    item = positioned(["".join(span["text"] for span in line["spans"])], line["bbox"], page.rect.width, page.rect.height)
                    if item: lines.append(item)
            return number, lines
        if not ocr:
            raise ValueError(f"扫描页需要英文 OCR: {path.name} PDF {number}")
        image = page.get_pixmap(matrix=pymupdf.Matrix(1850/page.rect.width,1850/page.rect.width),colorspace=pymupdf.csGRAY)
    run = subprocess.run([ocr,"stdin","stdout","-l","eng","--psm","3","tsv"],input=image.tobytes("png"),stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE,check=True,timeout=90,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
    grouped={}
    for row in csv.DictReader(io.StringIO(run.stdout.decode("utf8",errors="replace")), delimiter="\t",quoting=csv.QUOTE_NONE):
        if row["level"] != "5" or not row["text"].strip(): continue
        key = (row["block_num"],row["par_num"],row["line_num"])
        x,y,w,h = (int(row[n]) for n in ("left","top","width","height"))
        grouped.setdefault(key,[]).append((row["text"],x,y,x+w,y+h))
    lines=[]
    for words in grouped.values():
        box=(min(w[1] for w in words),min(w[2] for w in words),max(w[3] for w in words),max(w[4] for w in words))
        item=positioned([w[0] for w in words],box,image.width,image.height)
        if item:lines.append(item)
    return number, lines


def extract(engine, cache, ocr=None):
    catalog=json.loads((engine/"materials_catalog.json").read_text("utf-8-sig"))
    fingerprints={}
    for material in catalog["materials"]:
        asset=catalog["assets"][material["sections"]["reading"]["question_asset"]]
        pdf=(engine/asset["path"]).resolve()
        if pdf not in fingerprints:fingerprints[pdf]=sha256(pdf.read_bytes()).hexdigest()
        dest=cache/(material["id"]+".json")
        old=json.loads(dest.read_text("utf8")) if dest.is_file() else {}
        if old.get("format")==1 and old.get("sha256")==fingerprints[pdf] and set(map(int,old["pages"]))==set(asset["pages"]): continue
        with ThreadPoolExecutor(4) as pool:
            pages=dict(pool.map(lines_on_page,[(pdf,n,ocr or shutil.which("tesseract")) for n in asset["pages"]]))
        write(dest,{"format":1,"sha256":fingerprints[pdf],"pages":pages})
        print(material["id"],len(pages),flush=True)
