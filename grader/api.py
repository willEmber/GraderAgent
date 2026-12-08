from __future__ import annotations

import json
import logging
import re
import secrets
import shutil
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field

from grader import reviewer
from grader.config import freeze, frozen, load_config, safe_relative
from grader.domain import Model
from grader.exporter import UnapprovedGrades, export_batch, report
from grader.importer import active_submissions, check_document, reuse_batch
from grader.indexer import Anonymizer, extract, identity_view
from grader.llm import CompatibleProvider
from grader.pipeline import (
    STAGES,
    Pipeline,
    add_to_batch,
    create_batch,
    environment_checks,
    run_each,
    stages_for,
)
from grader.presentation import public_data
from grader.store import Store, new_id, now
from grader.task_config import PublishedTask
from grader.tasks import (
    ASSET_LIMIT,
    TEMPLATES,
    add_task,
    draft_of,
    freeze_task,
    get_assets,
    inspect_draft,
    restore_draft,
    save_asset,
    save_draft,
    task_list,
    validation_errors,
    version_task,
    version_view,
)

EXPORT_FORMATS = Literal["all", "csv", "json", "html", "markdown"]


SESSION_SECONDS = 12 * 3600
LOGIN_WINDOW_SECONDS, LOGIN_ATTEMPTS = 300, 5


class LoginBody(Model):
    username: str = Field(max_length=128)
    password: str = Field(max_length=256)


class Actor(Model):
    actor: str = Field(min_length=1, max_length=64)


class Reasoned(Actor):
    reason: str = Field(min_length=1, max_length=2000)


class ScoreBody(Reasoned):
    score: float


class PersonalBody(Reasoned):
    student_alias: str
    adjustment: float


class MemberBody(Model):
    key: str = Field(default="", max_length=64)
    name: str = Field(max_length=40)
    student_id: str = Field(default="", max_length=32)
    role: str = Field(default="", max_length=200)


class MembersBody(Actor):
    members: list[MemberBody] = Field(max_length=20)
    class_name: str = Field(default="", max_length=40)
    group_no: str = Field(default="", max_length=40)


class RunBody(Actor):
    only: str | None = None
    force: bool = False
    from_stage: str | None = None
    offline: bool = False


class ExportBody(Actor):
    format: EXPORT_FORMATS = "all"
    purpose: Literal["draft", "official"] = "draft"
    submissions: list[str] | None = None


class TaskBody(Model):
    title: str = Field(min_length=1, max_length=160)
    template_id: str = "blank"
    copy_from_version_id: str | None = None
    actor: str | None = None


class DraftRevision(Model):
    expected_revision: int = Field(ge=1)
    actor: str | None = None


class DraftBody(DraftRevision):
    payload: dict
    asset_names: list[str] | None = None


class BatchBody(Model):
    version_id: str
    name: str = Field(min_length=1, max_length=160)
    source_batch_id: str | None = None
    actor: str | None = None


class DraftRestore(DraftRevision):
    version_id: str


class CriterionBody(Model):
    points: float
    reason: str = Field(min_length=1, max_length=2000)
    expected_result_revision: int = Field(ge=1)
    actor: str | None = None


class MaterialRoleBody(Model):
    role: str
    actor: str | None = None


class EntryBody(Model):
    alias: str
    actor: str | None = None


class ActiveSubmissionBody(Model):
    submission_id: str
    actor: str | None = None


class SubmissionOptions(Model):
    upload_key: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,80}$")
    owner_key: str | None = Field(default=None, min_length=1, max_length=100)
    allow_duplicate: bool = False


class Jobs:
    """Single worker: batches advance serially, exactly as the CLI does."""

    def __init__(self, store: Store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="grader-job")
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self.contexts: dict[str, Store] = {}

    def active(self) -> list[dict]:
        with self.lock:
            return [j for j in self.jobs.values() if j["state"] in {"queued", "running"}]

    def busy(self, submission: str) -> bool:
        return any(
            s["id"] == submission and s["state"] in {"queued", "running"}
            for j in self.active()
            for s in j["submissions"]
        )

    def start(self, batch: str, body: RunBody, context: Store | None = None) -> dict:
        store = context or self.store
        data = store.get("batch", batch)["data"]
        if body.only and body.only not in data["submission_ids"]:
            raise ValueError("submission is outside batch")
        ids = [body.only] if body.only else active_submissions(data)
        config = frozen(store, data["assignment_id"])
        stages = stages_for(config)
        if body.from_stage and body.from_stage not in stages:
            raise ValueError("该作业没有所选批改阶段")
        job = {
            "id": new_id("job"),
            "batch_id": batch,
            "preview": context is not None,
            "stages": stages,
            "state": "queued",
            "created": now(),
            "started": None,
            "ended": None,
            "error": None,
            "options": body.model_dump(exclude={"actor"}),
            "submissions": [
                {
                    "id": id,
                    "group_alias": store.get("submission", id)["data"]["group_alias"],
                    "state": "queued",
                    "started": None,
                    "ended": None,
                    "result": None,
                }
                for id in ids
            ],
        }
        with self.lock:
            if any(
                j["batch_id"] == batch and j["state"] in {"queued", "running"}
                for j in self.jobs.values()
            ):
                raise ValueError("该批次已有批改任务")
            self.jobs[job["id"]] = job
            self.contexts[job["id"]] = store
        store.audit("batch.run", batch, body.actor, "web run request", after=job["options"])
        self.pool.submit(self.work, store, job, body, config.policy.llm_attempts)
        return self.view(job["id"])

    def work(self, store: Store, job: dict, body: RunBody, attempts: int):
        entries = {s["id"]: s for s in job["submissions"]}

        def on_start(id: str, _alias: str):
            entries[id].update(state="running", started=now())

        def on_done(id: str, summary: dict):
            entries[id].update(
                state="error" if "error" in summary else "done", ended=now(), result=summary
            )

        job.update(state="running", started=now())
        try:
            provider = None if body.offline else CompatibleProvider(store, attempts=attempts)
            run_each(
                store,
                Pipeline(store, provider),
                job["batch_id"],
                body.only,
                body.force,
                body.from_stage,
                on_start,
                on_done,
                requested_ids=list(entries),
            )
            job["state"] = "done"
        except Exception as exc:  # a job failure is a platform fault, never a student result
            job.update(state="error", error=type(exc).__name__)
            for entry in entries.values():
                if entry["state"] in {"queued", "running"}:
                    entry.update(state="error", ended=now())
        finally:
            job["ended"] = now()

    def view(self, id: str) -> dict:
        with self.lock:
            job = self.jobs.get(id)
            store = self.contexts.get(id)
        if job is None:
            raise ValueError(f"unknown job: {id}")
        submissions = []
        for entry in job["submissions"]:
            item = dict(entry) | {"label": identity_view(store, entry["id"])["label"]}
            # Stage records are written when a stage ends; a stage with no record after the
            # submission finished was served from cache.
            runs = {}
            if entry["started"]:
                for row in store.list("stage_run", entry["id"]):
                    if row["data"]["started"] >= entry["started"]:
                        runs[row["data"]["stage"]] = row["data"]["outcome"]
            stages, running_assigned = [], False
            for stage in job["stages"]:
                if stage in runs:
                    state = runs[stage]
                elif entry["state"] == "done":
                    state = "cached"
                elif entry["state"] == "running" and not running_assigned:
                    state, running_assigned = "running", True
                elif entry["state"] == "error":
                    state = "skipped"
                else:
                    state = "pending"
                stages.append({"stage": stage, "state": state})
            item["stages"] = stages
            submissions.append(item)
        return {**{k: v for k, v in job.items() if k != "submissions"}, "submissions": submissions}


