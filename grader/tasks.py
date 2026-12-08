from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import yaml
from pydantic import ValidationError
from sqlalchemy import select

from grader.config import FrozenConfig, frozen, load_config, safe_relative
from grader.domain import PolicyConfig, TestSuite, digest
from grader.store import Store
from grader.task_config import (
    CASE_BYTES,
    IOSuite,
    PublishedTask,
    TaskConfig,
    cents,
    integer_sequence,
)

TEMPLATES = {
    "blank": "空白作业",
    "materials": "文档评阅",
    "c_stdio": "C 标准输入输出",
    "legacy_c_project": "C 综合实践",
}
ASSET_LIMIT = 16 * 1024**2
ASSET_TOTAL = 64 * 1024**2


def legacy_task_id(version: str) -> str:
    return f"task_legacy_{version.removeprefix('assignment_')}"


def version_task(row: dict) -> str:
    return row["parent_id"] or legacy_task_id(row["id"])


def version_view(row: dict) -> dict:
    data = row["data"]
    if data.get("schema_version") == 2:
        task = data["config"]["task"]
        return {
            "id": row["id"],
            "task_id": version_task(row),
            "title": task["title"],
            "version": f"v{data['version_no']}",
            "version_no": data["version_no"],
            "max_points": task["rubric"]["max_points"],
            "runner": task["runner"],
            "asset_provenance": task.get("asset_provenance", "teacher"),
            "config_hash": data["config_hash"],
        }
    assignment = data["config"]["assignment"]
    return {
        "id": row["id"],
        "task_id": version_task(row),
        "title": assignment["title"],
        "version": assignment["version"],
        "version_no": 1,
        "max_points": 100,
        "runner": "legacy_c_project",
        "asset_provenance": assignment["asset_provenance"],
        "config_hash": data["config_hash"],
    }


def task_list(store: Store) -> list[dict]:
    tasks = {r["id"]: {"id": r["id"], **r["data"], "versions": []} for r in store.list("task")}
    for row in store.list("assignment"):
        version = version_view(row)
        key = version["task_id"]
        tasks.setdefault(key, {"id": key, "title": version["title"], "versions": []})
        tasks[key]["versions"].append(version)
    drafts = {row["id"] for row in store.list("task_draft")}
    for item in tasks.values():
        item["has_draft"] = item["id"] in drafts
    return list(tasks.values())


def adopt_version(store: Store, version: str) -> str:
    row = store.get("assignment", version)
    task = version_task(row)
    if row["parent_id"]:
        return task
    with store.write() as conn:
        relation = store.task_versions
        if conn.execute(select(relation).where(relation.c.version_id == version)).first() is None:
            summary = version_view(row)
            store.put("task", {"title": summary["title"]}, id=task)
            conn.execute(relation.insert().values(version_id=version, task_id=task, version_no=1))
    return task


def template(name: str, title: str, legacy: FrozenConfig | None = None) -> dict:
    if name == "legacy_c_project":
        if not legacy:
            raise ValueError("原课程模板尚未配置")
        return legacy_template(title, legacy)
    if name not in TEMPLATES:
        raise ValueError("未知作业模板")
    code = name == "c_stdio"
    materials = (
        []
        if name == "blank"
        else [
            {"role": "source", "title": "C 源码", "formats": ["c", "h"], "required": True}
            if code
            else {
                "role": "report",
                "title": "报告",
                "formats": ["pdf", "docx", "md", "txt"],
                "required": True,
            }
        ]
    )
    if code:
        criterion = {
            "id": "correctness",
            "title": "输出正确",
            "points": 10,
            "source": "tests",
            "case_points": {"example": 10},
        }
    elif name == "materials":
        criterion = {
            "id": "analysis",
            "title": "报告展示实验结果",
            "points": 10,
            "source": "finding",
            "roles": ["report"],
            "levels": [
                {"id": "supported", "points": 10, "description": "写明实验条件与对应测量值"},
                {"id": "absent", "points": 0, "description": "已核查报告，未给出测量结果"},
            ],
        }
    else:
        criterion = {"id": "manual", "title": "教师评分", "points": 10, "source": "teacher_only"}
    content = {
        "schema_version": 2,
        "title": title,
        "instructions": "",
        "runner": "c_stdio" if code else "materials",
        "submission": {"mode": "individual", "materials": materials},
        "rubric": {
            "max_points": 10,
            "categories": [
                {
                    "id": "assignment",
                    "title": "作业得分",
                    "items": [
                        {"id": "main", "title": criterion["title"], "criteria": [criterion]},
                    ],
                },
            ],
        },
    }
    if code:
        content["tests"] = {
            "comparator": "text_exact",
            "cases": [
                {"id": "example", "title": "样例", "stdin": "", "expected_stdout": ""},
            ],
        }
    return content


