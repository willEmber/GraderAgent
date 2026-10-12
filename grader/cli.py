from __future__ import annotations

import json
import os
from pathlib import Path

import typer
from dotenv import dotenv_values

from grader.config import freeze, frozen, init_config, load_config
from grader.exporter import export_batch, report
from grader.indexer import identity_view
from grader.llm import CompatibleProvider, ReplayProvider
from grader.pipeline import Pipeline, create_batch, environment_checks, run_each
from grader.reviewer import adjust_personal, approve, return_submission, set_score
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
    try:
        results = run_each(
            ctx.obj,
            Pipeline(ctx.obj, provider),
            batch,
            only,
            force,
            from_stage,
            on_start=lambda _, label: typer.echo(f"开始处理 {label}", err=True),
            on_done=lambda _, out: typer.echo(f"{out['label']} 已完成：{out['status']}", err=True),
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    emit(results)


@batch_app.command("status")
def batch_status(ctx: typer.Context, batch: str):
    emit(
        [
            {
                key: record["data"].get(key)
                for key in ("group_alias", "status", "flags", "proposed_total")
            }
            | {"id": id, "label": identity_view(ctx.obj, id)["label"]}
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


@app.command("doctor")
def doctor(ctx: typer.Context, llm: bool = False):
    emit(environment_checks(ctx.obj, llm))


@app.command("serve")
def serve(
    ctx: typer.Context,
    host: str = "127.0.0.1",
    port: int = 8000,
    config: Path = typer.Option(Path("configs/course"), help="校验与冻结使用的配置目录"),
    web: Path = typer.Option(Path("web/dist"), help="前端构建产物目录"),
):
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise typer.BadParameter("管理端只监听本机地址")
    import uvicorn

    from grader.api import create_app

    values = {**dotenv_values(".env"), **os.environ}
    account = (values.get("ADMIN") or "", values.get("PASSWORD") or "")
    if not all(account):
        raise typer.BadParameter("请先在 .env 中设置管理端登录账号 ADMIN 与 PASSWORD")
    typer.echo(f"管理端：http://{host}:{port}/", err=True)
    if not (web / "index.html").exists():
        typer.echo(
            f"未找到前端构建产物 {web}，仅提供 /api（在 web/ 下执行 npm run build）", err=True
        )
    uvicorn.run(
        create_app(ctx.obj, account, config, web), host=host, port=port, log_level="warning"
    )


if __name__ == "__main__":
    app()
