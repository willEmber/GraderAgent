from __future__ import annotations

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
from grader.config import freeze, frozen, load_config
from grader.domain import Model
from grader.exporter import export_batch, report
from grader.indexer import Anonymizer, identity_view
from grader.llm import CompatibleProvider
from grader.pipeline import (
    STAGES,
    Pipeline,
    add_to_batch,
    create_batch,
    environment_checks,
    run_each,
)
from grader.store import Store, new_id, now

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


class Jobs:
    """Single worker: batches advance serially, exactly as the CLI does."""

    def __init__(self, store: Store):
        self.store = store
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="grader-job")
        self.lock = threading.Lock()
        self.jobs: dict[str, dict] = {}

    def active(self) -> list[dict]:
        with self.lock:
            return [j for j in self.jobs.values() if j["state"] in {"queued", "running"}]

    def busy(self, submission: str) -> bool:
        return any(
            s["id"] == submission and s["state"] in {"queued", "running"}
            for j in self.active()
            for s in j["submissions"]
        )

    def start(self, batch: str, body: RunBody) -> dict:
        data = self.store.get("batch", batch)["data"]
        ids = data["submission_ids"]
        if body.only and body.only not in ids:
            raise ValueError("submission is outside batch")
        if body.from_stage and body.from_stage not in STAGES:
            raise ValueError("unknown stage")
        if any(j["batch_id"] == batch for j in self.active()):
            raise ValueError("this batch already has a running job")
        config = frozen(self.store, data["assignment_id"])
        job = {
            "id": new_id("job"),
            "batch_id": batch,
            "state": "queued",
            "created": now(),
            "started": None,
            "ended": None,
            "error": None,
            "options": body.model_dump(exclude={"actor"}),
            "submissions": [
                {
                    "id": id,
                    "group_alias": self.store.get("submission", id)["data"]["group_alias"],
                    "state": "queued",
                    "started": None,
                    "ended": None,
                    "result": None,
                }
                for id in ids
                if not body.only or id == body.only
            ],
        }
        with self.lock:
            self.jobs[job["id"]] = job
        self.store.audit("batch.run", batch, body.actor, "web run request", after=job["options"])
        self.pool.submit(self.work, job, body, config.policy.llm_attempts)
        return self.view(job["id"])

    def work(self, job: dict, body: RunBody, attempts: int):
        entries = {s["id"]: s for s in job["submissions"]}

        def on_start(id: str, _alias: str):
            entries[id].update(state="running", started=now())

        def on_done(id: str, summary: dict):
            entries[id].update(
                state="error" if "error" in summary else "done", ended=now(), result=summary
            )

        job.update(state="running", started=now())
        try:
            provider = None if body.offline else CompatibleProvider(self.store, attempts=attempts)
            run_each(
                self.store,
                Pipeline(self.store, provider),
                job["batch_id"],
                body.only,
                body.force,
                body.from_stage,
                on_start,
                on_done,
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
        if job is None:
            raise ValueError(f"unknown job: {id}")
        submissions = []
        for entry in job["submissions"]:
            item = dict(entry) | {"label": identity_view(self.store, entry["id"])["label"]}
            # Stage records are written when a stage ends; a stage with no record after the
            # submission finished was served from cache.
            runs = {}
            if entry["started"]:
                for row in self.store.list("stage_run", entry["id"]):
                    if row["data"]["started"] >= entry["started"]:
                        runs[row["data"]["stage"]] = row["data"]["outcome"]
            stages, running_assigned = [], False
            for stage in STAGES:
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
) -> FastAPI:
    app = FastAPI(title="GraderAgent", docs_url=None, redoc_url=None, openapi_url=None)
    jobs = Jobs(store)
    reviewer.keep_latest_batch(store)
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
            "proposed_total": data.get("proposed_total"),
            "resolved_points": round(
                sum(s["resolved_points"] if effective(s) is None else effective(s) for s in scores),
                4,
            ),
            "unresolved_items": sum(effective(s) is None for s in scores),
            "tests": {t["id"]: t["status"] for t in tests},
            "test_counts": dict(Counter(t["status"] for t in tests)),
            "categories": category_points(scores),
            "reviewer": data.get("reviewer"),
            "model": data.get("model"),
            "imported_at": row["created_at"],
            "busy": jobs.busy(id),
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
        totals = [r["proposed_total"] for r in rows if r["proposed_total"] is not None]
        view = {
            "id": row["id"],
            "assignment_id": data["assignment_id"],
            "created_at": row["created_at"],
            "submission_count": len(rows),
            "import_errors": data.get("import_errors", []),
            "status_counts": dict(Counter(r["status"] for r in rows)),
            "average_total": round(sum(totals) / len(totals), 2) if totals else None,
            "resolved_count": len(totals),
            "active_job": next(
                (j["id"] for j in jobs.active() if j["batch_id"] == row["id"]), None
            ),
        }
        if detail:
            config = frozen(store, data["assignment_id"])
            view.update(
                submissions=rows,
                test_cases=[
                    {"id": c.id, "title": c.title, "tier": c.tier} for c in config.suite.cases
                ],
                categories=[
                    {"id": c.id, "title": c.title, "max_score": c.max_score}
                    for c in config.rubric.categories
                ],
                draft=config.rubric.draft,
                asset_provenance=config.assignment.asset_provenance,
                exports=export_files(row["id"]),
            )
        return view

    def export_files(batch: str) -> list[dict]:
        directory = store.root / "exports" / batch
        if not directory.is_dir():
            return []
        return [
            {"name": p.name, "size": p.stat().st_size}
            for p in sorted(directory.iterdir())
            if p.is_file() and not p.is_symlink()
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
            view.update(before=data.get("before"), after=data.get("after"))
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
    def overview():
        submissions = [submission_row(row["id"]) for row in store.list("submission")]
        labels = {s["id"]: s["label"] for s in submissions}
        totals = [s["proposed_total"] for s in submissions if s["proposed_total"] is not None]
        categories: dict[str, dict] = {}
        for s in submissions:
            for id, entry in s["categories"].items():
                if entry["resolved"] and entry["max"]:
                    bucket = categories.setdefault(id, {"rate_sum": 0.0, "count": 0})
                    bucket["rate_sum"] += entry["points"] / entry["max"]
                    bucket["count"] += 1
        titles, cases = {}, {}
        for row in store.list("assignment"):
            config = row["data"]["config"]
            titles.update({c["id"]: c["title"] for c in config["rubric"]["categories"]})
            cases.update({c["id"]: c["title"] for c in config["suite"]["cases"]})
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
            "resolved_count": len(totals),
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
                if s["tests"]
            ],
            "recent_audit": [
                audit_view(row, detail=False) | {"label": labels.get(row["parent_id"])}
                for row in reversed(audits)
            ],
            "active_jobs": [jobs.view(j["id"]) for j in jobs.active()],
        }

    def assignment_view(row: dict, detail: bool = False) -> dict:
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

    def homework_view() -> dict:
        # Teachers manage one list of submissions; the batch behind it is an internal container.
        rows = store.list("batch")
        return {
            "batch": batch_view(rows[-1], detail=True) if rows else None,
            "ready": bool(rows or store.list("assignment")),
        }

    @api.get("/homework")
    def homework():
        return homework_view()

    @api.post("/homework/upload")
    def homework_upload(
        actor: str = Form(..., min_length=1, max_length=64),
        files: list[UploadFile] = File(...),
    ):
        batches, assignments = store.list("batch"), store.list("assignment")
        if not batches and not assignments:
            raise ValueError("请先启用评分标准，再上传作业")
        assignment_id = batches[-1]["data"]["assignment_id"] if batches else assignments[-1]["id"]
        config = frozen(store, assignment_id)
        limit = config.policy.max_archive_mb * 1024**2
        scratch = store.root / "uploads" / new_id("upload")
        scratch.mkdir(parents=True, mode=0o700)
        try:
            paths = []
            for n, upload in enumerate(files, 1):
                # The original name feeds anonymization, so it is kept, minus any path parts.
                name = re.sub(r"[\x00-\x1f/\\:]", "_", Path(upload.filename or "").name)
                if not name.lower().endswith(".zip"):
                    raise ValueError("only ZIP archives can be uploaded")
                target = scratch / f"{n:03}" / name
                target.parent.mkdir()
                size = 0
                with target.open("wb") as stream:
                    while chunk := upload.file.read(1024 * 1024):
                        size += len(chunk)
                        if size > limit:
                            raise ValueError("archive size exceeded")
                        stream.write(chunk)
                paths.append(target)
            id = batches[-1]["id"] if batches else create_batch(store, assignment_id, [])
            outcomes = add_to_batch(store, id, paths)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        store.audit(
            "batch.upload",
            id,
            actor,
            "web upload",
            after=dict(Counter(o["outcome"] for o in outcomes)),
        )
        return homework_view() | {"outcomes": outcomes}

    @api.get("/batches/{id}")
    def batch(id: str):
        return batch_view(store.get("batch", id), detail=True)

    @api.get("/batches/{id}/grades")
    def batch_grades(id: str):
        """Score table: every submission by rubric category, with the reasons behind each item."""
        data = store.get("batch", id)["data"]
        rubric = frozen(store, data["assignment_id"]).rubric
        rows = []
        for submission in data["submission_ids"]:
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
    def batch_export(id: str, body: ExportBody):
        export_batch(store, id, body.format)
        store.audit("export.request", id, body.actor, f"web export ({body.format})")
        return export_files(id)

    @api.get("/batches/{id}/export/{name}")
    def batch_download(id: str, name: str):
        store.get("batch", id)
        if name not in {f["name"] for f in export_files(id)}:
            raise HTTPException(404, "unknown export file")
        return FileResponse(store.root / "exports" / id / name, filename=name)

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
        return data | {
            "assignment_id": record["assignment_id"],
            "batch_ids": [
                row["id"]
                for row in store.list("batch", record["assignment_id"])
                if id in row["data"]["submission_ids"]
            ],
            "rubric": config.rubric.model_dump(mode="json"),
            "test_counts": dict(Counter(t["status"] for t in data["teacher_tests"])),
            "manual_review_reasons": reasons,
            "calibrated": record.get("calibrated"),
            "model": record.get("model"),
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
                    **{k: v for k, v in row["data"].items() if k != "plan"},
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
                **{k: v for k, v in row["data"].items() if k not in {"output", "input_hash"}},
            }
            | {"flags": (row["data"].get("output") or {}).get("flags", [])}
            for row in store.list("stage_run", id)
        ]

    @api.get("/submissions/{id}/audit")
    def audit(id: str):
        store.get("submission", id)
        return [audit_view(row) for row in reversed(store.list("audit_event", id))]

    @api.post("/submissions/{id}/scores/{item}")
    def score_set(id: str, item: str, body: ScoreBody):
        not_busy(id)
        reviewer.set_score(store, id, item, body.score, body.actor, body.reason)
        return submission(id)

    @api.post("/submissions/{id}/approve")
    def approve(id: str, body: Actor):
        not_busy(id)
        reviewer.approve(store, id, body.actor)
        return submission(id)

    @api.post("/submissions/{id}/return")
    def give_back(id: str, body: Reasoned):
        not_busy(id)
        reviewer.return_submission(store, id, body.actor, body.reason)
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
        reviewer.delete_submission(store, id, body.actor)
        return homework_view()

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
        models = CompatibleProvider(store).models
        return {"checks": checks, "models": models, "workspace": store.root.name}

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
