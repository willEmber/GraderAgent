from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from pathlib import Path

import typer
import yaml
from dotenv import dotenv_values

from grader.config import freeze, frozen, init_config, load_config
from grader.exporter import export_batch, report
from grader.indexer import identity_view
from grader.llm import CompatibleProvider, ReplayProvider
from grader.migration import inspect_workspace, migrate_workspace
from grader.pipeline import Pipeline, create_batch, environment_checks, run_each
from grader.reviewer import adjust_personal, approve, return_submission, set_criterion, set_score
from grader.store import Store
from grader.tasks import (
    TEMPLATES,
    add_task,
    draft_of,
    freeze_task,
    inspect_draft,
    read_package,
    save_asset,
    save_draft,
    task_list,
    template,
    validation_errors,
)

app = typer.Typer(
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
    help="作业辅助批改。正式成绩需教师确认。",
)
assignment_app = typer.Typer(no_args_is_help=True)
batch_app = typer.Typer(no_args_is_help=True)
submission_app = typer.Typer(no_args_is_help=True)
review_app = typer.Typer(no_args_is_help=True)
task_app = typer.Typer(no_args_is_help=True)
migrate_app = typer.Typer(no_args_is_help=True)
app.add_typer(assignment_app, name="assignment")
app.add_typer(batch_app, name="batch")
app.add_typer(submission_app, name="submission")
app.add_typer(review_app, name="review")
app.add_typer(task_app, name="task")
app.add_typer(migrate_app, name="migrate")


def emit(value):
    typer.echo(json.dumps(value, ensure_ascii=False, indent=2, default=str))


@app.callback()
def main(
    ctx: typer.Context, workspace: Path = typer.Option(Path("workspace"), "--workspace", "-w")
):
    ctx.obj = workspace


def workspace_store(ctx: typer.Context) -> Store:
    if isinstance(ctx.obj, Path):
        ctx.obj = Store(ctx.obj)
    return ctx.obj


@task_app.command("list")
def tasks(ctx: typer.Context):
    emit(task_list(workspace_store(ctx)))


@task_app.command("create")
def task_create(ctx: typer.Context, title: str = typer.Option(...), actor: str = "local"):
    emit(add_task(workspace_store(ctx), title, actor))


@task_app.command("init")
def task_init(
    directory: Path,
    template_id: str = typer.Option("materials", "--template"),
    legacy_directory: Path = typer.Option(Path("configs/course"), "--legacy-config"),
):
    if template_id not in TEMPLATES:
        raise typer.BadParameter("未知作业模板")
    legacy = load_config(legacy_directory) if template_id == "legacy_c_project" else None
    payload = template(template_id, directory.name or TEMPLATES[template_id], legacy)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "task.yaml").open("x", encoding="utf-8") as stream:
        yaml.safe_dump(payload, stream, allow_unicode=True, sort_keys=False)
    if legacy:
        import shutil

        shutil.copytree(legacy_directory / "teacher_assets", directory / "assets")
    emit({"task_file": str(directory / "task.yaml")})


def validated_package(directory: Path):
    try:
        payload, assets = read_package(directory)
        return payload, assets, inspect_draft(payload, assets)
    except (ValueError, OSError, yaml.YAMLError) as exc:
        emit({"valid": False, "errors": validation_errors(exc)})
        raise typer.Exit(2) from exc


@task_app.command("validate")
def task_validate(directory: Path):
    _, _, config = validated_package(directory)
    emit({"valid": True, "max_points": config.rubric.max_points, "runner": config.runner})


def publish_package(store: Store, id: str, payload: dict, assets: dict, actor: str) -> dict:
    draft = draft_of(store, id)
    manifest = {name: save_asset(store, content) for name, content in assets.items()}
    if draft["payload"] != payload or draft["assets"] != manifest:
        draft = save_draft(store, id, draft["revision"], actor, payload=payload, assets=manifest)
    return freeze_task(store, id, draft["revision"], actor)


@task_app.command("publish")
def task_publish(
    ctx: typer.Context, directory: Path, task: str = typer.Option(...), actor: str = "local"
):
    payload, assets, _ = validated_package(directory)
    emit(publish_package(workspace_store(ctx), task, payload, assets, actor))


@task_app.command("preview")
def task_preview(
    directory: Path,
    sample: Path = typer.Option(...),
    offline: bool = False,
    replay: Path | None = None,
    actor: str = "local",
):
    if offline and replay:
        raise typer.BadParameter("请在离线和回放模式中选择一个")
    payload, assets, config = validated_package(directory)
    with tempfile.TemporaryDirectory(prefix="grader-preview-") as scratch:
        store = Store(Path(scratch))
        draft = add_task(store, payload["title"], actor)
        version = publish_package(store, draft["task_id"], payload, assets, actor)
        batch = create_batch(store, version["id"], [sample], name="教师试评", actor=actor)
        provider = (
            None
            if offline
            else ReplayProvider(json.loads(replay.read_text()))
            if replay
            else CompatibleProvider(store, attempts=config.policy.llm_attempts)
        )
        outcomes = Pipeline(store, provider).run_batch(batch)
        if not outcomes:
            raise typer.BadParameter("无法导入试评样例")
        emit({"version": version, "result": report(store, outcomes[0]["id"])})


