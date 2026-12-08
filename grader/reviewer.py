from __future__ import annotations

import math
import shutil
from functools import wraps
from pathlib import Path

from grader.config import frozen
from grader.domain import Score
from grader.scoring import provisional, summarize_item, total
from grader.store import Store, now
from grader.task_config import PublishedTask, cents


def update_submission(func):
    @wraps(func)
    def wrapped(store: Store, submission: str, *args, **kwargs):
        with store.lock_submission(submission), store.write():
            record = store.get("submission", submission)["data"]
            shared = sum(
                submission in row["data"]["submission_ids"]
                for row in store.list("batch", record["assignment_id"])
            )
            if shared > 1:
                raise ValueError("此旧提交由多个批次共享，迁移工作区后可独立修改")
            return func(store, submission, *args, **kwargs)

    return wrapped


def get_scores(store: Store, submission: str) -> list[Score]:
    record = store.get("submission", submission)["data"]
    return [Score.model_validate(s) for s in record.get("scores", [])]


def open_status(record: dict, scores: list[Score]) -> str:
    # Same rule as the pipeline: a flag or an item still waiting for the teacher keeps it open.
    waiting = any(
        (s.review_status == "NEEDS_REVIEW" and s.teacher_score is None)
        or any(c.needs_recheck for c in s.criteria)
        for s in scores
    )
    return "NEEDS_REVIEW" if record.get("flags") or waiting else "READY_FOR_REVIEW"


@update_submission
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
    if selected.criteria:
        cents(value)
        selected.pending_max_points = 0
        record.setdefault("item_overrides", {})[item] = value
        record["result_revision"] = record.get("result_revision", 0) + 1
        record["pending_max_points"] = round(sum(s.pending_max_points or 0 for s in scores), 2)
    record.update(
        scores=[s.model_dump(mode="json") for s in scores],
        proposed_total=total(scores, record.get("max_points", 100)),
        status=open_status(record, scores),
    )
    store.update("submission", submission, record)
    store.audit("review.set", submission, actor, reason, before, selected.model_dump(mode="json"))


@update_submission
def set_criterion(
    store: Store,
    submission: str,
    criterion_id: str,
    value: float,
    actor: str,
    reason: str,
    expected_result_revision: int,
):
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        raise ValueError("已确认的提交请先退回")
    if record.get("result_revision") != expected_result_revision:
        raise ValueError("评分结果已变更，请刷新后修改")
    config = frozen(store, record["assignment_id"])
    if not isinstance(config, PublishedTask):
        raise ValueError("旧版量表使用评分项覆分")
    if not actor.strip() or not reason.strip() or not math.isfinite(value):
        raise ValueError("请填写有效的分值和理由")
    cents(value)
    scores = get_scores(store, submission)
    for index, score in enumerate(scores):
        criterion = next((c for c in score.criteria if c.id == criterion_id), None)
        if criterion is None:
            continue
        if not 0 <= value <= criterion.max_points:
            raise ValueError("分值超出该准则满分")
        before = criterion.model_dump(mode="json")
        criterion.teacher_points, criterion.teacher_reason = value, reason
        criterion.teacher_evidence_refs = list(criterion.evidence_refs)
        criterion.needs_recheck = False
        group = next(c for c in config.rubric.categories if c.id == score.category)
        item = next(i for i in group.items if i.id == score.id)
        record.get("item_overrides", {}).pop(item.id, None)
        scores[index] = summarize_item(item, group.id, score.criteria)
        record.update(
            scores=[s.model_dump(mode="json") for s in scores],
            proposed_total=total(scores, config.rubric.max_points),
            pending_max_points=round(sum(s.pending_max_points or 0 for s in scores), 2),
            status=open_status(record, scores),
            result_revision=expected_result_revision + 1,
        )
        store.update("submission", submission, record)
        store.audit(
            "review.criterion", submission, actor, reason, before, criterion.model_dump(mode="json")
        )
        return
    raise ValueError("该评分准则尚无结果")


@update_submission
def set_material(
    store: Store,
    submission: str,
    artifact: dict,
    role: str,
    actor: str,
    *,
    build_entry: bool = False,
):
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        raise ValueError("已确认的提交请先退回")
    config = frozen(store, record["assignment_id"])
    alias = artifact["alias"]
    suffix = Path(artifact["relative_path"]).suffix.lower().lstrip(".")
    if (
        not isinstance(config, PublishedTask)
        or not any(m.role == role and suffix in m.formats for m in config.task.submission.materials)
        or artifact["role"] in {"binary", "image"}
    ):
        raise ValueError("该文件不符合所选材料角色")
    if build_entry and (
        config.runner != "c_stdio" or suffix != "c" or "main" not in (artifact["text"] or "")
    ):
        raise ValueError("请选择包含 C 程序入口的源码")
    record.setdefault("material_roles", {})[alias] = role
    if build_entry:
        record["build_entry"] = alias
    flags = set(record["flags"]) | {"MATERIAL_CHANGED"}
    record.update(
        flags=sorted(flags),
        status="NEEDS_REVIEW",
        result_revision=record.get("result_revision", 0) + 1,
    )
    store.update("submission", submission, record)
    store.audit(
        "submission.material",
        submission,
        actor,
        "修改材料角色或程序入口",
        after={"artifact": alias, "role": role, "build_entry": build_entry},
    )


@update_submission
def approve(store: Store, submission: str, actor: str):
    if not actor.strip():
        raise ValueError("reviewer name is required")
    record = store.get("submission", submission)["data"]
    if record["status"] in {"APPROVED", "EXPORTED"}:
        return
    if "MATERIAL_CHANGED" in record["flags"]:
        raise ValueError("材料角色或程序入口已修改，请重新批改后确认")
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
    max_points = record.get("max_points", 100)
    resolved = total(scores, max_points)
    basis = resolved if "max_points" in record else provisional(scores)
    if basis is not None and any(
        not 0 <= round(basis + c["teacher_adjustment"], 4) <= max_points
        for c in contributions.values()
    ):
        raise ValueError("个人成绩超出作业满分范围")
    record.update(status="APPROVED", reviewer=actor, proposed_total=resolved, approved_at=now())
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


@update_submission
def return_submission(store: Store, submission: str, actor: str, reason: str):
    if not actor.strip() or not reason.strip():
        raise ValueError("actor and reason required")
    record = store.get("submission", submission)["data"]
    before = record["status"]
    record["status"] = open_status(record, get_scores(store, submission))
    store.transition(
        "submission", submission, record, "review.return", actor, reason, before, record["status"]
    )


@update_submission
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
    record["identity_revision"] = record.get("identity_revision", 0) + 1
    store.update("submission", submission, record)
    # The trail records member keys, as it does for personal adjustments.
    store.audit(
        "review.members",
        submission,
        actor,
        "teacher corrected the member list",
        before,
        [m["key"] for m in result],
    )


@update_submission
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
    if "max_points" in record:
        cents(value)
        maximum = record["max_points"]
        current = record.get("proposed_total")
        if (
            abs(value) > maximum
            or current is not None
            and not 0 <= round(current + value, 2) <= maximum
        ):
            raise ValueError("个人调整超出作业满分范围")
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


@update_submission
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
        if submission in data.get("alternate_submissions", []):
            data["alternate_submissions"].remove(submission)
        picks = data.get("effective_submissions", {})
        owner = record.get("owner_key")
        if owner and picks.get(owner) == submission:
            del picks[owner]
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
