import csv
import json
from pathlib import Path

import pytest
import yaml
from conftest import synthetic

from grader.config import freeze, load_config
from grader.domain import Action, Finding, ReviewResponse, Score, TraceJudgment
from grader.exporter import export_batch, report
from grader.indexer import index_submission
from grader.llm import LLMError, ReplayProvider
from grader.pipeline import Pipeline, create_batch
from grader.reviewer import adjust_personal, approve, return_submission, set_members, set_score
from grader.sandbox import BwrapBackend, SandboxError


@pytest.fixture
def sandbox_available(tmp_path):
    try:
        result = BwrapBackend().probe(tmp_path, tmp_path)
    except (SandboxError, OSError) as exc:
        pytest.skip(f"bubblewrap is unavailable: {type(exc).__name__}")
    if result.infra_error or result.exit_code != 0:
        pytest.skip("bubblewrap namespace unavailable under current runner permissions")


def replay(artifacts, plan):
    ai = next(a for a in artifacts if a.role == "ai_record")
    quote = ai.text.splitlines()[1]
    return ReplayProvider(
        {
            "interpret": plan.model_dump(mode="json"),
            "review": ReviewResponse(
                findings=[
                    Finding(
                        criterion_id="ai_interaction",
                        level="full",
                        rationale="三类记录可回查",
                        citations=[
                            {"artifact": ai.alias, "start_line": 2, "end_line": 2, "excerpt": quote}
                        ],
                        checked_artifacts=[a.alias for a in artifacts],
                    )
                ]
            ).model_dump(mode="json"),
            "oracle": TraceJudgment(
                status="PASS", rationale="无模型错误可回查", excerpts=["ERROR model unavailable"]
            ).model_dump(mode="json"),
        }
    )


def test_config_weights_and_immutable_version(course, tmp_path):
    store, assignment, _ = course
    directory = tmp_path / "configs"
    assert freeze(store, directory) == assignment
    p = directory / "tests.yaml"
    data = yaml.safe_load(p.read_text())
    data["probability_abs"] = 1e-5
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError, match="increment"):
        freeze(store, directory)
    rubric = directory / "rubric.yaml"
    data = yaml.safe_load(rubric.read_text())
    data["categories"][0]["max_score"] = 26
    rubric.write_text(yaml.safe_dump(data))
    with pytest.raises(ValueError):
        load_config(directory)


@pytest.mark.sandbox
@pytest.mark.parametrize("variant", ["cli", "menu", "invalid", "multi"])
def test_capability_pipeline_and_independent_roundtrip(
    course, tmp_path, sandbox_available, variant
):
    store, _, _ = course
    batch, submission, artifacts, plan = synthetic(tmp_path, course, variant)
    recorded = replay(artifacts, plan)

    class ContractProvider:
        model = recorded.model

        def complete(self, stage, system, payload, schema):
            if stage == "oracle":
                assert payload["expected_behavior"] == "model_unavailable"
                assert "stderr" in payload["acceptance_criteria"]
                assert "exit_code=0" in payload["acceptance_criteria"]
            return recorded.complete(stage, system, payload, schema)

    output = Pipeline(store, ContractProvider()).run_batch(batch)[0]
    assert "error" not in output, output
    results = {t["id"]: t for t in output["tests"]}
    assert len(results) == 8
    assert results["CORE-01"]["status"] == "PASS"
    assert results["CORE-08"]["status"] == "PASS"
    assert len(results["CORE-08"]["run_ids"]) == 3
    assert results["CORE-07"]["status"] == "PASS"
    if variant == "invalid":
        assert results["CORE-04"]["status"] == results["CORE-05"]["status"] == "FAIL"
        assert results["CORE-04"]["attribution"] == "student"
        assert len(results["CORE-04"]["evidence_refs"]) >= 2
    else:
        assert all(t["status"] == "PASS" for t in results.values()), results
    assert not Path("/tmp/grader-should-never-execute-makefile").exists()
    assert output["proposed_total"] is None
    assert "train" not in output["flags"]
    assert next(s for s in output["scores"] if s["id"] == "AI_INTERACTION")["suggested_score"] == 6
    run_count = len(store.list("run_attempt", submission))
    second = Pipeline(store, replay(artifacts, plan)).run_batch(batch)[0]
    assert second["tests"] == output["tests"]
    assert len(store.list("run_attempt", submission)) == run_count