def legacy_template(title: str, config: FrozenConfig) -> dict:
    categories = []
    for group in config.rubric.categories:
        items = []
        for item in group.items:
            criteria = []
            for criterion in item.criteria:
                values = criterion.model_dump(exclude={"cases", "roles"})
                if criterion.source == "tests":
                    share, remainder = divmod(cents(criterion.points), len(criterion.cases))
                    values["case_points"] = {
                        id: (share + (index < remainder)) / 100
                        for index, id in enumerate(criterion.cases)
                    }
                elif criterion.source == "finding":
                    values["roles"] = criterion.roles
                    values["levels"] = [
                        {
                            "id": key,
                            "points": round(criterion.points * factor, 2),
                            "description": desc,
                        }
                        for key, factor, desc in (
                            ("full", config.rubric.levels["full"], "全部达到本准则"),
                            ("mostly", config.rubric.levels["mostly"], "主要要求有充分证据"),
                            ("partial", config.rubric.levels["partial"], "仅部分要求有证据"),
                            ("absent", config.rubric.levels["absent"], "已核查材料，未体现要求"),
                        )
                    ]
                criteria.append(values)
            items.append({"id": item.id, "title": item.title, "criteria": criteria})
        categories.append({"id": group.id, "title": group.title, "items": items})
    return {
        "schema_version": 2,
        "title": title,
        "instructions": (
            "提交 C 语言小型恶意代码识别器、实验报告和协作记录。"
            "按课程要求实现 CSV 数据校验、分类预测和模型保存加载。"
            "训练、指标和混淆矩阵为选做，答辩由教师评定。"
        ),
        "runner": "legacy_c_project",
        "asset_provenance": config.assignment.asset_provenance,
        "submission": {
            "mode": "group",
            "materials": [
                {"role": "source", "title": "C 源码", "formats": ["c", "h"], "required": True},
                {
                    "role": "report",
                    "title": "实验报告",
                    "formats": ["pdf", "docx", "md", "txt"],
                    "required": False,
                },
                {
                    "role": "ai_record",
                    "title": "AI 记录",
                    "formats": ["md", "txt"],
                    "required": False,
                },
                {"role": "log", "title": "测试记录", "formats": ["log", "txt"], "required": False},
            ],
        },
        "rubric": {"max_points": 100, "categories": categories},
        "tests": config.suite.model_dump(mode="json"),
    }


def save_asset(store: Store, content: bytes) -> str:
    if len(content) > ASSET_LIMIT:
        raise ValueError("教师资产超过大小限制")
    sha = digest(content)
    root = store.root / "task_assets"
    root.mkdir(exist_ok=True, mode=0o700)
    destination = root / sha
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            path = Path(scratch) / sha
            path.write_bytes(content)
            path.chmod(0o400)
            path.replace(destination)
    return sha


def read_asset(store: Store, sha: str) -> bytes:
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("教师资产摘要无效")
    path = store.root / "task_assets" / sha
    if not path.is_file() or path.is_symlink():
        raise ValueError("教师资产已缺失")
    content = path.read_bytes()
    if digest(content) != sha:
        raise ValueError("教师资产内容发生变化")
    return content


