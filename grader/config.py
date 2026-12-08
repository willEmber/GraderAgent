from __future__ import annotations

import json
import shutil
from pathlib import Path

import yaml

from grader.domain import Model, PolicyConfig, Rubric, TestSuite, digest
from grader.store import Store
from grader.task_config import PublishedTask


class AssignmentConfig(Model):
    version: str
    title: str
    asset_provenance: str = "synthetic_development"
    specification: str | None = None


class FrozenConfig(Model):
    assignment: AssignmentConfig
    rubric: Rubric
    suite: TestSuite
    policy: PolicyConfig
    assets: dict[str, str]
    spec_hash: str | None = None


def safe_relative(value: str) -> Path:
    p = Path(value)
    if (
        not value
        or p.is_absolute()
        or ".." in p.parts
        or "\\" in value
        or ":" in value
        or "\0" in value
    ):
        raise ValueError(f"unsafe relative path: {value!r}")
    return p


def load_config(directory: Path) -> FrozenConfig:
    values = {}
    for name, cls in (
        ("assignment", AssignmentConfig),
        ("rubric", Rubric),
        ("tests", TestSuite),
        ("policy", PolicyConfig),
    ):
        values[name] = cls.model_validate(yaml.safe_load((directory / f"{name}.yaml").read_text()))
    assets = {}
    asset_root = directory / "teacher_assets"
    if asset_root.exists():
        for path in sorted(asset_root.rglob("*")):
            if path.is_symlink():
                raise ValueError("teacher assets may not contain symlinks")
            if path.is_file():
                assets[path.relative_to(asset_root).as_posix()] = digest(path.read_bytes())
    suite = values["tests"]
    for value in [suite.calibration_asset, suite.prediction_asset, suite.reference_model]:
        if value and str(safe_relative(value)) not in assets:
            raise ValueError(f"missing calibration/prediction/model asset: {value}")
    for case in suite.cases:
        if case.asset:
            safe_relative(case.asset)
    test_ids = {c.id for c in suite.cases}
    extended = {c.id for c in suite.cases if c.tier == "extended"}
    for category in values["rubric"].categories:
        for item in category.items:
            for criterion in item.criteria:
                if criterion.source == "tests" and (
                    not criterion.cases or not set(criterion.cases) <= test_ids
                ):
                    raise ValueError(f"invalid tests for {criterion.id}")
                if extended.intersection(criterion.cases):
                    raise ValueError("extended tests cannot deduct course base points")
    spec = values["assignment"].specification
    spec_hash = digest((directory / safe_relative(spec)).read_bytes()) if spec else None
    return FrozenConfig(
        assignment=values["assignment"],
        rubric=values["rubric"],
        suite=suite,
        policy=values["policy"],
        assets=assets,
        spec_hash=spec_hash,
    )


