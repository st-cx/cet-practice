"""Shared validation for saved scratch pads and vocabulary marks."""
import re


DRAFT_LIMIT = 30_000
WORD = re.compile(r"[a-z]+(?:['-][a-z]+)*\Z")


def vocabulary_word(text):
    word = text.strip().lower().replace('’', "'").replace('‑', '-').replace('‐', '-')
    return word if len(word) <= 60 and WORD.fullmatch(word) else None


def scope_sections(conn, uids):
    if not uids:
        return set()
    sql = 'SELECT DISTINCT section FROM questions WHERE uid IN (' + ','.join('?' for _ in uids) + ')'
    return {row['section'] for row in conn.execute(sql, uids)}
