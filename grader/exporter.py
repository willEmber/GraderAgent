from __future__ import annotations

import csv
import html
import json
import re
import tempfile
from pathlib import Path

from grader.domain import Score, digest
from grader.importer import active_submissions
from grader.indexer import identity_view
from grader.presentation import public_data
from grader.scoring import provisional
from grader.store import Store, now
from grader.tasks import version_view


def report(store: Store, submission: str) -> dict:
    data = store.get("submission", submission)["data"]
    version_row = store.get("assignment", data["assignment_id"])
    version = version_view(version_row)
    claims = []
    seen = set()
    for row in store.list("artifact", submission):
        artifact = row["data"]
        if artifact["alias"] in seen:
            continue
        seen.add(artifact["alias"])
        if artifact["role"] == "log":
            claims.append(
                {
                    "artifact": artifact["alias"],
                    "strength": "asserted",
                    "excerpt": (artifact["text"] or "")[:600],
                }
            )
    return {
        "submission_id": submission,
        "group_alias": data["group_alias"],
        **identity_view(store, submission),
        "status": data["status"],
        "archive_hash": data["archive_hash"],
        "assignment_id": data["assignment_id"],
        "assignment_title": version["title"],
        "version_name": version["version"],
        "owner_key": data.get("owner_key"),
        "synthetic_showcase": data.get("synthetic_showcase", False),
        "batch_id": data.get("batch_id"),
        "config_hash": version["config_hash"],
        "draft": data.get("draft", True),
        "asset_provenance": version["asset_provenance"],
        "scores": data.get("scores", []),
        "proposed_total": data.get("proposed_total"),
        "max_points": version["max_points"]
        if version_row["data"].get("schema_version") == 2
        else None,
        "pending_max_points": data.get("pending_max_points"),
        "result_revision": data.get("result_revision"),
        "approved_at": data.get("approved_at"),
        "flags": data["flags"],
        "teacher_tests": data.get("tests", []),
        "student_claims": claims,
        "findings": data.get("findings", []),
        "optional_records": data.get("optional_records", {}),
        "evidence": [
            {"id": row["id"], **row["data"]} for row in store.list("evidence", submission)
        ],
        "reviewer": data.get("reviewer"),
        "personal_adjustments": [r["data"] for r in store.list("student_contribution", submission)],
    }


def markdown(data: dict) -> str:
    lines = [
        f"# {data['label']} 批改报告",
        "",
        *(
            [
                "成员（取自提交的报告，学生自报）："
                + "；".join(f"{m['name']} {m['student_id']}".strip() for m in data["members"]),
                "",
            ]
            if data["members"]
            else []
        ),
        f"状态：{data['status']}；建议总分：{data['proposed_total']}",
        f"满分：{data.get('max_points') or 100}；待评额度：{data.get('pending_max_points')}",
        f"评分标准：{'草稿' if data['draft'] else '已确认'}",
        *([f"测试资产：{data['asset_provenance']}"] if "asset_provenance" in data else []),
        f"原包 SHA-256：{data['archive_hash']}",
        "",
        "## 逐项评分",
        "",
        "| 子项 | 满分 | 自动建议 | 已确定部分 | 教师覆分 |",
        "|---|---:|---:|---:|---:|",
    ]
    for item in data["scores"]:
        lines.append(
            f"| {item['title']} | {item['max_score']} | {item['suggested_score']} | {item['resolved_points']} | {item['teacher_score']} |"
        )
    lines += ["", "## 教师独立测试", ""]
    for test in data["teacher_tests"]:
        lines += [
            f"- {test['id']} {test['status']}（{test['attribution']} / {test['oracle']}）：{test['reason']}"
        ]
    lines += ["", "## 学生自报记录（asserted，不作为独立测试通过依据）", ""]
    lines.extend(f"- {claim['artifact']}" for claim in data["student_claims"])
    lines += ["", "## 分项理由与证据", ""]
    for item in data["scores"]:
        lines += [
            f"### {item['title']}",
            "",
            item["reason"],
            "",
            "证据：" + ", ".join(item["evidence_refs"]),
            "",
        ]
    lines += [
        "## 待复核标记",
        "",
        ", ".join(data["flags"]) or "无",
        "",
        "## 选做记录",
        "",
        json.dumps(data["optional_records"], ensure_ascii=False),
    ]
    return "\n".join(lines) + "\n"