def add_task(
    store: Store,
    title: str,
    actor: str,
    *,
    template_id: str = "blank",
    source_version: str | None = None,
    legacy_directory: Path | None = None,
) -> dict:
    title = title.strip()
    if not 1 <= len(title) <= 160:
        raise ValueError("作业标题应为 1 到 160 个字符")
    assets = {}
    if source_version:
        source = frozen(store, source_version)
        if isinstance(source, PublishedTask):
            payload = source.task.model_dump(mode="json", round_trip=True)
            payload["title"] = title
        else:
            payload = template("legacy_c_project", title, source)
        root = store.root / "assignments" / source_version / "teacher_assets"
        assets = {
            name: save_asset(store, (root / safe_relative(name)).read_bytes())
            for name in source.assets
        }
    elif template_id == "legacy_c_project" and legacy_directory:
        legacy = load_config(legacy_directory)
        payload = template(template_id, title, legacy)
        assets = {
            name: save_asset(
                store, (legacy_directory / "teacher_assets" / safe_relative(name)).read_bytes()
            )
            for name in legacy.assets
        }
    else:
        payload = template(template_id, title)
    with store.write():
        id = store.put("task", {"title": title})
        draft = {
            "task_id": id,
            "revision": 1,
            "payload": payload,
            "assets": assets,
            "based_on_version_id": source_version,
        }
        store.put("task_draft", draft, id=id)
        store.audit("task.create", id, actor, "创建作业", after=title)
    return draft


def draft_of(store: Store, id: str, revision: int | None = None) -> dict:
    draft = store.get("task_draft", id)["data"]
    if revision is not None and draft["revision"] != revision:
        raise ValueError(f"草稿已更新，当前修订为 {draft['revision']}，请重新加载")
    return draft


def save_draft(
    store: Store,
    id: str,
    revision: int,
    actor: str,
    *,
    payload: dict | None = None,
    assets: dict | None = None,
    based_on_version_id: str | None = None,
) -> dict:
    with store.write():
        current = draft_of(store, id, revision)
        next_draft = current | {"revision": revision + 1}
        if payload is not None:
            if len(json.dumps(payload, ensure_ascii=False).encode()) > 2 * 1024**2:
                raise ValueError("草稿过大，请将大文本作为资产上传")
            next_draft["payload"] = payload
        if assets is not None:
            next_draft["assets"] = assets
        if based_on_version_id is not None:
            next_draft["based_on_version_id"] = based_on_version_id
        store.update("task_draft", id, next_draft)
        store.audit("task.draft", id, actor, "保存草稿", before=revision, after=revision + 1)
        return next_draft


def restore_draft(store: Store, id: str, version: str, revision: int, actor: str) -> dict:
    if version_task(store.get("assignment", version)) != id:
        raise ValueError("版本不属于该作业")
    config = frozen(store, version)
    if not isinstance(config, PublishedTask):
        raise ValueError("原课程版本请通过复制建立自建作业")
    root = store.root / "assignments" / version / "teacher_assets"
    return save_draft(
        store,
        id,
        revision,
        actor,
        payload=config.task.model_dump(mode="json", round_trip=True),
        assets={name: save_asset(store, (root / name).read_bytes()) for name in config.assets},
        based_on_version_id=version,
    )


def case_text(case, assets: dict[str, bytes]) -> tuple[str, str]:
    def read(inline: str | None, name: str | None) -> str:
        try:
            content = inline.encode("utf-8") if inline is not None else assets[name]
            if len(content) > CASE_BYTES:
                raise ValueError("用例输入或答案超过大小限制")
            return content.decode("utf-8")
        except (KeyError, UnicodeError):
            raise ValueError("用例文件缺失或不是 UTF-8 文本") from None

    return read(case.stdin, case.input_asset), read(case.expected_stdout, case.expected_asset)


