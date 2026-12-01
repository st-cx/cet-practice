"""Personal post-submission revisions for CET and postgraduate writing and translation."""
from pydantic import BaseModel, Field

TEXT_LIMIT = 30000
REASON_LIMIT = 2000
TYPES = {"essay", "translation"}


class RevisionInput(BaseModel):
    session_key: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=TEXT_LIMIT)
    reason: str = Field(min_length=1, max_length=REASON_LIMIT)
    expected_at: str | None = Field(default=None, max_length=48)


def comparison(question, original, saved, session_key):
    materials = question.get("materials") or []
    group = question.get("group_key") or "main"
    material = next((m for m in materials if (m.get("group_key") or "main") == group), None)
    if material is None and len(materials) == 1:
        material = materials[0]
    content = (material or {}).get("content") or {}
    if question["qtype"] == "essay":
        reference = content.get("model_essay")
    elif question.get("variant") == "translation_sentence":
        reference = question.get("answer")
    else:
        reference = content.get("reference_translation") or "\n\n".join(content.get("reference_paragraphs") or [])
    return {"session_key":session_key, "original":original, "reference":reference or "",
            "prompt":question.get("stem") or content.get("prompt") or "", "saved":saved}


def valid_record(record):
    return (isinstance(record, dict) and isinstance(record.get("text"), str)
            and bool(record["text"].strip()) and len(record["text"]) <= TEXT_LIMIT
            and isinstance(record.get("reason"), str) and bool(record["reason"].strip())
            and len(record["reason"]) <= REASON_LIMIT and isinstance(record.get("updated_at"), str)
            and bool(record["updated_at"]))
