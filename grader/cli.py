from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import typer

from grader.config import freeze, frozen, init_config, load_config
from grader.domain import Model
from grader.exporter import draft_report, export_batch, report
from grader.llm import CompatibleProvider, LLMError, ReplayProvider
from grader.pipeline import Pipeline, create_batch
from grader.reviewer import adjust_personal, approve, return_submission, set_score
from grader.sandbox import BwrapBackend, SandboxError
from grader.store import Store

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
    help="C 作业辅助批改后端；所有正式成绩需教师复核。",
)
assignment_app = typer.Typer(no_args_is_help=True)
batch_app = typer.Typer(no_args_is_help=True)
submission_app = typer.Typer(no_args_is_help=True)
review_app = typer.Typer(no_args_is_help=True)
app.add_typer(assignment_app, name="assignment")
app.add_typer(batch_app, name="batch")
app.add_typer(submission_app, name="submission")
app.add_typer(review_app, name="review")


def emit(value):
    typer.echo(json.dumps(value, ensure_ascii=False, indent=2, default=str))


@app.callback()
def main(
    ctx: typer.Context, workspace: Path = typer.Option(Path("workspace"), "--workspace", "-w")
):
    ctx.obj = Store(workspace)


@assignment_app.command("init")
def assignment_init(ctx: typer.Context, directory: Path = typer.Argument(Path("configs/course"))):
    init_config(directory)
    emit({"config_dir": str(directory), "draft": True, "asset_provenance": "synthetic_development"})


@assignment_app.command("validate")
def assignment_validate(directory: Path = typer.Argument(Path("configs/course"))):
    config = load_config(directory)
    emit(
        {
            "valid": True,
            "version": config.assignment.version,
            "tests": len(config.suite.cases),
            "draft": config.rubric.draft,
        }
    )


@assignment_app.command("freeze")
def assignment_freeze(ctx: typer.Context, directory: Path = typer.Argument(Path("configs/course"))):
    emit({"assignment_id": freeze(ctx.obj, directory)})


@batch_app.command("create")
def batch_create(
    ctx: typer.Context, paths: list[Path], assignment: str = typer.Option(..., "--assignment")
):
    id = create_batch(ctx.obj, assignment, paths)
    emit({"batch_id": id, **ctx.obj.get("batch", id)["data"]})


@batch_app.command("run")
def batch_run(
    ctx: typer.Context,
    batch: str,
    only: str | None = None,
    force: bool = False,
    from_stage: str | None = None,
    offline: bool = False,
    replay: Path | None = typer.Option(None, help="显式录制响应，仅用于可重复测试"),
):
    config = frozen(ctx.obj, ctx.obj.get("batch", batch)["data"]["assignment_id"])
    if offline and replay:
        raise typer.BadParameter("choose offline or replay")
    provider = (
        None
        if offline
        else ReplayProvider(json.loads(replay.read_text()))
        if replay
        else CompatibleProvider(ctx.obj, attempts=config.policy.llm_attempts)
    )
    pipeline = Pipeline(ctx.obj, provider)
    results = []
    ids = ctx.obj.get("batch", batch)["data"]["submission_ids"]
    if only and only not in ids:
        raise typer.BadParameter("submission is outside batch")
    for id in ids:
        if only and id != only:
            continue
        alias = ctx.obj.get("submission", id)["data"]["group_alias"]
        typer.echo(f"开始处理 {alias}", err=True)
        output = pipeline.run_batch(batch, only=id, force=force, from_stage=from_stage)[0]
        path = draft_report(ctx.obj, id)
        results.append(
            {
                k: output[k]
                for k in ("id", "group_alias", "status", "flags", "proposed_total", "error")
                if k in output
            }
            | {"draft_report": str(path)}
        )
        typer.echo(f"{alias} 已完成：{output['status']}", err=True)
    emit(results)


@batch_app.command("status")
def batch_status(ctx: typer.Context, batch: str):
    emit(
        [
            {
                key: record["data"].get(key)
                for key in ("group_alias", "status", "flags", "proposed_total")
            }
            | {"id": id}
            for id in ctx.obj.get("batch", batch)["data"]["submission_ids"]
            for record in [ctx.obj.get("submission", id)]
        ]
    )


@submission_app.command("show")
def submission_show(
    ctx: typer.Context, submission: str, evidence: bool = False, trace: str | None = None
):
    data = report(ctx.obj, submission)
    if not evidence:
        data.pop("evidence", None)
    if trace:
        test = next((t for t in data["teacher_tests"] if t["id"] == trace), None)
        if not test:
            raise typer.BadParameter("unknown test ID")
        data["trace"] = [ctx.obj.get("run_attempt", id)["data"] for id in test["run_ids"]]
    emit(data)


@review_app.command("show")
def review_show(ctx: typer.Context, submission: str):
    emit(report(ctx.obj, submission))


@review_app.command("set")
def review_set(
    ctx: typer.Context,
    submission: str,
    item: str,
    score: float,
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    set_score(ctx.obj, submission, item, score, actor, reason)
    emit({"updated": item})


@review_app.command("approve")
def review_approve(ctx: typer.Context, submission: str, actor: str = typer.Option(...)):
    approve(ctx.obj, submission, actor)
    emit({"approved": submission})


@review_app.command("return")
def review_return(
    ctx: typer.Context,
    submission: str,
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    return_submission(ctx.obj, submission, actor, reason)
    emit({"returned": submission})


@review_app.command("personal")
def review_personal(
    ctx: typer.Context,
    submission: str,
    student_alias: str,
    adjustment: float,
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    adjust_personal(ctx.obj, submission, student_alias, adjustment, actor, reason)
    emit({"student_alias": student_alias, "adjustment": adjustment})


@app.command("export")
def export(ctx: typer.Context, batch: str, format: str = "all"):
    emit({"directory": str(export_batch(ctx.obj, batch, format))})


class Probe(Model):
    ok: bool


@app.command("doctor")
def doctor(ctx: typer.Context, llm: bool = False):
    checks = {"gcc": shutil.which("gcc") is not None, "bwrap": shutil.which("bwrap") is not None}
    with tempfile.TemporaryDirectory(prefix="grader-doctor-") as tmp:
        try:
            result = BwrapBackend().probe(Path(tmp), Path(tmp))
            checks["sandbox_isolation"] = result.exit_code == 0 and not result.infra_error
            checks["sandbox_error"] = result.infra_error
        except (SandboxError, OSError) as exc:
            checks.update(sandbox_isolation=False, sandbox_error=type(exc).__name__)
    provider = CompatibleProvider(ctx.obj)
    checks["llm_configured"] = bool(provider.base_url and provider.key and provider.model)
    if llm:
        try:
            checks["llm_connected"] = provider.complete(
                "doctor", "Return a JSON object with ok=true.", {"probe": True}, Probe
            ).ok
        except LLMError as exc:
            checks.update(llm_connected=False, llm_error=str(exc))
    emit(checks)


if __name__ == "__main__":
    app()
