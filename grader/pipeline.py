from __future__ import annotations

import csv
import re
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path

from grader.config import frozen
from grader.domain import (
    AdapterPlan,
    Artifact,
    BuildTarget,
    Citation,
    Finding,
    Model,
    Score,
    Status,
    TestResult,
    digest,
)
from grader.evidence import align_citation, citation_evidence
from grader.exporter import draft_report
from grader.importer import active_submissions, import_submission
from grader.indexer import identity_view, index_submission
from grader.interpreter import interpret, repair_extractors
from grader.llm import PROMPT_VERSION, CompatibleProvider, LLMError, Provider
from grader.policy import PolicyError, validate_plan
from grader.review import TaskFinding, review_evidence, review_task
from grader.sandbox import BwrapBackend, SandboxError
from grader.scoring import score, score_task, summarize_item, total
from grader.stdio import run_stdio
from grader.store import Store, SubmissionBusy, now
from grader.task_config import PublishedTask
from grader.testing import Executor

STAGES = ["index", "interpret", "execute", "review", "score"]


def stages_for(config) -> list[str]:
    if not isinstance(config, PublishedTask):
        return STAGES
    stages = ["index"]
    if config.runner == "legacy_c_project":
        stages.extend(["interpret", "execute"])
    elif config.runner == "c_stdio":
        stages.append("execute")
    if any(c.source == "finding" for c in config.rubric.criteria()):
        stages.append("review")
    return [*stages, "score"]


def create_batch(
    store: Store, assignment: str, paths: list[Path], *, name: str = "", actor: str = "local"
) -> str:
    frozen(store, assignment)
    batch = store.put(
        "batch",
        {
            "assignment_id": assignment,
            "name": name,
            "submission_ids": [],
            "import_errors": [],
            "created_by": actor,
        },
        assignment,
    )
    if paths:
        outcomes = add_to_batch(store, batch, paths)
        with store.write():
            data = store.get("batch", batch)["data"]
            data["import_errors"] = [
                {"input_index": index, "error": o["error"]}
                for index, o in enumerate(outcomes, 1)
                if o["outcome"] == "rejected"
            ]
            store.update("batch", batch, data)
    return batch


def add_to_batch(
    store: Store,
    batch: str,
    paths: list[Path],
    *,
    metadata: list[dict] | None = None,
) -> list[dict]:
    """Import more archives into a batch; one outcome per input, in input order."""
    data = store.get("batch", batch)["data"]
    config = frozen(store, data["assignment_id"])
    formats = config.task.submission.document_formats if isinstance(config, PublishedTask) else None
    outcomes = []
    for index, path in enumerate(paths):
        options = metadata[index] if metadata is not None else {}
        try:
            with store.write():
                before = store.get("batch", batch)["data"]["submission_ids"]
                id = import_submission(
                    store,
                    data["assignment_id"],
                    path,
                    config.policy,
                    batch=batch,
                    document_formats=formats,
                    **options,
                )
                flags = store.get("submission", id)["data"]["flags"]
        except (ValueError, OSError) as exc:
            outcomes.append(
                {
                    "outcome": "rejected",
                    "error": type(exc).__name__,
                    "reason": str(exc)
                    if isinstance(exc, ValueError) and re.search(r"[\u4e00-\u9fff]", str(exc))
                    else None,
                }
            )
            continue
        if id in before:
            outcomes.append({"outcome": "duplicate", "id": id})
            continue
        outcomes.append({"outcome": "added", "id": id, "unsafe": "UNSAFE_ARCHIVE" in flags})
    return outcomes


