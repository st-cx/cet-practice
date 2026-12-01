"""Read the four-skill workspace's saved work for its study desk."""
TASKS = ("listening", "reading", "w1", "w2", "speaking")


def round_key(a):
    cycle = a.get("cycle_id") or ""
    mid = a.get("material_id")
    if mid and cycle.startswith("整卷 " + mid + " / "):
        return (mid, cycle)
    return None


def study_progress(store):
    from domain import day  # Same local study day used to schedule the native workspace's reviews.

    with store.lock:
        attempts = [a for a in store.all("attempt") if a.get("task") in TASKS]
        reviews = store.all("review")
        feedback = {f.get("attempt_id") for f in store.all("feedback")}
        names = {m["id"]: m["title"] for m in store.catalog()["materials"]}
    return summarize(attempts, reviews, feedback, names, day().isoformat())


def summarize(attempts, reviews, feedback, names, today):
    def updated(a):
        return a.get("updated_at") or a.get("submitted_at") or a.get("created_at") or ""

    def entry(a, action):
        return {"id": a["id"], "action": action, "task": a["task"],
                "title": names.get(a.get("material_id")) or a.get("material_title") or "自选题",
                "updated": updated(a)}

    ordered = sorted(attempts, key=updated, reverse=True)
    rounds = {}
    locked = set()
    for a in ordered:
        key = round_key(a)
        if key:
            rounds.setdefault(key, []).append(a)
        if a.get("status") == "draft" and a.get("mode") in {"exam", "diagnostic"} and a.get("material_id"):
            locked.add(a["material_id"])

    drafts = []
    for (mid, _cycle), records in rounds.items():
        done = {a["task"] for a in records if a.get("status") == "submitted"}
        next_task = next((t for t in TASKS if t not in done), None)
        if next_task:
            locked.add(mid)
            row = entry(records[0], "round")
            row.update(task=next_task, done=len(done))
            drafts.append(row)
    recent = []
    available = {}
    for a in ordered:
        if a.get("status") == "draft" and not round_key(a):
            row = entry(a, "draft")
            if a["task"] in {"listening", "reading"}:
                row["answered"] = sum(bool(str(v or "").strip()) for v in (a.get("answers") or {}).values())
            elif a["task"] in {"w1", "w2"}:
                row["words"] = len((a.get("content") or "").split())
            else:
                row["recorded"] = bool(a.get("recording_id"))
            drafts.append(row)
        if a.get("status") != "submitted" or a.get("material_id") in locked:
            continue
        available[a["id"]] = a
        if len(recent) < 6:
            subjective = a["task"] in {"w1", "w2", "speaking"}
            row = entry(a, "feedback" if subjective else "result")
            grade = a.get("grading") or {}
            row.update(score=grade.get("raw_score"), total=grade.get("total"),
                       feedback=a["id"] in feedback)
            recent.append(row)
    queue = []
    for review in reviews:
        a = available.get(review.get("attempt_id"))
        if not a or review.get("status") == "transfer_verified":
            continue
        row = entry(a, "review")
        row.update(id=review["id"], due=review.get("due_date") or "",
                   number=review.get("question_number"))
        queue.append(row)
    queue.sort(key=lambda row: (row["due"] or "9999", row["id"]))
    return {"drafts":sorted(drafts, key=lambda r:r["updated"], reverse=True),
            "recent":recent, "reviews":queue, "today":today,
            "locked_papers":sorted(locked)}