@pytest.mark.sandbox
def test_menu_prerequisite_works_when_same_capability_calibrated_as_cli(
    course, tmp_path, sandbox_available
):
    store = course[0]
    batch, _, artifacts, plan = synthetic(tmp_path, course, "cli")
    guard = plan.capabilities["predict_without_model"][0]
    plan.capabilities["load_dataset"].append(
        Action(mode="menu", steps=guard.steps[:-1], citations=guard.citations)
    )
    guard.requires = ["load_dataset"]
    guard.steps = guard.steps[-1:]
    output = Pipeline(store, replay(artifacts, plan)).run_batch(batch)[0]
    assert "error" not in output, output
    assert all(t["status"] == "PASS" for t in output["tests"]), output["tests"]
    assert "predict_without_model" in output["calibrated"]


@pytest.mark.sandbox
def test_build_failure_still_reviews_documents(course, tmp_path, sandbox_available):
    store, _, _ = course
    batch, submission, artifacts, plan = synthetic(tmp_path, course, "broken")
    output = Pipeline(store, replay(artifacts, plan)).run_batch(batch)[0]
    assert "BUILD_FAILED" in output["flags"]
    assert all(t["status"] == "NOT_RUN" for t in output["tests"])
    assert next(s for s in output["scores"] if s["id"] == "AI_INTERACTION")["suggested_score"] == 6


@pytest.mark.sandbox
def test_focused_extractor_repair_requires_improved_real_calibration(
    course, tmp_path, sandbox_available
):
    store = course[0]
    batch, submission, artifacts, plan = synthetic(tmp_path, course)
    plan.extractors["sample_count"].pattern = r"WRONG=(\d+)"
    actions = plan.model_dump()["capabilities"]
    provider = replay(artifacts, plan)
    provider.responses["repair_extractors"] = {
        "extractors": {"sample_count": {"pattern": r"N=(\d+)"}},
    }
    output = Pipeline(store, provider).run_batch(batch)[0]
    assert "error" not in output, output
    assert all(t["status"] == "PASS" for t in output["tests"]), output["tests"]
    repaired = store.list("adapter_plan", submission)[-1]["data"]
    assert repaired["normalization"] == "calibrated_extractor_repair"
    assert repaired["plan"]["capabilities"] == actions
    event = next(
        r["data"]
        for r in store.list("audit_event", submission)
        if r["data"]["action"] == "adapter.repair_extractors"
    )
    assert event["after"]["calibration_runs"]


def test_missing_source_does_not_infer_zero_and_log_claim_is_not_pass(course, tmp_path):
    store, assignment, _ = course
    p = tmp_path / "logs-only"
    p.mkdir()
    (p / "全部通过.log").write_text("20/20 通过，全部完成")
    batch = create_batch(store, assignment, [p])
    output = Pipeline(store, None).run_batch(batch)[0]
    assert "MISSING_SOURCE" in output["flags"]
    assert all(t["status"] == "NOT_RUN" for t in output["tests"])
    assert output["proposed_total"] is None
    data = report(store, output["id"])
    assert data["student_claims"][0]["strength"] == "asserted"


def test_one_llm_failure_does_not_abort_batch(course, tmp_path):
    store, _, _ = course
    batch, submission, _, _ = synthetic(tmp_path, course)

    class BrokenProvider:
        model = "unavailable-test"

        def complete(self, *args, **kwargs):
            raise LLMError("service timeout")

    output = Pipeline(store, BrokenProvider()).run_batch(batch)[0]
    assert "LLM_ERROR" in output["flags"]
    assert output["status"] == "NEEDS_REVIEW" and output["proposed_total"] is None
    assert store.list("stage_run", submission)


def test_identity_docx_and_actual_index_wins_over_readme(course, tmp_path):
    from docx import Document

    store, assignment, _ = course
    p = tmp_path / "input"
    (p / "实际报告").mkdir(parents=True)
    (p / "README.md").write_text("报告在 report/missing.docx")
    doc = Document()
    doc.core_properties.author = "Author Test"
    doc.add_paragraph("实验报告")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "姓名"
    table.cell(0, 1).text = "学号"
    table.cell(1, 0).text = "测试乙"
    table.cell(1, 1).text = "2026987654"
    doc.save(p / "实际报告/实验报告_测试乙.docx")
    batch = create_batch(store, assignment, [p])
    id = store.get("batch", batch)["data"]["submission_ids"][0]
    artifacts, _ = index_submission(store, id)
    extracted = next(a for a in artifacts if a.relative_path.endswith(".docx"))
    assert extracted.role == "report" and extracted.text
    assert "测试乙" not in extracted.text and "2026987654" not in extracted.text
    assert "Author Test" in store.list("identity_map", id)[0]["data"]["replacements"]


