"""Expose the local IELTS catalog and limited study activity from the four-skill workspace."""
import json
import os
from pathlib import Path
import re
from typing import Literal
from urllib.parse import urlencode, urlsplit
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .ielts_sources import SOURCES


class ExamChoice(BaseModel):
    paper: str
    skill: Literal["full", "L", "R", "W1", "W2", "S"]


class SavedWork(BaseModel):
    action: Literal["round", "draft", "result", "feedback", "review"]
    id: str = Field(min_length=1, max_length=256)


def read(path):
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise HTTPException(503, "雅思资料索引暂时无法读取，请重新生成索引。")


def routes(resources):
    router = APIRouter(prefix="/api/ielts")
    cache = Path(os.getenv("CET_IELTS_LIBRARY", resources / "ielts")).resolve()
    books = os.getenv("CET_IELTS_BOOKS")
    roots = {"cache": cache / "media", "books": books, "engine": os.getenv("CET_IELTS_ENGINE_ROOT"),
             "audio": os.getenv("CET_IELTS_AUDIO") or (Path(books) / "音频" if books else None)}
    source_urls = {s["id"]: s["url"] for s in SOURCES}

    def offline(item):
        sha, fmt = item.get("sha256", ""), item.get("format", "")
        if re.fullmatch("[0-9a-f]{64}", sha) and fmt in {"pdf", "zip", "mp3"}:
            path = cache / "files" / f"{sha}.{fmt}"
            if path.is_file() and path.stat().st_size == item.get("bytes"):
                return path
        return None

    @router.get("/library")
    def library(request: Request):
        local = read(cache / "library.json")
        official = read(cache / "official.json")
        states = {s["id"]: s for s in official.get("sources", [])}
        sources = [{**s, **{k: states.get(s["id"], {}).get(k) for k in ("checked", "last_success", "error", "editions")}}
                   for s in SOURCES]
        items = [{**{k: a.get(k) for k in ("id", "url", "title", "format", "sources")}, "offline": bool(offline(a))}
                 for a in official.get("items", []) if any(s in source_urls for s in a.get("sources", []))]
        return {"books": local.get("books", []) if books else [], "items": items, "sources": sources,
                "checked": official.get("checked"),
                "engine": bool(getattr(request.app.state, "open_ielts_engine", None) or os.getenv("CET_IELTS_ENGINE_URL"))}

    @router.get("/files/{file_id}")
    def asset(file_id: str):
        item = read(cache / "library.json").get("files", {}).get(file_id, {})
        root = roots.get(item.get("root"))
        if root:
            root = Path(root).resolve()
            path = (root / item["path"]).resolve()
            if path.is_relative_to(root) and path.is_file() and path.suffix.lower() in {".pdf", ".mp3", ".m4a", ".ogg", ".wav", ".wma"}:
                return FileResponse(path, filename=path.name, content_disposition_type="inline")
        raise HTTPException(404, "本机暂时找不到这份雅思材料。")

    @router.get("/official/{item_id}")
    def official_asset(item_id: str):
        item = next((i for i in read(cache / "official.json").get("items", []) if i["id"] == item_id), {})
        path = offline(item)
        if not path:
            raise HTTPException(404, "离线文件尚未就绪，可打开官方来源。")
        filename = Path(urlsplit(item["url"]).path).name
        return FileResponse(path, filename=filename, content_disposition_type="inline")

    def require_local_origin(request: Request):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "请从本机雅思试卷库打开。")

    def engine_url(request: Request):
        launcher = getattr(request.app.state, "open_ielts_engine", None)
        try:
            base = launcher() if launcher else os.getenv("CET_IELTS_ENGINE_URL", "")
            u = urlsplit(base)
            if u.scheme != "http" or u.hostname not in {"127.0.0.1", "localhost", "::1"} or u.username or u.password or u.path not in {"", "/"} or u.query or u.fragment:
                raise ValueError("需要配置本机雅思四项服务")
            with build_opener(ProxyHandler({})).open(base.rstrip("/") + "/api/health", timeout=4) as response:
                health = json.loads(response.read(8192))
            if not str(health.get("app", "")).startswith("ielts-review"):
                raise ValueError("雅思服务身份未通过核对")
        except (OSError, ValueError, RuntimeError) as error:
            raise HTTPException(503, f"无法打开雅思四项服务。{error}") from error
        return base.rstrip("/")

    @router.post("/open")
    def open_exam(choice: ExamChoice, request: Request):
        require_local_origin(request)
        local = read(cache / "library.json")
        if not any(test["id"] == choice.paper and test["type"] == "graded" for b in local.get("books", []) for test in b["tests"]):
            raise HTTPException(404, "这套试卷尚未接入在线作答。")
        return {"url": engine_url(request) + "/?" + urlencode({"paper": choice.paper, "skill": choice.skill})}

    @router.post("/progress")
    def progress(request: Request):
        require_local_origin(request)
        base = engine_url(request)
        try:
            with build_opener(ProxyHandler({})).open(base + "/api/study-progress", timeout=8) as response:
                data = json.load(response)
            if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("drafts", "recent", "reviews", "locked_papers")):
                raise ValueError("学习档案格式不同")
            return data
        except HTTPError as error:
            if error.code == 404:
                raise HTTPException(503, "请更新雅思四项接入脚本并重启四项服务，然后刷新档案。") from error
            raise HTTPException(503, "雅思四项暂时无法读取学习档案。") from error
        except (ValueError, OSError) as error:
            raise HTTPException(503, "暂时无法读取学习档案，可刷新重试。") from error

    @router.post("/return")
    def return_to_work(target: SavedWork, request: Request):
        require_local_origin(request)
        return {"url": engine_url(request) + "/?" + urlencode({"entry": target.action, "record": target.id})}

    return router
