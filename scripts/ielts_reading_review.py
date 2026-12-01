"""Local IELTS v9 reading debrief. Invoked after the host server's origin check."""
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import NAMESPACE_URL, uuid5

CAUSES = {"locate":"定位段落错误","paraphrase":"没认出同义改写","judgement":"混淆反驳与未提及",
          "scope":"忽略限定或否定","logic":"推断或逻辑关系错","vocab":"词义或句法误读",
          "format":"拼写或字数限制","time":"时间或漏答","other":"其他原因"}


def compact(text):
    return " ".join(text.split())


@lru_cache(maxsize=12)
def pdf_digest(path, modified, size):
    with open(path, "rb") as pdf:
        digest = sha256()
        for block in iter(lambda: pdf.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def read_edition(store, mid, section):
    file = store.root/"assets"/"reading-evidence"/(mid+".json")
    if not file.is_file():
        return {}
    _, pdf = store.asset(section["question_asset"])
    stat = pdf.stat()
    index = json.loads(file.read_text("utf8"))
    if index.get("material") == mid and index.get("sha256") == pdf_digest(str(pdf), stat.st_mtime_ns, stat.st_size):
        return index
    return {}


def locked_materials(attempts):
    locked = {a.get("material_id") for a in attempts if a.get("task") == "reading"
              and a.get("mode") in {"exam", "diagnostic"} and a.get("status") == "draft"}
    rounds = {}
    for a in attempts:
        if str(a.get("cycle_id", "")).startswith("整卷 "):
            submitted = rounds.setdefault((a.get("material_id"), a["cycle_id"]), set())
            if a.get("status") == "submitted":
                submitted.add(a.get("task"))
    return locked | {mid for (mid, _), done in rounds.items()
                     if not {"listening", "reading", "w1", "w2", "speaking"} <= done}


def visible_reviews(bootstrap):
    attempts = bootstrap["attempts"]
    locked = locked_materials(attempts)
    hidden = {a["id"] for a in attempts if a.get("task") == "reading" and a.get("material_id") in locked}
    bootstrap["reviews"] = [r for r in bootstrap["reviews"] if r.get("attempt_id") not in hidden]
    return bootstrap


def diagnosis(row):
    choice=str(row.get("answer") or "").strip()
    accepted=row.get("accepted") or []
    if not choice: return "这题交卷时为空，可记录是漏答、没有定位到原文，还是时间不足。"
    if "字数" in str(row.get("reason")): return "本次判分记录为超过题目字数限制。对照题面要求，删去多余词后再试。"
    if "NOT GIVEN" in accepted: return "参考答案为 NOT GIVEN。检查题干新增的信息是否有依据，仅找到相关话题还不能判定真假。"
    if choice.upper()=="NOT GIVEN" and any(x in {"TRUE","FALSE","YES","NO"} for x in accepted):
        return "你选了 NOT GIVEN。参考答案表明原文对这一命题有明确立场，请找出支持或反驳它的措辞。"
    if row.get("type") in {"true_false_not_given","yes_no_not_given","judgement"}:
        return "核对题干与原文的主语、否定词和范围，区分意思相反与原文未交代。"
    if row.get("type")=="matching_headings": return "逐项比较整段主旨和所选标题，检查是否把段内一个例子当作主旨。"
    if row.get("type")=="completion": return "你的填空与本卷收录的可接受答案不符。核对定位句、词形、拼写和题目要求。"
    return "将你的选择和参考答案分别代回题干，核对人物、对象和范围与原文的关系。"


def dispatch(handler, attempt_id, number):
    store=handler.app.store
    with store.lock:
        attempt=store.get("attempt",attempt_id,False)
        if not attempt or attempt.get("task")!="reading":
            return handler.respond({"error":"没有对应的阅读作答"},404)
        if attempt.get("status")!="submitted":
            return handler.respond({"error":"提交阅读作答后可查看证据"},409)
        mid=attempt.get("material_id","")
        if not re.fullmatch(r"cambridge-\d+-test-\d+",mid):
            return handler.respond({"error":"本份材料暂未接入原卷定位"},404)
        if mid in locked_materials(store.all("attempt")):
            return handler.respond({"error":"限时作答进行中，完成后可复盘这篇阅读"},409)
        graded=next((x for x in (attempt.get("grading") or {}).get("details",[]) if x.get("number")==number),None)
        if not graded or type(graded.get("correct")) is not bool:
            return handler.respond({"error":"本次作答没有这道已判分的题"},404)
        correct = graded["correct"]
        if handler.command == "PUT" and correct:
            return handler.respond({"error":"这道题已答对，可查看原卷证据"},409)
        section=store.material(mid)["sections"]["reading"]
        index=read_edition(store, mid, section)
        item=index.get("questions",{}).get(str(number),{})
        asset_pages=section.get("source_pages") or []
        pages=item.get("pages") or asset_pages
        available=[{"number":p,"image":"/api/assets/"+section["question_asset"]+"?page="+str(asset_pages.index(p)+1),
                    "text":compact(index.get("texts",{}).get(str(p),""))} for p in pages if p in asset_pages]
        if not available:
            return handler.respond({"error":"这份材料还没有登记可显示的阅读原页"},404)
        related=[r for r in store.all("review") if r.get("attempt_id")==attempt_id and str(r.get("question_number"))==str(number)]
        old=max(related,key=lambda r:r.get("reading_updated_at") or r.get("created_at",""),default=None)
        version=(old.get("reading_updated_at") or old.get("created_at")) if old else None
        if handler.command in {"GET","HEAD"}:
            group = [{"number":int(no),"option":row.get("option"),"anchor":row["anchor"]}
                     for no,row in index.get("questions",{}).items()
                     if item.get("group") and row.get("group")==item["group"]]
            summary = None if correct else diagnosis(graded)
            if group and not correct and str(graded.get("answer","")).upper() in [s.upper() for s in graded["accepted"]]:
                summary = "这项属于正确答案，但已在同一组的另一格使用。同一项只能得一次分。"
            return handler.respond({"number":number,"title":attempt.get("material_title") or store.material(mid)["title"],
                "correct":correct,"choice":graded.get("answer"),"accepted":graded.get("accepted",[]),"diagnosis":summary,
                "group":group,"format_note":item.get("format_note"),
                "passage":item.get("passage"),"anchor":item.get("anchor"),"pages":available,
                "causes":CAUSES,"saved":old,"version":version})
        if handler.command!="PUT": return handler.respond({"error":"请求方式不正确"},405)
        body=handler.json_body()
        if not isinstance(body,dict): return handler.respond({"error":"复盘格式无效"},422)
        if body.get("version")!=version: return handler.respond({"error":"这题的复盘已更新，请重新打开后保存"},409)
        code=body.get("cause")
        if not isinstance(code,str) or code not in CAUSES: return handler.respond({"error":"请选择自己的错因"},422)
        for key,limit in (("quote",1000),("note",1500),("action",500)):
            if not isinstance(body.get(key),str) or len(body[key])>limit:
                return handler.respond({"error":"复盘内容过长或格式有误"},422)
        page=next((p for p in available if p["number"]==body.get("page")),None)
        excerpt=compact(body["quote"]); action=body["action"].strip()
        if not page or not excerpt or not action: return handler.respond({"error":"请填写原卷页、证据和下次的判断方法"},422)
        located=excerpt in page["text"]
        if not located and body.get("transcribed") is not True:
            return handler.respond({"error":"此摘录未在本页文字中找到。请对照原页，或选择按图手录。"},422)
        now=datetime.now(timezone.utc).isoformat(timespec="microseconds")
        review=dict(old) if old else {"id":str(uuid5(NAMESPACE_URL,"ielts-reading/"+attempt_id+"/"+str(number))),
            "created_at":now,"status":"due","due_date":(date.today()+timedelta(days=2)).isoformat(),"history":[]}
        review.update(attempt_id=attempt_id,question_number=number,cause_code=code,cause=CAUSES[code],
                      reading_note=body["note"].strip(),source_page=page["number"],evidence=excerpt,
                      evidence_mode="matched" if located else "transcribed",correction=action,reading_updated_at=now)
        store.put("review",review)
        return handler.respond({"saved":review,"version":now})