def test_review_audit_export_and_automatic_score_preserved(course, tmp_path):
    store, _, _ = course
    batch, submission, _, _ = synthetic(tmp_path, course)
    record = store.get("submission", submission)["data"]
    record.update(
        status="NEEDS_REVIEW",
        scores=[
            Score(
                id="one",
                title="单项",
                category="C_DATA",
                max_score=100,
                suggested_score=60,
                resolved_points=60,
                reason="initial",
                evidence_refs=["evidence"],
                review_status="READY_FOR_REVIEW",
            ).model_dump(mode="json")
        ],
    )
    store.update("submission", submission, record)
    # Exporting before approval is allowed, is marked unconfirmed and does not change the status.
    assert "False" in (export_batch(store, batch) / "grades.csv").read_text(encoding="utf-8-sig")
    assert store.get("submission", submission)["data"]["status"] == "NEEDS_REVIEW"
    set_score(store, submission, "one", 80, "Teacher", "已复核")
    changed = store.get("submission", submission)["data"]["scores"][0]
    assert changed["suggested_score"] == 60 and changed["teacher_score"] == 80
    audit = store.list("audit_event", submission)[-1]["data"]
    assert audit["before"]["suggested_score"] == 60 and audit["after"]["teacher_score"] == 80
    # Nothing is left for the teacher to score, so the submission only awaits confirmation.
    assert store.get("submission", submission)["data"]["status"] == "READY_FOR_REVIEW"
    approve(store, submission, "Teacher")
    path = export_batch(store, batch)
    assert (path / "grades.csv").read_bytes().startswith(b"\xef\xbb\xbf")
    assert json.loads((path / "测试甲.json").read_text())["scores"][0]["teacher_score"] == 80
    assert store.get("submission", submission)["data"]["status"] == "EXPORTED"
    with pytest.raises(ValueError):
        set_score(store, submission, "one", 90, "Teacher", "new")
    return_submission(store, submission, "Teacher", "重评")
    assert store.get("submission", submission)["data"]["status"] == "READY_FOR_REVIEW"
    # A flag keeps the submission open however many items the teacher has scored.
    flagged = store.get("submission", submission)["data"] | {"flags": ["BUILD_FAILED"]}
    store.update("submission", submission, flagged)
    set_score(store, submission, "one", 90, "Teacher", "new")
    assert store.get("submission", submission)["data"]["status"] == "NEEDS_REVIEW"


def test_corrected_roster_survives_reindex_and_export_lists_each_student(course, tmp_path):
    store, _, _ = course
    batch, submission, _, _ = synthetic(tmp_path, course)
    record = store.get("submission", submission)["data"]
    record.update(
        scores=[
            Score(
                id="one",
                title="单项",
                category="C_DATA",
                max_score=100,
                suggested_score=60,
                resolved_points=60,
                reason="initial",
                evidence_refs=["evidence"],
                review_status="READY_FOR_REVIEW",
            ).model_dump(mode="json")
        ]
    )
    store.update("submission", submission, record)
    extracted = report(store, submission)["members"]
    assert [m["name"] for m in extracted] == ["测试甲"]
    members = [*extracted, {"name": "=测试乙", "student_id": "2026123457", "role": "报告"}]
    set_members(store, submission, members, "网安1班", "7", "Teacher")
    with pytest.raises(ValueError):
        set_members(store, submission, [*members, members[1]], "", "", "Teacher")
    adjust_personal(store, submission, "2026123457", -5, "Teacher", "答辩")
    adjust_personal(store, submission, "outsider", 2, "Teacher", "名单外")
    index_submission(store, submission)
    assert [m["name"] for m in report(store, submission)["members"]] == ["测试甲", "=测试乙"]
    with (export_batch(store, batch, "csv") / "grades.csv").open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert [
        (r["student"], r["student_id"], r["personal_adjustment"], r["final_score"]) for r in rows
    ] == [
        ("测试甲", "2026123456", "0", "60.0"),
        ("'=测试乙", "2026123457", "-5", "55.0"),
        ("outsider", "", "2", "62.0"),
    ]
    assert {r["class"] for r in rows} == {"网安1班"}
    approve(store, submission, "Teacher")
    with pytest.raises(ValueError):
        set_members(store, submission, [], "", "", "Teacher")
