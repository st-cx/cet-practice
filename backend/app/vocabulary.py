"""Build fill-in prompts from the marked question or its published CET material."""
import json
import re

from .study_tools import vocabulary_word


TOKEN = re.compile(r"[A-Za-z]+(?:['’‐‑-][A-Za-z]+)*")
SENTENCES = re.compile(r"(?<=[!?。！？])\s*|(?<=\.)\s+(?=[A-Z“\"'(])|[\r\n]+")


def example_in(text, word):
    """Keep the wording of the source and blank every occurrence, including repeats."""
    if not isinstance(text, str) or not text:
        return None
    for sentence in SENTENCES.split(text):
        tokens = list(TOKEN.finditer(sentence))
        targets = [token for token in tokens if vocabulary_word(token[0]) == word]
        if not targets or len(targets) == len(tokens):
            continue
        # Some extracted PDFs have whole paragraphs without sentence breaks.
        target = targets[0]
        left = max(0, target.start() - 190)
        right = min(len(sentence), target.end() + 190)
        if left:
            space = sentence.find(" ", left, target.start())
            left = space + 1 if space >= 0 else target.start()
        if right < len(sentence):
            space = sentence.rfind(" ", target.end(), right)
            right = space if space >= 0 else target.end()
        excerpt = ("… " if left else "") + sentence[left:right].strip() + (" …" if right < len(sentence) else "")
        prompt = TOKEN.sub(lambda m: "____" if vocabulary_word(m[0]) == word else m[0], excerpt)
        if TOKEN.search(prompt):
            return {"sentence": excerpt, "prompt": prompt}
    return None


def _material_texts(content, mark, number):
    section, index = mark["section"], mark["passage_index"]
    if section == "listening":
        groups = content.get("groups") or []
        if 10 <= index < 10 + len(groups):
            groups = [groups[index - 10]]
        elif number is not None:
            groups = [g for g in groups if isinstance(g.get("from"), int) and isinstance(g.get("to"), int)
                      and g["from"] <= number <= g["to"]]
        for group in groups:
            for line in group.get("lines") or []:
                yield "听力原文", line.get("en")
    elif section == "matching":
        for para in content.get("paragraphs") or []:
            label = para.get("label")
            yield (f"长篇阅读 {label} 段" if label else "长篇阅读"), para.get("text")
    elif section in ("cloze", "reading1", "reading2"):
        for field in (("passage2", "passage") if index == 1 else ("passage", "passage2")):
            yield "阅读原文", content.get(field)
    else:
        for field, label in (("prompt", "题目"), ("model_essay", "参考范文"), ("reference_translation", "参考译文")):
            yield label, content.get(field)


def mark_example(conn, mark):
    index = mark["passage_index"]
    question = conn.execute("SELECT * FROM questions WHERE uid=? AND paper_id=? AND section=?",
                            (mark["question_uid"], mark["paper_id"], mark["section"])).fetchone()
    if question is None and index >= 1000:
        question = conn.execute("SELECT * FROM questions WHERE paper_id=? AND section=? AND q_no=?",
                                (mark["paper_id"], mark["section"], (index - 1000) // 100)).fetchone()
    number = question["q_no"] if question else None
    if number is not None and index >= 1000:
        slot = index - 1000 - 100 * number
        options = json.loads(question["options_json"] or "[]")
        text, label = None, None
        if slot == 0 or 40 <= slot < 50:
            text, label = question["stem"], "题干"
        elif 1 <= slot <= len(options):
            text, label = options[slot - 1].get("text"), "选项"
        elif slot == 30:
            text, label = question["analysis_text"], "题目解析"
        found = example_in(text, mark["word"])
        if found:
            return {**found, "source": label}
    rows = conn.execute("SELECT group_key, content_json FROM section_materials WHERE paper_id=? AND section=?",
                        (mark["paper_id"], mark["section"])).fetchall()
    if question and len(rows) > 1:
        rows = [row for row in rows if row["group_key"] == (question["group_key"] or "")]
    for row in rows:
        for label, text in _material_texts(json.loads(row["content_json"] or "{}"), mark, number):
            found = example_in(text, mark["word"])
            if found:
                return {**found, "source": label}
    return None