def effective(score: dict) -> float | None:
    return (
        score["teacher_score"] if score["teacher_score"] is not None else score["suggested_score"]
    )


def create_app(
    store: Store,
    account: tuple[str, str],
    config_dir: Path = Path("configs/course"),
    web_dir: Path | None = None,
    *,
    default_batch: str | None = None,
) -> FastAPI:
    app = FastAPI(title="GraderAgent", docs_url=None, redoc_url=None, openapi_url=None)
    jobs = Jobs(store)
    if not store.list("assignment"):
        # A fresh workspace (e.g. a new deployment) starts with the checked-in configuration enabled.
        try:
            freeze(store, config_dir)
        except Exception as exc:  # the teacher can still see the error via /assignments/validate
            logging.getLogger(__name__).warning(
                "未能自动启用评分标准 %s：%s: %s", config_dir, type(exc).__name__, exc
            )

    sessions: dict[str, tuple[str, float]] = {}
    failures: list[float] = []

    def authorized(request: Request) -> str:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        entry = sessions.get(token)
        if entry is None or entry[1] < time.time():
            sessions.pop(token, None)
            raise HTTPException(401, "登录已失效，请重新登录")
        return entry[0]

    @app.post("/api/v1/login")
    def login(body: LoginBody):
        moment = time.monotonic()
        failures[:] = [t for t in failures if moment - t < LOGIN_WINDOW_SECONDS]
        if len(failures) >= LOGIN_ATTEMPTS:
            raise HTTPException(429, "登录尝试过多，请稍后再试")
        # Both comparisons always run, so timing does not reveal which field was wrong.
        matched = secrets.compare_digest(body.username.encode(), account[0].encode())
        matched &= secrets.compare_digest(body.password.encode(), account[1].encode())
        if not matched:
            failures.append(moment)
            raise HTTPException(401, "账号或密码不正确")
        token = secrets.token_urlsafe(32)
        sessions[token] = (account[0], time.time() + SESSION_SECONDS)
        return {"token": token, "username": account[0]}

    @app.exception_handler(ValueError)
    def rejected(_: Request, exc: ValueError):
        message = str(exc)
        missing = re.match(r"unknown \w+: ", message) or message == "unknown record"
        return JSONResponse({"detail": message}, 404 if missing else 409)

    @app.exception_handler(UnapprovedGrades)
    def export_rejected(_: Request, exc: UnapprovedGrades):
        return JSONResponse(
            {"detail": str(exc), "code": "unapproved_grades", "affected_ids": exc.ids},
            status_code=409,
        )

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            "font-src 'self' data:; frame-ancestors 'none'"
        )
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    api = APIRouter(prefix="/api/v1", dependencies=[Depends(authorized)])

    def submission_row(id: str) -> dict:
        row = store.get("submission", id)
        data = row["data"]
        tests = data.get("tests", [])
        scores = data.get("scores", [])
        return {
            "id": id,
            "group_alias": data["group_alias"],
            **identity_view(store, id),
            "status": data["status"],
            "flags": data["flags"],
            "graded": bool(scores),
            "proposed_total": data.get("proposed_total"),
            "resolved_points": round(
                sum(s["resolved_points"] if effective(s) is None else effective(s) for s in scores),
                4,
            ),
            "unresolved_items": sum(effective(s) is None for s in scores),
            "pending_max_points": data.get("pending_max_points"),
            "tests": {t["id"]: t["status"] for t in tests},
            "test_counts": dict(Counter(t["status"] for t in tests)),
            "categories": category_points(scores),
            "reviewer": data.get("reviewer"),
            "imported_at": row["created_at"],
            "busy": jobs.busy(id),
            "owner_key": data.get("owner_key"),
        }

    def category_points(scores: list[dict]) -> dict:
        result: dict[str, dict] = {}
        for s in scores:
            entry = result.setdefault(s["category"], {"max": 0.0, "points": 0.0, "resolved": True})
            entry["max"] += s["max_score"]
            value = effective(s)
            if value is None:
                entry["resolved"] = False
                entry["points"] += s["resolved_points"]
            else:
                entry["points"] += value
        return result

    def batch_view(row: dict, detail: bool = False) -> dict:
        data = row["data"]
        rows = [submission_row(id) for id in data["submission_ids"]]
        active = set(active_submissions(data))
        for entry in rows:
            entry["active"] = entry["id"] in active
        current = [r for r in rows if r["active"]]
        totals = [
            r["proposed_total"] if r["proposed_total"] is not None else r["resolved_points"]
            for r in current
            if r["graded"]
        ]
        view = {
            "id": row["id"],
            "assignment_id": data["assignment_id"],
            "name": data.get("name") or "收件批次",
            "version": version_view(store.get("assignment", data["assignment_id"])),
            "created_at": row["created_at"],
            "submission_count": len(rows),
            "import_errors": data.get("import_errors", []),
            "active_count": len(current),
            "status_counts": dict(Counter(r["status"] for r in current)),
            "average_total": round(sum(totals) / len(totals), 2) if totals else None,
            "average_count": len(totals),
            "provisional_count": sum(r["graded"] and r["proposed_total"] is None for r in current),
            "resolved_count": sum(r["proposed_total"] is not None for r in current),
            "active_job": next(
                (j["id"] for j in jobs.active() if j["batch_id"] == row["id"]), None
            ),
        }
        if detail:
            config = frozen(store, data["assignment_id"])
            view.update(
                submissions=rows,
                test_cases=[
                    {"id": c.id, "title": c.title or c.id, "tier": c.tier}
                    for c in config.suite.cases
                ],
                categories=[
                    {"id": c.id, "title": c.title, "max_score": c.max_score}
                    for c in config.rubric.categories
                ],
                draft=config.rubric.draft,
                asset_provenance=config.task.asset_provenance
                if isinstance(config, PublishedTask)
                else config.assignment.asset_provenance,
                stages=stages_for(config),
                document_formats=sorted(config.task.submission.document_formats)
                if isinstance(config, PublishedTask)
                else [],
                submission_mode=config.task.submission.mode
                if isinstance(config, PublishedTask)
                else "group",
                exports=export_files(row["id"]),
            )
        return view

    def export_manifests(batch: str) -> list[dict]:
        return [
            row["data"]["after"]
            for row in store.list("audit_event", batch)
            if row["data"]["action"] == "export.request"
            and isinstance(row["data"].get("after"), dict)
            and row["data"]["after"].get("export_id")
        ]

    def export_current(manifest: dict) -> bool:
        if manifest["purpose"] != "official":
            return True
        active = set(active_submissions(store.get("batch", manifest["batch_id"])["data"]))
        if set(manifest["submission_ids"]) - active:
            return False
        for id, revision in manifest["revisions"].items():
            try:
                data = store.get("submission", id)["data"]
            except ValueError:
                return False
            if (
                data["status"] not in {"APPROVED", "EXPORTED"}
                or data.get("result_revision") != revision
            ):
                return False
            if any(
                r["data"]["action"] == "review.return"
                and r["data"]["time"] >= manifest["created_at"]
                for r in store.list("audit_event", id)
            ):
                return False
        return True

    def export_files(batch: str, manifest: dict | None = None) -> list[dict]:
        directory = store.root / "exports" / batch
        if manifest is None:
            manifest = next(
                (m for m in reversed(export_manifests(batch)) if export_current(m)),
                None,
            )
        if manifest:
            directory = directory / manifest["purpose"] / manifest["export_id"]
        if not directory.is_dir():
            return []
        return [
            {
                "name": p.name,
                "size": p.stat().st_size,
                **(
                    {"export_id": manifest["export_id"], "purpose": manifest["purpose"]}
                    if manifest
                    else {}
                ),
            }
            for p in sorted(directory.iterdir())
            if p.is_file() and not p.is_symlink() and (not manifest or p.name in manifest["files"])
        ]

    def audit_view(row: dict, detail: bool = True) -> dict:
        data = row["data"]
        view = {
            "id": row["id"],
            "target": row["parent_id"],
            "action": data["action"],
            "actor": data["actor"],
            "reason": data["reason"],
            "time": data["time"],
        }
        if detail:
            view.update(
                before=public_data(data.get("before")), after=public_data(data.get("after"))
            )
        return view

    def not_busy(submission: str):
        if jobs.busy(submission):
            raise ValueError("submission is being graded; wait for the running job")

    def artifacts_of(submission: str) -> dict[str, dict]:
        latest = {}
        for row in store.list("artifact", submission):
            latest[row["data"]["alias"]] = row["data"]
        return latest

    @api.get("/session")
    def session(username: str = Depends(authorized)):
        return {"workspace": store.root.name, "stages": STAGES, "username": username}

    @api.post("/logout")
    def logout(request: Request):
        sessions.pop(request.headers.get("authorization", "").removeprefix("Bearer "), None)
        return {"ok": True}

    @api.get("/overview")
    def overview(batch_id: str | None = None, all_batches: bool = False):
        batches = store.list("batch")
        scope = None
        if batch_id:
            scope = store.get("batch", batch_id)
        elif not all_batches:
            scope = next((row for row in batches if row["id"] == default_batch), None)
        if scope is None and len(batches) == 1:
            scope = batches[0]

        if scope:
            ids = active_submissions(scope["data"])
        elif all_batches:
            ids = list(
                dict.fromkeys(id for row in batches for id in active_submissions(row["data"]))
            )
        else:
            ids = [row["id"] for row in store.list("submission")]
        submissions = [submission_row(id) for id in ids]
        labels = {s["id"]: s["label"] for s in submissions}
        max_points = None
        if scope:
            max_points = version_view(store.get("assignment", scope["data"]["assignment_id"]))[
                "max_points"
            ]
        elif all_batches:
            versions = {row["data"]["assignment_id"] for row in batches}
            scales = {version_view(store.get("assignment", id))["max_points"] for id in versions}
            if len(scales) == 1:
                max_points = scales.pop()
        totals = [
            s["proposed_total"] if s["proposed_total"] is not None else s["resolved_points"]
            for s in submissions
            if max_points is not None and s["graded"]
        ]
        categories: dict[str, dict] = {}
        for s in submissions if scope else []:
            for id, entry in s["categories"].items():
                if entry["resolved"] and entry["max"]:
                    bucket = categories.setdefault(id, {"rate_sum": 0.0, "count": 0})
                    bucket["rate_sum"] += entry["points"] / entry["max"]
                    bucket["count"] += 1
        titles, cases = {}, {}
        if scope:
            config = frozen(store, scope["data"]["assignment_id"])
            titles = {c.id: c.title for c in config.rubric.categories}
            cases = {c.id: c.title or c.id for c in config.suite.cases}
        audits = store.list("audit_event")[-30:]
        return {
            "counts": {
                "assignments": len(store.list("assignment")),
                "batches": len(store.list("batch")),
                "submissions": len(submissions),
            },
            "status_counts": dict(Counter(s["status"] for s in submissions)),
            "flag_counts": dict(Counter(f for s in submissions for f in s["flags"])),
            "test_status_counts": dict(
                Counter(status for s in submissions for status in s["tests"].values())
            ),
            "average_total": round(sum(totals) / len(totals), 2) if totals else None,
            "average_count": len(totals),
            "batch_id": scope["id"] if scope else None,
            "batches": [batch_view(row) for row in batches],
            "max_points": max_points,
            "provisional_count": sum(
                s["graded"] and s["proposed_total"] is None for s in submissions
            )
            if max_points is not None
            else 0,
            "resolved_count": sum(s["proposed_total"] is not None for s in submissions),
            "totals": totals,
            "category_rates": [
                {
                    "id": id,
                    "title": titles.get(id, id),
                    "rate": round(bucket["rate_sum"] / bucket["count"], 4),
                    "count": bucket["count"],
                }
                for id, bucket in categories.items()
            ],
            "test_cases": [{"id": id, "title": title} for id, title in sorted(cases.items())],
            "matrix": [
                {k: s[k] for k in ("id", "label", "status", "tests")}
                for s in submissions
                if scope and s["tests"]
            ],
            "recent_audit": [
                audit_view(row, detail=False) | {"label": labels.get(row["parent_id"])}
                for row in reversed(audits)
            ],
            "active_jobs": [jobs.view(j["id"]) for j in jobs.active() if not j["preview"]],
        }

    def assignment_view(row: dict, detail: bool = False) -> dict:
        if row["data"].get("schema_version") == 2:
            result = version_view(row) | {
                "created_at": row["created_at"],
                "draft": False,
                "rubric_version": "2",
                "suite_version": "2",
                "policy_version": "policy-v1",
            }
            if detail:
                config = frozen(store, row["id"])
                result.update(
                    task=config.task.model_dump(mode="json", round_trip=True),
                    rubric=config.rubric.model_dump(mode="json"),
                    suite=config.suite.model_dump(mode="json"),
                    assets=config.assets,
                    policy=config.policy.model_dump(mode="json"),
                )
            return result
        config = row["data"]["config"]
        view = {
            "id": row["id"],
            "created_at": row["created_at"],
            "config_hash": row["data"]["config_hash"],
            "version": config["assignment"]["version"],
            "title": config["assignment"]["title"],
            "asset_provenance": config["assignment"]["asset_provenance"],
            "draft": config["rubric"]["draft"],
            "rubric_version": config["rubric"]["version"],
            "suite_version": config["suite"]["version"],
            "policy_version": config["policy"]["version"],
            "batch_count": len(store.list("batch", row["id"])),
        }
        if detail:
            view.update(
                rubric=config["rubric"],
                suite=config["suite"],
                policy=config["policy"],
                assets=config["assets"],
                spec_hash=config.get("spec_hash"),
            )
        return view

    @api.get("/assignments")
    def assignments():
        return [assignment_view(row) for row in reversed(store.list("assignment"))]

    @api.get("/templates")
    def templates():
        return [{"id": id, "title": label} for id, label in TEMPLATES.items()]

    @api.get("/tasks")
    def tasks():
        return task_list(store)

    @api.get("/tasks/{id}")
    def task(id: str):
        result = next((entry for entry in task_list(store) if entry["id"] == id), None)
        if result is None:
            raise ValueError(f"unknown task: {id}")
        return result

    @api.post("/tasks")
    def task_create(body: TaskBody, actor: str = Depends(authorized)):
        return add_task(
            store,
            body.title,
            actor,
            template_id=body.template_id,
            source_version=body.copy_from_version_id,
            legacy_directory=config_dir,
        )

    @api.get("/tasks/{id}/draft")
    def task_draft(id: str):
        return draft_of(store, id)

    @api.put("/tasks/{id}/draft")
    def task_save(id: str, body: DraftBody, actor: str = Depends(authorized)):
        current = draft_of(store, id, body.expected_revision)
        names = set(body.asset_names) if body.asset_names is not None else set(current["assets"])
        if names - current["assets"].keys():
            raise ValueError("草稿引用了尚未上传的资产")
        assets = {name: sha for name, sha in current["assets"].items() if name in names}
        return save_draft(
            store, id, body.expected_revision, actor, payload=body.payload, assets=assets
        )

    @api.post("/tasks/{id}/draft/restore")
    def task_restore(id: str, body: DraftRestore, actor: str = Depends(authorized)):
        return restore_draft(store, id, body.version_id, body.expected_revision, actor)

    @api.post("/tasks/{id}/draft/assets")
    def task_asset(
        id: str,
        file: UploadFile = File(...),
        expected_revision: int = Form(...),
        name: str | None = Form(None),
        actor: str = Depends(authorized),
    ):
        current = draft_of(store, id, expected_revision)
        name = safe_relative(name or Path(file.filename or "").name).as_posix()
        if name == ".":
            raise ValueError("请提供资产名称")
        content = file.file.read(ASSET_LIMIT + 1)
        sha = save_asset(store, content)
        return save_draft(
            store, id, expected_revision, actor, assets=current["assets"] | {name: sha}
        )

    @api.post("/tasks/{id}/draft/specification")
    def task_specification(
        id: str,
        file: UploadFile = File(...),
        expected_revision: int = Form(...),
        actor: str = Depends(authorized),
    ):
        current = draft_of(store, id, expected_revision)
        name = "specification" + Path(file.filename or "").suffix.lower()
        suffix = Path(name).suffix.lstrip(".")
        if suffix not in {"pdf", "docx", "md", "txt"}:
            raise ValueError("任务书可上传 PDF、DOCX、Markdown 或纯文本")
        content = file.file.read(ASSET_LIMIT + 1)
        sha = save_asset(store, content)
        check_document(suffix, content)
        try:
            source, *_ = extract(Path(name), content)
        except Exception as exc:
            raise ValueError("暂时无法读取这份任务书，请输入正文") from exc
        if not source or not source.strip() or len(source) > 40000:
            raise ValueError("提取到的正文为空或过长，请输入任务要求")
        return save_draft(
            store,
            id,
            expected_revision,
            actor,
            payload=current["payload"] | {"instructions": source, "specification_asset": name},
            assets=current["assets"] | {name: sha},
        )

    @api.post("/tasks/{id}/draft/validate")
    def task_validate(id: str, body: DraftRevision):
        draft = draft_of(store, id, body.expected_revision)
        try:
            config = inspect_draft(draft["payload"], get_assets(store, draft))
        except ValueError as exc:
            return {"valid": False, "errors": validation_errors(exc)}
        return {
            "valid": True,
            "errors": [],
            "max_points": config.rubric.max_points,
            "stages": stages_for(config),
        }

    @api.get("/tasks/{id}/versions")
    def task_versions(id: str):
        return task(id)["versions"]

    @api.post("/tasks/{id}/versions")
    def task_publish(id: str, body: DraftRevision, actor: str = Depends(authorized)):
        try:
            return freeze_task(store, id, body.expected_revision, actor)
        except ValueError as exc:
            # Validation is shared with the draft preview. A stale draft remains a conflict.
            draft = draft_of(store, id, body.expected_revision)
            try:
                inspect_draft(draft["payload"], get_assets(store, draft))
            except ValueError as invalid:
                return JSONResponse(
                    {"detail": "请修正作业配置", "errors": validation_errors(invalid)},
                    status_code=422,
                )
            raise exc

    @api.get("/tasks/{id}/batches")
    def task_batches(id: str):
        version_ids = {entry["id"] for entry in task(id)["versions"]}
        return [
            batch_view(row)
            for row in store.list("batch")
            if row["data"]["assignment_id"] in version_ids
        ]

    @api.post("/tasks/{id}/batches")
    def task_batch(id: str, body: BatchBody, actor: str = Depends(authorized)):
        row = store.get("assignment", body.version_id)
        if version_task(row) != id:
            raise ValueError("所选版本不属于该作业")
        if not body.name.strip():
            raise ValueError("请填写收件批次名称")
        if body.source_batch_id:
            source = store.get("batch", body.source_batch_id)["data"]
            if version_task(store.get("assignment", source["assignment_id"])) != id:
                raise ValueError("源批次不属于该作业")
            batch_id = reuse_batch(
                store, body.source_batch_id, body.version_id, body.name.strip(), actor
            )
        else:
            batch_id = create_batch(store, body.version_id, [], name=body.name.strip(), actor=actor)
        store.audit("batch.create", batch_id, actor, "创建收件批次", after=body.version_id)
        return batch_view(store.get("batch", batch_id), detail=True)

    @api.get("/assignments/{id}")
    def assignment(id: str):
        return assignment_view(store.get("assignment", id), detail=True)

    @api.post("/assignments/validate")
    def assignment_validate():
        try:
            config = load_config(config_dir)
        except Exception as exc:  # report every configuration error to the teacher
            return {"valid": False, "error": f"{type(exc).__name__}: {exc}"}
        return {
            "valid": True,
            "version": config.assignment.version,
            "tests": len(config.suite.cases),
            "draft": config.rubric.draft,
            "asset_provenance": config.assignment.asset_provenance,
        }

    @api.post("/assignments/freeze")
    def assignment_freeze(body: Actor):
        id = freeze(store, config_dir)
        store.audit("assignment.freeze_request", id, body.actor, "web freeze request")
        return assignment_view(store.get("assignment", id))

    def homework_view(batch_id: str | None = None) -> dict:
        rows = store.list("batch")
        row = store.get("batch", batch_id) if batch_id else rows[0] if len(rows) == 1 else None
        return {
            "batch": batch_view(row, detail=True) if row else None,
            "ready": bool(rows or store.list("assignment")),
        }

    @api.get("/homework")
    def homework():
        return homework_view()

    def receive(context: Store, id: str, files: list[UploadFile], metadata=None):
        data = context.get("batch", id)["data"]
        config = frozen(context, data["assignment_id"])
        formats = {"zip"}
        if isinstance(config, PublishedTask):
            formats |= config.task.submission.document_formats
        scratch = context.root / "uploads" / new_id("upload")
        scratch.mkdir(parents=True, mode=0o700)
        limit = config.policy.max_archive_mb * 1024**2
        try:
            result = []
            for n, file in enumerate(files, 1):
                name = re.sub(r"[\x00-\x1f/\\:]", "_", Path(file.filename or "").name)
                if Path(name).suffix.lower().lstrip(".") not in formats:
                    result.append({"outcome": "rejected", "reason": "所选作业不接收该文件格式"})
                    continue
                target = scratch / f"{n:03}" / name
                target.parent.mkdir()
                size = 0
                with target.open("wb") as stream:
                    while chunk := file.file.read(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            break
                        stream.write(chunk)
                if size > limit:
                    result.append({"outcome": "rejected", "reason": "上传文件超过作业大小限制"})
                    continue
                result.extend(
                    add_to_batch(
                        context,
                        id,
                        [target],
                        metadata=[metadata[n - 1]] if metadata else None,
                    )
                )
            return result
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    @api.post("/homework/upload")
    def homework_upload(
        actor: str = Form(..., min_length=1, max_length=64),
        files: list[UploadFile] = File(...),
    ):
        with store.write():
            batches, assignments = store.list("batch"), store.list("assignment")
            if len(batches) > 1 or (not batches and len(assignments) > 1):
                raise HTTPException(409, detail="有多个作业或批次，请打开目标批次后上传")
            if not batches and not assignments:
                raise ValueError("请先发布作业，再上传提交")
            if any(Path(f.filename or "").suffix.lower() != ".zip" for f in files):
                raise ValueError("此入口仅接收 ZIP，请在目标批次上传文档")
            id = batches[0]["id"] if batches else create_batch(store, assignments[0]["id"], [])
        outcomes = receive(store, id, files)
        store.audit(
            "batch.upload",
            id,
            actor,
            "web upload",
            after=dict(Counter(o["outcome"] for o in outcomes)),
        )
        return homework_view(id) | {"outcomes": outcomes}

    @api.get("/batches")
    def batches():
        return [batch_view(row) for row in store.list("batch")]

    @api.post("/batches/{id}/submissions")
    def batch_upload(
        id: str,
        files: list[UploadFile] = File(...),
        metadata: str | None = Form(None),
        actor: str = Depends(authorized),
    ):
        options = None
        if metadata is not None:
            try:
                raw = json.loads(metadata)
                if not isinstance(raw, list) or len(raw) != len(files):
                    raise ValueError("metadata must match files")
                options = [SubmissionOptions.model_validate(entry).model_dump() for entry in raw]
            except ValueError as exc:
                raise HTTPException(422, detail="每份提交的上传信息无效") from exc
        outcomes = receive(store, id, files, options)
        store.audit(
            "batch.upload",
            id,
            actor,
            "上传提交",
            after=dict(Counter(o["outcome"] for o in outcomes)),
        )
        return homework_view(id) | {"outcomes": outcomes}

    @api.post("/tasks/{id}/previews", status_code=202)
    def task_preview(
        id: str,
        file: UploadFile = File(...),
        expected_revision: int = Form(...),
        offline: bool = Form(False),
        actor: str = Depends(authorized),
    ):
        draft = draft_of(store, id, expected_revision)
        assets = get_assets(store, draft)
        try:
            inspect_draft(draft["payload"], assets)
        except ValueError as exc:
            raise HTTPException(422, detail="请先校验作业配置") from exc
        preview_id = new_id("preview")
        context = Store(store.root / "previews" / preview_id)
        clone = add_task(context, draft["payload"]["title"], actor)
        created = save_draft(
            context,
            clone["task_id"],
            clone["revision"],
            actor,
            payload=draft["payload"],
            assets={name: save_asset(context, content) for name, content in assets.items()},
        )
        version = freeze_task(context, clone["task_id"], created["revision"], actor)
        batch_id = create_batch(context, version["id"], [], name="教师试评", actor=actor)
        outcomes = receive(context, batch_id, [file])
        if outcomes[0]["outcome"] != "added" or outcomes[0]["unsafe"]:
            raise ValueError(outcomes[0].get("reason") or "试评材料无法读取")
        job = jobs.start(batch_id, RunBody(actor=actor, offline=offline), context)
        record = {
            "id": preview_id,
            "task_id": id,
            "draft_revision": expected_revision,
            "draft_hash": version["config_hash"],
            "job_id": job["id"],
            "submission_id": outcomes[0]["id"],
        }
        store.put("preview", record, id, preview_id)
        store.audit("task.preview", id, actor, "教师样例试评", after=preview_id)
        return record | {"job": job}

    @api.get("/tasks/{id}/previews")
    def previews(id: str):
        task(id)
        return [row["data"] for row in store.list("preview", id)]

    @api.get("/previews/{id}")
    def preview(id: str):
        record = store.get("preview", id)["data"]
        try:
            job = jobs.view(record["job_id"])
        except ValueError:
            job = None
        output = None
        if job is None or job["state"] in {"done", "error"}:
            context = Store(store.root / "previews" / id)
            output = public_data(report(context, record["submission_id"]))
        return record | {"job": job, "result": output}

    @api.get("/batches/{id}")
    def batch(id: str):
        return batch_view(store.get("batch", id), detail=True)

    @api.put("/batches/{id}/active-submission")
    def select_submission(id: str, body: ActiveSubmissionBody, actor: str = Depends(authorized)):
        with store.write():
            data = store.get("batch", id)["data"]
            if body.submission_id not in data["submission_ids"]:
                raise ValueError("该提交不属于当前批次")
            not_busy(body.submission_id)
            key = store.get("submission", body.submission_id)["data"].get("owner_key")
            if not key:
                raise ValueError("仅有明确提交人的收件可以选择修订")
            picks = data.setdefault("effective_submissions", {})
            before = picks.get(key)
            if before != body.submission_id:
                others = set(data.get("alternate_submissions", []))
                if before:
                    not_busy(before)
                    others.add(before)
                data["alternate_submissions"] = sorted(others - {body.submission_id})
                picks[key] = body.submission_id
                store.update("batch", id, data)
                store.audit(
                    "batch.select_submission",
                    id,
                    actor,
                    "选择该提交人的有效收件",
                    before=before,
                    after=body.submission_id,
                )
        return batch_view(store.get("batch", id), detail=True)

    @api.get("/batches/{id}/grades")
    def batch_grades(id: str):
        """Score table: every submission by rubric category, with the reasons behind each item."""
        data = store.get("batch", id)["data"]
        rubric = frozen(store, data["assignment_id"]).rubric
        rows = []
        for submission in active_submissions(data):
            record = store.get("submission", submission)["data"]
            scores = {s["id"]: s for s in record.get("scores", [])}
            tests = {t["id"]: t for t in record.get("tests", [])}
            findings = {f["criterion_id"]: f for f in record.get("findings", [])}
            # The teacher's latest stated reason per item doubles as the teacher comment.
            teacher_reasons = {
                row["data"]["after"]["id"]: row["data"]["reason"]
                for row in store.list("audit_event", submission)
                if row["data"]["action"] == "review.set"
            }
            categories = []
            for category in rubric.categories:
                items = []
                for item in category.items:
                    score = scores.get(item.id)
                    if score is None:
                        continue
                    items.append(
                        {
                            "id": item.id,
                            "title": item.title,
                            "max_score": item.max_score,
                            "score": effective(score),
                            "suggested_score": score["suggested_score"],
                            "teacher_score": score["teacher_score"],
                            "resolved_points": score["resolved_points"],
                            "pending_max_points": score.get("pending_max_points"),
                            "teacher_reason": teacher_reasons.get(item.id)
                            if score["teacher_score"] is not None
                            else None,
                            "teacher_only": any(c.source == "teacher_only" for c in item.criteria),
                            "tests": [
                                {
                                    "id": case,
                                    "title": tests[case]["title"],
                                    "status": tests[case]["status"],
                                }
                                for c in item.criteria
                                if c.source == "tests"
                                for case in c.cases
                                if case in tests
                            ],
                            "findings": [
                                {
                                    "level": findings[c.id]["level"],
                                    "rationale": findings[c.id]["rationale"],
                                }
                                for c in item.criteria
                                if c.source == "finding" and c.id in findings
                            ],
                        }
                    )
                resolved = bool(items) and all(i["score"] is not None for i in items)
                categories.append(
                    {
                        "id": category.id,
                        "points": round(
                            sum(
                                i["resolved_points"] if i["score"] is None else i["score"]
                                for i in items
                            ),
                            4,
                        ),
                        "resolved": resolved,
                        "items": items,
                    }
                )
            rows.append(
                {
                    "id": submission,
                    "group_alias": record["group_alias"],
                    **identity_view(store, submission),
                    "status": record["status"],
                    "flags": record["flags"],
                    "total": record.get("proposed_total"),
                    "pending_max_points": record.get("pending_max_points"),
                    "resolved_points": round(sum(c["points"] for c in categories), 4),
                    "unresolved_items": sum(
                        i["score"] is None for c in categories for i in c["items"]
                    ),
                    "graded": bool(scores),
                    "categories": categories,
                }
            )
        # Every graded submission is ranked. A total with open items counts the points settled
        # so far and is flagged as provisional, so the table never presents it as final.
        for row in rows:
            row["provisional"] = row["graded"] and row["total"] is None
            row["ranking_score"] = (
                None
                if not row["graded"]
                else row["resolved_points"]
                if row["total"] is None
                else row["total"]
            )
        totals = [r["ranking_score"] for r in rows if r["ranking_score"] is not None]
        for row in rows:
            row["rank"] = (
                None
                if row["ranking_score"] is None
                else 1 + sum(t > row["ranking_score"] for t in totals)
            )
        rows.sort(
            key=lambda r: (
                r["rank"] is None,
                r["rank"] or 0,
                -r["resolved_points"],
                r["label"],
            )
        )
        return {
            "max_points": getattr(rubric, "max_points", 100),
            "categories": [
                {"id": c.id, "title": c.title, "max_score": c.max_score} for c in rubric.categories
            ],
            "rows": rows,
            "stats": {
                "ranked": len(totals),
                "highest": max(totals, default=None),
                "lowest": min(totals, default=None),
                "average": round(sum(totals) / len(totals), 2) if totals else None,
                "provisional": sum(r["provisional"] for r in rows),
            },
        }

    @api.post("/batches/{id}/run")
    def batch_run(id: str, body: RunBody):
        return jobs.start(id, body)

    @api.get("/jobs/{id}")
    def job(id: str):
        return jobs.view(id)

    @api.post("/batches/{id}/export")
    def batch_export(id: str, body: ExportBody, actor: str = Depends(authorized)):
        path = export_batch(
            store, id, body.format, purpose=body.purpose, submissions=body.submissions, actor=actor
        )
        manifest = json.loads((path / "manifest.json").read_text())
        return export_files(id, manifest)

    @api.get("/batches/{id}/export/{name}")
    def batch_download(id: str, name: str):
        store.get("batch", id)
        entry = next((f for f in export_files(id) if f["name"] == name), None)
        if entry is None:
            raise HTTPException(404, "unknown export file")
        root = store.root / "exports" / id
        if entry.get("export_id"):
            root = root / entry["purpose"] / entry["export_id"]
        return FileResponse(root / name, filename=name)

    @api.get("/batches/{id}/exports/{export_id}/{name}")
    def run_download(id: str, export_id: str, name: str):
        store.get("batch", id)
        manifest = next((m for m in export_manifests(id) if m["export_id"] == export_id), None)
        if manifest is None or name not in {f["name"] for f in export_files(id, manifest)}:
            raise HTTPException(404, "unknown export file")
        if not export_current(manifest):
            raise HTTPException(409, "该正式导出已失效，请使用最新确认结果导出")
        path = store.root / "exports" / id / manifest["purpose"] / export_id / name
        return FileResponse(path, filename=name)

    @api.get("/submissions/{id}")
    def submission(id: str):
        data = report(store, id)
        record = store.get("submission", id)["data"]
        config = frozen(store, record["assignment_id"])
        reasons = [f"标记 {flag}" for flag in data["flags"]]
        reasons += [
            f"{t['id']} {t['status']}：{t['reason']}"
            for t in data["teacher_tests"]
            if t["status"] in {"REVIEW", "NOT_RUN", "INFRA_ERROR"}
        ]
        reasons += [
            f"{s['title']} 待教师评分"
            for s in data["scores"]
            if s["review_status"] == "NEEDS_REVIEW" and s["teacher_score"] is None
        ]
        reasons += [
            f"{s['title']} 的引用证据已变化，请核对教师分"
            for s in data["scores"]
            if any(c.get("needs_recheck") for c in s.get("criteria", []))
        ]
        return public_data(data) | {
            "assignment_id": record["assignment_id"],
            "batch_ids": [
                row["id"]
                for row in store.list("batch", record["assignment_id"])
                if id in row["data"]["submission_ids"]
            ],
            "rubric": config.rubric.model_dump(mode="json"),
            "runner": config.runner if isinstance(config, PublishedTask) else "legacy_c_project",
            "stages": stages_for(config),
            "materials": [r.model_dump(mode="json") for r in config.task.submission.materials]
            if isinstance(config, PublishedTask)
            else [],
            "build_entry": record.get("build_entry"),
            "test_counts": dict(Counter(t["status"] for t in data["teacher_tests"])),
            "manual_review_reasons": reasons,
            "calibrated": record.get("calibrated"),
            "import_error": record.get("import_error"),
            "pipeline_error": record.get("pipeline_error"),
            "privacy": record.get("privacy"),
            "busy": jobs.busy(id),
        }

    @api.get("/submissions/{id}/artifacts")
    def artifacts(id: str):
        record = store.get("submission", id)["data"]
        identity = store.list("identity_map", id)
        anonymizer = Anonymizer(
            record["group_alias"], identity[0]["data"].get("replacements") if identity else None
        )
        return [
            {
                "alias": a["alias"],
                # Display path with every discovered identity replaced by its alias.
                "path": anonymizer.apply(a["relative_path"]),
                "role": a["role"],
                "media_type": a["media_type"],
                "encoding": a["encoding"],
                "extraction_status": a["extraction_status"],
                "lines": len(a["text"].splitlines()) if a.get("text") else 0,
                "sha256": a["sha256"],
            }
            for a in artifacts_of(id).values()
        ]

    @api.get("/submissions/{id}/artifacts/{alias}")
    def artifact(id: str, alias: str):
        store.get("submission", id)
        found = artifacts_of(id).get(alias)
        if found is None:
            raise HTTPException(404, "unknown artifact")
        return {
            k: found.get(k)
            for k in (
                "alias",
                "role",
                "media_type",
                "encoding",
                "extraction_status",
                "text",
                "sections",
            )
        }

    @api.get("/submissions/{id}/tests/{test}/trace")
    def trace(id: str, test: str):
        tests = store.get("submission", id)["data"].get("tests", [])
        found = next((t for t in tests if t["id"] == test), None)
        if found is None:
            raise HTTPException(404, "unknown test")
        runs = {row["id"]: row["data"] for row in store.list("run_attempt", id)}
        return {"test": found, "runs": [runs[r] for r in found["run_ids"] if r in runs]}

    @api.get("/submissions/{id}/runs")
    def runs(id: str):
        store.get("submission", id)
        return [
            {
                k: row["data"].get(k)
                for k in (
                    "id",
                    "phase",
                    "argv",
                    "exit_code",
                    "signal",
                    "timed_out",
                    "duration",
                    "infra_error",
                )
            }
            for row in store.list("run_attempt", id)
        ]

    @api.get("/submissions/{id}/runs/{run}")
    def run(id: str, run: str):
        row = store.get("run_attempt", run)
        if row["parent_id"] != id:
            raise HTTPException(404, "unknown run")
        return row["data"]

    @api.get("/submissions/{id}/plan")
    def plan(id: str):
        store.get("submission", id)
        rows = store.list("adapter_plan", id)
        return {
            "current": rows[-1]["data"]["plan"] if rows else None,
            "revisions": [
                {
                    "created_at": row["created_at"],
                    **{k: v for k, v in row["data"].items() if k not in {"plan", "prompt_version"}},
                }
                for row in rows
            ],
        }

    @api.get("/submissions/{id}/stages")
    def stages(id: str):
        store.get("submission", id)
        return [
            {
                "id": row["id"],
                **{
                    k: v
                    for k, v in row["data"].items()
                    if k not in {"output", "input_hash", "model", "prompt_version"}
                },
            }
            | {"flags": (row["data"].get("output") or {}).get("flags", [])}
            for row in store.list("stage_run", id)
        ]

    @api.get("/submissions/{id}/audit")
    def audit(id: str):
        store.get("submission", id)
        return [audit_view(row) for row in reversed(store.list("audit_event", id))]

    @api.post("/submissions/{id}/scores/{item}")
    def score_set(id: str, item: str, body: ScoreBody, actor: str = Depends(authorized)):
        not_busy(id)
        reviewer.set_score(store, id, item, body.score, actor, body.reason)
        return submission(id)

    @api.put("/submissions/{id}/criteria/{criterion}/score")
    def criterion_set(
        id: str, criterion: str, body: CriterionBody, actor: str = Depends(authorized)
    ):
        not_busy(id)
        reviewer.set_criterion(
            store, id, criterion, body.points, actor, body.reason, body.expected_result_revision
        )
        return submission(id)

    @api.put("/submissions/{id}/artifacts/{alias}/role")
    def material_role(
        id: str, alias: str, body: MaterialRoleBody, actor: str = Depends(authorized)
    ):
        not_busy(id)
        artifact = artifacts_of(id).get(alias)
        if artifact is None:
            raise ValueError(f"unknown artifact: {alias}")
        reviewer.set_material(store, id, artifact, body.role, actor)
        return submission(id)

    @api.put("/submissions/{id}/build-entry")
    def entry_set(id: str, body: EntryBody, actor: str = Depends(authorized)):
        not_busy(id)
        artifact = artifacts_of(id).get(body.alias)
        if artifact is None:
            raise ValueError(f"unknown artifact: {body.alias}")
        reviewer.set_material(store, id, artifact, "source", actor, build_entry=True)
        return submission(id)

    @api.post("/submissions/{id}/approve")
    def approve(id: str, body: Actor, actor: str = Depends(authorized)):
        not_busy(id)
        reviewer.approve(store, id, actor)
        return submission(id)

    @api.post("/submissions/{id}/return")
    def give_back(id: str, body: Reasoned, actor: str = Depends(authorized)):
        not_busy(id)
        reviewer.return_submission(store, id, actor, body.reason)
        return submission(id)

    @api.post("/submissions/{id}/personal")
    def personal(id: str, body: PersonalBody):
        not_busy(id)
        reviewer.adjust_personal(
            store, id, body.student_alias, body.adjustment, body.actor, body.reason
        )
        return submission(id)

    @api.post("/submissions/{id}/delete")
    def delete(id: str, body: Actor):
        not_busy(id)
        record = store.get("submission", id)["data"]
        reviewer.delete_submission(store, id, body.actor)
        return homework_view(record.get("batch_id"))

    @api.post("/submissions/{id}/members")
    def members(id: str, body: MembersBody):
        not_busy(id)
        reviewer.set_members(
            store,
            id,
            [m.model_dump() for m in body.members],
            body.class_name,
            body.group_no,
            body.actor,
        )
        return submission(id)

    @api.get("/audit")
    def audit_log(limit: int = 200):
        labels = {
            row["id"]: identity_view(store, row["id"])["label"] for row in store.list("submission")
        }
        rows = store.list("audit_event")[-max(1, min(limit, 1000)) :]
        return [
            audit_view(row, detail=False) | {"label": labels.get(row["parent_id"])}
            for row in reversed(rows)
        ]

    @api.get("/system/doctor")
    def doctor(llm: bool = False):
        checks = environment_checks(store, llm)
        checks.pop("llm_error", None)
        return {"checks": checks, "workspace": store.root.name}

    app.include_router(api)

    @app.api_route("/api/{rest:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
    def unknown_api(rest: str):
        raise HTTPException(404, "unknown endpoint")

    if web_dir and (web_dir / "index.html").is_file():
        root = web_dir.resolve()

        @app.get("/{path:path}")
        def spa(path: str):
            candidate = (root / path).resolve()
            if path and candidate.is_file() and root in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app
