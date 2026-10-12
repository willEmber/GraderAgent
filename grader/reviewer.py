from __future__ import annotations

import math

from grader.domain import Score
from grader.scoring import provisional, total
from grader.store import Store


def get_scores(store: Store, submission: str) -> list[Score]:
    record = store.get("submission", submission)["data"]
    return [Score.model_validate(s) for s in record.get("scores", [])]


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
        status="NEEDS_REVIEW",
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
    record["status"] = "NEEDS_REVIEW"
    store.transition(
        "submission", submission, record, "review.return", actor, reason, before, "NEEDS_REVIEW"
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