@migrate_app.command("tasks")
def migrate_tasks(
    ctx: typer.Context,
    dry_run: bool = typer.Option(False, "--dry-run"),
    apply: bool = typer.Option(False, "--apply"),
    verify: bool = typer.Option(False, "--verify"),
):
    if sum((dry_run, apply, verify)) != 1:
        raise typer.BadParameter("请选择 --dry-run、--apply 或 --verify")
    try:
        result = migrate_workspace(ctx.obj) if apply else inspect_workspace(ctx.obj)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise typer.BadParameter(str(exc)) from exc
    emit(result)
    keys = ("issues", "foreign_key_issues")
    if not dry_run:
        keys += (
            "shared_submissions",
            "unbatched_submissions",
            "unlinked_versions",
            "unlinked_submissions",
        )
    if result["integrity"] != "ok" or any(result[key] for key in keys):
        raise typer.Exit(1)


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
    emit({"assignment_id": freeze(workspace_store(ctx), directory)})


@batch_app.command("create")
def batch_create(
    ctx: typer.Context, paths: list[Path], assignment: str = typer.Option(..., "--assignment")
):
    id = create_batch(workspace_store(ctx), assignment, paths)
    emit({"batch_id": id, **workspace_store(ctx).get("batch", id)["data"]})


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
    config = frozen(
        workspace_store(ctx), workspace_store(ctx).get("batch", batch)["data"]["assignment_id"]
    )
    if offline and replay:
        raise typer.BadParameter("choose offline or replay")
    provider = (
        None
        if offline
        else ReplayProvider(json.loads(replay.read_text()))
        if replay
        else CompatibleProvider(workspace_store(ctx), attempts=config.policy.llm_attempts)
    )
    try:
        results = run_each(
            workspace_store(ctx),
            Pipeline(workspace_store(ctx), provider),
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
            | {"id": id, "label": identity_view(workspace_store(ctx), id)["label"]}
            for id in workspace_store(ctx).get("batch", batch)["data"]["submission_ids"]
            for record in [workspace_store(ctx).get("submission", id)]
        ]
    )


@submission_app.command("show")
def submission_show(
    ctx: typer.Context, submission: str, evidence: bool = False, trace: str | None = None
):
    data = report(workspace_store(ctx), submission)
    if not evidence:
        data.pop("evidence", None)
    if trace:
        test = next((t for t in data["teacher_tests"] if t["id"] == trace), None)
        if not test:
            raise typer.BadParameter("unknown test ID")
        data["trace"] = [
            workspace_store(ctx).get("run_attempt", id)["data"] for id in test["run_ids"]
        ]
    emit(data)


@review_app.command("show")
def review_show(ctx: typer.Context, submission: str):
    emit(report(workspace_store(ctx), submission))


@review_app.command("set")
def review_set(
    ctx: typer.Context,
    submission: str,
    item: str,
    score: float,
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    set_score(workspace_store(ctx), submission, item, score, actor, reason)
    emit({"updated": item})


@review_app.command("approve")
def review_approve(ctx: typer.Context, submission: str, actor: str = typer.Option(...)):
    approve(workspace_store(ctx), submission, actor)
    emit({"approved": submission})


@review_app.command("criterion")
def review_criterion(
    ctx: typer.Context,
    submission: str,
    criterion: str,
    points: float,
    revision: int = typer.Option(...),
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    store = workspace_store(ctx)
    set_criterion(store, submission, criterion, points, actor, reason, revision)
    emit(report(store, submission))


@review_app.command("return")
def review_return(
    ctx: typer.Context,
    submission: str,
    actor: str = typer.Option(...),
    reason: str = typer.Option(...),
):
    return_submission(workspace_store(ctx), submission, actor, reason)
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
    adjust_personal(workspace_store(ctx), submission, student_alias, adjustment, actor, reason)
    emit({"student_alias": student_alias, "adjustment": adjustment})


@app.command("export")
def export(
    ctx: typer.Context,
    batch: str,
    format: str = "all",
    purpose: str = "draft",
    actor: str = "local",
):
    try:
        output = export_batch(workspace_store(ctx), batch, format, purpose=purpose, actor=actor)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    emit({"directory": str(output), "purpose": purpose})


@app.command("doctor")
def doctor(ctx: typer.Context, llm: bool = False):
    emit(environment_checks(workspace_store(ctx), llm))


@app.command("serve")
def serve(
    ctx: typer.Context,
    host: str = "127.0.0.1",
    port: int = 8000,
    config: Path = typer.Option(Path("configs/course"), help="校验与冻结使用的配置目录"),
    web: Path = typer.Option(Path("web/dist"), help="前端构建产物目录"),
    default_batch: str | None = typer.Option(
        None, envvar="GRADER_DEFAULT_BATCH", help="登录后总览默认显示的收件批次 ID"
    ),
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
        create_app(workspace_store(ctx), account, config, web, default_batch=default_batch),
        host=host,
        port=port,
        log_level="warning",
    )


if __name__ == "__main__":
    app()