def fallback_plan(artifacts: list[Artifact]) -> AdapterPlan:
    targets = []
    non_main = [
        a.alias
        for a in artifacts
        if a.role == "source"
        and a.alias.endswith(".c")
        and not re.search(r"\bmain\s*\(", a.text or "")
    ]
    for a in artifacts:
        if a.role != "source" or not a.alias.endswith(".c"):
            continue
        match = re.search(r"\bmain\s*\([^)]*\)", a.text or "")
        if match:
            start = a.text[: match.start()].count("\n") + 1
            end = start + match[0].count("\n")
            targets.append(
                BuildTarget(
                    id=f"fallback_{a.alias.replace('.', '_')}",
                    sources=[a.alias, *non_main],
                    citations=[
                        Citation(artifact=a.alias, start_line=start, end_line=end, excerpt=match[0])
                    ],
                )
            )
    return AdapterPlan(
        targets=targets, capabilities={}, extractors={}, uncertainties=["启发式构建，接口仍待复核"]
    )


class Pipeline:
    def __init__(self, store: Store, provider: Provider | None):
        self.store, self.provider = store, provider
        self.model = provider.model if provider else "offline"
        self.code_hash = digest(
            {
                str(p.relative_to(Path(__file__).parent)): digest(p.read_bytes())
                for p in Path(__file__).parent.rglob("*.py")
            }
        )

    def stage(
        self, submission: str, name: str, inputs: dict, work: Callable[[], dict], force: bool
    ) -> dict:
        input_hash = digest(
            {
                "inputs": inputs,
                "model": self.model,
                "prompt": PROMPT_VERSION,
                "code": self.code_hash,
            }
        )
        if not force:
            for row in reversed(self.store.list("stage_run", submission)):
                data = row["data"]
                if (
                    data["stage"] == name
                    and data["input_hash"] == input_hash
                    and data["outcome"] == "complete"
                ):
                    return data["output"]
        start = now()
        attempt = (
            sum(r["data"]["stage"] == name for r in self.store.list("stage_run", submission)) + 1
        )
        try:
            output = work()
            outcome = "retryable" if output.get("retryable") else "complete"
            self.store.put(
                "stage_run",
                {
                    "stage": name,
                    "input_hash": input_hash,
                    "attempt": attempt,
                    "model": self.model,
                    "prompt_version": PROMPT_VERSION,
                    "started": start,
                    "ended": now(),
                    "outcome": outcome,
                    "output": output,
                },
                submission,
            )
            return output
        except Exception as exc:
            self.store.put(
                "stage_run",
                {
                    "stage": name,
                    "input_hash": input_hash,
                    "attempt": attempt,
                    "started": start,
                    "ended": now(),
                    "outcome": "error",
                    "error_code": type(exc).__name__,
                },
                submission,
            )
            raise

    def run_submission(self, submission: str, force: bool = False, from_stage: str | None = None):
        with self.store.lock_submission(submission):
            return self._run_submission(submission, force, from_stage)

    def _run_submission(self, submission: str, force: bool, from_stage: str | None):
        record = self.store.get("submission", submission)["data"]
        if (
            sum(
                submission in row["data"]["submission_ids"]
                for row in self.store.list("batch", record["assignment_id"])
            )
            > 1
        ):
            raise SubmissionBusy("此旧提交由多个批次共享，迁移后可独立批改")
        if record["status"] in {"APPROVED", "EXPORTED"}:
            if force or from_stage:
                raise ValueError("return an approved submission before rerunning")
            return record
        if "UNSAFE_ARCHIVE" in record["flags"]:
            return record
        config = frozen(self.store, record["assignment_id"])
        snapshot = self.store.get("assignment", record["assignment_id"])["data"]["config_hash"]
        stages = stages_for(config)
        if from_stage and from_stage not in stages:
            raise ValueError("unknown stage")

        def should_force(stage: str) -> bool:
            return force or bool(from_stage and stages.index(stage) >= stages.index(from_stage))

        def indexing():
            rules = config.task.submission if isinstance(config, PublishedTask) else None
            artifacts, flags = index_submission(self.store, submission, rules=rules)
            for artifact in artifacts:
                self.store.put("artifact", artifact.model_dump(mode="json"), submission)
            return {"artifacts": [a.model_dump(mode="json") for a in artifacts], "flags": flags}

        indexed = self.stage(
            submission,
            "index",
            {
                "archive": record["archive_hash"],
                "config": snapshot,
                "material_roles": record.get("material_roles", {}),
                "identity_revision": record.get("identity_revision", 0),
            },
            indexing,
            should_force("index"),
        )
        artifacts = [Artifact.model_validate(a) for a in indexed["artifacts"]]
        flags = set(indexed["flags"])
        artifact_hash = digest([a.model_dump(mode="json") for a in artifacts])
        if isinstance(config, PublishedTask):
            return self.run_custom(
                submission,
                record,
                config,
                artifacts,
                flags,
                snapshot,
                artifact_hash,
                should_force,
            )
        executed = self.execute_course(
            submission,
            record,
            config,
            artifacts,
            snapshot,
            artifact_hash,
            should_force,
        )
        flags.update(executed.get("interpret_flags", []))
        flags.update(executed["flags"])
        tests = [TestResult.model_validate(t) for t in executed["tests"]]

        def reviewing():
            findings, optional, error = review_evidence(
                self.provider, artifacts, config.rubric, executed, config.policy.context_chars
            )
            return self.record_findings(submission, artifacts, findings, optional, error)

        reviewed = self.stage(
            submission,
            "review",
            {"artifacts": artifact_hash, "executed": executed, "config": snapshot},
            reviewing,
            should_force("review"),
        )
        flags.update(reviewed["flags"])

        def scoring():
            scores = score(
                config.rubric,
                tests,
                [Finding.model_validate(f) for f in reviewed["findings"]],
                reviewed["evidence"],
            )
            for item in scores:
                self.store.put("rubric_score", item.model_dump(mode="json"), submission)
            return {"scores": [s.model_dump(mode="json") for s in scores]}

        scored = self.stage(
            submission,
            "score",
            {"reviewed": reviewed, "tests": executed["tests"], "config": snapshot},
            scoring,
            should_force("score"),
        )
        scores = [Score.model_validate(s) for s in scored["scores"]]
        previous = {s["id"]: s for s in record.get("scores", [])}
        for item in scores:
            if item.id in previous and previous[item.id].get("teacher_score") is not None:
                item.teacher_score = previous[item.id]["teacher_score"]
                item.review_status = "APPROVED"
        record.update(
            status="NEEDS_REVIEW"
            if flags or any(s.review_status == "NEEDS_REVIEW" for s in scores)
            else "READY_FOR_REVIEW",
            flags=sorted(flags),
            scores=[s.model_dump(mode="json") for s in scores],
            proposed_total=total(scores),
            tests=executed["tests"],
            findings=reviewed["findings"],
            optional_records=reviewed["optional_records"],
            calibrated=executed["calibrated"],
            draft=config.rubric.draft,
            asset_provenance=config.assignment.asset_provenance,
            model=self.model,
            config_hash=snapshot,
        )
        self.store.update("submission", submission, record)
        return record

    def record_findings(self, submission, artifacts, findings, optional, error):
        refs = {}
        for finding in findings:
            self.store.put("finding", finding.model_dump(mode="json"), submission)
            refs[finding.criterion_id] = []
            for citation in finding.citations:
                artifact = next(a for a in artifacts if a.alias == citation.artifact)
                refs[finding.criterion_id].append(
                    self.store.put("evidence", citation_evidence(citation, artifact), submission)
                )
        return {
            "findings": [f.model_dump(mode="json") for f in findings],
            "evidence": refs,
            "optional_records": optional,
            "flags": ["LLM_ERROR"] if error and self.provider else [],
            "retryable": bool(error and self.provider),
        }

    def run_custom(
        self,
        submission,
        record,
        config,
        artifacts,
        flags,
        snapshot,
        artifact_hash,
        should_force,
    ):
        inputs = {"config": snapshot, "artifacts": artifact_hash}
        executed = {"tests": [], "flags": []}
        if config.runner == "legacy_c_project":
            executed = self.execute_course(
                submission,
                record,
                config,
                artifacts,
                snapshot,
                artifact_hash,
                should_force,
            )
            flags.update(executed.get("interpret_flags", []))
        elif config.runner == "c_stdio":

            def execute():
                plan = fallback_plan(artifacts)
                entry = record.get("build_entry")
                if entry:
                    plan.targets = [t for t in plan.targets if t.sources[0] == entry]
                root = self.store.root / "assignments" / record["assignment_id"] / "teacher_assets"
                result = run_stdio(self.store, submission, config, artifacts, plan, root)
                for test in result["tests"]:
                    self.store.put("test_result", test, submission)
                return result

            toolchain = Path("/usr/bin/gcc")
            toolchain_stat = toolchain.stat() if toolchain.exists() else None
            executed = self.stage(
                submission,
                "execute",
                inputs
                | {
                    "entry": record.get("build_entry"),
                    "toolchain_mtime": toolchain_stat.st_mtime_ns if toolchain_stat else None,
                },
                execute,
                should_force("execute"),
            )
        flags.update(executed["flags"])
        reviewed = {"findings": [], "evidence": {}, "flags": []}
        if "review" in stages_for(config):

            def reviewing():
                findings, error = review_task(
                    self.provider,
                    artifacts,
                    config.task,
                    executed,
                    config.policy.context_chars,
                )
                return self.record_findings(submission, artifacts, findings, {}, error)

            reviewed = self.stage(
                submission,
                "review",
                inputs | {"executed": executed},
                reviewing,
                should_force("review"),
            )
            flags.update(reviewed["flags"])

        def scoring():
            scores = score_task(
                config.rubric,
                [TestResult.model_validate(t) for t in executed["tests"]],
                [TaskFinding.model_validate(f) for f in reviewed["findings"]],
                reviewed["evidence"],
            )
            return {"scores": [s.model_dump(mode="json") for s in scores]}

        scored = self.stage(
            submission,
            "score",
            inputs | {"reviewed": reviewed, "tests": executed["tests"]},
            scoring,
            should_force("score"),
        )
        automatic = {s["id"]: Score.model_validate(s) for s in scored["scores"]}
        previous = {s["id"]: Score.model_validate(s) for s in record.get("scores", [])}
        scores = []
        for category in config.rubric.categories:
            for item in category.items:
                latest = automatic[item.id]
                old = previous.get(item.id)
                old_criteria = {c.id: c for c in old.criteria} if old else {}
                override = record.get("item_overrides", {}).get(item.id)
                for criterion in latest.criteria:
                    prior = old_criteria.get(criterion.id)
                    if prior and prior.teacher_points is not None:
                        criterion.teacher_points = prior.teacher_points
                        criterion.teacher_reason = prior.teacher_reason
                        criterion.teacher_evidence_refs = prior.teacher_evidence_refs
                        criterion.needs_recheck = prior.needs_recheck or (
                            prior.suggested_points != criterion.suggested_points
                            or prior.evidence_refs != criterion.evidence_refs
                        )
                scores.append(summarize_item(item, category.id, latest.criteria, override))
        from grader.reviewer import open_status

        record.update(
            flags=sorted(flags),
            scores=[s.model_dump(mode="json") for s in scores],
            proposed_total=total(scores, config.rubric.max_points),
            pending_max_points=round(sum(s.pending_max_points or 0 for s in scores), 2),
            tests=executed["tests"],
            findings=reviewed["findings"],
            optional_records={},
            calibrated=executed.get("calibrated", []),
            draft=False,
            asset_provenance=config.task.asset_provenance,
            model=self.model,
            config_hash=snapshot,
            max_points=config.rubric.max_points,
            result_revision=record.get("result_revision", 0) + 1,
        )
        record["status"] = open_status(record, scores)
        self.store.update("submission", submission, record)
        return record

    def execute_course(
        self,
        submission,
        record,
        config,
        artifacts,
        snapshot,
        artifact_hash,
        should_force,
    ):
        teacher_assets = (
            self.store.root / "assignments" / record["assignment_id"] / "teacher_assets"
        )
        calibration_contract = {}
        for name, asset in (
            ("dataset", config.suite.calibration_asset),
            ("prediction", config.suite.prediction_asset),
        ):
            with (teacher_assets / asset).open(encoding="utf-8-sig", newline="") as stream:
                rows = list(csv.reader(stream))
            calibration_contract[name] = {
                "header": rows[0],
                "sample_count": len(rows) - 1,
            }
        calibration_contract["prediction_output"] = (
            "one probability and predicted label per input row"
        )

        def validate_adapter(plan: AdapterPlan):
            changes = []
            for obj in [
                *plan.targets,
                *(a for actions in plan.capabilities.values() for a in actions),
            ]:
                aligned = []
                for citation in obj.citations:
                    corrected = align_citation(citation, artifacts)
                    if corrected != citation:
                        changes.append(
                            {"before": citation.model_dump(), "after": corrected.model_dump()}
                        )
                    aligned.append(corrected)
                obj.citations = aligned
            validate_plan(plan, artifacts, config.suite.capabilities)
            if changes:
                self.store.audit(
                    "adapter.align_citations",
                    submission,
                    "system",
                    "unchanged quotes uniquely matched original text; corrected line numbers",
                    after=changes,
                )

        def interpreting():
            if self.provider is None:
                return {
                    "plan": fallback_plan(artifacts).model_dump(mode="json"),
                    "flags": ["LLM_DISABLED"],
                    "retryable": False,
                }
            try:
                feedback = []
                for revision in range(config.policy.adapter_revisions + 1):
                    plan = interpret(
                        self.provider,
                        artifacts,
                        config.suite.capabilities,
                        feedback,
                        calibration_contract,
                    )
                    try:
                        validate_adapter(plan)
                        break
                    except PolicyError as exc:
                        if revision == config.policy.adapter_revisions:
                            raise
                        feedback = [
                            {
                                "policy_error": str(exc),
                                "previous_plan": plan.model_dump(mode="json"),
                            }
                        ]
                self.store.put(
                    "adapter_plan",
                    {"plan": plan.model_dump(mode="json"), "prompt_version": PROMPT_VERSION},
                    submission,
                )
                return {"plan": plan.model_dump(mode="json"), "flags": []}
            except (LLMError, PolicyError) as exc:
                flag = "LLM_ERROR" if isinstance(exc, LLMError) else "ADAPTER_BLOCKED"
                return {
                    "plan": fallback_plan(artifacts).model_dump(mode="json"),
                    "flags": [flag],
                    "retryable": isinstance(exc, LLMError),
                }

        interpreted = self.stage(
            submission,
            "interpret",
            {"artifacts": artifact_hash, "config": snapshot},
            interpreting,
            should_force("interpret"),
        )
        plan = AdapterPlan.model_validate(interpreted["plan"])

        def execute():
            local_flags = []
            executor = None
            tests = []
            if not plan.targets:
                return {
                    "tests": [
                        TestResult(
                            id=c.id,
                            title=c.title,
                            status=Status.NOT_RUN,
                            attribution="upstream",
                            reason="未找到可构建入口",
                        ).model_dump(mode="json")
                        for c in config.suite.cases
                    ],
                    "flags": ["MISSING_SOURCE"],
                    "calibrated": [],
                }
            try:
                backend = BwrapBackend()
                executor = Executor(self.store, submission, config, artifacts, plan, backend)
                built, flag = executor.build()
                if flag:
                    local_flags.append(flag)
                if built:
                    feedback = executor.calibrate()
                    for revision in range(config.policy.adapter_revisions):
                        needed = {c.capability for c in config.suite.cases} | {"predict_batch"}
                        if (
                            needed <= set(executor.calibrated)
                            or self.provider is None
                            or not plan.capabilities
                        ):
                            break
                        previous_plan = executor.plan
                        previous_calibrated = dict(executor.calibrated)
                        previous_model = executor.model_path
                        try:
                            repaired = repair_extractors(
                                self.provider,
                                executor.plan,
                                artifacts,
                                feedback,
                                calibration_contract,
                            )
                            candidate = executor.plan.model_copy(deep=True)
                            allowed = set(candidate.extractors) | {
                                "sample_count",
                                "probabilities",
                                "labels",
                                "menu_probabilities",
                                "errors",
                                "model_errors",
                                "invalid_rows",
                            }
                            if set(repaired.extractors) - allowed:
                                raise PolicyError("unknown repaired extractor")
                            candidate.extractors.update(repaired.extractors)
                            validate_adapter(candidate)
                            if candidate.extractors != executor.plan.extractors:
                                executor.plan = candidate
                                executor.calibrated.clear()
                                repaired_feedback = executor.calibrate()
                                if set(previous_calibrated) < set(executor.calibrated):
                                    feedback = repaired_feedback
                                    self.store.put(
                                        "adapter_plan",
                                        {
                                            "plan": candidate.model_dump(mode="json"),
                                            "normalization": "calibrated_extractor_repair",
                                        },
                                        submission,
                                    )
                                    self.store.audit(
                                        "adapter.repair_extractors",
                                        submission,
                                        "system",
                                        "focused LLM repair independently increased calibrated capabilities",
                                        {
                                            k: v.model_dump()
                                            for k, v in previous_plan.extractors.items()
                                        },
                                        {
                                            "extractors": {
                                                k: v.model_dump()
                                                for k, v in candidate.extractors.items()
                                            },
                                            "calibration_runs": executor.calibration_runs,
                                        },
                                    )
                                    if needed <= set(executor.calibrated):
                                        break
                                else:
                                    executor.plan = previous_plan
                                    executor.calibrated = previous_calibrated
                                    executor.model_path = previous_model
                        except (LLMError, PolicyError):
                            executor.plan = previous_plan
                            executor.calibrated = previous_calibrated
                            executor.model_path = previous_model
                        try:
                            revised = interpret(
                                self.provider,
                                artifacts,
                                config.suite.capabilities,
                                [
                                    {"previous_plan": executor.plan.model_dump(mode="json")},
                                    *feedback,
                                ],
                                calibration_contract,
                            )
                            validate_adapter(revised)
                            # A new target needs a new build. Never execute a plan against an unrelated binary.
                            executor.plan = revised
                            executor.calibrated.clear()
                            built, flag = executor.build()
                            self.store.put(
                                "adapter_plan",
                                {"plan": revised.model_dump(mode="json"), "revision": revision + 1},
                                submission,
                            )
                            if not built:
                                local_flags.append(flag or "BUILD_FAILED")
                                break
                            feedback = executor.calibrate()
                        except (LLMError, PolicyError):
                            break
                    if built:
                        tests = executor.test(self.provider)
                        if any(t.attribution == "adapter" for t in tests):
                            local_flags.append("ADAPTER_BLOCKED")
                        if any(t.status == Status.INFRA_ERROR for t in tests):
                            local_flags.append("INFRA_ERROR")
                if not tests:
                    status = Status.INFRA_ERROR if flag == "INFRA_ERROR" else Status.NOT_RUN
                    attribution = "infra" if status == Status.INFRA_ERROR else "upstream"
                    tests = [
                        TestResult(
                            id=c.id,
                            title=c.title,
                            status=status,
                            attribution=attribution,
                            reason=flag or "构建未完成",
                        )
                        for c in config.suite.cases
                    ]
            except (SandboxError, OSError) as exc:
                local_flags.append("INFRA_ERROR")
                tests = [
                    TestResult(
                        id=c.id,
                        title=c.title,
                        status=Status.INFRA_ERROR,
                        attribution="infra",
                        reason=f"沙箱不可用 ({type(exc).__name__})",
                    )
                    for c in config.suite.cases
                ]
            finally:
                if executor:
                    executor.close()
            for test in tests:
                self.store.put("test_result", test.model_dump(mode="json"), submission)
            return {
                "tests": [t.model_dump(mode="json") for t in tests],
                "flags": local_flags,
                "calibrated": sorted(executor.calibrated) if executor else [],
                "retryable": "INFRA_ERROR" in local_flags,
            }

        executed = self.stage(
            submission,
            "execute",
            {"plan": interpreted, "config": snapshot, "artifacts": artifact_hash},
            execute,
            should_force("execute"),
        )
        return executed | {"interpret_flags": interpreted["flags"]}

    def run_batch(
        self,
        batch: str,
        only: str | None = None,
        force: bool = False,
        from_stage: str | None = None,
    ):
        data = self.store.get("batch", batch)["data"]
        if only and only not in data["submission_ids"]:
            raise ValueError("submission does not belong to this batch")
        result = []
        for submission in [only] if only else active_submissions(data):
            if only and submission != only:
                continue
            try:
                result.append(
                    {"id": submission, **self.run_submission(submission, force, from_stage)}
                )
            except Exception as exc:
                record = self.store.get("submission", submission)["data"]
                if not isinstance(exc, SubmissionBusy) and record["status"] not in {
                    "APPROVED",
                    "EXPORTED",
                }:
                    record.update(
                        status="NEEDS_REVIEW",
                        flags=sorted(set(record["flags"]) | {"PIPELINE_ERROR"}),
                        pipeline_error=type(exc).__name__,
                    )
                    self.store.update("submission", submission, record)
                result.append(
                    {
                        "id": submission,
                        "group_alias": record["group_alias"],
                        "status": record["status"],
                        "error": type(exc).__name__,
                    }
                )
        return result


