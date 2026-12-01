"""六级刷题网站后端：FastAPI + SQLite，仅监听 127.0.0.1。

路由前缀 /api；静态前端构建产物由本服务直接托管。
"""
from __future__ import annotations

import asyncio
import json
import hmac
import logging
import os
import math
import mimetypes
import sqlite3
import time
import uuid
from contextlib import closing
from datetime import datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, HTMLResponse
from starlette.background import BackgroundTask
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import cet_media, db, ielts, kaoyan, learning, mock_exam, reading_review, study_tools, vocabulary, writing_revision

PROJECT = Path(os.environ.get("CET6_PROJECT_DIR", Path(__file__).resolve().parents[2]))
ROOT = Path(os.environ.get("CET_RESOURCE_ROOT", os.environ.get("CET6_RESOURCE_ROOT", PROJECT / "resources")))
PDF_ROOT = Path(os.environ["CET_PDF_RESOURCE_ROOT"]) if os.environ.get("CET_PDF_RESOURCE_ROOT") else None
FRONTEND_DIST = Path(os.environ.get("CET6_FRONTEND_DIST", PROJECT / "frontend" / "dist"))
AUDIO_EDITION = os.environ.get("CET_AUDIO_EDITION", "WithAudio")
LISTENING_TIMINGS = Path(os.environ.get("CET_LISTENING_TIMINGS", ROOT / "listening-timings"))
PRINT_PAPERS = Path(os.environ.get("CET_PRINT_PAPERS", ROOT / "print-papers"))
ALIGNMENT = cet_media.AlignmentJob(os.environ.get("CET_ALIGNMENT_PYTHON"),
                                  os.environ.get("CET_ALIGNMENT_SCRIPT"), LISTENING_TIMINGS)

def _audio_available(path):
    if AUDIO_EDITION == "NoAudio" or not path:
        return False
    try:
        audio = _safe_source_path(path)
        return audio.is_file() and audio.stat().st_size > 32
    except (HTTPException, OSError):
        return False


app = FastAPI(title="四六级研习室", docs_url=None, redoc_url=None)
app.include_router(ielts.routes(ROOT))
app.include_router(learning.routes(_audio_available))


