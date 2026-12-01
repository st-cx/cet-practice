"""Ground a submitted reading mistake in its own passage and the options used when grading."""
from difflib import SequenceMatcher
from functools import lru_cache
import json
import re

SECTIONS = {"reading1", "reading2", "matching", "cloze"}
CAUSES = {
    "locate": ("定位段落错误", "先圈出题干的对象，在原文找出指向同一对象的句子。"),
    "paraphrase": ("没认出同义改写", "写下题干与原文中意思相同的两个表达。"),
    "scope": ("忽略限定或否定", "圈出双方的否定词、数量、范围和程度，再逐项核对。"),
    "logic": ("推断或逻辑关系错", "写出原文的因果、转折或比较关系，再检查选项能否推出。"),
    "vocab": ("词义或句法误读", "标出影响判断的词，拆出主语、谓语及修饰成分。"),
    "task": ("漏看题目要求", "核对题目问的是细节、主旨、作者态度还是词性。"),
    "time": ("时间或作答失误", "重新限时定位，并在交卷前核对题号与答案。"),
    "other": ("其他原因", "记录当时的判断及下次准备怎样验证。"),
}
WORD = re.compile(r"[a-zA-Z0-9]+")
TAG = re.compile(r"【([^】\n]{1,14})】")


def tokens(text):
    return [m[0].lower() for m in WORD.finditer(text)]


def sections(text):
    tags = list(TAG.finditer(text or ""))
    return {tag[1]: text[tag.end():tags[i+1].start() if i+1 < len(tags) else None].strip()
            for i, tag in enumerate(tags)}


def matches_answer(q, fields, answer):
    cited = re.match(r"\s*([A-O])(?:\b|[)）段])", fields.get("答案", ""))
    return answer == q["answer"] and (not cited or cited[1] == answer)


def source_blocks(question, material):
    content = json.loads(material["content_json"] or "{}") if material else {}
    labeled = content.get("source_paragraphs") or content.get("paragraphs")
    if isinstance(labeled, list) and labeled:
        return [{"label": str(p.get("label") or i+1), "text": p["text"].strip()} for i,p in enumerate(labeled)
                if isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip()]
    passage = content.get("passage2") if question["group_key"] == "passage2" and content.get("passage2") else content.get("passage")
    if not isinstance(passage, str): return []
    chunks = [s.strip() for s in re.split(r"\n\s*\n", passage) if s.strip()]
    return [{"label": str(i+1) if len(chunks)>1 else "", "text": s} for i,s in enumerate(chunks)]


def material_for(conn, q):
    rows = conn.execute("SELECT * FROM section_materials WHERE paper_id=? AND section=?", (q["paper_id"],q["section"])).fetchall()
    return next((m for m in rows if m["group_key"] == q["group_key"]), rows[0] if len(rows)==1 else None)


def anchor(blocks, i, start, end, kind):
    text = blocks[i]["text"]
    return {"block": i, "start": start, "end": end, "quote": text[start:end], "kind": kind}


def exact(blocks, text):
    text = text.strip()
    matches = [(i,m.start(),m.end()) for i,b in enumerate(blocks) for m in re.finditer(re.escape(text),b["text"])] if text else []
    return anchor(blocks,*matches[0],"自己选取的原文") if len(matches)==1 else None