def inspect_draft(payload: dict, assets: dict[str, bytes]) -> PublishedTask:
    for name in assets:
        path = safe_relative(name)
        if (
            path.as_posix() != name
            or name == "."
            or any(p.as_posix() in assets for p in path.parents)
        ):
            raise ValueError("教师资产路径不规范或与目录重名")
    if sum(len(content) for content in assets.values()) > ASSET_TOTAL:
        raise ValueError("教师资产总大小超过限制")
    task = TaskConfig.model_validate(payload)
    if task.specification_asset and task.specification_asset not in assets:
        raise ValueError("任务书附件不存在")
    if task.runner == "c_stdio" and isinstance(task.tests, IOSuite):
        for case in task.tests.cases:
            try:
                _, expected = case_text(case, assets)
                if task.tests.comparator == "integer_sequence":
                    integer_sequence(expected)
            except ValueError as exc:
                raise ValueError(f"用例 {case.id}：{exc}") from exc
    if isinstance(task.tests, TestSuite):
        paths = [
            task.tests.calibration_asset,
            task.tests.prediction_asset,
            task.tests.reference_model,
        ]
        for name in [p for p in paths if p]:
            if name not in assets:
                raise ValueError(f"缺少课程测试资产 {name}")
        for case in task.tests.cases:
            if case.asset:
                safe_relative(case.asset)
                if case.asset not in assets and case.expected != "reject":
                    raise ValueError(f"缺少用例 {case.id} 的输入")
    return PublishedTask(
        task=task,
        assets={name: digest(content) for name, content in assets.items()},
        policy=PolicyConfig(version="policy-v1"),
    )


def validation_errors(error: ValueError) -> list[dict]:
    if isinstance(error, ValidationError):
        return [
            {"field_path": ".".join(map(str, e["loc"])), "message": e["msg"]}
            for e in error.errors(include_input=False, include_context=False)
        ]
    return [{"field_path": "", "message": str(error)}]


def get_assets(store: Store, draft: dict) -> dict[str, bytes]:
    files, size = {}, 0
    for name, sha in draft["assets"].items():
        content = read_asset(store, sha)
        size += len(content)
        if size > ASSET_TOTAL:
            raise ValueError("教师资产总大小超过限制")
        files[name] = content
    return files


def read_package(directory: Path) -> tuple[dict, dict[str, bytes]]:
    payload = yaml.safe_load((directory / "task.yaml").read_text(encoding="utf-8"))
    assets = {}
    root = directory / "assets"
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("作业包资产不能包含符号链接")
        if path.is_file():
            name = path.relative_to(root).as_posix()
            safe_relative(name)
            if path.stat().st_size > ASSET_LIMIT:
                raise ValueError(f"教师资产超过大小限制：{name}")
            assets[name] = path.read_bytes()
    return payload, assets


def freeze_task(store: Store, id: str, revision: int, actor: str) -> dict:
    with store.write() as conn:
        relation = store.task_versions
        previous = conn.execute(
            select(relation.c.version_id).where(
                relation.c.task_id == id, relation.c.draft_revision == revision
            )
        ).scalar_one_or_none()
        if previous:
            return version_view(store.get("assignment", previous))
        draft = draft_of(store, id, revision)
        versions = conn.execute(
            select(relation.c.version_no).where(relation.c.task_id == id)
        ).scalars()
        number = max(versions, default=0) + 1
        assets = get_assets(store, draft)
        config = inspect_draft(draft["payload"], assets)
        payload = config.model_dump(mode="json", round_trip=True)
        sha = digest(payload)
        version = f"assignment_{digest([id, revision, sha])[:24]}"
        root = store.root / "assignments"
        target = root / version
        if not target.exists():
            scratch = Path(tempfile.mkdtemp(dir=root))
            try:
                (scratch / "config.json").write_text(json.dumps(payload, ensure_ascii=False))
                for name, content in assets.items():
                    path = scratch / "teacher_assets" / safe_relative(name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                for p in sorted(scratch.rglob("*"), reverse=True):
                    p.chmod(0o500 if p.is_dir() else 0o400)
                scratch.replace(target)
                target.chmod(0o500)
            finally:
                if scratch.exists():
                    for p in scratch.rglob("*"):
                        if p.is_dir():
                            p.chmod(0o700)
                    shutil.rmtree(scratch)
        store.put(
            "assignment",
            {
                "config": payload,
                "config_hash": sha,
                "schema_version": 2,
                "version_no": number,
                "draft_revision": revision,
            },
            id,
            version,
        )
        conn.execute(
            relation.insert().values(
                version_id=version, task_id=id, version_no=number, draft_revision=revision
            )
        )
        frozen(store, version)
        store.update("task", id, {"title": config.task.title})
        store.audit(
            "task.publish", id, actor, "发布作业版本", after={"version": version, "hash": sha}
        )
        return version_view(store.get("assignment", version))