def run_each(
    store: Store,
    pipeline: Pipeline,
    batch: str,
    only: str | None = None,
    force: bool = False,
    from_stage: str | None = None,
    on_start: Callable[[str, str], None] | None = None,
    on_done: Callable[[str, dict], None] | None = None,
    requested_ids: list[str] | None = None,
) -> list[dict]:
    """Serial batch run shared by the CLI and the API; writes a draft report per submission."""
    scope = store.get("batch", batch)["data"]
    if only and only not in scope["submission_ids"]:
        raise ValueError("submission is outside batch")
    ids = (
        requested_ids
        if requested_ids is not None
        else [only]
        if only
        else active_submissions(scope)
    )
    results = []
    for id in ids:
        if only and id != only:
            continue
        if on_start:
            on_start(id, identity_view(store, id)["label"])
        output = pipeline.run_batch(batch, only=id, force=force, from_stage=from_stage)[0]
        path = draft_report(store, id)
        summary = {
            k: output[k]
            for k in ("id", "group_alias", "status", "flags", "proposed_total", "error")
            if k in output
        } | {"label": identity_view(store, id)["label"], "draft_report": str(path)}
        results.append(summary)
        if on_done:
            on_done(id, summary)
    return results


class Probe(Model):
    ok: bool


def environment_checks(store: Store, llm: bool = False) -> dict:
    checks = {"gcc": shutil.which("gcc") is not None, "bwrap": shutil.which("bwrap") is not None}
    with tempfile.TemporaryDirectory(prefix="grader-doctor-") as tmp:
        try:
            result = BwrapBackend().probe(Path(tmp), Path(tmp))
            checks["sandbox_isolation"] = result.exit_code == 0 and not result.infra_error
            checks["sandbox_error"] = result.infra_error
        except (SandboxError, OSError) as exc:
            checks.update(sandbox_isolation=False, sandbox_error=type(exc).__name__)
    provider = CompatibleProvider(store)
    checks["llm_configured"] = bool(provider.base_url and provider.key and provider.model)
    if llm:
        try:
            checks["llm_connected"] = provider.complete(
                "doctor", "Return a JSON object with ok=true.", {"probe": True}, Probe
            ).ok
        except LLMError as exc:
            checks.update(llm_connected=False, llm_error=str(exc))
    return checks
