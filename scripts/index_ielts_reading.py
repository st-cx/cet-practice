"""Index text from personally supplied IELTS reading pages. Scanned pages use local English OCR."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import pymupdf


def page_text(job):
    path, page, ocr = job
    with pymupdf.open(path) as doc:
        p = doc[page - 1]
        raw = p.get_text(sort=True)
        ordinary_lines=sum(bool(re.search(r"(?:[A-Za-z]+[ ,.-]{1,3}){5}",line)) for line in raw.splitlines())
        if ordinary_lines >= 3:
            return page, raw
        if not ocr:
            return page, ""
        pix = p.get_pixmap(matrix=pymupdf.Matrix(1850/p.rect.width,1850/p.rect.width), colorspace=pymupdf.csGRAY)
    result = subprocess.run([ocr, "stdin", "stdout", "-l", "eng", "--psm", "3"], input=pix.tobytes("png"),
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=55,
                            env={**os.environ, "OMP_THREAD_LIMIT":"1"})
    return page, result.stdout.decode("utf-8", errors="replace")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as f:
        json.dump(data,f,ensure_ascii=False)
    Path(f.name).replace(path)


def extract(engine, cache, ocr):
    catalog=json.loads((engine/"materials_catalog.json").read_text("utf-8-sig"))
    digests={}
    for m in catalog["materials"]:
        asset=catalog["assets"][m["sections"]["reading"]["question_asset"]]
        pdf=(engine/asset["path"]).resolve()
        if pdf not in digests: digests[pdf]=sha256(pdf.read_bytes()).hexdigest()
        dest=cache/(m["id"]+".json")
        old=json.loads(dest.read_text("utf8")) if dest.is_file() else {}
        if old.get("sha256")==digests[pdf] and old.get("extraction")==2 and (old.get("ocr") or not ocr):continue
        with ThreadPoolExecutor(4) as pool:
            text=dict(pool.map(page_text,[(pdf,n,ocr) for n in asset["pages"]]))
        write(dest,{"sha256":digests[pdf],"pages":text,"extraction":2,"ocr":bool(ocr)})


def clean(text):
    lines=[]
    for line in text.splitlines():
        line=line.strip()
        if not line or "hujiang.com" in line.lower() or re.search(r"[\u4e00-\u9fff]{3}",line) or line.isdigit(): continue
        lines.append(" ".join(line.split()))
    return "\n".join(lines)


def sentence(text,start,end):
    left=list(re.finditer(r"[.!?][\"’”']?\s+",text[:start]))
    right=re.search(r"[.!?](?=\s|$)",text[end:])
    return text[left[-1].end() if left else 0:end+right.end() if right else len(text)].strip()


def checked_anchor(text,info):
    spans=list(re.finditer(r"[a-z0-9]+",text,re.I|re.ASCII))
    n=info["words"]
    matches=[]
    for i in range(len(spans)-n+1):
        key=" ".join(m[0].lower() for m in spans[i:i+n])
        if sha256(key.encode()).hexdigest()[:24]==info["fingerprint"]:
            matches.append(sentence(text,spans[i].start(),spans[i+n-1].end()))
    if len(matches)==1: return {"page":info["page"],"quote":matches[0],"reason":info["reason"],"kind":"checked"}
    return None


def build(engine,cache,out):
    maps=json.loads(Path(__file__).with_name("ielts_reading_map.json").read_text("utf8"))
    catalog=json.loads((engine/"materials_catalog.json").read_text("utf-8-sig"))
    counts={"questions":0,"checked":0,"clue":0}
    for material in catalog["materials"]:
        mid=material["id"]
        src=json.loads((cache/(mid+".json")).read_text("utf8"))
        layout=maps["books"].get(src["sha256"])
        if not layout: continue
        starts=layout["starts"][material["test"]-1]
        section=material["sections"]["reading"]
        physical=section["source_pages"]
        pages={str(p):clean(src["pages"][str(p)]) for p in physical}
        questions={}
        for q in section["answers"]:
            no=q["number"]; idx=0 if no<=13 else 1 if no<=26 else 2
            last=(starts[idx+1]-1) if idx<2 else physical[-1]
            if mid=="cambridge-09-test-4" and idx==0: last+=1
            span=list(range(starts[idx],last+1))
            item={"passage":idx+1,"pages":span,"anchor":None}
            info=maps["reviewed"].get(mid,{}).get(str(no))
            if info:
                item["anchor"]=checked_anchor(" ".join(pages[str(info["page"])].split()),info)
                if not item["anchor"]: raise ValueError(f"原文摘句与已核对版本不一致: {mid} {no}")
            elif q["type"]=="completion":
                words=q.get("accepted") or q.get("answers") or []
                hits=set()
                for page in span:
                    raw=pages[str(page)]
                    # Stop before exercises on a mixed page. Later question pages can contain text copied from the passage.
                    if page>span[0]+1: break
                    raw=re.split(r"(?im)^Questions?\s+\d+\s*[-~—–]\s*\d+\b",raw)[0]
                    body=" ".join(raw.split())
                    for word in words:
                        if not re.fullmatch(r"[A-Za-z][A-Za-z '-]{2,45}",word): continue
                        for m in re.finditer(r"(?<!\w)"+re.escape(word)+r"(?!\w)",body,re.I):
                            excerpt=sentence(body,m.start(),m.end())
                            if 15 < len(excerpt)<650: hits.add((page,excerpt))
                if len(hits)==1:
                    page,excerpt=hits.pop()
                    item["anchor"]={"page":page,"quote":excerpt,"kind":"clue","reason":"此处含有参考答案用词。请核查题干的对象和限定条件。"}
            if item["anchor"]:counts[item["anchor"]["kind"]]+=1
            counts["questions"]+=1;questions[str(no)]=item
        write(out/(mid+".json"),{"material":mid,"sha256":src["sha256"],"texts":pages,"questions":questions})
    print(counts)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine",required=True,type=Path)
    p.add_argument("--cache",required=True,type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--tesseract",default=shutil.which("tesseract"))
    args=p.parse_args()
    extract(args.engine,args.cache,args.tesseract)
    if args.output:build(args.engine,args.cache,args.output)
