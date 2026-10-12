from __future__ import annotations

import math
import shutil
from pathlib import Path

from grader.domain import Score
from grader.scoring import provisional, total
from grader.store import Store


def get_scores(store: Store, submission: str) -> list[Score]:
    record = store.get("submission", submission)["data"]
    return [Score.model_validate(s) for s in record.get("scores", [])]


def open_status(record: dict, scores: list[Score]) -> str:
    # Same rule as the pipeline: a flag or an item still waiting for the teacher keeps it open.
    waiting = any(s.review_status == "NEEDS_REVIEW" and s.teacher_score is None for s in scores)
    return "NEEDS_REVIEW" if record.get("flags") or waiting else "READY_FOR_REVIEW"


def set_score(store: Store, submission: str, item: str, value: float, actor: str, reason: str):
    if not actor.strip() or not reason.strip():
        raise ValueError("review requires actor and reason")
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        raise ValueError("return the submission before modifying an approved score")
    scores = get_scores(store, submission)
    selected = next((s for s in scores if s.id == item), None)
    if selected is None or not math.isfinite(value) or not 0 <= value <= selected.max_score:
        raise ValueError("unknown item or score outside its range")
    before = selected.model_dump(mode="json")
    selected.teacher_score = value
    selected.review_status = "APPROVED"
    record.update(
        scores=[s.model_dump(mode="json") for s in scores],
        proposed_total=total(scores),
        status=open_status(record, scores),
    )
    # Score mutation and its audit event form one transaction.
    with store.engine.begin() as conn:
        conn.execute(
            store.tables["submission"]
            .update()
            .where(store.tables["submission"].c.id == submission)
            .values(data=record)
        )
        from grader.store import new_id, now

        conn.execute(
            store.tables["audit_event"]
            .insert()
            .values(
                id=new_id("audit"),
                parent_id=submission,
                created_at=now(),
                data={
                    "action": "review.set",
                    "actor": actor,
                    "reason": reason,
                    "time": now(),
                    "before": before,
                    "after": selected.model_dump(mode="json"),
                },
            )
        )


def approve(store: Store, submission: str, actor: str):
    if not actor.strip():
        raise ValueError("reviewer name is required")
    record = store.get("submission", submission)["data"]
    scores = get_scores(store, submission)
    if not scores:
        raise ValueError("nothing to approve before grading")
    # Open items no longer block approval; they are recorded with it so the gap stays visible.
    waiting = [
        s.id for s in scores if s.review_status == "NEEDS_REVIEW" and s.teacher_score is None
    ]
    before = record["status"]
    contributions = {
        r["data"]["student_alias"]: r["data"]
        for r in store.list("student_contribution", submission)
    }
    if any(
        not 0 <= provisional(scores) + c["teacher_adjustment"] <= 100
        for c in contributions.values()
    ):
        raise ValueError("personal final score outside 0..100")
    record.update(status="APPROVED", reviewer=actor, proposed_total=total(scores))
    store.transition(
        "submission",
        submission,
        record,
        "review.approve",
        actor,
        "teacher approval"
        + (f" with {len(waiting)} item(s) not reviewed: {', '.join(waiting)}" if waiting else ""),
        before,
        "APPROVED",
    )


def return_submission(store: Store, submission: str, actor: str, reason: str):
    if not actor.strip() or not reason.strip():
        raise ValueError("actor and reason required")
    record = store.get("submission", submission)["data"]
    before = record["status"]
    record["status"] = open_status(record, get_scores(store, submission))
    store.transition(
        "submission", submission, record, "review.return", actor, reason, before, record["status"]
    )


