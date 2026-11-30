"""Paper resources and verified links from a transcript to its local audio."""
from functools import lru_cache
from hashlib import file_digest
import json
import math
from pathlib import Path
import re
import subprocess
from threading import Lock


PAPER_KEY = re.compile(r'(?:cet4-)?[0-9]{4}-[0-9]{2}-[123]\Z')


def resource(root, key, extension):
    if not PAPER_KEY.fullmatch(key):
        return None
    path = root / (key + extension)
    if path.is_file() and path.resolve().is_relative_to(root.resolve()):
        return path
    return None


@lru_cache(maxsize=128)
def _hash_audio(path, size, modified):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def alignment(root, key, audio, number):
    timing = resource(root, key, '.json')
    if timing is None or not timing.stat().st_size < 512_000:
        return None
    try:
        data = json.loads(timing.read_text('utf-8'))
        info = audio.stat()
        if data['audio_bytes'] != info.st_size or data['audio_sha256'] != _hash_audio(audio, info.st_size, info.st_mtime_ns):
            return None
        if data['method'] != 'asr-word-alignment' or not isinstance(data['duration'], (int, float)):
            return None
        duration = data['duration']
        if not math.isfinite(duration) or duration <= 0:
            return None
        rows = []
        for row in data['sentences']:
            if not (int(row['from']) <= number <= int(row['to']) and isinstance(row['text'], str)):
                continue
            start, end = row.get('start'), row.get('end')
            matched = isinstance(start, (int, float)) and isinstance(end, (int, float)) and 0 <= start < end <= duration
            rows.append({'text': row['text'], 'speaker': row.get('speaker', ''),
                         'start': start if matched else None, 'end': end if matched else None})
        return rows
    except (OSError, TypeError, ValueError, KeyError):
        return None


class AlignmentJob:
    """The runtime allows one local alignment process at a time."""
    def __init__(self, python, script, destination):
        self.python = Path(python) if python else None
        self.script = Path(script) if script else None
        self.destination = destination
        self.worker = None
        self.paper = None
        self.lock = Lock()

    @property
    def configured(self):
        return bool(self.python and self.python.is_file() and self.script and self.script.is_file())

    def status(self, key):
        with self.lock:
            if self.paper != key or self.worker is None:
                return None
            code = self.worker.poll()
            return 'running' if code is None else ('finished' if code == 0 else 'failed')

    def start(self, key):
        if not self.configured or not PAPER_KEY.fullmatch(key):
            raise ValueError('本机未配置离线对齐环境')
        with self.lock:
            if self.worker is not None and self.worker.poll() is None:
                if self.paper == key:
                    return
                raise ValueError('另一套卷的听力正在生成逐句位置')
            self.destination.mkdir(parents=True, exist_ok=True)
            with (self.destination / 'alignment.log').open('ab') as log:
                self.worker = subprocess.Popen(
                    [str(self.python), '-X', 'utf8', '-B', str(self.script), '--out', str(self.destination), key],
                    cwd=self.script.parent, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    creationflags=(getattr(subprocess, 'CREATE_NO_WINDOW', 0) |
                                   getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)),
                )
                self.paper = key
