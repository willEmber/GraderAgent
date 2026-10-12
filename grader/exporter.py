from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from grader.domain import Score
from grader.scoring import provisional
from grader.store import Store


def report(store: Store, submission: str) -> dict:
    data = store.get("submission", submission)["data"]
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
        "status": data["status"],
        "archive_hash": data["archive_hash"],
        "config_hash": data.get("config_hash"),
        "draft": data.get("draft", True),
        "asset_provenance": data.get("asset_provenance"),
        "scores": data.get("scores", []),
        "proposed_total": data.get("proposed_total"),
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
        f"# {data['group_alias']} 批改报告",
        "",
        f"状态：{data['status']}；建议总分：{data['proposed_total']}",
        f"Rubric：{'草稿' if data['draft'] else '已确认'}；测试资产：{data['asset_provenance']}",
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


def draft_report(store: Store, submission: str) -> Path:
    data = report(store, submission)
    directory = store.root / "exports" / "drafts"
    directory.mkdir(exist_ok=True)
    p = directory / f"{submission}.md"
    p.write_text(markdown(data))
    (directory / f"{submission}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2))
    return p


def export_batch(store: Store, batch: str, format: str = "all") -> Path:
    if format not in {"all", "csv", "json", "html", "markdown"}:
        raise ValueError("unsupported export format")
    submission_ids = store.get("batch", batch)["data"]["submission_ids"]
    if not submission_ids:
        raise ValueError("cannot export an empty batch")
    # Export is not gated on approval: each row states whether it was confirmed and how many
    # items are still unscored, so an unfinished grade cannot pass for a final one.
    reports = [report(store, id) for id in submission_ids]
    directory = store.root / "exports" / batch
    directory.mkdir(exist_ok=True)
    for data in reports:
        alias = data["group_alias"]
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
        items = next(([s["id"] for s in r["scores"]] for r in reports if r["scores"]), [])
        with (directory / "grades.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(
                [
                    "group_alias",
                    "student_alias",
                    *items,
                    "group_score",
                    "personal_adjustment",
                    "final_score",
                    "reviewer",
                    "confirmed",
                    "unscored_items",
                    "rubric_draft",
                ]
            )
            for data in reports:
                scores = [Score.model_validate(s) for s in data["scores"]]
                by_id = {s.id: s for s in scores}
                unscored = sum(
                    s.teacher_score is None and s.suggested_score is None for s in scores
                )
                adjustments = {p["student_alias"]: p for p in data["personal_adjustments"]}
                for personal in list(adjustments.values()) or [
                    {"student_alias": "", "teacher_adjustment": 0}
                ]:
                    group = provisional(scores) if scores else None
                    adjusted = None if group is None else group + personal["teacher_adjustment"]
                    if adjusted is not None and not 0 <= adjusted <= 100:
                        raise ValueError("personal final score outside 0..100")
                    reviewer = data["reviewer"] or ""
                    if reviewer.startswith(("=", "+", "-", "@", "\t", "\r")):
                        reviewer = "'" + reviewer
                    writer.writerow(
                        [
                            data["group_alias"],
                            personal["student_alias"],
                            *(
                                ""
                                if id not in by_id
                                else by_id[id].teacher_score
                                if by_id[id].teacher_score is not None
                                else by_id[id].suggested_score
                                for id in items
                            ),
                            group,
                            personal["teacher_adjustment"],
                            adjusted,
                            reviewer,
                            data["status"] in {"APPROVED", "EXPORTED"},
                            unscored if scores else "",
                            data["draft"],
                        ]
                    )
    for id in submission_ids:
        record = store.get("submission", id)["data"]
        if record["status"] not in {"APPROVED", "EXPORTED"}:
            continue
        record["status"] = "EXPORTED"
        store.transition(
            "submission",
            id,
            record,
            "export",
            "local",
            f"approved batch export ({format})",
            after=batch,
        )
    return directory