def cell(value: str) -> str:
    # Names come from student files: keep a spreadsheet from reading one as a formula.
    return "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value


def draft_report(store: Store, submission: str) -> Path:
    data = report(store, submission)
    if data["synthetic_showcase"]:
        data = public_data(data)
    directory = store.root / "exports" / "drafts"
    directory.mkdir(exist_ok=True)
    p = directory / f"{submission}.md"
    p.write_text(markdown(data))
    (directory / f"{submission}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return p


def export_batch(
    store: Store,
    batch: str,
    format: str = "all",
    *,
    purpose: str = "draft",
    submissions: list[str] | None = None,
    actor: str = "local",
) -> Path:
    from grader.config import frozen

    if format not in {"all", "csv", "json", "html", "markdown"} or purpose not in {
        "draft",
        "official",
    }:
        raise ValueError("导出用途或格式无效")
    with store.write():
        scope = store.get("batch", batch)["data"]
        ids = active_submissions(scope)
        if submissions is not None:
            if not set(submissions) <= set(ids):
                raise ValueError("选择的提交超出该批次")
            ids = [id for id in ids if id in submissions]
        if not ids:
            raise ValueError("批次内没有要导出的提交")
        reports = [report(store, id) for id in ids]
        reports = [public_data(row) if row["synthetic_showcase"] else row for row in reports]
        if purpose == "official":
            waiting = [
                r["submission_id"] for r in reports if r["status"] not in {"APPROVED", "EXPORTED"}
            ]
            if waiting:
                raise UnapprovedGrades(waiting)
        qualified = [
            r | {"status": "APPROVED"} if r["status"] == "EXPORTED" else r for r in reports
        ]
        fingerprint = digest([batch, purpose, format, qualified])
        export_id = f"export_{fingerprint[:24]}"
        root = store.root / "exports" / batch / purpose
        root.mkdir(parents=True, exist_ok=True)
        target = root / export_id
        if target.exists():
            manifest = json.loads((target / "manifest.json").read_text())
            if manifest.get("fingerprint") != fingerprint or any(
                not (target / name).is_file() or digest((target / name).read_bytes()) != checksum
                for name, checksum in manifest.get("file_hashes", {}).items()
            ):
                raise ValueError("已导出的快照校验失败")
        else:
            config = frozen(store, scope["assignment_id"])
            items = [item.id for group in config.rubric.categories for item in group.items]
            if not any(s["id"] in items for r in reports for s in r["scores"]):
                items = list(dict.fromkeys(s["id"] for r in reports for s in r["scores"])) or items
            with tempfile.TemporaryDirectory(dir=root) as scratch:
                directory = Path(scratch) / "output"
                directory.mkdir()
                stamp = now()
                metadata = {
                    "export_id": export_id,
                    "batch_id": batch,
                    "batch_name": scope.get("name") or "收件批次",
                    "assignment_id": scope["assignment_id"],
                    "purpose": purpose,
                    "created_at": stamp,
                }
                write_export(directory, [r | metadata for r in reports], format, purpose, items)
                manifest = metadata | {
                    "submission_ids": ids,
                    "format": format,
                    "fingerprint": fingerprint,
                    "revisions": {r["submission_id"]: r.get("result_revision") for r in reports},
                    "files": sorted(p.name for p in directory.iterdir()),
                    "file_hashes": {p.name: digest(p.read_bytes()) for p in directory.iterdir()},
                }
                (directory / "manifest.json").write_text(
                    json.dumps(manifest, ensure_ascii=False, indent=2)
                )
                directory.replace(target)
        committed = any(
            row["data"]["action"] == "export.request"
            and (row["data"].get("after") or {}).get("export_id") == export_id
            for row in store.list("audit_event", batch)
            if isinstance(row["data"].get("after"), dict)
        )
        if committed:
            return target
        store.audit("export.request", batch, actor, f"导出{purpose}", after=manifest)
        if purpose == "official":
            for id in ids:
                record = store.get("submission", id)["data"]
                if record["status"] != "EXPORTED":
                    before = record["status"]
                    record["status"] = "EXPORTED"
                    store.transition(
                        "submission",
                        id,
                        record,
                        "export",
                        actor,
                        "正式成绩导出",
                        before=before,
                        after=export_id,
                    )
        return target


class UnapprovedGrades(ValueError):
    def __init__(self, ids: list[str]):
        super().__init__("正式导出前请先确认所选提交")
        self.ids = ids


def write_export(
    directory: Path,
    reports: list[dict],
    format: str,
    purpose: str,
    items: list[str],
):
    names = {"manifest"}
    for data in reports:
        # Files are named after the members; a repeated name gets a counter.
        stem = re.sub(r"[^\w-]+", "_", data["label"]).strip("_")[:80] or data["submission_id"]
        alias = next(
            name
            for n in range(1, len(reports) + 2)
            for name in [stem if n == 1 else f"{stem}_{n}"]
            if name not in names
        )
        names.add(alias)
        if format in {"all", "json"}:
            (directory / f"{alias}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
        if format in {"all", "markdown"}:
            (directory / f"{alias}.md").write_text(markdown(data))
        if format in {"all", "html"}:
            (directory / f"{alias}.html").write_text(
                "<!doctype html><meta charset='utf-8'><title>批改报告</title><pre>"
                + html.escape(markdown(data))
                + "</pre>"
            )
    if format in {"all", "csv"}:
        with (directory / "grades.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "group",
                    "class",
                    "members",
                    "student",
                    "student_id",
                    *(cell(id) for id in items),
                    "group_score",
                    "personal_adjustment",
                    "final_score",
                    "reviewer",
                    "confirmed",
                    "unscored_items",
                    "rubric_draft",
                    "purpose",
                    "assignment_id",
                    "assignment_title",
                    "version",
                    "batch_id",
                    "batch_name",
                    "exported_at",
                    "max_points",
                    "provisional_points",
                    "pending_max_points",
                ]
            )
            for data in reports:
                scores = [Score.model_validate(s) for s in data["scores"]]
                by_id = {s.id: s for s in scores}
                unscored = sum(
                    s.teacher_score is None and s.suggested_score is None for s in scores
                )
                adjustments = {p["student_alias"]: p for p in data["personal_adjustments"]}
                # One row per student: every listed member, then any adjustment recorded for
                # someone outside the list. A submission with neither still gets its one row.
                students = [(m["key"], m["name"], m["student_id"]) for m in data["members"]]
                listed = {key for key, _, _ in students}
                students += [(key, cell(key), "") for key in adjustments if key not in listed]
                fallback_key = data.get("owner_key") or ""
                for key, name, student_id in students or [(fallback_key, "", fallback_key)]:
                    adjustment = adjustments.get(key, {}).get("teacher_adjustment", 0)
                    group = provisional(scores) if scores else None
                    basis = (
                        group
                        if purpose == "draft" and data.get("max_points") is None
                        else data["proposed_total"]
                    )
                    adjusted = None if basis is None else round(basis + adjustment, 4)
                    if adjusted is not None and not 0 <= adjusted <= (
                        data.get("max_points") or 100
                    ):
                        if purpose == "official":
                            raise ValueError("个人成绩超出作业满分")
                        adjusted = None
                    if purpose == "draft" and data.get("max_points") is not None:
                        adjusted = None
                    writer.writerow(
                        [
                            cell(data["label"]),
                            cell(data["class_name"]),
                            cell(
                                "；".join(
                                    f"{m['name']} {m['student_id']}".strip()
                                    for m in data["members"]
                                )
                            ),
                            cell(name),
                            cell(student_id),
                            *(
                                ""
                                if id not in by_id
                                else by_id[id].teacher_score
                                if by_id[id].teacher_score is not None
                                else by_id[id].suggested_score
                                for id in items
                            ),
                            group,
                            adjustment,
                            adjusted,
                            cell(data["reviewer"] or ""),
                            data["status"] in {"APPROVED", "EXPORTED"},
                            unscored if scores else "",
                            data["draft"],
                            purpose,
                            data["assignment_id"],
                            cell(data["assignment_title"]),
                            cell(data["version_name"]),
                            data["batch_id"],
                            cell(data["batch_name"]),
                            data["created_at"],
                            data.get("max_points") or 100,
                            group,
                            data.get("pending_max_points"),
                        ]
                    )