def freeze(store: Store, directory: Path) -> str:
    config = load_config(directory)
    payload = config.model_dump(mode="json")
    config_hash = digest(payload)
    for row in store.list("assignment"):
        previous = row["data"]
        if previous.get("schema_version") == 2:
            continue
        if previous["config_hash"] == config_hash:
            return row["id"]
        if previous["config"]["assignment"]["version"] == config.assignment.version:
            raise ValueError("configuration changed: increment assignment.version before freezing")
    id = f"assignment_{config_hash[:16]}"
    destination = store.root / "assignments" / id
    destination.mkdir(exist_ok=True)
    if (directory / "teacher_assets").exists():
        shutil.copytree(
            directory / "teacher_assets", destination / "teacher_assets", dirs_exist_ok=True
        )
    (destination / "config.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2))
    for path in destination.rglob("*"):
        path.chmod(0o555 if path.is_dir() else 0o444)
    destination.chmod(0o555)
    store.put("assignment", {"config": payload, "config_hash": config_hash}, id=id)
    store.audit(
        "assignment.freeze", id, "local", "freeze versioned configuration", after=config_hash
    )
    return id


def frozen(store: Store, id: str) -> FrozenConfig | PublishedTask:
    row = store.get("assignment", id)["data"]
    payload = row["config"]
    if row.get("schema_version") == 2:
        config = PublishedTask.model_validate(payload)
    else:
        config = FrozenConfig.model_validate(payload)
    root = store.root / "assignments" / id / "teacher_assets"
    if digest(config.model_dump(mode="json", round_trip=True)) != row["config_hash"]:
        raise ValueError("frozen configuration hash mismatch")
    for name, sha in config.assets.items():
        p = root / safe_relative(name)
        if (
            not p.resolve().is_relative_to(root.resolve())
            or p.is_symlink()
            or digest(p.read_bytes()) != sha
        ):
            raise ValueError("frozen teacher asset hash mismatch")
    return config


def init_config(directory: Path):
    """Create the explicit, editable development defaults without overwriting files."""
    directory.mkdir(parents=True, exist_ok=True)
    descriptions = [
        (
            "C_DATA",
            "C 语言基础与数据处理",
            25,
            [
                (
                    "CSV_READ",
                    "文件与 CSV 读取",
                    8,
                    [
                        ("read_tests", 5, "tests", ["CORE-01", "CORE-02"]),
                        ("read_code", 3, "finding", []),
                    ],
                ),
                ("STRUCTURE", "数据结构、函数与数组组织", 7, [("structure", 7, "finding", [])]),
                (
                    "VALIDATION",
                    "合法性检查与错误处理",
                    10,
                    [
                        (
                            "validation_tests",
                            7,
                            "tests",
                            ["CORE-03", "CORE-04", "CORE-05", "CORE-06"],
                        ),
                        ("validation_code", 3, "finding", []),
                    ],
                ),
            ],
        ),
        (
            "PREDICT",
            "分类预测与系统集成",
            25,
            [
                ("PREDICTION", "归一化与逻辑回归预测", 9, [("prediction_code", 9, "finding", [])]),
                (
                    "INTEGRATION",
                    "交互与结果展示集成",
                    8,
                    [
                        ("model_guard", 3, "tests", ["CORE-07"]),
                        ("integration_code", 5, "finding", []),
                    ],
                ),
                (
                    "PERSISTENCE",
                    "保存加载与预测一致性",
                    8,
                    [
                        ("persistence_tests", 5, "tests", ["CORE-08"]),
                        ("persistence_code", 3, "finding", []),
                    ],
                ),
            ],
        ),
        (
            "AI",
            "大模型协作与代码审查",
            20,
            [
                (
                    "AI_INTERACTION",
                    "三类 AI 交互及约束提示",
                    6,
                    [("ai_interaction", 6, "finding", [])],
                ),
                ("AI_DECISIONS", "AI 建议的理解与取舍", 6, [("ai_decisions", 6, "finding", [])]),
                ("AI_BUGFIX", "A/B 错误修复证据", 8, [("ai_bugfix", 8, "finding", [])]),
            ],
        ),
        (
            "TESTING",
            "测试验证与问题诊断",
            20,
            [
                ("TEST_COVERAGE", "正常与异常测试覆盖", 9, [("test_coverage", 9, "finding", [])]),
                ("DIAGNOSIS", "失败复现、定位与回归测试", 11, [("diagnosis", 11, "finding", [])]),
            ],
        ),
        (
            "SAFETY_TEAM",
            "安全规范、协作与汇报",
            10,
            [
                ("SAFETY", "数据来源、安全边界与诚信声明", 5, [("safety", 5, "finding", [])]),
                (
                    "TEAM_DEFENSE",
                    "团队分工、材料质量与答辩",
                    5,
                    [("team_docs", 2, "finding", []), ("defense", 3, "teacher_only", [])],
                ),
            ],
        ),
    ]
    categories = []
    for id, title, maximum, items in descriptions:
        output_items = []
        for item_id, item_title, points, criteria in items:
            output_items.append(
                {
                    "id": item_id,
                    "title": item_title,
                    "max_score": points,
                    "criteria": [
                        {
                            "id": cid,
                            "title": item_title,
                            "points": cp,
                            "source": source,
                            "cases": cases,
                            "roles": ["report", "ai_record", "log"]
                            if id in {"AI", "TESTING", "SAFETY_TEAM"}
                            else ["source", "report"],
                        }
                        for cid, cp, source, cases in criteria
                    ],
                }
            )
        categories.append({"id": id, "title": title, "max_score": maximum, "items": output_items})
    cases = [
        ("CORE-01", "有效带标签 CSV", "load_dataset", "valid.csv", "count", 4),
        ("CORE-02", "CSV 路径不存在", "load_dataset", "missing.csv", "reject", None),
        ("CORE-03", "空数据集", "validate", "empty.csv", "reject", None),
        ("CORE-04", "非法标签 2 与 -1", "validate", "invalid_label.csv", "reject", None),
        ("CORE-05", "比例特征越界", "validate", "invalid_ratio.csv", "reject", None),
        ("CORE-06", "非数字字段", "validate", "nonnumeric.csv", "reject", None),
        (
            "CORE-07",
            "模型未加载时预测",
            "predict_without_model",
            "valid.csv",
            "model_unavailable",
            None,
        ),
        ("CORE-08", "模型重载后跨数据集预测一致", "save_model", "predict_b.csv", "roundtrip", None),
    ]
    configs = {
        "assignment": {
            "version": "c-security-dev-v1",
            "title": "C 语言综合实践辅助批改（开发资产）",
            "asset_provenance": "synthetic_development",
        },
        "rubric": {
            "version": "rubric-draft-v1",
            "draft": True,
            "categories": categories,
            "optional_records": [
                "independent_training",
                "metrics",
                "confusion_matrix",
                "threshold_analysis",
            ],
        },
        "tests": {
            "version": "core-dev-v1",
            "capabilities": [
                "load_dataset",
                "validate",
                "load_model",
                "train",
                "predict_batch",
                "predict_without_model",
                "save_model",
                "quit",
            ],
            "calibration_asset": "valid.csv",
            "prediction_asset": "predict_b.csv",
            "reference_model": "reference_model.txt",
            "probability_abs": 1e-6,
            "invalid_rows_policy": "reject_or_skip",
            "cases": [
                {
                    "id": id,
                    "title": title,
                    "capability": cap,
                    "asset": asset,
                    "expected": expect,
                    "expected_count": count,
                }
                for id, title, cap, asset, expect, count in cases
            ],
        },
        "policy": PolicyConfig(version="policy-v1").model_dump(mode="json"),
    }
    for name, value in configs.items():
        path = directory / f"{name}.yaml"
        if not path.exists():
            path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False))
    assets = directory / "teacher_assets"
    assets.mkdir(exist_ok=True)
    header = "file_size,string_count,entropy,byte_00_ratio,byte_ff_ratio,label\n"
    valid = ["100,10,2,.1,.2,0", "200,20,4,.2,.1,1", "300,30,6,.3,.4,1", "400,40,7,.4,.3,0"]
    files = {
        "valid.csv": header + "\n".join(valid) + "\n",
        "empty.csv": header,
        "invalid_label.csv": header
        + valid[0]
        + "\n200,20,4,.2,.1,2\n"
        + valid[2]
        + "\n400,40,7,.4,.3,-1\n",
        "invalid_ratio.csv": header
        + valid[0]
        + "\n200,20,4,1.3,.1,1\n"
        + valid[2]
        + "\n400,40,7,.4,-.1,0\n",
        "nonnumeric.csv": header + valid[0] + "\n200,abc,4,.2,.1,1\n" + valid[2] + "\n",
        "predict_b.csv": header + "500,50,7.8,.5,.6,1\n50,5,1.0,.01,.02,0\n",
        "reference_model.txt": "TEACHMODEL_V1\n5\n.5 -.2 .4 .3 -.1\n-.2\n0 0 0 0 0\n1000 100 8 1 1\n",
    }
    for name, content in files.items():
        if not (assets / name).exists():
            (assets / name).write_text(content)