def set_members(
    store: Store,
    submission: str,
    members: list[dict],
    class_name: str,
    group_no: str,
    actor: str,
):
    """Teacher correction of the roster read from the report; it then survives re-indexing."""
    import re

    from grader.indexer import Anonymizer

    if not actor.strip():
        raise ValueError("actor is required")
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        raise ValueError("return before changing the member list")
    row = store.list("identity_map", submission)[0]
    identity = row["data"]
    known = {m["key"] for m in identity.get("members", [])}
    anonymizer = Anonymizer(record["group_alias"], identity.get("replacements"))
    result = []
    for member in members:
        name, student_id = member["name"].strip(), member.get("student_id", "").strip()
        if not re.fullmatch(r"[^\x00-\x1f|]{1,40}", name) or not re.fullmatch(
            r"[A-Za-z0-9_-]{0,32}", student_id
        ):
            raise ValueError("each member needs a name; a student id is letters, digits, _ or -")
        # Registered so the names are also replaced the next time the materials are indexed.
        anonymizer.register(name)
        anonymizer.register(student_id)
        # An existing member keeps its key, so recorded personal adjustments stay attached.
        key = member.get("key") if member.get("key") in known else None
        result.append(
            {
                "name": name,
                "student_id": student_id,
                "role": re.sub(r"[\x00-\x1f]", " ", member.get("role", "")).strip()[:80],
                "key": key or student_id or anonymizer.values[name],
            }
        )
    if len(result) > 20 or len({m["key"] for m in result}) != len(result):
        raise ValueError("members must be distinct, at most 20")
    before = [m["key"] for m in identity.get("members", [])]
    identity.update(
        members=result,
        class_name=re.sub(r"[\x00-\x1f]", " ", class_name).strip()[:40],
        group_no=re.sub(r"[\x00-\x1f]", " ", group_no).strip()[:40],
        members_edited=True,
        replacements=anonymizer.values,
    )
    store.update("identity_map", row["id"], identity)
    # The trail records member keys, as it does for personal adjustments.
    store.audit(
        "review.members",
        submission,
        actor,
        "teacher corrected the member list",
        before,
        [m["key"] for m in result],
    )


def adjust_personal(
    store: Store, submission: str, alias: str, value: float, actor: str, reason: str
):
    import re

    if (
        not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", alias)
        or not math.isfinite(value)
        or not actor.strip()
        or not reason.strip()
    ):
        raise ValueError("student alias, finite adjustment, actor and reason are required")
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        raise ValueError("return before changing a personal adjustment")
    store.put(
        "student_contribution",
        {"student_alias": alias, "teacher_adjustment": value, "actor": actor, "reason": reason},
        submission,
    )
    store.audit(
        "review.personal", submission, actor, reason, after={"alias": alias, "adjustment": value}
    )


def remove(path: Path):
    if path.is_dir():
        # Extracted trees are stored read-only.
        for p in [path, *path.rglob("*")]:
            if p.is_dir() and not p.is_symlink():
                p.chmod(0o700)
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def delete_submission(store: Store, submission: str, actor: str):
    """Erase a submission with its records, files and history; only the deletion stays audited."""
    if not actor.strip():
        raise ValueError("actor is required")
    record = store.get("submission", submission)["data"]
    runs = [row["id"] for row in store.list("run_attempt", submission)]
    derived = {row["data"].get("derived_hash") for row in store.list("artifact", submission)}
    batches = [r for r in store.list("batch") if submission in r["data"]["submission_ids"]]
    store.purge(submission)
    store.delete("submission", submission)
    for row in batches:
        data = row["data"]
        data["submission_ids"] = [id for id in data["submission_ids"] if id != submission]
        store.update("batch", row["id"], data)
        # Earlier exports still carry this submission; they are regenerated on the next export.
        remove(store.root / "exports" / row["id"])
    remove(store.root / "extracted" / submission)
    for run in runs:
        remove(store.root / "runs" / run)
    for suffix in ("md", "json"):
        remove(store.root / "exports" / "drafts" / f"{submission}.{suffix}")
    # Originals and extracted text are content-addressed and may be shared with another record.
    derived -= {row["data"].get("derived_hash") for row in store.list("artifact")} | {None}
    for name in derived:
        remove(store.root / "derived" / f"{name}.json")
    if all(r["data"]["archive_hash"] != record["archive_hash"] for r in store.list("submission")):
        remove(store.root / record["original"])
    store.audit(
        "submission.delete",
        batches[0]["id"] if batches else submission,
        actor,
        "teacher deleted submission",
        before={"group_alias": record["group_alias"], "archive_hash": record["archive_hash"]},
    )


def keep_latest_batch(store: Store):
    """The management page works on one batch: earlier batches and their submissions are erased."""
    *stale, latest = store.list("batch") or [None]
    if not stale:
        return
    for row in store.list("submission"):
        if row["id"] not in latest["data"]["submission_ids"]:
            delete_submission(store, row["id"], "local")
    for row in stale:
        store.delete("batch", row["id"])
        remove(store.root / "exports" / row["id"])
