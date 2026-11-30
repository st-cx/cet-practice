"""Map existing CET transcripts to local recordings using offline Whisper word times."""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3

from faster_whisper import WhisperModel


ROOT = Path(os.environ.get('CET6_PROJECT_DIR', Path(__file__).resolve().parents[1]))
DB_PATH = Path(os.environ.get('CET6_DB_PATH', ROOT / 'data/cet6.db'))
RESOURCE_ROOT = Path(os.environ.get('CET_RESOURCE_ROOT', os.environ.get('CET6_RESOURCE_ROOT', ROOT / 'resources')))
TIMINGS_DIR = Path(os.environ.get('CET_LISTENING_TIMINGS', RESOURCE_ROOT / 'listening-timings'))
WORD = re.compile(r"[a-z0-9]+(?:'[a-z]+)?", re.I)
SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z“"\d])')
MODELS = Path.home() / '.cache/huggingface/hub/models--Systran--faster-whisper-medium/snapshots'


def words(text):
    return WORD.findall(text.lower().replace('’', "'"))


def sentences(group):
    for line in group['lines']:
        text = line['en'].strip()
        if not text:
            continue
        # Keep common abbreviations in the same sentence.
        text = re.sub(r'\b(Mrs|Mr|Ms|Dr|Prof|St|U\.S|U\.K)\.', lambda match: match[1] + '\x01', text)
        for sentence in SENTENCE_END.split(text):
            sentence = sentence.replace('\x01', '.').strip()
            if words(sentence):
                yield sentence, line.get('speaker') or ''


def transcribe(model, audio):
    segments, info = model.transcribe(str(audio), language='en', beam_size=1, word_timestamps=True,
                                      vad_filter=True, condition_on_previous_text=False)
    timed = [(token, part.start, part.end) for segment in segments for part in segment.words or []
             if part.start is not None and part.end is not None for token in words(part.word)]
    return timed, info.duration


def align(groups, heard, duration):
    transcript, ranges = [], []
    for group in groups:
        for sentence, speaker in sentences(group):
            start = len(transcript)
            transcript.extend(words(sentence))
            ranges.append((group['from'], group['to'], sentence, speaker, start, len(transcript)))
    matching = SequenceMatcher(None, transcript, [line[0] for line in heard], autojunk=False)
    matches = {a + k: b + k for a, b, n in matching.get_matching_blocks() for k in range(n)}
    output = []
    for first, last, sentence, speaker, a, b in ranges:
        row = {'from': first, 'to': last, 'text': sentence, 'speaker': speaker}
        positions = [matches[i] for i in range(a, b) if i in matches]
        # Require matches at both ends and a plausible continuous span. Leave uncertain rows untimed.
        if len(positions) >= max(1, (b - a) * 0.80) and a in matches and b - 1 in matches:
            start = heard[positions[0]][1]
            end = heard[positions[-1]][2]
            if len(positions) >= 2 and 0 <= start < end <= duration and end - start <= 1.4 * (b - a) + 1.5:
                row.update(start=round(start, 3), end=round(end, 3))
        output.append(row)
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('paper', nargs='+')
    parser.add_argument('--out', type=Path, default=TIMINGS_DIR)
    parser.add_argument('--device', choices=['cuda', 'cpu'], default='cpu')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    model_dir = next(p.parent for p in MODELS.glob('*/model.bin'))
    model = WhisperModel(str(model_dir), device=args.device, cpu_threads=7,
                         compute_type='int8_float16' if args.device == 'cuda' else 'int8', local_files_only=True)
    with sqlite3.connect(DB_PATH.resolve().as_uri() + '?mode=ro', uri=True) as database:
        cached = {}
        for key in args.paper:
            if not re.fullmatch(r'(?:cet4-)?\d{4}-\d{2}-[123]', key):
                raise ValueError(key)
            path = args.out / f'{key}.json'
            source = database.execute('SELECT p.audio_path, m.content_json FROM papers p JOIN section_materials m '
                                      "ON m.paper_id=p.id AND m.section='listening' WHERE p.paper_key=?", (key,)).fetchone()
            if not source or not source[0]:
                continue
            audio = (RESOURCE_ROOT / source[0]).resolve()
            if not audio.is_relative_to(RESOURCE_ROOT.resolve()) or not audio.is_file():
                continue
            fingerprint = sha256(audio.read_bytes()).hexdigest()
            if path.is_file():
                try:
                    if json.loads(path.read_text('utf8')).get('audio_sha256') == fingerprint:
                        continue
                except (OSError, ValueError):
                    pass
            print('Aligning', key, flush=True)
            if audio not in cached:
                cached[audio] = transcribe(model, audio)
            heard, duration = cached[audio]
            rows = align(json.loads(source[1])['groups'], heard, duration)
            count = sum('start' in line for line in rows)
            if count:
                data = {'method': 'asr-word-alignment', 'audio_bytes': audio.stat().st_size,
                        'audio_sha256': fingerprint, 'duration': duration, 'sentences': rows}
                staging = path.with_suffix(f'.{os.getpid()}.tmp')
                staging.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
                staging.replace(path)
            print('Aligned', key, count, '/', len(rows), flush=True)


if __name__ == '__main__':
    main()
