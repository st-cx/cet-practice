"""Derive a study queue from graded attempts. The original attempts remain the source of truth."""
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, timedelta
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query

from . import db, kaoyan

Exam = Literal["cet4", "cet6", "kaoyan"]
Track = Literal["one", "two", "historical"]
INTERVALS = (1, 3, 7)


def recall_step(previous, verdict, revealed, day):
    if revealed or verdict == "wrong":
        return (0, day)
    if previous is None or verdict != "correct":
        return previous
    streak, due = previous
    if due is None or day < due:
        return previous
    return (streak + 1, day + timedelta(days=INTERVALS[streak]) if streak < len(INTERVALS) else None)


def study_state(conn, exam, track, limit, audio_available, today):
    if track and exam != "kaoyan":
        raise HTTPException(422, "卷种仅适用于考研英语")
    papers = {p["id"]:p for p in conn.execute(
        "SELECT id,paper_key,exam_type,year,month,set_no,audio_path FROM papers WHERE exam_type=? "
        "ORDER BY year DESC,month DESC,set_no,id", (exam,))
        if not track or kaoyan.track(p["paper_key"], p["set_no"]) == track}
    questions = {q["uid"]:q for q in conn.execute(
        "SELECT q.uid,q.paper_id,q.section,q.group_key,COALESCE(trim(q.answer), '') <> '' AS keyed FROM questions q "
        "JOIN papers p ON p.id=q.paper_id WHERE p.exam_type=? ORDER BY p.year DESC,p.month DESC,p.set_no,q.q_index,q.id", (exam,))
        if q["paper_id"] in papers}
    attempts = conn.execute(
        "SELECT s.id,s.mode,s.paper_id,s.scope_json,s.strict_limit_sec,s.updated_at,s.started_at,s.submitted_at,"
        "s.answers_json,s.revealed_uids,s.result_json,s.writing_revisions_json FROM sessions s JOIN papers p ON p.id=s.paper_id "
        "WHERE p.exam_type=? ORDER BY COALESCE(s.submitted_at,s.updated_at,s.started_at),s.id", (exam,))
    recall, seen, latest = {}, set(), {}
    daily = defaultdict(set)
    assisted = defaultdict(set)
    drafts, writing, locked = [], [], set()
    recent = None
    for s in attempts:
        pid = s["paper_id"]
        if not s["submitted_at"]:
            strict = s["mode"] == "mock" or s["strict_limit_sec"] is not None
            if strict:
                locked.add(pid)
            if pid in papers:
                drafts.append({"id":s["id"],"paper_key":papers[pid]["paper_key"],"mode":s["mode"],"strict":strict,
                               "answered":sum(bool(str(v or "").strip()) for v in json.loads(s["answers_json"] or "{}").values()),
                               "date":s["updated_at"] or s["started_at"],"pid":pid,"scope":json.loads(s["scope_json"] or "[]")})
            continue
        try:
            day = date.fromisoformat(s["submitted_at"][:10])
        except (ValueError, TypeError):
            continue
        result = json.loads(s["result_json"] or "{}")
        reveals = set(json.loads(s["revealed_uids"] or "[]"))
        revisions = json.loads(s["writing_revisions_json"] or "{}")
        participated = False
        for uid, row in (result.get("detail") or {}).items():
            q = questions.get(uid)
            if q is None or not isinstance(row, dict):
                continue
            if row.get("kind") == "subjective":
                if str(row.get("text") or "").strip():
                    seen.add(uid)
                    writing.append((q["paper_id"], {"id":s["id"],"uid":uid,"paper_key":papers[q["paper_id"]]["paper_key"],
                                                   "section":q["section"],"revised":uid in revisions,"date":day.isoformat()}))
                    participated = True
                continue
            verdict = row.get("verdict")
            peek = bool(row.get("revealed")) or uid in reveals
            if verdict not in ("correct","wrong") and not peek:
                continue
            seen.add(uid)
            participated = True
            if not q["keyed"] or verdict == "no_key":
                continue
            if peek:
                assisted[day].add(uid)
            else:
                daily[day].add(uid)
                latest[uid] = (day, verdict)
            step = recall_step(recall.get(uid),verdict,peek,day)
            if step is not None:
                recall[uid] = step
        if pid in papers and participated:
            recent = {"id":s["id"],"mode":s["mode"],"paper_key":papers[pid]["paper_key"],"date":day.isoformat(),"pid":pid}

    def available(uid):
        return questions[uid]["paper_id"] not in locked

    # Each question contributes its latest unaided answer once to the 30-day section comparison.
    stats = defaultdict(Counter)
    for uid,(day,verdict) in latest.items():
        if today-timedelta(days=29) <= day <= today and available(uid):
            stats[questions[uid]["section"]][verdict] += 1
    sections = [{"section":key,"correct":v["correct"],"total":sum(v.values())} for key,v in stats.items()]
    sections.sort(key=lambda x:(x["correct"]/x["total"],-x["total"],x["section"]))
    weak_sections = [row["section"] for row in sections if row["total"] >= 3 and row["correct"] < row["total"]]
    audio = {}
    def usable(uid):
        q = questions[uid]
        if not available(uid):
            return False
        if q["section"] == "listening":
            pid = q["paper_id"]
            if pid not in audio:
                audio[pid] = audio_available(papers[pid]["audio_path"])
            return audio[pid]
        return True

    due = sorted((due_day,uid) for uid,(_,due_day) in recall.items() if due_day and due_day <= today and usable(uid))
    upcoming = sorted(d for uid,(_,d) in recall.items() if d and d > today and usable(uid))
    ordered_sections = list(dict.fromkeys([*weak_sections,"reading1","reading2","cloze","matching","listening"]))
    groups = defaultdict(list)
    for uid,q in questions.items():
        if q["section"] in ordered_sections:
            groups[(q["section"],q["paper_id"],q["group_key"])].append(uid)
    new_group, transfer = [], None
    for section in ordered_sections:
        for (name,pid,group),uids in groups.items():
            if name != section or any(uid in seen or not questions[uid]["keyed"] for uid in uids) or not usable(uids[0]):
                continue
            new_group = uids
            transfer = {"paper_key":papers[pid]["paper_key"],"section":name,"count":len(uids),"weakness":name in weak_sections}
            break
        if new_group:
            break
    drafts = [d for d in drafts if d["strict"] or (d["pid"] not in locked and all(available(uid) for uid in d["scope"] if uid in questions))]
    drafts.sort(key=lambda d:(d["strict"],d["date"],d["id"]),reverse=True)
    active = {k:v for k,v in drafts[0].items() if k not in ("pid","scope")} if drafts else None
    past_writing = [w for pid,w in reversed(writing) if pid not in locked]
    latest_writing = next((w for w in past_writing if not w["revised"]), next(iter(past_writing),None))
    prompts = {}
    for uid,q in questions.items():
        if q["section"] in ("writing","translation") and q["section"] not in prompts and uid not in seen and available(uid):
            prompts[q["section"]] = uid
    listening = next((p["paper_key"] for pid,p in papers.items() if pid not in locked and audio_available(p["audio_path"])),None)
    week = []
    for offset in reversed(range(7)):
        day = today-timedelta(days=offset)
        week.append({"day":day.isoformat(),"independent":len(daily[day]),"assisted":len(assisted[day])})
    summary = {"exam":exam,"date":today.isoformat(),"papers":len(papers),"week":week,"sections":sections,"active":active,
               "recent":recent if recent and recent["pid"] not in locked else None,"writing":latest_writing,"transfer":transfer,
               "prompts":list(prompts),"listening":listening,"due":len(due),"batch_size":min(limit,len(due)),
               "next_due":upcoming[0].isoformat() if upcoming else None}
    tasks = {section:[uid] for section,uid in prompts.items()}
    tasks.update(recall=[uid for _,uid in due[:limit]],transfer=new_group)
    return summary, tasks