@app.middleware("http")
async def add_no_cache_for_html(request: Request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith(".html") or not "." in path.split("/")[-1]:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Non-finite numeric input must remain a 422, not break JSON error serialization.
    detail = jsonable_encoder(exc.errors(), custom_encoder={
        float: lambda value: value if math.isfinite(value) else str(value),
    })
    return JSONResponse(status_code=422, content={"detail": detail})

SECTION_CN = {
    "listening": "听力", "cloze": "选词填空", "matching": "长篇阅读",
    "reading1": "仔细阅读一", "reading2": "仔细阅读二",
    "writing": "写作", "translation": "翻译",
}
SECTION_ORDER = ["listening", "cloze", "matching", "reading1", "reading2", "writing", "translation"]
SECTION_ORDER_SQL = ("CASE section WHEN 'listening' THEN 1 WHEN 'cloze' THEN 2 "
                     "WHEN 'matching' THEN 3 WHEN 'reading1' THEN 4 WHEN 'reading2' THEN 5 "
                     "WHEN 'writing' THEN 6 WHEN 'translation' THEN 7 END")
OBJECTIVE_SECTIONS = {"listening", "cloze", "matching", "reading1", "reading2"}
ExamType = Literal["cet4", "cet6", "kaoyan"]
# Papers whose row is gone (orphan marks) fall back to the key pattern; kaoyan.exam_of_key mirrors it.
EXAM_FALLBACK_SQL = "CASE WHEN {key} LIKE 'cet4-%' THEN 'cet4' WHEN {key} LIKE '%-kaoyan-%' THEN 'kaoyan' ELSE 'cet6' END"


def _section_cn(section: str, exam: str | None) -> str:
    return kaoyan.section_label(section) if exam == "kaoyan" else SECTION_CN.get(section, section)


def _has_table(conn, name: str) -> bool:
    # Tables added after a database was created exist only once init_db has run on it.
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _ids(values) -> tuple[list, str]:
    values = list(dict.fromkeys(values))
    return values, ",".join("?" for _ in values)


def _kaoyan_layouts(conn, paper_ids) -> dict[int, dict]:
    """Paper-wide kaoyan facts (Part B variant, translation sentences, cloze text): two queries for any number of papers."""
    ids, ph = _ids(paper_ids)
    if not ids:
        return {}
    mats = conn.execute(
        f"SELECT paper_id, section, group_key, directions, content_json FROM section_materials "
        f"WHERE paper_id IN ({ph}) AND section IN ('cloze','matching','translation') ORDER BY paper_id, section, group_key", ids,
    ).fetchall()
    qs = conn.execute(
        f"SELECT paper_id, section, q_no, stem, options_json, answer FROM questions "
        f"WHERE paper_id IN ({ph}) AND section IN ('matching','translation') ORDER BY paper_id, q_no", ids,
    ).fetchall()
    return {pid: kaoyan.paper_layout([m for m in mats if m["paper_id"] == pid], [q for q in qs if q["paper_id"] == pid]) for pid in ids}


class _KaoyanContext:
    """Facts shared by the kaoyan questions of one response, read once: layouts, answer checks, source URLs."""

    def __init__(self, layouts=None, checks=None, urls=None):
        self.layouts, self.checks, self.urls = layouts or {}, checks or {}, urls or {}


def _kaoyan_context(conn, rows, with_answer: bool) -> _KaoyanContext:
    """rows: the kaoyan question rows of one response (with uid, paper_id, section)."""
    paper_ids, paper_ph = _ids(r["paper_id"] for r in rows)
    uids, ph = _ids(r["uid"] for r in rows if with_answer and r["section"] in OBJECTIVE_SECTIONS)
    checks = urls = None
    if uids and _has_table(conn, "answer_checks"):
        checks = {r["uid"]: r for r in conn.execute(f"SELECT * FROM answer_checks WHERE uid IN ({ph})", uids)}
    if uids and _has_table(conn, "kaoyan_canonical"):
        urls = {r["paper_id"]: r["source_url"] for r in conn.execute(
            f"SELECT paper_id, source_url FROM kaoyan_canonical WHERE paper_id IN ({paper_ph})", paper_ids)}
    return _KaoyanContext(_kaoyan_layouts(conn, paper_ids), checks, urls)


def _question_or_404(conn, uid: str):
    row = conn.execute("SELECT * FROM questions WHERE uid=?", (uid,)).fetchone()
    if row is None:
        raise HTTPException(404, "题目不存在")
    return row


def _choice_keys(conn, question) -> set[str]:
    options = json.loads(question["options_json"] or "[]")
    keys = {item["key"] for item in options if isinstance(item, dict) and isinstance(item.get("key"), str)}
    if question["qtype"] == "match":
        material = conn.execute(
            "SELECT content_json FROM section_materials WHERE paper_id=? AND section=? AND group_key=?",
            (question["paper_id"], question["section"], question["group_key"] or ""),
        ).fetchone()
        if material:
            content = json.loads(material["content_json"] or "{}")
            keys.update(p["label"] for p in content.get("paragraphs", [])
                        if isinstance(p, dict) and isinstance(p.get("label"), str))
    # Missing source options do not make a valid A-Z key impossible to correct.
    return keys or set("ABCD" if question["qtype"] == "mcq" else "ABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _normalize_answer(conn, question, value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise HTTPException(400, "作答必须是选项字母或草稿文本")
    if question["section"] not in OBJECTIVE_SECTIONS:
        return value
    value = value.strip().upper()
    if not value:
        return None
    if value not in _choice_keys(conn, question):
        raise HTTPException(400, f"{question['uid']} 的选项无效")
    return value


def _normalize_fix(conn, question, field: str, value):
    if field == "answer":
        if question["section"] not in OBJECTIVE_SECTIONS:
            raise HTTPException(400, "仅支持校正客观题的选项答案")
        return _normalize_answer(conn, question, value)
    if field == "stem":
        if value is not None and (not isinstance(value, str) or len(value) > 8000):
            raise HTTPException(400, "题干必须为不超过 8000 字符的文本或空值")
        return value
    raise HTTPException(400, "不支持的校正字段")


# ================================================================ 试卷库
def _answer_check_counts(conn, paper_ids) -> dict[int, dict]:
    """Objective questions per answer-check status; no row counts as source_only, a manual fix as manual."""
    ids, ph = _ids(paper_ids)
    if not ids:
        return {}
    joined = _has_table(conn, "answer_checks")
    rows = conn.execute(
        f"SELECT q.paper_id, q.manual_locked, {'a.status' if joined else 'NULL'} AS status FROM questions q "
        f"{'LEFT JOIN answer_checks a ON a.uid=q.uid ' if joined else ''}"
        f"WHERE q.paper_id IN ({ph}) AND q.section IN ('cloze','reading1','matching')", ids,
    ).fetchall()
    statuses: dict[int, list] = {pid: [] for pid in ids}
    for r in rows:
        statuses[r["paper_id"]].append("manual" if r["manual_locked"] else r["status"] or "source_only")
    return {pid: kaoyan.check_counts(values) for pid, values in statuses.items()}


@app.get("/api/papers")
def list_papers(year: int | None = None, month: int | None = None,
                section: str | None = None, exam: ExamType | None = None):
    conn = db.connect()
    try:
        sql = "SELECT * FROM papers"
        cond, args = [], []
        if exam:
            cond.append("exam_type=?"); args.append(exam)
        if year:
            cond.append("year=?"); args.append(year)
        if month:
            cond.append("month=?"); args.append(month)
        if cond:
            sql += " WHERE " + " AND ".join(cond)
        sql += " ORDER BY year DESC, month DESC, set_no"
        papers = [dict(r) for r in conn.execute(sql, args).fetchall()]
        # Never touches kaoyan_canonical.document_json (≈72 MB); the counts come from answer_checks.
        check_counts = _answer_check_counts(conn, [p["id"] for p in papers if p["exam_type"] == "kaoyan"])
        for p in papers:
            qs = conn.execute(
                "SELECT section, qtype, COUNT(*) n, SUM(answer IS NOT NULL) na "
                "FROM questions WHERE paper_id=? GROUP BY section, qtype",
                (p["id"],),
            ).fetchall()
            obj_n = obj_key = 0
            sections = {}
            for r in qs:
                sections[r["section"]] = {"n": r["n"], "answers": r["na"] or 0}
                if r["section"] in OBJECTIVE_SECTIONS:
                    obj_n += r["n"]; obj_key += r["na"] or 0
            p["question_counts"] = sections
            p["objective_total"] = obj_n
            p["objective_keyed"] = obj_key
            p["has_audio"] = _audio_available(p["audio_path"])
            p["audio_edition"] = AUDIO_EDITION
            p["shared_sources"] = json.loads(p.get("shared_sources_json") or "{}")
            p["mock"] = mock_exam.availability(p["exam_type"], sections, p["has_audio"])
            if p["mock"]:
                active_mock = conn.execute("SELECT id FROM sessions WHERE paper_id=? AND mode='mock' "
                                           "AND submitted_at IS NULL ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
                p["mock"]["active_id"] = active_mock["id"] if active_mock else None
            s = conn.execute(
                "SELECT id, started_at, updated_at, submitted_at, answers_json FROM sessions WHERE paper_id=? AND mode='full' "
                "ORDER BY id DESC", (p["id"],),
            ).fetchall()
            answered = 0
            active = None
            last_submitted_row = next((row for row in s if row["submitted_at"]), None)
            last_submitted = last_submitted_row["submitted_at"] if last_submitted_row else None
            has_work = False
            # The newest attempt owns the current status. Older attempts remain available.
            latest = s[0] if s else None
            if latest and latest["submitted_at"] is None:
                active = latest["id"]
                try:
                    answers = json.loads(latest["answers_json"] or "{}")
                    scope = {q["uid"]: q["qtype"] for q in conn.execute(
                        "SELECT uid, qtype FROM questions WHERE paper_id=?", (p["id"],)
                    )}
                    filled = {uid: value for uid, value in answers.items()
                              if uid in scope and isinstance(value, str) and value.strip()}
                    has_work = bool(filled)
                    answered = sum(scope[uid] in ('mcq', 'blank', 'match') for uid in filled)
                except (ValueError, TypeError, AttributeError):
                    pass
            p["active_session_id"] = active
            p["active_updated_at"] = (latest["updated_at"] or latest["started_at"]) if active else None
            p["active_answered"] = answered
            p["last_submitted_at"] = last_submitted
            p["last_submitted_session_id"] = last_submitted_row["id"] if last_submitted_row else None
            p["status"] = (
                ("in_progress" if has_work else "not_started") if active else
                ("done" if last_submitted else "not_started")
            )
            p["_filtered_out"] = bool(section and section not in sections)
            if p["exam_type"] == "kaoyan":
                p.update(kaoyan.paper_fields(p), coverage_note=kaoyan.coverage_note(p["year"]),
                         answer_check_counts=check_counts.get(p["id"], {}))
        if section:
            papers = [p for p in papers if not p["_filtered_out"]]
        return {"papers": papers, "section_cn": kaoyan.SECTION_CN if exam == "kaoyan" else SECTION_CN}
    finally:
        conn.close()


def _paper_or_404(conn, paper_key: str):
    row = conn.execute("SELECT * FROM papers WHERE paper_key=?", (paper_key,)).fetchone()
    if row is None:
        raise HTTPException(404, "试卷不存在")
    return row


def _question_public(r: sqlite3.Row, with_answer: bool = False, exam: str | None = None,
                     ky: _KaoyanContext | None = None) -> dict:
    exam = exam or kaoyan.exam_of_key(r["paper_key"])
    flags = json.loads(r["flags_json"] or "[]")
    d = {
        "uid": r["uid"], "paper_key": r["paper_key"], "exam_type": exam,
        "section": r["section"], "section_cn": SECTION_CN.get(r["section"], r["section"]),
        "q_no": r["q_no"], "q_index": r["q_index"], "qtype": r["qtype"],
        "group_key": r["group_key"], "stem": r["stem"],
        "options": json.loads(r["options_json"] or "[]"),
        # Kaoyan rows store an object (canonical type, category); the UI only knows flag lists.
        "status": r["status"], "flags": flags if isinstance(flags, list) else [],
        "source_file": r["source_file"], "source_page": r["source_page"],
        "has_answer": r["answer"] is not None,
        "has_analysis": bool(r["analysis_text"]),
    }
    if exam == "kaoyan":
        return _kaoyan_question(r, d, with_answer, ky or _KaoyanContext())
    if with_answer:
        d["answer"] = r["answer"]
        d["answer_source"] = r["answer_source"]
        d["analysis_text"] = r["analysis_text"]
        ajson = json.loads(r["analysis_json"] or "{}") if r["analysis_json"] else {}
        d["answer_word"] = ajson.get("answer_word", "")
        if r["qtype"] == "blank" and r["manual_locked"]:
            # Derive the displayed word from the corrected key without rewriting analysis.
            d["answer_word"] = next((o.get("text", "") for o in d["options"] if o.get("key") == r["answer"]), "")
    return d


def _kaoyan_question(r: sqlite3.Row, d: dict, with_answer: bool, ky: _KaoyanContext) -> dict:
    variant = kaoyan.question_variant(r["section"], ky.layouts.get(r["paper_id"]), r["answer"])
    # source_file is a lazynote section URL, not a local PDF: expose it as source_url so no 原 PDF link breaks.
    d.update(section_cn=kaoyan.section_label(r["section"], variant), variant=variant,
             options=kaoyan.clean_options(d["options"]), source_file=None, source_url=r["source_file"])
    if with_answer:
        d["answer"] = r["answer"]
        d["answer_source"] = kaoyan.answer_source(r["section"])
        d["analysis_text"] = r["analysis_text"]
        d["answer_word"] = kaoyan.answer_word(r["section"], d["options"], r["answer"])
        if r["section"] in OBJECTIVE_SECTIONS:
            url = ky.urls.get(r["paper_id"]) or (r["answer_source"] if str(r["answer_source"] or "").startswith("http") else None)
            d["answer_check"] = kaoyan.answer_check(r["answer"], r["manual_locked"], ky.checks.get(r["uid"]), url)
    return d


def _kaoyan_paper(p) -> dict:
    """A kaoyan paper row plus its track, title and coverage note (month is never meaningful)."""
    return {**dict(p), **kaoyan.paper_fields(p), "coverage_note": kaoyan.coverage_note(p["year"])}


def _kaoyan_sections(conn, paper_id: int, include_refs: bool, layout: dict | None = None, section: str | None = None) -> dict:
    rows = conn.execute(
        "SELECT * FROM section_materials WHERE paper_id=?" + (" AND section=?" if section else "") + " ORDER BY section, group_key",
        (paper_id, section) if section else (paper_id,),
    ).fetchall()
    if layout is None:
        layout = _kaoyan_layouts(conn, [paper_id]).get(paper_id)
    return kaoyan.materials(rows, layout, include_refs)


@app.get("/api/papers/{paper_key}")
def paper_detail(paper_key: str):
    conn = db.connect()
    try:
        p = _paper_or_404(conn, paper_key)
        sealed = _active_exam_sections(conn, p["id"])
        materials = [dict(r) for r in conn.execute(
            "SELECT section, kind, file_path, pages FROM materials WHERE paper_id=?",
            (p["id"],),
        ).fetchall()]
        raw_pdfs = [] if sealed else [m["file_path"] for m in materials if m["kind"] in ("question", "analysis")]
        if p["exam_type"] == "kaoyan":
            rows = conn.execute("SELECT * FROM questions WHERE paper_id=? ORDER BY q_no", (p["id"],)).fetchall()
            ky = _kaoyan_context(conn, rows, with_answer=False)
            questions = [_question_public(r, False, "kaoyan", ky) for r in rows]
            for question in questions:
                if question["section"] in sealed:
                    question["source_url"] = None
            return {
                "paper": _kaoyan_paper(p), "sections": _kaoyan_sections(conn, p["id"], False, ky.layouts.get(p["id"])),
                "questions": questions,
                "raw_pdfs": raw_pdfs, "audio_url": None,
            }
        smats = conn.execute(
            "SELECT * FROM section_materials WHERE paper_id=? ORDER BY section, group_key", (p["id"],),
        ).fetchall()
        sections = {}
        for r in smats:
            content = json.loads(r["content_json"] or "{}")
            if r["section"] in sealed:
                sections.setdefault(r["section"], {})[r["group_key"] or "main"] = {
                    "directions": r["directions"], "content": mock_exam.exam_content(r["section"], content),
                }
                continue
            sections.setdefault(r["section"], {})[r["group_key"] or "main"] = {
                "directions": r["directions"],
                "content": content,
                "translation": json.loads(r["translation_json"] or "{}") if r["translation_json"] else {},
                "analysis_text": r["analysis_text"],
                "status": r["status"],
                "source_file": r["source_file"],
            }
        questions = [_question_public(r, exam=p["exam_type"]) for r in conn.execute(
            f"SELECT * FROM questions WHERE paper_id=? ORDER BY {SECTION_ORDER_SQL}, q_index",
            (p["id"],),
        ).fetchall()]
        for question in questions:
            if question["section"] in sealed:
                question["source_file"] = None
        return {
            "paper": dict(p), "sections": sections, "questions": questions,
            "raw_pdfs": raw_pdfs,
            "audio_url": f"/api/audio/{paper_key}" if _audio_available(p["audio_path"]) else None,
        }
    finally:
        conn.close()


# ================================================================ 做题会话
class SaveState(BaseModel):
    answers: dict[str, str | None] | None = None
    current_uid: str | None = None
    elapsed_sec: int | None = Field(default=None, ge=0, le=2147483647)
    audio_pos: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    audio_paper_key: str | None = None
    client_id: str | None = Field(default=None, min_length=1, max_length=128)
    client_revision: int | None = Field(default=None, ge=0, le=9223372036854775806)
    base_revision: int | None = Field(default=None, ge=0, le=9223372036854775806)


class RevealBody(BaseModel):
    uid: str


class SectionTestBody(BaseModel):
    paper_key: str = Field(min_length=1, max_length=100)
    sections: list[Literal["listening", "cloze", "matching", "reading1", "reading2", "writing", "translation"]] = Field(min_length=1, max_length=7)
    reading_groups: list[str] | None = Field(default=None, min_length=1, max_length=50)
    strict_minutes: int | None = Field(default=None, strict=True, ge=1, le=mock_exam.MAX_LIMIT_MINUTES)


class ScratchBody(BaseModel):
    session_key: str = Field(min_length=1, max_length=64)
    revision: int = Field(ge=0, lt=2_147_483_647)
    text: str = Field(max_length=study_tools.DRAFT_LIMIT)


class RedoBody(BaseModel):
    uids: list[str] = Field(max_length=10000)
    mode: Literal["redo", "wrong_redo"] = "redo"


@app.post("/api/sessions")
def create_session(paper_key: str, mode: Literal["full", "redo", "wrong_redo", "mock"] = "full", restart: bool = False):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        p = _paper_or_404(conn, paper_key)
        started = None
        if mode == "mock":
            now = time.time()
            active = conn.execute("SELECT * FROM sessions WHERE paper_id=? AND mode='mock' "
                                  "AND submitted_at IS NULL ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
            if active is not None:
                if _mock_status(conn, active, now)["phase"] != "finished":
                    return {"session_id": active["id"], "resumed": True}
                _grade_session(conn, active, elapsed_sec=mock_exam.total_seconds(p["exam_type"]), automatic=True)
            counts = {r["section"]: dict(r) for r in conn.execute(
                "SELECT section, COUNT(*) n FROM questions WHERE paper_id=? GROUP BY section", (p["id"],))}
            available = mock_exam.availability(p["exam_type"], counts, _audio_available(p["audio_path"]))
            if not available or not available["available"]:
                raise HTTPException(409, "全真模考需要完整题目和可用的本地听力音频")
            started = now
        if mode == "full" and not restart:
            row = conn.execute(
                "SELECT id, submitted_at FROM sessions WHERE paper_id=? AND mode='full' "
                "ORDER BY id DESC LIMIT 1", (p["id"],),
            ).fetchone()
            if row:
                return {"session_id": row["id"], "resumed": not bool(row["submitted_at"]),
                        "reviewing": bool(row["submitted_at"])}
        cur = conn.execute("INSERT INTO sessions(paper_id, mode, session_key, mock_started_epoch) VALUES(?,?,?,?)",
                           (p["id"], mode, str(uuid.uuid4()), started))
        conn.commit()
        return {"session_id": cur.lastrowid, "resumed": False}
    finally:
        conn.close()


@app.post("/api/sessions/redo")
def create_redo(body: RedoBody):
    """错题重做：跨试卷按 uid 建会话，不覆盖旧记录。"""
    if not body.uids:
        raise HTTPException(400, "uids 为空")
    conn = db.connect()
    try:
        uids = list(dict.fromkeys(body.uids))
        ph = ",".join("?" for _ in uids)
        rows = conn.execute(
            f"SELECT q.uid, q.paper_id, p.exam_type FROM questions q JOIN papers p ON p.id=q.paper_id WHERE q.uid IN ({ph})", uids
        ).fetchall()
        if len(rows) != len(uids):
            raise HTTPException(404, "部分题目不存在，请刷新题目列表")
        # A session belongs to one exam: labels, ordering, grading notes and history all follow it.
        if len({row["exam_type"] for row in rows}) > 1:
            raise HTTPException(400, "不能把不同考试的题目放在同一次重做中，请分别重做")
        pid = next(row["paper_id"] for row in rows if row["uid"] == uids[0])
        cur = conn.execute(
            "INSERT INTO sessions(paper_id, mode, scope_json, session_key) VALUES(?,?,?,?)",
            (pid, body.mode, json.dumps(uids), str(uuid.uuid4())),
        )
        conn.commit()
        return {"session_id": cur.lastrowid}
    finally:
        conn.close()


@app.post("/api/sessions/section-test")
def create_section_test(body: SectionTestBody):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        paper = _paper_or_404(conn, body.paper_key)
        sections = set(body.sections)
        order = "q_no" if paper["exam_type"] == "kaoyan" else f"{SECTION_ORDER_SQL}, q_index"
        rows = conn.execute(f"SELECT uid, section, group_key FROM questions WHERE paper_id=? ORDER BY {order}", (paper["id"],))
        scoped = [row for row in rows if row["section"] in sections]
        if {row["section"] for row in scoped} != sections:
            raise HTTPException(400, "这套卷缺少所选题型")
        if body.reading_groups is not None:
            if paper["exam_type"] != "kaoyan" or "reading1" not in sections:
                raise HTTPException(400, "按篇选择需要勾选本套考研卷的阅读理解")
            chosen = set(body.reading_groups)
            available = {row["group_key"] or "main" for row in scoped if row["section"] == "reading1"}
            if not chosen <= available:
                raise HTTPException(400, "这套卷没有所选阅读篇目，请重新选择")
            scoped = [r for r in scoped if r["section"] != "reading1" or (r["group_key"] or "main") in chosen]
        if "listening" in sections and not _audio_available(paper["audio_path"]):
            raise HTTPException(409, "这套卷的专项听力需要本地音频")
        scope = json.dumps([row["uid"] for row in scoped])
        duration = body.strict_minutes * 60 if body.strict_minutes else None
        now = time.time()
        existing = conn.execute("SELECT * FROM sessions WHERE paper_id=? AND mode='section_test' "
                                "AND scope_json=? AND submitted_at IS NULL AND (strict_limit_sec IS NOT NULL)=? "
                                "ORDER BY id DESC LIMIT 1", (paper["id"], scope, duration is not None)).fetchone()
        if existing is not None:
            if duration is None or existing["strict_deadline_epoch"] > now:
                return {"session_id": existing["id"], "resumed": True}
            _grade_session(conn, existing, elapsed_sec=existing["strict_limit_sec"], automatic=True)
        result = conn.execute("INSERT INTO sessions(paper_id, mode, scope_json, session_key, strict_limit_sec, "
                              "strict_deadline_epoch) VALUES(?,?,?,?,?,?)",
                              (paper["id"], "section_test", scope, str(uuid.uuid4()), duration,
                               now + duration if duration is not None else None))
        conn.commit()
        return {"session_id": result.lastrowid, "resumed": False}
    finally:
        conn.close()


def _session_or_404(conn, sid: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if row is None:
        raise HTTPException(404, "会话不存在")
    return row


def _mock_status(conn, session, now=None):
    if session["mode"] != "mock":
        return None
    exam = conn.execute("SELECT exam_type FROM papers WHERE id=?", (session["paper_id"],)).fetchone()[0]
    return mock_exam.status(exam, session["mock_started_epoch"], time.time() if now is None else now,
                            submitted=bool(session["submitted_at"]))


def _strict_test_status(session):
    if session["strict_limit_sec"] is None:
        return None
    return mock_exam.strict_status(session["strict_limit_sec"], session["strict_deadline_epoch"], time.time(),
                                   session["elapsed_sec"] if session["submitted_at"] else None)


def _running_exams(conn, paper_id=None):
    now = time.time()
    query = "SELECT * FROM sessions WHERE submitted_at IS NULL AND (mode='mock' OR strict_deadline_epoch>?)"
    args = [now]
    if paper_id is not None:
        query += " AND paper_id=?"
        args.append(paper_id)
    for session in conn.execute(query, args):
        if session["mode"] != "mock" or _mock_status(conn, session, now)["phase"] != "finished":
            yield session


def _active_exam_sections(conn, paper_id):
    """Protect the same questions when the learner opens their analysis from another app page."""
    sections = set()
    for session in _running_exams(conn, paper_id):
        if session["mode"] == "mock":
            return set(SECTION_ORDER)
        sections.update(study_tools.scope_sections(conn, _scope_uids(conn, session)))
    return sections


def _guard_result_access(conn, uids):
    """Allow disjoint attempt results, including a different passage of the same paper."""
    locked = set()
    for exam in _running_exams(conn):
        locked.update(_scope_uids(conn, exam))
    if locked.intersection(uids):
        raise HTTPException(409, "这份作答含有正在模考的题目，请交卷后查看结果")
    if not locked:
        return set()
    ids, ph = _ids(locked)
    return {(r["paper_key"], r["section"], r["group_key"] or "main") for r in conn.execute(
        f"SELECT DISTINCT paper_key,section,group_key FROM questions WHERE uid IN ({ph})", ids)}


@app.post("/api/sessions/{sid}/restart")
def restart_session(sid: int):
    """Open a blank attempt with the same scope; preserve all previous answers and results."""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        previous = _session_or_404(conn, sid)
        if previous["mode"] == "mock" or previous["strict_limit_sec"] is not None:
            raise HTTPException(409, "请从试卷库开始下一场模考")
        cur = conn.execute(
            "INSERT INTO sessions(paper_id, mode, scope_json, session_key) VALUES(?,?,?,?)",
            (previous["paper_id"], previous["mode"], previous["scope_json"] or "[]", str(uuid.uuid4())),
        )
        conn.commit()
        return {"session_id": cur.lastrowid, "resumed": False}
    finally:
        conn.close()


def _scope_uids(conn, sess: sqlite3.Row) -> list[str]:
    try:
        scope = json.loads(sess["scope_json"] or "[]")
        if not isinstance(scope, list) or any(not isinstance(uid, str) for uid in scope):
            raise ValueError("scope")
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, "练习范围数据损坏，无法恢复该会话") from exc
    if scope:
        return list(dict.fromkeys(scope))
    paper = conn.execute("SELECT exam_type FROM papers WHERE id=?", (sess["paper_id"],)).fetchone()
    # Kaoyan q_no already runs in exam order (完形 → 阅读 A → 新题型 → 翻译 → 写作).
    order = "q_no" if paper and paper["exam_type"] == "kaoyan" else f"{SECTION_ORDER_SQL}, q_index"
    return [r["uid"] for r in conn.execute(
        f"SELECT uid FROM questions WHERE paper_id=? ORDER BY {order}",
        (sess["paper_id"],),
    ).fetchall()]


@app.get("/api/sessions/{sid}/scratch")
def get_scratch(sid: int):
    conn = db.connect()
    try:
        session = _session_or_404(conn, sid)
        sections = study_tools.scope_sections(conn, _scope_uids(conn, session))
        return {"session_key": session["session_key"], "sections": sorted(sections),
                "drafts": json.loads(session["scratch_json"])}
    finally:
        conn.close()


@app.put("/api/sessions/{sid}/scratch/{section}")
def save_scratch(sid: int, section: str, body: ScratchBody):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        session = _session_or_404(conn, sid)
        if session["session_key"] != body.session_key:
            raise HTTPException(409, "作答记录已变更，请重新打开草稿")
        if section not in study_tools.scope_sections(conn, _scope_uids(conn, session)):
            raise HTTPException(400, "草稿题型不在本次作答范围内")
        drafts = json.loads(session["scratch_json"])
        current = drafts.get(section, {"text": "", "revision": 0, "updated_at": None})
        if current["text"] == body.text:
            return current
        if current["revision"] != body.revision:
            raise HTTPException(409, "另一窗口已保存同题型的新草稿")
        current = {"text": body.text, "revision": body.revision + 1,
                   "updated_at": datetime.now().isoformat(timespec="microseconds")}
        drafts[section] = current
        conn.execute("UPDATE sessions SET scratch_json=? WHERE id=?", (json.dumps(drafts, ensure_ascii=False), sid))
        conn.commit()
        return current
    finally:
        conn.close()


def _paper_brief(p) -> dict:
    brief = {"paper_key": p["paper_key"], "exam_type": p["exam_type"], "year": p["year"], "month": p["month"], "set_no": p["set_no"]}
    return {**brief, **kaoyan.paper_fields(p)} if p["exam_type"] == "kaoyan" else brief


def _kaoyan_pdfs(conn, papers) -> dict[str, list]:
    """Whole-paper PDFs registered as materials.section='full'; paths are relative to ROOT for /api/pdf."""
    keys = {p["id"]: p["paper_key"] for p in papers}
    out: dict[str, list] = {key: [] for key in keys.values()}
    ids, ph = _ids(keys)
    for r in conn.execute(
        f"SELECT paper_id, kind, file_path FROM materials WHERE section='full' AND kind IN ('question','analysis') "
        f"AND paper_id IN ({ph}) ORDER BY paper_id, kind DESC, file_path", ids,
    ):
        out[keys[r["paper_id"]]].append({"label": kaoyan.PDF_LABEL[r["kind"]], "path": r["file_path"],
                                            "url": kaoyan.PDF_LINKS.get(keys[r["paper_id"]], {}).get(r["kind"])})
    return out


@app.get("/api/sessions/{sid}")
def get_session(sid: int):
    conn = db.connect()
    try:
        conn.execute("BEGIN")
        sess = _session_or_404(conn, sid)
        mock = _mock_status(conn, sess)
        strict = _strict_test_status(sess)
        expired = (mock and mock["phase"] == "finished") or (strict and strict["remaining_ms"] == 0)
        if expired and not sess["submitted_at"]:
            conn.rollback()
            submit_session(sid)
            conn.execute("BEGIN")
            sess = _session_or_404(conn, sid)
            mock = _mock_status(conn, sess)
            strict = _strict_test_status(sess)
        uids = _scope_uids(conn, sess)
        ph = ",".join("?" for _ in uids)
        submitted = bool(sess["submitted_at"])
        sealed_groups = _guard_result_access(conn, uids) if submitted or not (mock or strict) else set()
        sealed_sections = {(key, section) for key, section, group in sealed_groups}
        sealed_papers = {key for key, section in sealed_sections}
        rows = conn.execute(f"SELECT * FROM questions WHERE uid IN ({ph})", uids).fetchall()
        p = conn.execute("SELECT * FROM papers WHERE id=?", (sess["paper_id"],)).fetchone()
        paper_keys = sorted({r["paper_key"] for r in rows} | {p["paper_key"]})
        paper_ph = ",".join("?" for _ in paper_keys)
        papers = {row["paper_key"]: row for row in conn.execute(
            f"SELECT * FROM papers WHERE paper_key IN ({paper_ph}) ORDER BY paper_key", paper_keys)}
        exam_of = {key: papers[key]["exam_type"] if key in papers else kaoyan.exam_of_key(key) for key in paper_keys}
        ky = _kaoyan_context(conn, [r for r in rows if exam_of[r["paper_key"]] == "kaoyan"], with_answer=submitted)
        qs = [_question_public(r, submitted, exam_of[r["paper_key"]], ky) for r in rows]
        for question in qs:
            if ((mock or strict) and not submitted) or question["paper_key"] in sealed_papers:
                question["source_file"] = None
                question["source_url"] = None
        if p["exam_type"] == "kaoyan":
            qs = kaoyan.kaoyan_order(qs, uids)
        else:
            order = {s: i for i, s in enumerate(SECTION_ORDER)}
            qs.sort(key=lambda q: (order.get(q["section"], 99), q["q_index"]))
        section_test = sess["mode"] == "section_test"
        active_sections = mock["sections"] if mock and not submitted else None
        test_sections = {q["section"] for q in qs} if section_test else None
        if active_sections is not None:
            qs = [q for q in qs if q["section"] in active_sections]
            for q in qs:
                if q["section"] == "listening":
                    q["stem"] = ""
        smats = conn.execute(
            f"SELECT sm.*, p.paper_key FROM section_materials sm JOIN papers p ON p.id=sm.paper_id WHERE p.paper_key IN ({paper_ph}) "
            "ORDER BY p.paper_key, sm.section, sm.group_key", paper_keys,
        ).fetchall()
        sections_by_paper = {}
        kaoyan_mats: dict[str, list] = {}
        for r in smats:
            if (r["paper_key"], r["section"]) in sealed_sections:
                # Only the grouped postgraduate reading materials are reliably passage-specific.
                if (exam_of[r["paper_key"]] != "kaoyan" or r["section"] != "reading1"
                        or (r["paper_key"], r["section"], r["group_key"] or "main") in sealed_groups):
                    continue
            if active_sections is not None and r["section"] not in active_sections:
                continue
            if test_sections is not None and r["section"] not in test_sections:
                continue
            sections = sections_by_paper.setdefault(r["paper_key"], {})
            if exam_of[r["paper_key"]] == "kaoyan":
                kaoyan_mats.setdefault(r["paper_key"], []).append(r)  # normalized below, one paper at a time
                continue
            if active_sections is not None or (section_test and not submitted):
                sections.setdefault(r["section"], {})[r["group_key"] or "main"] = {
                    "directions": r["directions"],
                    "content": mock_exam.exam_content(r["section"], json.loads(r["content_json"] or "{}")),
                }
                continue
            sections.setdefault(r["section"], {})[r["group_key"] or "main"] = {
                "directions": r["directions"],
                "content": json.loads(r["content_json"] or "{}") if r["content_json"] else {},
                "translation": json.loads(r["translation_json"] or "{}") if r["translation_json"] else {},
                "analysis_text": r["analysis_text"],
                "status": r["status"],
            }
        if kaoyan_mats:
            ids = [papers[key]["id"] for key in kaoyan_mats]
            layouts = {**_kaoyan_layouts(conn, [pid for pid in ids if pid not in ky.layouts]), **ky.layouts}
            reading_groups = {(q["paper_key"], q["group_key"] or "main") for q in qs if q["section"] == "reading1"}
            for key, mats in kaoyan_mats.items():
                if section_test:
                    mats = [r for r in mats if r["section"] != "reading1" or (key, r["group_key"] or "main") in reading_groups]
                # Reference translations, model essays and paragraph translations appear only after submission.
                sections_by_paper[key] = kaoyan.materials(mats, layouts.get(papers[key]["id"]), include_refs=submitted)
        result = {
            "session": {
                "id": sess["id"], "paper_id": sess["paper_id"], "mode": sess["mode"],
                "session_key": sess["session_key"],
                "paper_key": p["paper_key"], "started_at": sess["started_at"],
                "submitted_at": sess["submitted_at"],
                "answers": json.loads(sess["answers_json"] or "{}"),
                "current_uid": sess["current_uid"],
                "elapsed_sec": strict["elapsed_sec"] if strict else sess["elapsed_sec"], "audio_pos": sess["audio_pos"],
                "audio_paper_key": sess["audio_paper_key"] or p["paper_key"],
                "state_revision": sess["state_revision"],
                "revealed": json.loads(sess["revealed_uids"] or "[]"),
                "reveal_times": json.loads(sess["reveal_times_json"]),
                "scope": uids,
                "mock": mock,
                "strict_test": strict,
                "result": json.loads(sess["result_json"]) if sess["result_json"] else None,
            },
            "paper": _kaoyan_paper(p) if p["exam_type"] == "kaoyan" else dict(p),
            "questions": qs, "sections": sections_by_paper.get(p["paper_key"], {}),
            "sections_by_paper": sections_by_paper,
            "audio_by_paper": {row["paper_key"]: f"/api/audio/{row['paper_key']}" if _audio_available(row["audio_path"]) else None
                               for row in conn.execute(f"SELECT paper_key, audio_path FROM papers WHERE paper_key IN ({paper_ph})", paper_keys)},
            "audio_url": f"/api/audio/{p['paper_key']}" if _audio_available(p["audio_path"]) else None,
            "audio_edition": AUDIO_EDITION,
            "papers_by_key": {key: _paper_brief(row) for key, row in papers.items()},
        }
        kaoyan_papers = [row for row in papers.values() if row["exam_type"] == "kaoyan" and row["paper_key"] not in sealed_papers]
        if ((active_sections is not None and "listening" not in active_sections) or
                (test_sections is not None and "listening" not in test_sections)):
            result["audio_url"] = None
            result["audio_by_paper"] = {}
        if kaoyan_papers and (submitted or not strict):
            result["pdfs_by_paper"] = _kaoyan_pdfs(conn, kaoyan_papers)
        return result
    finally:
        conn.close()


@app.put("/api/sessions/{sid}")
@app.post("/api/sessions/{sid}")  # sendBeacon uses POST when a tab closes or reloads.
def save_state(sid: int, body: SaveState):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        sess = _session_or_404(conn, sid)
        if sess["submitted_at"]:
            raise HTTPException(400, "已交卷，不能再修改作答")
        mock = _mock_status(conn, sess)
        if mock and mock["phase"] == "finished":
            raise HTTPException(409, "模考时间已到，请打开交卷结果")
        strict = _strict_test_status(sess)
        if strict and strict["remaining_ms"] == 0:
            _grade_session(conn, sess, elapsed_sec=strict["limit_sec"], automatic=True)
            conn.commit()
            raise HTTPException(400, "模考时间已到，已自动交卷")
        versioned = body.client_id is not None or body.client_revision is not None or body.base_revision is not None
        if versioned:
            if body.client_id is None or body.client_revision is None or body.base_revision is None:
                raise HTTPException(400, "保存版本字段不完整")
            if body.client_id == sess["state_client_id"]:
                if body.client_revision <= sess["state_client_revision"]:
                    return {"ok": True, "ignored": True, "state_revision": sess["state_revision"]}
            elif body.base_revision != sess["state_revision"]:
                raise HTTPException(409, "另一页面已修改此练习，请保留当前作答并刷新核对")
        scope = _scope_uids(conn, sess)
        ph = ",".join("?" for _ in scope)
        questions = {row["uid"]: row for row in conn.execute(
            f"SELECT * FROM questions WHERE uid IN ({ph})", scope,
        )}
        answers = json.loads(sess["answers_json"] or "{}")
        if body.answers is not None:
            if any(uid not in questions for uid in body.answers):
                raise HTTPException(400, "作答包含本次练习范围以外的题目")
            for uid, value in body.answers.items():
                value = _normalize_answer(conn, questions[uid], value)
                if mock and questions[uid]["section"] not in mock["sections"]:
                    if (value or None) != answers.get(uid):
                        raise HTTPException(422, "该题型在当前模考阶段已锁定")
                    continue
                if value is None or value == "":
                    answers.pop(uid, None)
                else:
                    answers[uid] = value
        cur = sess["current_uid"] if "current_uid" not in body.model_fields_set else body.current_uid
        if cur is not None and cur not in questions:
            raise HTTPException(400, "当前题目不在本次练习范围内")
        elapsed = sess["elapsed_sec"] if body.elapsed_sec is None else body.elapsed_sec
        audio = sess["audio_pos"] if body.audio_pos is None else body.audio_pos
        audio_key = body.audio_paper_key if body.audio_paper_key is not None else sess["audio_paper_key"]
        if audio_key is not None and audio_key not in {q["paper_key"] for q in questions.values()}:
            raise HTTPException(400, "音频所属试卷不在本次练习范围内")
        if mock:
            elapsed = mock["elapsed_sec"]
            audio = mock["listen_offset_sec"] or 0
        elif strict:
            elapsed = strict["elapsed_sec"]
        revision = sess["state_revision"] + 1
        conn.execute(
            "UPDATE sessions SET answers_json=?, current_uid=?, elapsed_sec=?, audio_pos=?, audio_paper_key=?, "
            "state_revision=?, state_client_id=?, state_client_revision=?, "
            "updated_at=datetime('now','localtime') WHERE id=?",
            (json.dumps(answers, ensure_ascii=False), cur, elapsed, audio, audio_key,
             revision, body.client_id, body.client_revision or 0, sid),
        )
        conn.commit()
        return {"ok": True, "saved": len(answers), "state_revision": revision}
    finally:
        conn.close()


@app.post("/api/sessions/{sid}/reveal")
def mark_revealed(sid: int, body: RevealBody):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        sess = _session_or_404(conn, sid)
        if body.uid not in _scope_uids(conn, sess):
            raise HTTPException(400, "题目不在本次练习范围内")
        if sess["submitted_at"]:
            return {"ok": True}
        if sess["mode"] == "mock" or sess["strict_limit_sec"] is not None:
            raise HTTPException(409, "交卷后可查看模考解析")
        response = {"ok": True}
        times = json.loads(sess["reveal_times_json"])
        if sess["mode"] == "section_test":
            detail = _question_details(conn, body.uid, sid)
            times.setdefault(body.uid, datetime.now().isoformat(timespec="seconds"))
            response.update(detail=detail, revealed_at=times[body.uid])
        else:
            question = conn.execute("SELECT paper_id, section FROM questions WHERE uid=?", (body.uid,)).fetchone()
            if question and question["section"] in _active_exam_sections(conn, question["paper_id"]):
                raise HTTPException(409, "对应模考交卷后可查看解析")
        rev = set(json.loads(sess["revealed_uids"] or "[]"))
        rev.add(body.uid)
        conn.execute("UPDATE sessions SET revealed_uids=?, reveal_times_json=? WHERE id=?",
                     (json.dumps(sorted(rev)), json.dumps(times), sid))
        conn.commit()
        return response
    finally:
        conn.close()


@app.post("/api/sessions/{sid}/submit")
def submit_session(sid: int):
    """Grade any submitted practice or mock within a single write transaction."""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        session = _session_or_404(conn, sid)
        mock = _mock_status(conn, session)
        strict = _strict_test_status(session)
        if session["submitted_at"] or (not mock and not strict):
            _guard_result_access(conn, _scope_uids(conn, session))
        if mock and not session["submitted_at"] and mock["phase"] in {"writing", "listening"}:
            raise HTTPException(409, "阅读与翻译阶段开放主动交卷")
        clock = mock or strict
        automatic = mock["phase"] == "finished" if mock else bool(strict and strict["remaining_ms"] == 0)
        result = _grade_session(conn, session, elapsed_sec=clock["elapsed_sec"] if clock else None, automatic=automatic)
        conn.commit()
        return result
    finally:
        conn.close()


def _grade_session(conn, sess, *, elapsed_sec=None, automatic=False):
    sid = sess["id"]
    if sess["submitted_at"]:
        return {"ok": True, "already": True,
                "result": json.loads(sess["result_json"]) if sess["result_json"] else None}
    uids = _scope_uids(conn, sess)
    ph = ",".join("?" for _ in uids)
    qrows = {r["uid"]: r for r in conn.execute(
        f"SELECT * FROM questions WHERE uid IN ({ph})", uids
    ).fetchall()}
    paper = conn.execute("SELECT exam_type, year FROM papers WHERE id=?", (sess["paper_id"],)).fetchone()
    is_kaoyan = paper is not None and paper["exam_type"] == "kaoyan"
    if is_kaoyan:
        # Statistics follow the exam order, so per_section reads 完形 → 阅读 → 新题型.
        uids = [q["uid"] for q in kaoyan.kaoyan_order([qrows[uid] for uid in uids if uid in qrows], uids)]
    answers = json.loads(sess["answers_json"] or "{}")
    revealed = set(json.loads(sess["revealed_uids"] or "[]"))
    detail = {}
    per_section: dict[str, dict[str, int]] = {}
    for uid in uids:
        q = qrows.get(uid)
        if q is None:
            continue
        choice = answers.get(uid)
        obj = q["section"] in OBJECTIVE_SECTIONS
        if not obj:
            detail[uid] = {"kind": "subjective", "text": choice if isinstance(choice, str) else ""}
            continue
        if not q["answer"]:
            detail[uid] = {"kind": "objective", "verdict": "no_key",
                           "choice": choice or None, "revealed": uid in revealed}
            st = per_section.setdefault(q["section"], {
                "correct": 0, "wrong": 0, "unanswered": 0, "no_key": 0, "revealed": 0})
            st["no_key"] += 1
            st["revealed"] += int(uid in revealed)
            continue
        verdict = "unanswered" if not choice else ("correct" if choice == q["answer"] else "wrong")
        detail[uid] = {"kind": "objective", "verdict": verdict,
                       "choice": choice or None, "answer": q["answer"],
                       "revealed": uid in revealed}
        st = per_section.setdefault(q["section"], {
            "correct": 0, "wrong": 0, "unanswered": 0, "no_key": 0, "revealed": 0})
        st[verdict] += 1
        if uid in revealed:
            st["revealed"] += 1
    correct = sum(1 for d in detail.values()
                  if d.get("kind") == "objective" and d["verdict"] == "correct")
    wrong = sum(1 for d in detail.values()
                if d.get("kind") == "objective" and d["verdict"] == "wrong")
    unanswered = sum(1 for d in detail.values()
                     if d.get("kind") == "objective" and d["verdict"] == "unanswered")
    no_key = sum(1 for d in detail.values()
                 if d.get("kind") == "objective" and d["verdict"] == "no_key")
    graded = correct + wrong
    labels = kaoyan.SECTION_CN if is_kaoyan else SECTION_CN
    result = {
        "submitted_at": datetime.now().isoformat(timespec="seconds"),
        "correct": correct, "wrong": wrong, "unanswered": unanswered,
        "no_key": no_key,
        "accuracy": round(correct / graded, 4) if graded else None,
        "per_section": {labels.get(k, k): v for k, v in per_section.items()},
        "detail": detail,
        "note": kaoyan.RESULT_NOTE if is_kaoyan else "正确率为客观题正确数/已作答且有标准答案的题数，非四六级考试成绩。",
    }
    if is_kaoyan and sess["mode"] == "full" and paper["year"] >= kaoyan.SCORE_FROM_YEAR:
        # Extra key: _backup_result ignores it, and backups carry result_json verbatim.
        result["score"] = kaoyan.score((qrows[uid]["section"], d["verdict"]) for uid, d in detail.items()
                                       if d.get("kind") == "objective")
    if sess["mode"] == "section_test":
        result["test_sections"] = list(dict.fromkeys(qrows[uid]["section"] for uid in uids if uid in qrows))
        result["revealed_count"] = len(revealed.intersection(uids))
        if sess["strict_limit_sec"] is not None:
            result["elapsed_sec"] = elapsed_sec if elapsed_sec is not None else sess["elapsed_sec"]
    if automatic:
        result["auto_submitted"] = True
    conn.execute(
        "UPDATE sessions SET submitted_at=datetime('now','localtime'), result_json=?, elapsed_sec=COALESCE(?, elapsed_sec) "
        "WHERE id=?",
        (json.dumps(result, ensure_ascii=False), elapsed_sec, sid),
    )
    for uid, d in detail.items():
        if d.get("kind") == "objective" and d["verdict"] == "wrong":
            changed_at = datetime.now().isoformat(timespec="microseconds")
            conn.execute(
                "INSERT INTO wrong_book(uid, session_id, wrong_count, last_wrong_at, updated_at) "
                "VALUES(?,?,1,?,?) "
                "ON CONFLICT(uid) DO UPDATE SET wrong_count=wrong_count+1, "
                "resolved=0, session_id=excluded.session_id, "
                "last_wrong_at=excluded.last_wrong_at, updated_at=excluded.updated_at",
                (uid, sid, changed_at, changed_at),
            )
        elif d.get("kind") == "objective" and d["verdict"] == "correct" and not d["revealed"]:
            conn.execute("UPDATE wrong_book SET resolved=1, updated_at=? WHERE uid=?",
                         (datetime.now().isoformat(timespec="microseconds"), uid))
    return {"ok": True, "result": result}


@app.get("/api/sessions/{sid}/result")
def get_result(sid: int):
    conn = db.connect()
    try:
        conn.execute("BEGIN")
        sess = _session_or_404(conn, sid)
        if not sess["result_json"]:
            raise HTTPException(400, "尚未交卷")
        _guard_result_access(conn, _scope_uids(conn, sess))
        return json.loads(sess["result_json"])
    finally:
        conn.close()


@app.get("/api/history")
def history(limit: int = Query(100, ge=1, le=1000)):
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT s.id, s.mode, s.started_at, s.submitted_at, s.result_json, s.strict_limit_sec, "
            "p.paper_key, p.year, p.month, p.set_no, p.exam_type "
            "FROM sessions s JOIN papers p ON p.id=s.paper_id "
            "WHERE s.submitted_at IS NOT NULL ORDER BY s.submitted_at DESC, s.id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            exam = d.pop("exam_type")
            res = json.loads(d.pop("result_json") or "{}")
            d["correct"] = res.get("correct")
            d["wrong"] = res.get("wrong")
            d["accuracy"] = res.get("accuracy")
            limit = d.pop("strict_limit_sec")
            if d["mode"] == "section_test":
                d["sections"] = res.get("test_sections", [])
                d["revealed_count"] = res.get("revealed_count", 0)
                if limit is not None:
                    d["strict_limit_sec"] = limit
            if res.get("auto_submitted"):
                d["auto_submitted"] = True
            if exam == "kaoyan":
                d.update(exam_type=exam, **kaoyan.paper_fields(r))
                if isinstance(res.get("score"), dict):
                    d["score"] = {"earned": res["score"].get("earned"), "total": res["score"].get("total")}
            out.append(d)
        return {"history": out}
    finally:
        conn.close()


# ================================================================ 解析（单题）
@app.get("/api/questions/{uid}")
def question_detail(uid: str, session: int | None = None):
    conn = db.connect()
    try:
        if session is not None:
            active = conn.execute("SELECT * FROM sessions WHERE id=?", (session,)).fetchone()
            if active and not active["submitted_at"]:
                if active["mode"] == "mock" or active["strict_limit_sec"] is not None:
                    raise HTTPException(409, "交卷后可查看模考解析")
                if active["mode"] == "section_test" and uid not in json.loads(active["revealed_uids"]):
                    raise HTTPException(409, "请通过专项测试页面查看解析")
        return _question_details(conn, uid, session)
    finally:
        conn.close()


def _question_details(conn, uid, session):
    r = conn.execute("SELECT * FROM questions WHERE uid=?", (uid,)).fetchone()
    if r is None:
        raise HTTPException(404, "题目不存在")
    if r["section"] in _active_exam_sections(conn, r["paper_id"]):
        raise HTTPException(409, "对应模考交卷后可查看解析")
    paper = conn.execute("SELECT exam_type FROM papers WHERE id=?", (r["paper_id"],)).fetchone()
    exam = paper["exam_type"] if paper else kaoyan.exam_of_key(r["paper_key"])
    if exam == "kaoyan":
        # The UI records a reveal before opening this, so references and evidence are always included.
        ky = _kaoyan_context(conn, [r], with_answer=True)
        q = _question_public(r, True, exam, ky)
        mats = _kaoyan_sections(conn, r["paper_id"], True, ky.layouts.get(r["paper_id"]), r["section"]).get(r["section"], {})
        if session is not None:
            # A practice page asks with its session: until that session is submitted, only this question's own references.
            sess = conn.execute("SELECT submitted_at FROM sessions WHERE id=?", (session,)).fetchone()
            if sess is None or not sess["submitted_at"]:
                mats = kaoyan.own_references(mats, r)
        q["materials"] = list(mats.values())
    else:
        q = _question_public(r, with_answer=True, exam=exam)
        mats = conn.execute(
            "SELECT * FROM section_materials WHERE paper_id=? AND section=? ORDER BY section, group_key",
            (r["paper_id"], r["section"]),
        ).fetchall()
        q["materials"] = [
            {"group_key": m["group_key"], "directions": m["directions"],
             "content": json.loads(m["content_json"] or "{}") if m["content_json"] else {},
             "translation": json.loads(m["translation_json"] or "{}") if m["translation_json"] else {},
             "analysis_text": m["analysis_text"]}
            for m in mats
        ]
    note = conn.execute("SELECT text FROM notes WHERE uid=?", (uid,)).fetchone()
    fav = conn.execute("SELECT 1 FROM favorites WHERE uid=?", (uid,)).fetchone()
    q["note"] = note["text"] if note else ""
    q["favorite"] = bool(fav)
    return q


def _writing_attempt(conn, sid, uid):
    session = _session_or_404(conn, sid)
    if not session["submitted_at"]:
        raise HTTPException(409, "交卷后可修改写作与翻译")
    result = json.loads(session["result_json"] or "{}").get("detail", {}).get(uid)
    if not result or result.get("kind") != "subjective" or uid not in _scope_uids(conn, session):
        raise HTTPException(404, "本次作答没有这道主观题")
    question = conn.execute("SELECT section,paper_id,qtype FROM questions WHERE uid=?", (uid,)).fetchone()
    if not question or question["qtype"] not in writing_revision.TYPES:
        raise HTTPException(404, "题目不支持改稿")
    if question["section"] in _active_exam_sections(conn, question["paper_id"]):
        raise HTTPException(409, "当前正在考这套卷的对应题型，交卷后再改稿")
    return session, result


@app.get("/api/sessions/{sid}/writing-revision/{uid}")
def writing_comparison(sid: int, uid: str):
    with closing(db.connect()) as conn:
        conn.execute("BEGIN")
        session, result = _writing_attempt(conn, sid, uid)
        saved = json.loads(session["writing_revisions_json"]).get(uid)
        return writing_revision.comparison(_question_details(conn, uid, sid), result.get("text") or "",
                                           saved, session["session_key"])


@app.put("/api/sessions/{sid}/writing-revision/{uid}")
def save_writing_revision(sid: int, uid: str, body: writing_revision.RevisionInput):
    with closing(db.connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        session, _ = _writing_attempt(conn, sid, uid)
        revisions = json.loads(session["writing_revisions_json"])
        old = revisions.get(uid, {})
        if session["session_key"] != body.session_key:
            raise HTTPException(409, "作答记录已更换，请重新打开")
        if not body.text.strip() or not body.reason.strip():
            raise HTTPException(422, "请填写二稿和修改理由")
        if old.get("text") == body.text and old.get("reason") == body.reason:
            return old
        if body.expected_at != old.get("updated_at"):
            raise HTTPException(409, "已有另一份二稿更新，请保留本页内容，重新打开后核对")
        entry = {"text":body.text, "reason":body.reason, "updated_at":datetime.now().isoformat(timespec="microseconds")}
        revisions[uid] = entry
        conn.execute("UPDATE sessions SET writing_revisions_json=? WHERE id=?",
                     (json.dumps(revisions, ensure_ascii=False), sid))
        conn.commit()
        return entry


class ReadingReflection(BaseModel):
    session_key: str = Field(min_length=1, max_length=64)
    cause: str = Field(min_length=1, max_length=24)
    quote: str = Field(default="", max_length=1000)
    note: str = Field(default="", max_length=1500)
    action: str = Field(default="", max_length=500)
    expected_at: str | None = Field(default=None, max_length=40)


def _reading_attempt(conn, uid, sid):
    q = conn.execute("SELECT * FROM questions WHERE uid=?", (uid,)).fetchone()
    if not q or q["section"] not in reading_review.SECTIONS:
        raise HTTPException(404, "这道题没有阅读复盘")
    if q["section"] in _active_exam_sections(conn,q["paper_id"]):
        raise HTTPException(409, "本次模考交卷后可查看阅读证据")
    if sid is None:
        last = conn.execute("SELECT session_id FROM wrong_book WHERE uid=?", (uid,)).fetchone()
        sid = last["session_id"] if last else None
    s = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if s and not s["submitted_at"]: raise HTTPException(409, "交卷后可复盘阅读错题")
    result = json.loads(s["result_json"] or "{}").get("detail",{}).get(uid) if s else None
    if not result or result.get("verdict") != "wrong": raise HTTPException(404, "没有这道题已判错的作答记录")
    return q,s,result


@app.get("/api/questions/{uid}/reading-review")
def reading_mistake(uid: str, session: int | None = None):
    from urllib.parse import quote
    with closing(db.connect()) as conn:
        conn.execute("BEGIN")
        q,s,result = _reading_attempt(conn,uid,session)
        def sources(material):
            paths = []
            full = cet_media.resource(PRINT_PAPERS, q["paper_key"], ".pdf")
            if full: paths.append((full, f"/api/papers/{quote(q['paper_key'])}/original-pdf"))
            if material and material["source_file"]:
                rel = material["source_file"]
                paths.append((_safe_source_path(rel,PDF_ROOT),"/api/pdf?path="+quote(rel,safe="")))
            return paths
        reviews = json.loads(s["reading_reviews_json"])
        return {"session":s["id"],"session_key":s["session_key"],"uid":uid,**reading_review.describe(conn,q,result,reviews.get(uid),sources)}


@app.put("/api/questions/{uid}/reading-review")
def save_reading_mistake(uid: str, session: int, body: ReadingReflection):
    with closing(db.connect()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        q,s,_ = _reading_attempt(conn,uid,session)
        reviews = json.loads(s["reading_reviews_json"])
        old = reviews.get(uid,{})
        if s["session_key"] != body.session_key or old.get("updated_at") != body.expected_at:
            raise HTTPException(409, "另一处已更新这道题的复盘，请重新读取后保存")
        if body.cause not in reading_review.CAUSES: raise HTTPException(422, "请选择自己的错因")
        selected = body.quote.strip()
        if selected and not reading_review.exact(reading_review.source_blocks(q,reading_review.material_for(conn,q)),selected):
            raise HTTPException(422, "请从本题原文选取一段可唯一定位的连续文字")
        reviews[uid] = {"cause":body.cause,"quote":selected,"note":body.note.strip(),"action":body.action.strip(),
                        "updated_at":datetime.now().isoformat(timespec="microseconds")}
        conn.execute("UPDATE sessions SET reading_reviews_json=? WHERE id=?", (json.dumps(reviews,ensure_ascii=False),session))
        conn.commit()
        return reviews[uid]


# ================================================================ 收藏 / 笔记 / 人工校正
class NoteBody(BaseModel):
    text: str = Field(max_length=10000)


class FixBody(BaseModel):
    field: str          # answer / stem
    value: Any


@app.post("/api/favorites/{uid}")
def add_favorite(uid: str):
    conn = db.connect()
    try:
        _question_or_404(conn, uid)
        conn.execute("INSERT OR IGNORE INTO favorites(uid) VALUES(?)", (uid,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.delete("/api/favorites/{uid}")
def del_favorite(uid: str):
    conn = db.connect()
    try:
        conn.execute("DELETE FROM favorites WHERE uid=?", (uid,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.put("/api/notes/{uid}")
def save_note(uid: str, body: NoteBody):
    conn = db.connect()
    try:
        _question_or_404(conn, uid)
        conn.execute(
            "INSERT INTO notes(uid, text, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(uid) DO UPDATE SET text=excluded.text, "
            "updated_at=excluded.updated_at",
            (uid, body.text, datetime.now().isoformat(timespec="microseconds")),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/questions/{uid}/fix")
def manual_fix(uid: str, body: FixBody):
    """人工校正：写入题目并锁定，不再被后续导入覆盖。"""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        question = _question_or_404(conn, uid)
        value = _normalize_fix(conn, question, body.field, body.value)
        conn.execute(f"UPDATE questions SET {body.field}=?, manual_locked=1 WHERE uid=?", (value, uid))
        conn.execute(
            "INSERT INTO manual_fixes(uid, field, value, created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(uid, field) DO UPDATE SET value=excluded.value, created_at=excluded.created_at",
            (uid, body.field, json.dumps(value, ensure_ascii=False), datetime.now().isoformat(timespec="microseconds")),
        )
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ================================================================ 复习
def _review_papers(conn, rows) -> tuple[dict, dict]:
    """Paper rows and kaoyan layouts behind wrong-book / favorite rows, read once per request."""
    ids, ph = _ids(r["paper_id"] for r in rows)
    papers = {p["id"]: p for p in conn.execute(
        f"SELECT id, paper_key, exam_type, year, month, set_no FROM papers WHERE id IN ({ph})", ids)} if ids else {}
    return papers, _kaoyan_layouts(conn, [pid for pid, p in papers.items() if p["exam_type"] == "kaoyan"])


def _review_row(r, row: dict, papers: dict, layouts: dict) -> dict:
    """Kaoyan rows gain paper and layout fields plus a readable preview; CET rows stay exactly as they were."""
    paper = papers.get(r["paper_id"])
    if paper is None or paper["exam_type"] != "kaoyan":
        return row
    layout = layouts.get(r["paper_id"])
    variant = kaoyan.question_variant(r["section"], layout)
    row.update(section_cn=kaoyan.section_label(r["section"], variant), options=kaoyan.clean_options(row["options"]),
               exam_type="kaoyan", year=paper["year"], month=paper["month"], set_no=paper["set_no"], **kaoyan.paper_fields(paper),
               group_key=r["group_key"], variant=variant, preview=kaoyan.preview(r["section"], r["q_no"], r["stem"], layout))
    return row


@app.get("/api/review/wrong")
def wrong_book():
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT w.uid, w.session_id, s.reading_reviews_json, w.wrong_count, w.first_wrong_at, w.last_wrong_at, w.resolved, "
            "q.section, q.q_no, q.stem, q.paper_key, q.options_json, q.answer, q.status, q.flags_json, q.paper_id, q.group_key "
            "FROM wrong_book w JOIN questions q ON q.uid=w.uid LEFT JOIN sessions s ON s.id=w.session_id "
            "ORDER BY w.resolved ASC, w.last_wrong_at DESC",
        ).fetchall()
        papers, layouts = _review_papers(conn, rows)
        out = []
        for r in rows:
            flags = json.loads(r["flags_json"] or "[]")
            cause = json.loads(r["reading_reviews_json"] or "{}").get(r["uid"],{}).get("cause")
            out.append(_review_row(r, {
                "uid": r["uid"], "wrong_count": r["wrong_count"],
                "reading_cause": cause, "reading_cause_label": reading_review.CAUSES[cause][0] if cause in reading_review.CAUSES else None,
                "reading_session": r["session_id"] if r["section"] in reading_review.SECTIONS else None,
                "last_wrong_at": r["last_wrong_at"], "resolved": bool(r["resolved"]),
                "section": r["section"], "section_cn": SECTION_CN.get(r["section"], r["section"]),
                "q_no": r["q_no"], "stem": (r["stem"] or "")[:120],
                "paper_key": r["paper_key"],
                "options": json.loads(r["options_json"] or "[]"),
                "has_answer": r["answer"] is not None,
                "status": r["status"], "flags": flags if isinstance(flags, list) else [],
            }, papers, layouts))
        return {"wrong": out}
    finally:
        conn.close()


@app.get("/api/review/favorites")
def favorites_list():
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT f.uid, f.created_at, q.section, q.q_no, q.stem, q.paper_key, q.options_json, q.paper_id, q.group_key "
            "FROM favorites f JOIN questions q ON q.uid=f.uid ORDER BY f.created_at DESC",
        ).fetchall()
        papers, layouts = _review_papers(conn, rows)
        return {"favorites": [_review_row(r, {
            "uid": r["uid"], "created_at": r["created_at"],
            "section": r["section"], "section_cn": SECTION_CN.get(r["section"], r["section"]),
            "q_no": r["q_no"], "stem": (r["stem"] or "")[:120], "paper_key": r["paper_key"],
            "options": json.loads(r["options_json"] or "[]"),
        }, papers, layouts) for r in rows]}
    finally:
        conn.close()


# ================================================================ 导入报告
@app.get("/api/report")
def import_report(exam: ExamType | None = None):
    data = {}
    if exam != "kaoyan":  # import-report.json is written by the CET importer and knows no kaoyan paper.
        report_path = PROJECT / "data" / "import-report.json"
        if not report_path.exists():
            raise HTTPException(404, "尚未生成导入报告")
        data = json.loads(report_path.read_text(encoding="utf-8"))
    conn = db.connect()
    try:
        issues = [dict(r) for r in conn.execute(
            "SELECT paper_key, section, uid, level, message FROM import_issues "
            "ORDER BY paper_key, section"
        ).fetchall()]
        stats = conn.execute(
            "SELECT COUNT(DISTINCT paper_key) papers, COUNT(*) questions, "
            "SUM(answer IS NOT NULL) answers FROM questions"
        ).fetchone()
        obj = conn.execute(
            "SELECT COUNT(*) n, SUM(answer IS NOT NULL) a FROM questions "
            "WHERE qtype IN ('mcq','blank','match')"
        ).fetchone()
        subj = conn.execute(
            "SELECT COUNT(*) n FROM questions WHERE qtype IN ('essay','translation')"
        ).fetchone()
        # Count papers, not material rows: a kaoyan paper has separate Part A / Part B essays.
        essays = conn.execute(
            "SELECT COUNT(DISTINCT paper_id) c FROM section_materials WHERE section='writing' "
            "AND content_json LIKE '%model_essay%'"
        ).fetchone()
        trans = conn.execute(
            "SELECT COUNT(DISTINCT paper_id) c FROM section_materials WHERE section='translation' "
            "AND content_json LIKE '%reference_translation%'"
        ).fetchone()
        if exam:
            keys = {r[0] for r in conn.execute("SELECT paper_key FROM papers WHERE exam_type=?", (exam,))}
            issues = [r for r in issues if r["paper_key"] in keys]
            data["papers"] = [r for r in data.get("papers", []) if r["paper_key"] in keys]
            stats = conn.execute("SELECT COUNT(DISTINCT q.paper_key) papers, COUNT(*) questions, SUM(q.answer IS NOT NULL) answers FROM questions q JOIN papers p ON q.paper_id=p.id WHERE p.exam_type=?", (exam,)).fetchone()
            obj = conn.execute("SELECT COUNT(*) n, SUM(q.answer IS NOT NULL) a FROM questions q JOIN papers p ON q.paper_id=p.id WHERE p.exam_type=? AND q.qtype IN ('mcq','blank','match')", (exam,)).fetchone()
            subj = conn.execute("SELECT COUNT(*) n FROM questions q JOIN papers p ON q.paper_id=p.id WHERE p.exam_type=? AND q.qtype IN ('essay','translation')", (exam,)).fetchone()
            essays = conn.execute("SELECT COUNT(DISTINCT s.paper_id) c FROM section_materials s JOIN papers p ON s.paper_id=p.id WHERE p.exam_type=? AND s.section='writing' AND s.content_json LIKE '%model_essay%'", (exam,)).fetchone()
            trans = conn.execute("SELECT COUNT(DISTINCT s.paper_id) c FROM section_materials s JOIN papers p ON s.paper_id=p.id WHERE p.exam_type=? AND s.section='translation' AND s.content_json LIKE '%reference_translation%'", (exam,)).fetchone()
        summary = {
            "papers": stats["papers"], "questions": stats["questions"],
            "objective": {"questions": obj["n"], "with_answers": obj["a"]},
            "subjective": subj["n"],
            "writing_with_model_essay": essays["c"],
            "translation_with_reference": trans["c"],
            "generated_at": data.get("generated_at"),
        }
        if exam == "kaoyan":
            return _kaoyan_report(conn, summary, issues)
        return {
            "summary": summary,
            "papers": data.get("papers", []),
            "issues": issues,
        }
    finally:
        conn.close()


def _kaoyan_report(conn, summary: dict, import_issues: list) -> dict:
    """题库报告（考研）：逐套明细、答案核验分布与待核对清单都取自数据库。"""
    papers = conn.execute("SELECT * FROM papers WHERE exam_type='kaoyan' ORDER BY year DESC, set_no").fetchall()
    created = conn.execute("SELECT MAX(created_at) FROM papers WHERE exam_type='kaoyan'").fetchone()[0]
    summary["generated_at"] = created.replace(" ", "T") if created else None
    counts: dict[int, dict] = {}
    for r in conn.execute(
        "SELECT q.paper_id, q.section, COUNT(*) n, SUM(q.answer IS NOT NULL) a FROM questions q "
        "JOIN papers p ON p.id=q.paper_id WHERE p.exam_type='kaoyan' GROUP BY q.paper_id, q.section"
    ):
        counts.setdefault(r["paper_id"], {})[r["section"]] = {"questions": r["n"], "answers": r["a"] or 0}
    with_essay = {r[0] for r in conn.execute(
        "SELECT DISTINCT paper_id FROM section_materials WHERE section='writing' AND content_json LIKE '%model_essay%'")}
    with_reference = {r[0] for r in conn.execute(
        "SELECT DISTINCT paper_id FROM section_materials WHERE section='translation' AND content_json LIKE '%reference_translation%'")}
    joined = _has_table(conn, "answer_checks")
    checks = conn.execute(
        "SELECT q.uid, q.paper_id, q.paper_key, q.section, q.q_no, q.answer, q.manual_locked, "
        + ("a.status, a.answer AS checked_answer, a.summary " if joined else "NULL AS status, NULL AS checked_answer, NULL AS summary ")
        + "FROM questions q JOIN papers p ON p.id=q.paper_id "
        + ("LEFT JOIN answer_checks a ON a.uid=q.uid " if joined else "")
        + "WHERE p.exam_type='kaoyan' AND q.section IN ('cloze','reading1','matching') ORDER BY q.paper_key, q.q_no"
    ).fetchall()
    statuses: dict[int, list] = {}
    # Ordered by paper, then coverage note, import issues and per-question checks (in q_no order).
    issues = [(r["paper_key"], 1, i, r) for i, r in enumerate(import_issues)]
    for r in checks:
        status = "manual" if r["manual_locked"] else r["status"] or "source_only"
        statuses.setdefault(r["paper_id"], []).append(status)
        base = {"paper_key": r["paper_key"], "section": r["section"], "uid": r["uid"]}
        if status in ("disputed_resolved", "disputed_unresolved"):
            issues.append((r["paper_key"], 2, r["q_no"], {**base, "level": "info" if status == "disputed_resolved" else "warn",
                                                          "message": r["summary"] or kaoyan.CHECK_SUMMARY[status]}))
        if r["status"] and status != "manual" and r["checked_answer"] != r["answer"]:
            issues.append((r["paper_key"], 2, r["q_no"], {**base, "level": "warn",
                                                          "message": f"答案核验记录已过期：核对时为 {r['checked_answer'] or '空'}，题库现为 {r['answer'] or '空'}"}))
    for p in papers:
        note = kaoyan.coverage_note(p["year"])
        if note:
            issues.append((p["paper_key"], 0, 0, {"paper_key": p["paper_key"], "section": None, "uid": None, "level": "info", "message": note}))
    rows = []
    for p in papers:
        sections = {}
        for section in kaoyan.SECTION_ORDER:
            if section in counts.get(p["id"], {}):
                sections[section] = dict(counts[p["id"]][section])
                if section == "writing":
                    sections[section]["essay"] = p["id"] in with_essay
                elif section == "translation":
                    sections[section]["reference_translation"] = p["id"] in with_reference
        rows.append({"paper_key": p["paper_key"], **kaoyan.paper_fields(p), "coverage_note": kaoyan.coverage_note(p["year"]),
                     "sections": sections, "answer_check_counts": kaoyan.check_counts(statuses.get(p["id"], []))})
    meta = conn.execute("SELECT value FROM meta WHERE key='kaoyan_answer_checks'").fetchone()
    try:
        sources = json.loads(meta["value"]) if meta else None
    except ValueError:
        sources = None
    return {
        "summary": summary,
        "answer_checks": kaoyan.check_counts(s for values in statuses.values() for s in values),
        "answer_sources": sources,
        "papers": rows,
        "issues": [item for *_, item in sorted(issues, key=lambda entry: entry[:3])],
    }


# ================================================================ 文章标记
class TextMark(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    paper_key: str = Field(min_length=1, max_length=100)
    section: Literal["listening", "cloze", "matching", "reading1", "reading2", "writing", "translation"]
    passage_index: int = Field(ge=0, le=999999)
    start_offset: int = Field(ge=0, le=1000000)
    end_offset: int = Field(ge=1, le=1000000)
    text: str = Field(min_length=1, max_length=500)
    created_at: str
    color: Literal["yellow", "blue", "pink"] = "yellow"
    word: str | None = Field(default=None, max_length=60)
    question_uid: str | None = Field(default=None, max_length=240)
    edited_at: str | None = None


class MarkStyle(BaseModel):
    color: Literal["yellow", "blue", "pink"] | None = None
    vocabulary: bool | None = None


INSERT_MARK = ("INSERT INTO text_marks(id,paper_key,section,passage_index,start_offset,end_offset,text,created_at,color,word,question_uid,edited_at) "
               "VALUES(:id,:paper_key,:section,:passage_index,:start_offset,:end_offset,:text,:created_at,:color,:word,:question_uid,:edited_at)")


def _validate_mark(conn, row):
    try:
        mark = TextMark(**row)
        uuid.UUID(mark.id)
        datetime.fromisoformat(mark.created_at)
        if mark.edited_at is not None:
            datetime.fromisoformat(mark.edited_at)
        if mark.end_offset <= mark.start_offset or mark.end_offset - mark.start_offset != len(mark.text.encode('utf-16-le')) // 2:
            raise ValueError("offset")
        if not conn.execute("SELECT 1 FROM papers WHERE paper_key=?", (mark.paper_key,)).fetchone():
            raise ValueError("paper")
        if mark.word is not None:
            if study_tools.vocabulary_word(mark.text) != mark.word:
                raise ValueError("word")
        if mark.question_uid is not None and not conn.execute(
            "SELECT 1 FROM questions WHERE uid=? AND paper_key=? AND section=?", (mark.question_uid, mark.paper_key, mark.section)
        ).fetchone():
            raise ValueError("question")
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, "标记记录无效") from exc
    return mark.model_dump()


@app.get("/api/marks")
def get_marks(paper_key: str, section: str):
    conn = db.connect()
    try:
        return {"marks": [dict(r) for r in conn.execute("SELECT * FROM text_marks WHERE paper_key=? AND section=? ORDER BY created_at", (paper_key, section))]}
    finally:
        conn.close()


@app.get("/api/marks/all")
def all_marks(exam: ExamType | None = None):
    """复习空间：全部标记连同试卷信息，最新在前；试卷缺失的标记也保留。"""
    conn = db.connect()
    try:
        # Orphan marks have no paper row, so the exam falls back to the paper_key pattern.
        exam_sql = f"COALESCE(p.exam_type, {EXAM_FALLBACK_SQL.format(key='t.paper_key')})"
        sql = (f"SELECT t.*, {exam_sql} AS exam_type, p.year, p.month, p.set_no, p.id IS NULL AS paper_missing, "
               "q.q_no AS question_no FROM text_marks t LEFT JOIN papers p ON p.paper_key=t.paper_key "
               "LEFT JOIN questions q ON q.uid=t.question_uid")
        args: list[Any] = []
        if exam:
            sql += f" WHERE {exam_sql}=?"; args.append(exam)
        rows = conn.execute(sql + " ORDER BY t.created_at DESC, t.rowid DESC", args).fetchall()
        return {"marks": [{**dict(r), "paper_missing": bool(r["paper_missing"]),
                           "section_cn": _section_cn(r["section"], r["exam_type"])} for r in rows]}
    finally:
        conn.close()


@app.get("/api/marks/{mark_id}/example")
def vocabulary_example(mark_id: str):
    conn = db.connect()
    try:
        conn.execute("BEGIN")
        mark = conn.execute(
            "SELECT t.*, p.id AS paper_id, p.exam_type FROM text_marks t "
            "LEFT JOIN papers p ON p.paper_key=t.paper_key WHERE t.id=? AND t.word IS NOT NULL", (mark_id,),
        ).fetchone()
        if mark is None:
            raise HTTPException(404, "这条生词标记已移除")
        if mark["exam_type"] not in ("cet4", "cet6"):
            return {"example": None}
        if mark["section"] in _active_exam_sections(conn, mark["paper_id"]):
            raise HTTPException(409, "对应模考交卷后可练习本题型的例句")
        return {"example": vocabulary.mark_example(conn, mark)}
    finally:
        conn.close()


@app.post("/api/marks")
def add_mark(body: TextMark):
    conn = db.connect()
    try:
        row = _validate_mark(conn, body.model_dump())
        conn.execute(INSERT_MARK + " ON CONFLICT(id) DO NOTHING", row)
        conn.commit()
        return dict(conn.execute("SELECT * FROM text_marks WHERE id=?", (row["id"],)).fetchone())
    finally:
        conn.close()


@app.patch("/api/marks/{mark_id}")
def update_mark(mark_id: str, body: MarkStyle):
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        current = conn.execute("SELECT * FROM text_marks WHERE id=?", (mark_id,)).fetchone()
        if current is None:
            raise HTTPException(404, "找不到这条标记")
        mark = dict(current)
        mark["color"] = body.color or current["color"]
        if body.vocabulary is not None:
            mark["word"] = study_tools.vocabulary_word(mark["text"]) if body.vocabulary else None
            if body.vocabulary and mark["word"] is None:
                raise HTTPException(400, "请选一个英文单词加入生词本")
        if any(mark[name] != current[name] for name in ("color", "word")):
            mark["edited_at"] = datetime.now().isoformat(timespec="microseconds")
            conn.execute("UPDATE text_marks SET color=:color, word=:word, edited_at=:edited_at WHERE id=:id", mark)
        conn.commit()
        return mark
    finally:
        conn.close()


@app.delete("/api/marks/{mark_id}")
def delete_mark(mark_id: str):
    conn = db.connect()
    try:
        conn.execute("DELETE FROM text_marks WHERE id=?", (mark_id,))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


# ================================================================ 备份/恢复
@app.get("/api/backup/export")
def backup_export():
    """导出个人数据：作答会话、错题本、收藏、笔记、人工校正。不含题库本体。"""
    conn = db.connect()
    try:
        conn.execute("BEGIN")
        data = {
            "format": "cet6-backup", "version": 1,
            "exported_at": datetime.now().isoformat(timespec="seconds"),
            "sessions": [dict(r) for r in conn.execute(
                "SELECT s.*, p.paper_key FROM sessions s JOIN papers p ON p.id=s.paper_id ORDER BY s.id"
            ).fetchall()],
            "wrong_book": [dict(r) for r in conn.execute("SELECT * FROM wrong_book").fetchall()],
            "favorites": [dict(r) for r in conn.execute("SELECT * FROM favorites").fetchall()],
            "notes": [dict(r) for r in conn.execute("SELECT * FROM notes").fetchall()],
            "text_marks": [dict(r) for r in conn.execute("SELECT * FROM text_marks").fetchall()],
            "manual_fixes": [dict(r) for r in conn.execute("SELECT * FROM manual_fixes").fetchall()],
        }
        fname = f"cet6-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        return JSONResponse(
            content=data,
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    finally:
        conn.close()


class BackupImport(BaseModel):
    data: dict


def _backup_json(value, expected, label):
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, f"{label} 不是有效的 JSON，未修改任何数据") from exc
    if not isinstance(parsed, expected):
        raise HTTPException(400, f"{label} 类型不正确，未修改任何数据")
    return parsed


def _backup_int(value, label, minimum=0):
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= 9223372036854775806:
        raise HTTPException(400, f"{label} 必须是有效的整数，未修改任何数据")
    return value


def _backup_time(value, label):
    if value is None:
        return None
    try:
        if not isinstance(value, str):
            raise ValueError(label)
        datetime.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(400, f"{label} 时间无效，未修改任何数据") from exc
    return value


def _time_number(value):
    if not value:
        return float("-inf")
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError, OSError, OverflowError):
        return float("-inf")


def _backup_result(value, scope):
    result = _backup_json(value, dict, "交卷结果")
    detail = result.get("detail")
    if not isinstance(detail, dict) or set(detail) != set(scope):
        raise HTTPException(400, "交卷结果的题目范围无效，未修改任何数据")
    counts = dict.fromkeys(("correct", "wrong", "unanswered", "no_key"), 0)
    for item in detail.values():
        if not isinstance(item, dict) or item.get("kind") not in ("objective", "subjective"):
            raise HTTPException(400, "交卷结果的题目判定无效，未修改任何数据")
        if item["kind"] == "objective":
            if item.get("verdict") not in counts:
                raise HTTPException(400, "交卷结果的题目判定无效，未修改任何数据")
            counts[item["verdict"]] += 1
    for key, count in counts.items():
        if _backup_int(result.get(key), f"交卷结果 {key}") != count:
            raise HTTPException(400, "交卷结果统计与明细不一致，未修改任何数据")
    accuracy = result.get("accuracy")
    graded = counts["correct"] + counts["wrong"]
    expected = round(counts["correct"] / graded, 4) if graded else None
    if accuracy != expected or isinstance(accuracy, bool):
        raise HTTPException(400, "交卷结果正确率无效，未修改任何数据")
    sections = result.get("per_section")
    if not isinstance(sections, dict):
        raise HTTPException(400, "交卷结果分题型统计无效，未修改任何数据")
    for section in sections.values():
        if not isinstance(section, dict):
            raise HTTPException(400, "交卷结果分题型统计无效，未修改任何数据")
        for key in (*counts, "revealed"):
            _backup_int(section.get(key, 0), f"分题型统计 {key}")
    return result


def _prepare_backup(conn, data):
    """Validate the entire payload before deleting or applying any record."""
    if data.get("format") != "cet6-backup" or type(data.get("version")) is not int or data["version"] != 1:
        raise HTTPException(400, "文件格式或备份版本不正确")
    required = {"sessions": ("id", "paper_id"), "wrong_book": ("uid",),
                "favorites": ("uid",), "notes": ("uid",), "manual_fixes": ("uid", "field")}
    prepared = {}
    for table, fields in required.items():
        if not isinstance(data.get(table), list):
            raise HTTPException(400, f"文件缺少 {table} 列表，未修改任何数据")
        prepared[table] = []
        seen = set()
        for row in data[table]:
            if not isinstance(row, dict) or any(row.get(field) is None for field in fields):
                raise HTTPException(400, f"{table} 记录格式无效，未修改任何数据")
            key = (row.get("uid"), row.get("field")) if table == "manual_fixes" else row.get("id" if table == "sessions" else "uid")
            if isinstance(key, (list, dict)) or (isinstance(key, tuple) and any(not isinstance(v, str) for v in key)):
                raise HTTPException(400, f"{table} 记录标识无效，未修改任何数据")
            if key in seen:
                raise HTTPException(400, f"{table} 含重复记录，未修改任何数据")
            seen.add(key)
            prepared[table].append(dict(row))
    marks = data.get("text_marks", [])
    if not isinstance(marks, list):
        raise HTTPException(400, "标记列表无效，未修改任何数据")
    prepared["text_marks"] = []
    mark_ids = set()
    for row in marks:
        if not isinstance(row, dict):
            raise HTTPException(400, "标记记录无效，未修改任何数据")
        mark = _validate_mark(conn, row)
        if mark["id"] in mark_ids:
            raise HTTPException(400, "标记记录重复，未修改任何数据")
        mark_ids.add(mark["id"])
        prepared["text_marks"].append(mark)
    papers = {row["paper_key"]: row["id"] for row in conn.execute("SELECT id, paper_key FROM papers")}
    paper_ids = {pid: key for key, pid in papers.items()}
    questions = {row["uid"]: row for row in conn.execute(
        "SELECT uid, paper_id, paper_key, section, qtype, options_json, group_key FROM questions"
    )}

    def require_uids(uids, label):
        if any(not isinstance(uid, str) or uid not in questions for uid in uids):
            raise HTTPException(400, f"{label} 包含题库中不存在的题目，未修改任何数据")

    for session in prepared["sessions"]:
        _backup_int(session["id"], "会话编号", 1)
        _backup_int(session["paper_id"], "试卷编号", 1)
        session_key = session.get("session_key")
        if session_key is not None:
            try:
                if not isinstance(session_key, str):
                    raise ValueError("session_key")
                session["session_key"] = str(uuid.UUID(session_key))
            except (ValueError, AttributeError) as exc:
                raise HTTPException(400, "练习记录标识无效，未修改任何数据") from exc
        mode = session.get("mode", "full")
        if mode not in ("full", "redo", "wrong_redo", "mock", "section_test"):
            raise HTTPException(400, "会话模式无效，未修改任何数据")
        session["mode"] = mode
        started = session.get("mock_started_epoch")
        if mode == "mock" and (isinstance(started, bool) or not isinstance(started, (int, float))
                               or not math.isfinite(started) or not 0 < started <= time.time() + 300):
            raise HTTPException(400, "模考起始时间无效，未修改任何数据")
        session["mock_started_epoch"] = started if mode == "mock" else None
        limit = session.get("strict_limit_sec")
        deadline = session.get("strict_deadline_epoch")
        if (limit is not None or deadline is not None) and (
            mode != "section_test" or type(limit) is not int
            or not 60 <= limit <= mock_exam.MAX_LIMIT_MINUTES * 60 or limit % 60
            or isinstance(deadline, bool) or not isinstance(deadline, (int, float))
            or not math.isfinite(deadline) or not 0 < deadline - limit <= time.time() + 300
        ):
            raise HTTPException(400, "严格模考的限时或截止时间无效，未修改任何数据")
        session["strict_limit_sec"], session["strict_deadline_epoch"] = limit, deadline
        scope = _backup_json(session.get("scope_json", "[]"), list, "练习范围")
        answers = _backup_json(session.get("answers_json", "{}"), dict, "作答内容")
        revealed = _backup_json(session.get("revealed_uids", "[]"), list, "查看解析记录")
        require_uids(scope, "练习范围")
        require_uids(answers, "作答内容")
        require_uids(revealed, "查看解析记录")
        if limit is not None and revealed:
            raise HTTPException(400, "严格模考不能包含交卷前查看解析的记录")
        scope = list(dict.fromkeys(scope))
        # v1 backups from older builds can often recover their stable key from question UIDs.
        key = session.get("paper_key")
        if key is None:
            candidate_uids = scope or list(answers) or ([session["current_uid"]] if session.get("current_uid") else [])
            require_uids(candidate_uids, "当前题目")
            candidate_keys = {questions[uid]["paper_key"] for uid in candidate_uids}
            key = (questions[scope[0]]["paper_key"] if scope else next(iter(candidate_keys))) if candidate_keys else paper_ids.get(session["paper_id"])
            if not scope and len(candidate_keys) > 1:
                raise HTTPException(400, "旧备份无法确定试卷归属，未修改任何数据")
        if not isinstance(key, str) or key not in papers:
            raise HTTPException(400, "备份所需的试卷尚未导入，未修改任何数据")
        session["paper_id"] = papers[key]
        if mode == "mock" and not conn.execute(
            "SELECT 1 FROM papers WHERE id=? AND exam_type IN ('cet4','cet6')", (session["paper_id"],)
        ).fetchone():
            raise HTTPException(400, "模考试卷不属于四六级，未修改任何数据")
        effective_scope = scope or [uid for uid, q in questions.items() if q["paper_key"] == key]
        allowed = set(effective_scope)
        if mode == "section_test" and (not scope or any(questions[uid]["paper_key"] != key for uid in scope)):
            raise HTTPException(400, "专项测试必须属于一套试卷")
        if not set(answers).issubset(allowed) or not set(revealed).issubset(allowed):
            raise HTTPException(400, "作答或查看解析记录超出练习范围，未修改任何数据")
        reveal_times = _backup_json(session.get("reveal_times_json", "{}"), dict, "解析查看时间")
        if not set(reveal_times).issubset(revealed) or any(value is None for value in reveal_times.values()):
            raise HTTPException(400, "解析查看时间与题目记录不一致")
        for value in reveal_times.values():
            _backup_time(value, "解析查看")
        session["reveal_times_json"] = json.dumps(reveal_times, ensure_ascii=False)
        drafts = _backup_json(session.get("scratch_json", "{}"), dict, "草稿")
        allowed_sections = {questions[uid]["section"] for uid in allowed}
        for section, draft in drafts.items():
            if (section not in allowed_sections or not isinstance(draft, dict) or not isinstance(draft.get("text"), str)
                    or len(draft["text"]) > study_tools.DRAFT_LIMIT or not draft.get("updated_at")):
                raise HTTPException(400, "备份中的草稿无效，未修改任何数据")
            revision = _backup_int(draft.get("revision"), "草稿版本", 1)
            if revision >= 2_147_483_646:
                raise HTTPException(400, "备份中的草稿版本超出范围")
            drafts[section] = {"text": draft["text"], "revision": revision,
                               "updated_at": _backup_time(draft["updated_at"], "草稿")}
        session["scratch_json"] = json.dumps(drafts, ensure_ascii=False)
        current = session.get("current_uid")
        if current is not None and (not isinstance(current, str) or current not in allowed):
            raise HTTPException(400, "当前题目不在练习范围内，未修改任何数据")
        cleaned = {}
        for uid, answer in answers.items():
            normalized = _normalize_answer(conn, questions[uid], answer)
            if normalized is not None and normalized != "":
                cleaned[uid] = normalized
        session["answers_json"] = json.dumps(cleaned, ensure_ascii=False)
        session["scope_json"] = json.dumps(scope)
        session["revealed_uids"] = json.dumps(list(dict.fromkeys(revealed)))
        session["elapsed_sec"] = _backup_int(session.get("elapsed_sec", 0), "练习用时")
        audio = session.get("audio_pos", 0)
        if isinstance(audio, bool) or not isinstance(audio, (int, float)) or not math.isfinite(audio) or audio < 0:
            raise HTTPException(400, "音频播放位置无效，未修改任何数据")
        session["audio_pos"] = audio
        audio_key = session.get("audio_paper_key")
        if audio_key is not None and (not isinstance(audio_key, str) or audio_key not in {questions[uid]["paper_key"] for uid in allowed}):
            raise HTTPException(400, "音频所属试卷不在练习范围内，未修改任何数据")
        for field in ("started_at", "updated_at", "submitted_at"):
            _backup_time(session.get(field), f"会话 {field}")
        session["state_revision"] = _backup_int(session.get("state_revision", 0), "保存版本")
        result = session.get("result_json")
        if bool(session.get("submitted_at")) != (result is not None):
            raise HTTPException(400, "交卷时间和结果不一致，未修改任何数据")
        if result is not None:
            _backup_result(result, effective_scope)
        reviews = _backup_json(session.get("reading_reviews_json","{}"), dict, "阅读复盘")
        if reviews:
            detail = json.loads(result)["detail"] if result else {}
            for uid, review in reviews.items():
                if (uid not in allowed or questions[uid]["section"] not in reading_review.SECTIONS
                        or detail.get(uid,{}).get("verdict") != "wrong" or not isinstance(review, dict)
                        or not isinstance(review.get("cause"),str) or review["cause"] not in reading_review.CAUSES
                        or any(not isinstance(review.get(k),str) or len(review[k]) > n for k,n in (("quote",1000),("note",1500),("action",500)))
                        or not review.get("updated_at")):
                    raise HTTPException(400,"备份中阅读错因或证据无效")
                review["updated_at"] = _backup_time(review["updated_at"],"阅读复盘")
        session["reading_reviews_json"] = json.dumps(reviews,ensure_ascii=False)
        revisions = _backup_json(session.get("writing_revisions_json", "{}"), dict, "写作与翻译二稿")
        if revisions:
            details = json.loads(result)["detail"] if result else {}
            for uid, entry in revisions.items():
                if (uid not in allowed or questions[uid]["qtype"] not in writing_revision.TYPES
                        or details.get(uid, {}).get("kind") != "subjective" or not writing_revision.valid_record(entry)):
                    raise HTTPException(400, "备份中的二稿或修改理由无效")
                entry["updated_at"] = _backup_time(entry["updated_at"], "二稿修改时间")
        session["writing_revisions_json"] = json.dumps(revisions, ensure_ascii=False)
        session["_scope"] = allowed
    session_keys = [s["session_key"] for s in prepared["sessions"] if s.get("session_key")]
    if len(session_keys) != len(set(session_keys)):
        raise HTTPException(400, "备份含重复的练习记录标识，未修改任何数据")
    for table in ("wrong_book", "favorites", "notes", "manual_fixes"):
        for row in prepared[table]:
            require_uids([row["uid"]], table)
    for row in prepared["wrong_book"]:
        row["wrong_count"] = _backup_int(row.get("wrong_count", 1), "答错次数", 1)
        if type(row.get("resolved", 0)) not in (int, bool) or row.get("resolved", 0) not in (0, 1):
            raise HTTPException(400, "错题掌握状态无效，未修改任何数据")
        if row.get("session_id") is not None:
            _backup_int(row["session_id"], "错题会话编号", 1)
        for field in ("first_wrong_at", "last_wrong_at", "updated_at"):
            _backup_time(row.get(field), f"错题 {field}")
    for row in prepared["favorites"]:
        _backup_time(row.get("created_at"), "收藏创建时间")
    for row in prepared["notes"]:
        if not isinstance(row.get("text", ""), str) or len(row.get("text", "")) > 10000:
            raise HTTPException(400, "笔记文本无效或超过 10000 字符，未修改任何数据")
        _backup_time(row.get("updated_at"), "笔记更新时间")
    for row in prepared["manual_fixes"]:
        raw = row.get("value")
        value = raw
        if isinstance(raw, str):
            try:
                value = json.loads(raw)
            except ValueError:
                pass  # Also accept old hand-edited v1 files with an unquoted string.
        row["_value"] = _normalize_fix(conn, questions[row["uid"]], row["field"], value)
        row["value"] = json.dumps(row["_value"], ensure_ascii=False)
        _backup_time(row.get("created_at"), "人工校正更新时间")
    return prepared


def _session_backup_identity(session):
    """Content identity for v1 backups produced before stable session keys existed."""
    fields = ("paper_id", "mode", "started_at", "updated_at", "submitted_at", "current_uid",
              "elapsed_sec", "audio_pos", "audio_paper_key", "mock_started_epoch", "strict_limit_sec", "strict_deadline_epoch")
    values = [session.get(field) for field in fields]
    for field, default in (("answers_json", "{}"), ("scope_json", "[]"),
                           ("revealed_uids", "[]"), ("result_json", "null")):
        values.append(json.loads(session.get(field) or default))
    return json.dumps(values, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _merge_session_annotations(conn, current, incoming):
    if any(current[name] != incoming[name] for name in ("paper_id", "mode", "strict_limit_sec", "strict_deadline_epoch")):
        return
    if set(_scope_uids(conn, current)) != incoming["_scope"]:
        return
    drafts = json.loads(current["scratch_json"])
    times = json.loads(current["reveal_times_json"])
    revealed = set(json.loads(current["revealed_uids"]))
    changed = False
    reviews = json.loads(current["reading_reviews_json"])
    current_results = json.loads(current["result_json"] or "{}").get("detail",{})
    revisions = json.loads(current["writing_revisions_json"])
    incoming_results = json.loads(incoming.get("result_json") or "{}").get("detail", {})
    for uid, entry in json.loads(incoming["writing_revisions_json"]).items():
        if (current_results.get(uid) == incoming_results.get(uid) and uid in current_results
                and (uid not in revisions or _time_number(entry["updated_at"]) > _time_number(revisions[uid]["updated_at"]))):
            revisions[uid] = entry
            changed = True
    for uid,review in json.loads(incoming["reading_reviews_json"]).items():
        old = reviews.get(uid)
        if current_results.get(uid,{}).get("verdict") == "wrong" and (not old or _time_number(review["updated_at"]) > _time_number(old["updated_at"])):
            reviews[uid] = review
            changed = True
    for section, draft in json.loads(incoming["scratch_json"]).items():
        old = drafts.get(section)
        if not old or _time_number(draft["updated_at"]) > _time_number(old["updated_at"]):
            drafts[section] = {**draft, "revision": max(draft["revision"], old["revision"] if old else 0) + 1}
            changed = True
    for uid, when in json.loads(incoming["reveal_times_json"]).items():
        if (uid in revealed or (current["mode"] == "section_test" and not current["submitted_at"])) and (
                uid not in times or _time_number(when) < _time_number(times[uid])):
            revealed.add(uid)
            times[uid] = when
            changed = True
    if changed:
        conn.execute("UPDATE sessions SET scratch_json=?, reveal_times_json=?, revealed_uids=?, reading_reviews_json=?, writing_revisions_json=? WHERE id=?",
                     (json.dumps(drafts, ensure_ascii=False), json.dumps(times), json.dumps(sorted(revealed)),
                      json.dumps(reviews,ensure_ascii=False), json.dumps(revisions,ensure_ascii=False), current["id"]))


@app.post("/api/backup/import")
def backup_import(body: BackupImport, merge: bool = Query(True)):
    """原子恢复学习记录；保留较新的题目校正，避免丢失无法还原的校正台账。"""
    conn = db.connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        d = _prepare_backup(conn, body.data)
        counts = dict.fromkeys(d, 0)
        existing = {row["id"]: dict(row) for row in conn.execute("SELECT * FROM sessions")} if merge else {}
        by_key = {row["session_key"]: row["id"] for row in existing.values() if row["session_key"]}
        legacy_identities = {_session_backup_identity(row): row["id"] for row in existing.values()}
        used_ids = set(existing)
        next_id = max([*used_ids, *(s["id"] for s in d["sessions"]), 0]) + 1
        session_ids = {}
        imports = []
        for session in d["sessions"]:
            old_id = session["id"]
            session_key = session.get("session_key")
            duplicate = by_key.get(session_key) if session_key else legacy_identities.get(_session_backup_identity(session))
            if duplicate is not None:
                session_ids[old_id] = duplicate
                _merge_session_annotations(conn, existing[duplicate], session)
                continue
            new_id = old_id
            if new_id in used_ids:
                new_id = next_id
                next_id += 1
            session_ids[old_id] = new_id
            session["id"] = new_id
            session["session_key"] = session_key or str(uuid.uuid4())
            used_ids.add(new_id)
            imports.append(session)
        # References follow the incoming record, even when its numeric ID collided.
        surviving_scopes = {sid: set(_scope_uids(conn, row)) for sid, row in existing.items()}
        surviving_scopes.update({s["id"]: s["_scope"] for s in imports})
        for row in d["wrong_book"]:
            sid = row.get("session_id")
            if sid is not None:
                sid = session_ids.get(sid, sid)
                row["session_id"] = sid
            if sid is not None and row["uid"] not in surviving_scopes.get(sid, set()):
                raise HTTPException(400, "错题的会话引用无效或与本地编号冲突，未修改任何数据")
        if not merge:
            previous = {row["id"]: row for row in conn.execute("SELECT id, state_revision, scratch_json FROM sessions")}
            for session in d["sessions"]:
                old = previous.get(session["id"])
                if old is not None:
                    # A queued save from a page opened before replacement must conflict.
                    session["state_revision"] = _backup_int(
                        max(session["state_revision"], old["state_revision"]) + 1, "恢复后的保存版本",
                    )
                    prior_drafts = json.loads(old["scratch_json"])
                    next_drafts = json.loads(session["scratch_json"])
                    for section in study_tools.scope_sections(conn, list(session["_scope"])) & prior_drafts.keys():
                        draft = next_drafts.setdefault(section, {"text": "", "revision": 0,
                                                                 "updated_at": datetime.now().isoformat(timespec="microseconds")})
                        draft["revision"] = max(draft["revision"], prior_drafts[section]["revision"]) + 1
                    session["scratch_json"] = json.dumps(next_drafts, ensure_ascii=False)
            conn.execute("DELETE FROM wrong_book")
            conn.execute("DELETE FROM sessions")
            conn.execute("DELETE FROM favorites")
            conn.execute("DELETE FROM notes")
            conn.execute("DELETE FROM text_marks")
        for s in imports:
            conn.execute(
                "INSERT INTO sessions(id, paper_id, mode, started_at, updated_at, submitted_at, "
                "answers_json, current_uid, elapsed_sec, audio_pos, revealed_uids, result_json, scope_json, "
                "audio_paper_key, state_revision, session_key, mock_started_epoch, scratch_json, reveal_times_json, "
                "strict_limit_sec, strict_deadline_epoch, reading_reviews_json, writing_revisions_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (s["id"], s["paper_id"], s.get("mode", "full"),
                 s.get("started_at"), s.get("updated_at"), s.get("submitted_at"),
                 s["answers_json"], s.get("current_uid"), s["elapsed_sec"], s["audio_pos"],
                 s["revealed_uids"], s.get("result_json"), s["scope_json"],
                 s.get("audio_paper_key"), s["state_revision"], s["session_key"], s.get("mock_started_epoch"),
                 s["scratch_json"], s["reveal_times_json"], s["strict_limit_sec"], s["strict_deadline_epoch"],
                 s["reading_reviews_json"], s["writing_revisions_json"]),
            )
            counts["sessions"] += 1
        for row in d["wrong_book"]:
            current = conn.execute("SELECT * FROM wrong_book WHERE uid=?", (row["uid"],)).fetchone()
            incoming_time = row.get("updated_at") or row.get("last_wrong_at")
            if current is None:
                conn.execute(
                    "INSERT INTO wrong_book(uid, session_id, wrong_count, first_wrong_at, last_wrong_at, resolved, updated_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (row["uid"], row.get("session_id"), row["wrong_count"], row.get("first_wrong_at"),
                     row.get("last_wrong_at"), int(row.get("resolved", 0)), incoming_time),
                )
                counts["wrong_book"] += 1
            else:
                values = dict(current)
                values["wrong_count"] = max(current["wrong_count"], row["wrong_count"])
                if _time_number(row.get("last_wrong_at")) > _time_number(current["last_wrong_at"]):
                    values.update(last_wrong_at=row.get("last_wrong_at"), session_id=row.get("session_id"))
                if row.get("first_wrong_at") and (not current["first_wrong_at"] or _time_number(row["first_wrong_at"]) < _time_number(current["first_wrong_at"])):
                    values["first_wrong_at"] = row["first_wrong_at"]
                if _time_number(incoming_time) > _time_number(current["updated_at"] or current["last_wrong_at"]):
                    values.update(resolved=int(row.get("resolved", 0)), updated_at=incoming_time)
                if values != dict(current):
                    conn.execute(
                        "UPDATE wrong_book SET session_id=:session_id, wrong_count=:wrong_count, first_wrong_at=:first_wrong_at, "
                        "last_wrong_at=:last_wrong_at, resolved=:resolved, updated_at=:updated_at WHERE uid=:uid", values,
                    )
                    counts["wrong_book"] += 1
        for row in d["favorites"]:
            counts["favorites"] += conn.execute(
                "INSERT OR IGNORE INTO favorites(uid, created_at) VALUES(?,?)",
                (row["uid"], row.get("created_at")),
            ).rowcount
        for row in d["notes"]:
            current = conn.execute("SELECT updated_at FROM notes WHERE uid=?", (row["uid"],)).fetchone()
            if current is not None and _time_number(row.get("updated_at")) <= _time_number(current["updated_at"]):
                continue
            conn.execute(
                "INSERT INTO notes(uid, text, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(uid) DO UPDATE SET text=excluded.text, updated_at=excluded.updated_at",
                (row["uid"], row.get("text", ""), row.get("updated_at")),
            )
            counts["notes"] += 1
        for mark in d["text_marks"]:
            current = conn.execute("SELECT * FROM text_marks WHERE id=?", (mark["id"],)).fetchone()
            if current is None:
                counts["text_marks"] += conn.execute(INSERT_MARK, mark).rowcount
            elif (all(current[name] == mark[name] for name in ("paper_key", "section", "passage_index", "start_offset", "end_offset", "text"))
                  and _time_number(mark["edited_at"] or mark["created_at"]) > _time_number(current["edited_at"] or current["created_at"])):
                counts["text_marks"] += conn.execute("UPDATE text_marks SET color=:color, word=:word, "
                                                      "question_uid=:question_uid, edited_at=:edited_at WHERE id=:id", mark).rowcount
        retained_fixes = {(row["uid"], row["field"]) for row in conn.execute("SELECT uid, field FROM manual_fixes")}
        for fx in d["manual_fixes"]:
            current = conn.execute("SELECT created_at FROM manual_fixes WHERE uid=? AND field=?",
                                   (fx["uid"], fx["field"])).fetchone()
            if current is not None and _time_number(fx.get("created_at")) <= _time_number(current["created_at"]):
                continue
            conn.execute(
                "INSERT INTO manual_fixes(uid, field, value, created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(uid, field) DO UPDATE SET value=excluded.value, created_at=excluded.created_at",
                (fx["uid"], fx["field"], fx["value"], fx.get("created_at")),
            )
            conn.execute(f"UPDATE questions SET {fx['field']}=?, manual_locked=1 WHERE uid=?", (fx["_value"], fx["uid"]))
            retained_fixes.discard((fx["uid"], fx["field"]))
            counts["manual_fixes"] += 1
        conn.commit()
        return {"ok": True, "imported": counts, "retained_manual_fixes": len(retained_fixes)}
    except HTTPException:
        conn.rollback()
        raise
    except (KeyError, TypeError, ValueError, OverflowError, sqlite3.IntegrityError) as exc:
        conn.rollback()
        raise HTTPException(400, "备份记录无效，已回滚本次导入") from exc
    finally:
        conn.close()


# ================================================================ 媒体（音频 / 原PDF）
def _safe_source_path(rel_path: str, root: Path | None = None) -> Path:
    """只允许访问题库根目录内的文件，防目录穿越。"""
    root = ROOT if root is None else root
    rel_path = rel_path.replace("\\", "/")
    if ".." in rel_path.split("/") or rel_path.startswith("/") or PureWindowsPath(rel_path).drive or "\x00" in rel_path:
        raise HTTPException(403, "非法路径")
    try:
        p = (root / rel_path).resolve()
    except (OSError, ValueError) as exc:
        raise HTTPException(403, "非法路径") from exc
    if not p.is_relative_to(root.resolve()):
        raise HTTPException(403, "非法路径")
    return p


@app.get("/api/audio/{paper_key}")
def audio_file(paper_key: str, request: Request):
    conn = db.connect()
    try:
        p = _paper_or_404(conn, paper_key)
        relp = p["audio_path"]
    finally:
        conn.close()
    if AUDIO_EDITION == "NoAudio":
        raise HTTPException(404, "当前为无听力音频版，题目、录音原文和解析仍可使用")
    if not relp:
        raise HTTPException(404, "该套次无听力音频")
    path = _safe_source_path(relp)
    if not path.is_file():
        raise HTTPException(404, "音频文件不存在")
    media_type = mimetypes.guess_type(path.name)[0] or "audio/mp4"
    # Starlette handles suffix/open ranges, If-Range, and 416 responses consistently.
    return FileResponse(path, media_type=media_type, headers={"Accept-Ranges": "bytes"})


@app.get("/api/papers/{paper_key}/listening-timing")
def listening_timing(paper_key: str, number: int = Query(ge=1, le=25)):
    conn = db.connect()
    try:
        p = _paper_or_404(conn, paper_key)
        if "listening" in _active_exam_sections(conn, p["id"]):
            raise HTTPException(409, "对应模考交卷后可查看听力原文和逐句听写")
    finally:
        conn.close()
    audio = _safe_source_path(p["audio_path"]) if _audio_available(p["audio_path"]) else None
    lines = cet_media.alignment(LISTENING_TIMINGS, paper_key, audio, number) if audio else None
    return {"audio_url": f"/api/audio/{paper_key}" if audio else None, "sentences": lines,
            "can_align": bool(audio and ALIGNMENT.configured), "job": ALIGNMENT.status(paper_key)}


@app.post("/api/papers/{paper_key}/listening-timing")
def start_alignment(paper_key: str, request: Request):
    if request.headers.get("origin") != f"http://{request.url.netloc}":
        raise HTTPException(403, "请从本机工作台启动听力对齐")
    conn = db.connect()
    try:
        p = _paper_or_404(conn, paper_key)
        if p["exam_type"] not in mock_exam.LISTENING or not _audio_available(p["audio_path"]):
            raise HTTPException(409, "本机没有这套卷的听力音频")
    finally:
        conn.close()
    try:
        ALIGNMENT.start(paper_key)
    except (OSError, ValueError) as exc:
        raise HTTPException(409, f"暂时无法生成逐句位置。{exc}") from exc
    return {"job": "running"}


@app.get("/api/papers/{paper_key}/print-materials")
def print_materials(paper_key: str):
    conn = db.connect()
    try:
        p = _paper_or_404(conn, paper_key)
        if p["exam_type"] not in mock_exam.LISTENING:
            raise HTTPException(404, "这套试卷不使用四六级答题纸")
        return {"paper": _paper_brief(p),
                "pdf_url": f"/api/papers/{paper_key}/original-pdf" if cet_media.resource(PRINT_PAPERS, paper_key, '.pdf') else None}
    finally:
        conn.close()


@app.get("/api/papers/{paper_key}/original-pdf")
def original_pdf(paper_key: str):
    meta = print_materials(paper_key)
    path = cet_media.resource(PRINT_PAPERS, paper_key, '.pdf')
    if not path:
        raise HTTPException(404, "这套卷暂未接入本机原卷")
    exam = "四级" if meta["paper"]["exam_type"] == "cet4" else "六级"
    name = f'{exam}-{meta["paper"]["year"]}-{meta["paper"]["month"]}-第{meta["paper"]["set_no"]}套-题目.pdf'
    return FileResponse(path, media_type="application/pdf", filename=name, content_disposition_type="inline")


@app.get("/api/pdf")
def pdf_file(path: str = Query(...)):
    p = _safe_source_path(path, PDF_ROOT)
    if p.suffix.lower() != ".pdf" or not p.is_file():
        return HTMLResponse('<meta charset="utf-8"><h1>尚未安装这份原 PDF</h1><p>刷题和解析不受影响。四六级原 PDF 可从项目 Releases 下载 Optional-PDF；考研 PDF 请使用练习页的在线下载入口。</p>', status_code=404)
    return FileResponse(p, media_type="application/pdf", filename=p.name)


# ================================================================ 启动
@app.on_event("startup")
def startup():
    db.init_db()
    if os.environ.get("CET6_SEED_DB"):
        from .seed_upgrade import upgrade_from_seed
        upgrade_from_seed(db.DB_PATH, Path(os.environ["CET6_SEED_DB"]), fresh=os.environ.get("CET6_FRESH_DATABASE") == "1")


def _submit_expired_exams():
    conn = db.connect()
    try:
        now = time.time()
        expired = [row["id"] for row in conn.execute(
            "SELECT s.id, s.mock_started_epoch, p.exam_type FROM sessions s JOIN papers p ON p.id=s.paper_id "
            "WHERE s.mode='mock' AND s.submitted_at IS NULL"
        ) if now >= row["mock_started_epoch"] + mock_exam.total_seconds(row["exam_type"])]
        expired.extend(row["id"] for row in conn.execute(
            "SELECT id FROM sessions WHERE strict_deadline_epoch<=? AND submitted_at IS NULL", (now,)))
    finally:
        conn.close()
    for sid in expired:
        submit_session(sid)


async def _mock_clock():
    while True:
        try:
            await asyncio.to_thread(_submit_expired_exams)
        except Exception:
            logging.getLogger(__name__).exception("模考自动交卷失败")
        await asyncio.sleep(1)


@app.on_event("startup")
async def start_mock_clock():
    app.state.mock_clock = asyncio.create_task(_mock_clock())


@app.on_event("shutdown")
async def stop_mock_clock():
    app.state.mock_clock.cancel()
    try:
        await app.state.mock_clock
    except asyncio.CancelledError:
        pass


@app.get("/api/health")
def local_health():
    return {"ok": True, "instance_id": getattr(app.state, "instance_id", "source"), "version": "1.5.0", "audio_edition": AUDIO_EDITION}


@app.post("/api/local/shutdown")
def local_shutdown(request: Request):
    token = os.environ.get("CET6_INSTANCE_TOKEN", "")
    if not token or not hmac.compare_digest(request.headers.get("X-CET6-Instance", ""), token):
        raise HTTPException(403, "仅允许本机启动器停止此实例")
    server = getattr(app.state, "local_server", None)
    if server is None:
        raise HTTPException(503, "未由便携启动器启动")
    return JSONResponse({"stopping": True}, background=BackgroundTask(setattr, server, "should_exit", True))


if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="static")
