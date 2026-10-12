"""Live grading of the real samples, with a separate simulated approval/export check.

No recorded adapters or invented document findings are used. Scores supplied by the
simulated reviewer exist only in a database copy labelled TEST_ONLY.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import time
from pathlib import Path

from grader.config import freeze
from grader.domain import Artifact, Finding, Score, digest
from grader.evidence import verify_citation
from grader.exporter import draft_report, export_batch, report
from grader.llm import CompatibleProvider
from grader.pipeline import Pipeline, create_batch
from grader.reviewer import approve, set_score
from grader.scoring import total
from grader.store import Store, now

SAMPLES = [Path("学生1_小型恶意代码识别器"), Path("学生2_实验报告和数据")]


def fingerprint() -> str:
    return digest(
        {
            str(path): digest(path.read_bytes())
            for root in SAMPLES
            for path in sorted(root.rglob("*"))
            if path.is_file()
        }
    )


class ObservedProvider(CompatibleProvider):
    def complete(self, stage, system, payload, schema):
        started = time.monotonic()
        print(f"[{now()}] LLM {stage}: start", flush=True)
        try:
            result = super().complete(stage, system, payload, schema)
            print(f"[{now()}] LLM {stage}: valid ({time.monotonic() - started:.1f}s)", flush=True)
            return result
        except Exception as exc:
            print(f"[{now()}] LLM {stage}: {type(exc).__name__}", flush=True)
            raise


def simulated_review(store: Store, batch: str, destination: Path) -> dict:
    """Exercise review gates on a copy, never approve the original real-sample batch."""
    simulated = Store(destination)
    with sqlite3.connect(store.root / "grader.db") as source:
        with sqlite3.connect(simulated.root / "grader.db") as target:
            source.backup(target)
    (destination / "TEST_ONLY.md").write_text(
        "# 测试用途\n\n这是复核与导出流程的演练副本。缺失评分使用测试占位值，"
        "不代表教师意见或正式成绩；真实批改结果留在上级工作区。\n"
    )
    ids = simulated.get("batch", batch)["data"]["submission_ids"]
    try:
        export_batch(simulated, batch)
    except ValueError as exc:
        assert "approval" in str(exc)
    else:
        raise AssertionError("unapproved export was allowed")
    supplied = []
    for submission in ids:
        before = simulated.get("submission", submission)["data"]
        automatic = {s["id"]: s["suggested_score"] for s in before["scores"]}
        try:
            approve(simulated, submission, "TEST_ONLY_SIMULATED_REVIEWER")
        except ValueError as exc:
            assert "unresolved" in str(exc)
        else:
            raise AssertionError("unresolved approval was allowed")
        for item in before["scores"]:
            if item["suggested_score"] is None or item["review_status"] == "NEEDS_REVIEW":
                value = (
                    item["resolved_points"]
                    if item["suggested_score"] is None
                    else item["suggested_score"]
                )
                set_score(
                    simulated,
                    submission,
                    item["id"],
                    value,
                    "TEST_ONLY_SIMULATED_REVIEWER",
                    "仅验证流程的测试占位值；未观察答辩，不代表教师评分或正式成绩",
                )
                supplied.append(
                    {"group_alias": before["group_alias"], "item": item["id"], "test_value": value}
                )
        approve(simulated, submission, "TEST_ONLY_SIMULATED_REVIEWER")
        current = simulated.get("submission", submission)["data"]
        assert automatic == {s["id"]: s["suggested_score"] for s in current["scores"]}
        assert total([Score.model_validate(s) for s in current["scores"]]) is not None
        assert simulated.list("audit_event", submission)
    directory = export_batch(simulated, batch)
    with (directory / "grades.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(ids)
    for submission in ids:
        record = simulated.get("submission", submission)["data"]
        alias = record["group_alias"]
        assert record["status"] == "EXPORTED"
        for suffix in ("json", "md", "html"):
            assert (directory / f"{alias}.{suffix}").is_file()
        assert (
            json.loads((directory / f"{alias}.json").read_text())["reviewer"]
            == "TEST_ONLY_SIMULATED_REVIEWER"
        )
        assert store.get("submission", submission)["data"]["status"] not in {"APPROVED", "EXPORTED"}
    return {
        "status": "PASS",
        "test_only": True,
        "supplied_scores": supplied,
        "directory": str(directory),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path("workspace/full-validation"))
    parser.add_argument(
        "--from-stage", choices=("index", "interpret", "execute", "review", "score")
    )
    args = parser.parse_args()
    store = Store(args.workspace)
    manifest_path = store.root / "validation-input.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
    else:
        assignment = freeze(store, Path("configs/course"))
        batch = create_batch(store, assignment, SAMPLES)
        manifest = {
            "assignment": assignment,
            "batch": batch,
            "original_fingerprint": fingerprint(),
            "created_at": now(),
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    assert fingerprint() == manifest["original_fingerprint"]
    batch = manifest["batch"]
    provider = ObservedProvider(store)
    pipeline = Pipeline(store, provider)
    output = {"batch": batch, "live_llm": True, "submissions": [], "completed_at": None}
    for submission in store.get("batch", batch)["data"]["submission_ids"]:
        alias = store.get("submission", submission)["data"]["group_alias"]
        print(f"[{now()}] {alias}: grading", flush=True)
        result = pipeline.run_batch(batch, only=submission, from_stage=args.from_stage)[0]
        assert "error" not in result, result.get("error")
        draft = draft_report(store, submission)
        data = report(store, submission)
        artifacts = [Artifact.model_validate(r["data"]) for r in store.list("artifact", submission)]
        for finding in data["findings"]:
            assert all(
                verify_citation(c, artifacts) for c in Finding.model_validate(finding).citations
            )
        entry = {
            "group_alias": alias,
            "submission_id": submission,
            "status": data["status"],
            "flags": data["flags"],
            "proposed_total": data["proposed_total"],
            "resolved_points": sum(s["resolved_points"] for s in data["scores"]),
            "tests": [
                {k: t[k] for k in ("id", "status", "attribution", "reason")}
                for t in data["teacher_tests"]
            ],
            "unresolved_items": [
                {k: s[k] for k in ("id", "reason", "resolved_points")}
                for s in data["scores"]
                if s["suggested_score"] is None
            ],
            "verified_findings": sum(f["verified"] for f in data["findings"]),
            "finding_count": len(data["findings"]),
            "draft_report": str(draft),
        }
        output["submissions"].append(entry)
        (store.root / "validation-summary.json").write_text(
            json.dumps(output, ensure_ascii=False, indent=2)
        )
        print(
            f"[{now()}] {alias}: tests={[(t['id'], t['status']) for t in entry['tests']]}, verified={entry['verified_findings']}/{entry['finding_count']}",
            flush=True,
        )
        counts = {
            table: len(store.list(table, submission))
            for table in ("stage_run", "run_attempt", "finding", "rubric_score")
        }
        calls = len(store.list("llm_call"))
        repeated = pipeline.run_batch(batch, only=submission)[0]
        assert repeated["scores"] == result["scores"]
        assert counts == {table: len(store.list(table, submission)) for table in counts}
        assert calls == len(store.list("llm_call"))
    assert fingerprint() == manifest["original_fingerprint"]
    output["originals_unchanged"] = True
    output["resume_cache"] = "PASS"
    output["review_export_simulation"] = simulated_review(
        store, batch, store.root / "review-simulation-TEST_ONLY"
    )
    output["completed_at"] = now()
    output["automatic_checks_complete"] = all(
        all(t["status"] == "PASS" for t in entry["tests"])
        and entry["verified_findings"] == entry["finding_count"]
        and not entry["flags"]
        for entry in output["submissions"]
    )
    (store.root / "validation-summary.json").write_text(
        json.dumps(output, ensure_ascii=False, indent=2)
    )
    print(json.dumps(output, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