def routes(audio_available):
    router = APIRouter(prefix="/api/learning")
    @router.get("/{exam}")
    def overview(exam: Exam, track: Track | None = None, limit: int = Query(10,ge=1,le=30)):
        with closing(db.connect()) as conn:
            conn.execute("BEGIN")
            return study_state(conn,exam,track,limit,audio_available,date.today())[0]

    @router.post("/{exam}/{task}")
    def start(exam: Exam, task: Literal["recall","transfer","writing","translation"], track: Track | None = None, limit: int = Query(10,ge=1,le=30)):
        with closing(db.connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")
            _, tasks = study_state(conn,exam,track,limit,audio_available,date.today())
            uids = tasks.get(task)
            if not uids:
                raise HTTPException(409, "当前没有符合条件的题目，请刷新学习页")
            mode = "wrong_redo" if task == "recall" else "section_test"
            pid = conn.execute("SELECT paper_id FROM questions WHERE uid=?", (uids[0],)).fetchone()[0]
            for row in conn.execute("SELECT id,scope_json FROM sessions WHERE paper_id=? AND mode=? AND submitted_at IS NULL "
                                    "AND strict_limit_sec IS NULL ORDER BY id DESC", (pid,mode)):
                if set(json.loads(row["scope_json"] or "[]")) == set(uids):
                    return {"session_id":row["id"]}
            cur = conn.execute("INSERT INTO sessions(paper_id,mode,scope_json,session_key) VALUES(?,?,?,?)",
                               (pid,mode,json.dumps(uids),str(uuid4())))
            conn.commit()
            return {"session_id":cur.lastrowid}
    return router
