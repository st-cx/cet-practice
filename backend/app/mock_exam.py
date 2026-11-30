"""The CET clock and the material permitted at each point in an attempt."""
from math import ceil


WRITING = 30 * 60
READING_AND_TRANSLATION = 70 * 60
LISTENING = {'cet4': 25 * 60, 'cet6': 30 * 60}
MAX_LIMIT_MINUTES = 240
PHASE_SECTIONS = {
    'writing': ('writing',),
    'listening': ('listening',),
    'remaining': ('cloze', 'matching', 'reading1', 'reading2', 'translation'),
    'finished': (),
}
QUESTION_COUNTS = {'writing': 1, 'listening': 25, 'cloze': 10, 'matching': 10,
                   'reading1': 5, 'reading2': 5, 'translation': 1}
CONTENT_KEYS = {
    'writing': ('prompt',), 'translation': ('prompt',),
    'cloze': ('passage', 'word_bank'), 'matching': ('title', 'paragraphs'),
    'reading1': ('passage', 'passage2'), 'reading2': ('passage', 'passage2'),
}


def total_seconds(exam):
    return WRITING + LISTENING[exam] + READING_AND_TRANSLATION


def availability(exam, counts, has_audio):
    if exam not in LISTENING:
        return None
    missing = [section for section, required in QUESTION_COUNTS.items()
               if counts.get(section, {}).get('n') != required]
    return {'available': not missing and has_audio, 'missing_sections': missing,
            'has_audio': has_audio, 'total_sec': total_seconds(exam), 'listening_sec': LISTENING[exam]}


def status(exam, started, now, submitted=False):
    listening_end = WRITING + LISTENING[exam]
    total = total_seconds(exam)
    elapsed = max(0.0, min(total, now - started))
    if submitted or elapsed >= total:
        phase, phase_start, phase_end = 'finished', elapsed, elapsed
    elif elapsed >= listening_end:
        phase, phase_start, phase_end = 'remaining', listening_end, total
    elif elapsed >= WRITING:
        phase, phase_start, phase_end = 'listening', WRITING, listening_end
    else:
        phase, phase_start, phase_end = 'writing', 0, WRITING
    return {
        'phase': phase, 'sections': PHASE_SECTIONS[phase], 'elapsed_sec': int(elapsed), 'total_sec': total,
        'phase_elapsed_sec': int(elapsed - phase_start),
        'phase_left_sec': max(0, ceil(phase_end - elapsed)), 'total_left_sec': max(0, ceil(total - elapsed)),
        'listen_offset_sec': max(0, elapsed - WRITING) if phase == 'listening' else None,
    }


def strict_status(limit, deadline, now, submitted_elapsed=None):
    """A single clock for a scoped exam, with no automatic changes of section."""
    if submitted_elapsed is None:
        remaining = max(0.0, min(limit, deadline - now))
    else:
        remaining = max(0, limit - submitted_elapsed)
    return {'limit_sec': limit, 'elapsed_sec': limit - ceil(remaining),
            'remaining_ms': ceil(remaining * 1000)}


def exam_content(section, content):
    if section == 'listening':
        return {'groups': [{'from': group['from'], 'to': group['to']} for group in content.get('groups', [])]}
    return {key: content[key] for key in CONTENT_KEYS[section] if key in content}