def locate(q, blocks, fields, answer, current_key):
    if not blocks: return None
    if q["section"] == "cloze":
        blank = re.compile(r"(?:_+\s*\(\s*|\b_{1,})"+str(q["q_no"])+r"\s*\)?\s*_+")
        for i,b in enumerate(blocks):
            for match in blank.finditer(b["text"]):
                before = list(re.finditer(r"[.!?](?:[’”\x22']?)(?:\s+|$)", b["text"][:match.start()]))
                after = re.search(r"[.!?](?=\s|$)",b["text"][match.end():])
                return anchor(blocks,i,before[-1].end() if before else 0,match.end()+after.end() if after else len(b["text"]),"题号对应的原句")
    matched = [i for i,b in enumerate(blocks) if b["label"].upper() == str(answer or "").upper()] if q["section"]=="matching" else []
    references = [(fields.get("定位",""), "解析定位与原文相符")]
    key_notes = options(fields.get("选项","")).get(answer,"")
    for line in key_notes.splitlines():
        if "↔" in line:
            references.append((line.split("↔",1)[0], "正确项解析所引原文"))
    if "↔" in key_notes:
        references.append((key_notes.split("↔",1)[0], "正确项解析所引原文"))
    for cited,kind in references if current_key else []:
        if not cited: continue
        candidates = [t.strip() for t in re.split(r"[\u3400-\u9fff\n…]|\.{3,}|(?<=[.!?])\s+(?=[A-Z])", cited) if len(tokens(t)) >= 4]
        best = []
        for fragment in candidates:
            words = tokens(fragment)
            for i in matched or range(len(blocks)):
                spans = list(WORD.finditer(blocks[i]["text"]))
                hay = [m[0].lower() for m in spans]
                m = SequenceMatcher(None, words, hay, autojunk=False).find_longest_match()
                if m.size >= (4 if m.size == len(words) else 7) and m.size >= .65*len(words):
                    best.append((m.size,i,spans[m.b].start(),spans[m.b+m.size-1].end()))
        if best:
            size = max(v[0] for v in best)
            hits = {(i,s,e) for n,i,s,e in best if n==size}
            if len(hits) == 1:
                i, start, end = hits.pop()
                phrase = " " + " ".join(tokens(blocks[i]["text"][start:end])) + " "
                texts = (" " + " ".join(tokens(blocks[n]["text"])) + " " for n in matched or range(len(blocks)))
                if sum(text.count(phrase) for text in texts) == 1:
                    return anchor(blocks, i, start, end, kind)
    if len(matched)==1:
        i = matched[0]
        return anchor(blocks,i,0,len(blocks[i]["text"]),"交卷答案对应段落")
    return None


def options(text):
    markers = list(re.finditer(r"(?:^|\n)\s*([A-O])\s*[)）]\s*", text or ""))
    return {m[1]: text[m.end():markers[i+1].start() if i+1<len(markers) else None].strip() for i,m in enumerate(markers)}


@lru_cache(maxsize=18)
def pdf_text(path, modified, size):
    import pymupdf
    with pymupdf.open(path) as doc:
        return [" ".join(tokens(page.get_text(sort=True))) for page in doc]


def original_page(evidence, sources):
    words = tokens(evidence["quote"])
    if len(words)<5: return None
    # A placeholder in a word-bank exercise can differ between the typeset PDF and the imported passage.
    windows = [words[:min(12,len(words))], words[-min(12,len(words)):]]
    for path, url in sources:
        try:
            stat = path.stat()
            pages = pdf_text(path,stat.st_mtime_ns,stat.st_size)
        except (OSError, ValueError, RuntimeError, ImportError): continue
        hits = {n for n,text in enumerate(pages,1) for window in windows if (" "+" ".join(window)+" ") in (" "+text+" ")}
        if len(hits)==1:
            page = hits.pop()
            return {"page": page, "url": f"{url}#page={page}"}
    return None


def describe(conn, q, result, saved, sources):
    material = material_for(conn,q)
    blocks = source_blocks(q,material)
    choice, answer = str(result.get("choice") or ""), str(result.get("answer") or "")
    fields = sections(q["analysis_text"] or "")
    current_key = matches_answer(q, fields, answer)
    ev = locate(q,blocks,fields,answer,current_key)
    custom = exact(blocks,saved.get("quote","")) if saved else None
    for item in (ev,custom):
        if item: item["source"] = original_page(item,sources(material))
    by_key = options(fields.get("选项") or fields.get("竞争词") or "") if current_key else {}
    choices = {x["key"]:x.get("text","") for x in json.loads(q["options_json"] or "[]") if isinstance(x,dict) and "key" in x}
    correct = by_key.get(answer,"") or (fields.get("依据") or fields.get("改写") or fields.get("锚点") or "" if current_key else "")
    distractor = by_key.get(choice,"")
    picked = next((b["text"] for b in blocks if q["section"]=="matching" and b["label"]==choice),None)
    return {"choice":choice,"answer":answer,"choice_text":choices.get(choice),"answer_text":choices.get(answer),
            "blocks":blocks,"evidence":ev,"personal_evidence":custom,"correct_reason":correct[:1800],
            "distractor":distractor[:1600],"picked_paragraph":picked,
            "key_changed":not current_key,"saved":saved,
            "causes":[{"id":k,"name":v[0],"action":v[1]} for k,v in CAUSES.items()]}
