"""Index official IELTS sample pages and keep their public attachments for offline study."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request
import zipfile
from io import BytesIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.ielts_sources import SOURCES

HOSTS = {"ielts.org", "www.ielts.org", "takeielts.britishcouncil.org", "www.britishcouncil.org",
         "www.cambridgeenglish.org", "assets.cambridge.org", "www.chinaielts.org", "ielts.idp.com"}
FORMATS = {".pdf", ".zip", ".mp3"}
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"


def trusted(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname in HOSTS and p.port in (None, 443) and not p.username and not p.password


class PublisherRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted(newurl):
            raise ValueError("重定向已离开资料来源")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit, cached=None):
    if not trusted(url):
        raise ValueError("未知资料来源")
    headers = {"User-Agent": AGENT, "Accept-Encoding": "identity"}
    for key, header in (("etag", "If-None-Match"), ("modified", "If-Modified-Since")):
        if cached and cached.get(key):
            headers[header] = cached[key]
    try:
        response = build_opener(PublisherRedirect()).open(Request(url, headers=headers), timeout=22)
    except HTTPError as exc:
        if exc.code == 304 and cached:
            return None, {}
        raise
    with response:
        data = response.read(limit + 1)
        if not data or len(data) > limit:
            raise ValueError("文件为空或超过大小上限")
        return data, {"etag": response.headers.get("ETag"), "modified": response.headers.get("Last-Modified")}


class Links(HTMLParser):
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links = {}
        self.anchor = None
        self.words = []
        self.headings = []
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.anchor = dict(attrs).get("href")
            self.words = []
        if tag in {"h2", "h3", "h4"}:
            self.heading = []

    def handle_data(self, data):
        if self.anchor: self.words.append(data)
        if self.heading is not None: self.heading.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor:
            url = urldefrag(urljoin(self.base, self.anchor)).url
            label = " ".join(" ".join(self.words).split())
            name = Path(urlsplit(url).path).name
            if trusted(url) and Path(name).suffix.lower() in FORMATS and "ielts" in url.lower():
                self.links.setdefault(url, label or name)
            self.anchor = None
        if tag in {"h2", "h3", "h4"} and self.heading is not None:
            title = " ".join(" ".join(self.heading).split())
            if re.search(r"IELTS\s+\d+\s+(Academic|General Training)", title, re.I):
                self.headings.append(title)
            self.heading = None


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
        except BaseException:
            handle.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def exclusive(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / "refresh.lock").open("a+b") as handle:
        if not handle.tell(): handle.write(b"0"); handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def validate(data, suffix):
    if suffix == ".pdf" and data.startswith(b"%PDF-") and b"%%EOF" in data[-8192:]:
        return
    if suffix == ".zip" and zipfile.is_zipfile(BytesIO(data)):
        with zipfile.ZipFile(BytesIO(data)) as archive:
            if any(i.filename.lower().endswith((".pdf", ".mp3")) for i in archive.infolist()):
                return
    if suffix == ".mp3" and (data.startswith(b"ID3") or (len(data) > 1 and data[0] == 255 and data[1] & 224 == 224)):
        return
    raise ValueError("附件格式核验失败")


def sync(root):
    manifest = root / "official.json"
    previous = json.loads(manifest.read_text("utf-8")) if manifest.exists() else {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    items = {a["url"]: dict(a) for a in previous.get("items", [])}
    pages = {p["id"]: dict(p) for p in previous.get("sources", [])}
    discovered = set()
    problems = []
    def read_source(source):
        old = pages.get(source["id"], {})
        if old.get("url") != source["url"]:
            old = {}
        state = {**old, **source, "checked": now}
        try:
            data, metadata = fetch(source["url"], 5 << 20, old if old.get("last_success") else None)
            if data is not None:
                parser = Links(source["url"])
                parser.feed(data.decode("utf-8", errors="replace"))
                if b"ielts" not in data.lower() or (source["id"] in {"academic","general","cambridge"} and not parser.links):
                    raise ValueError("未识别来源目录")
                state.update(metadata, links=parser.links, editions=parser.headings)
            state.update(last_success=now, error=None)
        except (OSError, ValueError) as exc:
            state["error"] = str(exc)[:160]
        return state

    with ThreadPoolExecutor(4) as pool:
        for state in pool.map(read_source, SOURCES):
            sid = state["id"]
            pages[sid] = state
            if state["error"]: problems.append(sid)
            for url, title in state.get("links", {}).items():
                item = items.setdefault(url, {"id": hashlib.sha256(url.encode()).hexdigest()[:24],
                    "url": url, "title": title, "sources": []})
                if sid not in item["sources"]: item["sources"].append(sid)
                discovered.add(url)

    def mirror(url):
        item = dict(items[url])
        suffix = Path(urlsplit(url).path).suffix.lower()
        path = root / "files" / (item.get("sha256", "") + suffix)
        try:
            cached = path.is_file() and path.stat().st_size == item.get("bytes") and hashlib.sha256(path.read_bytes()).hexdigest() == item.get("sha256")
            blob, meta = fetch(url, 80 << 20, item if cached else None)
            if blob is not None:
                validate(blob, suffix)
                digest = hashlib.sha256(blob).hexdigest()
                dest = path.parent / (digest + suffix)
                if not cached or digest != item.get("sha256"): save(dest, blob)
                item.update(meta, sha256=digest, bytes=len(blob), format=suffix[1:])
            item.update(last_success=now, error=None)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            item["error"] = str(exc)[:160]
        return item

    with ThreadPoolExecutor(5) as pool:
        for item in pool.map(mirror, sorted(discovered)):
            items[item["url"]] = item
            if item.get("error"): problems.append(item["id"])
    result = {"checked": now, "sources": list(pages.values()), "items": list(items.values())}
    before = {a["url"]: a.get("sha256") for a in previous.get("items", [])}
    changed = sum(bool(a.get("sha256")) and before.get(a["url"]) != a["sha256"] for a in items.values())
    save(manifest, json.dumps(result, ensure_ascii=False, indent=2).encode())
    print(json.dumps({"downloaded_or_updated": changed, "offline_files": sum(bool(a.get("sha256")) for a in items.values()),
                      "checked_sources": len(SOURCES), "source_errors": [s["id"] for s in pages.values() if s.get("error")],
                      "errors": len(problems)}, ensure_ascii=False))
    return 1 if problems else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with exclusive(args.output):
        sys.exit(sync(args.output))
