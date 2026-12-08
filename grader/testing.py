from __future__ import annotations

import csv
import json
import math
import re
import shutil
import tempfile
from pathlib import Path

import regex

from grader.config import FrozenConfig
from grader.domain import (
    Action,
    AdapterPlan,
    Artifact,
    InputStep,
    RunResult,
    Status,
    TestResult,
    TestSuite,
    TraceJudgment,
    digest,
)
from grader.indexer import Anonymizer
from grader.llm import LLMError, Provider
from grader.sandbox import BwrapBackend, RunSpec
from grader.store import Store
from grader.task_config import PublishedTask


def extract_values(plan: AdapterPlan, name: str, output: str, files: dict[str, bytes]) -> list[str]:
    extractor = plan.extractors.get(name)
    if extractor is None:
        return []
    if extractor.kind == "regex":
        # Console output is a sequence of lines; ^/$ apply to each line. PTYs
        # emit CRLF while CLI pipes usually emit LF, so normalize both forms.
        normalized = output.replace("\r\n", "\n").replace("\r", "\n")
        return [
            m.group(extractor.group)
            for m in regex.finditer(
                extractor.pattern, normalized, flags=regex.MULTILINE, timeout=0.1
            )
        ]
    text = (
        output
        if extractor.path == "stdout"
        else files.get("out_predictions_path", b"").decode("utf-8-sig", errors="replace")
    )
    lines = text.splitlines()
    values = []
    for index, line in enumerate(lines):
        header = next(csv.reader([line]))
        if extractor.column not in header:
            continue
        position = header.index(extractor.column)
        for row in csv.reader(lines[index + 1 :]):
            if len(row) != len(header) or not row or row == header:
                break
            try:
                float(row[position])
            except ValueError:
                break
            values.append(row[position])
        break
    return values


class Executor:
    def __init__(
        self,
        store: Store,
        submission: str,
        config: FrozenConfig | PublishedTask,
        artifacts: list[Artifact],
        plan: AdapterPlan,
        backend: BwrapBackend,
    ):
        self.store, self.submission, self.config = store, submission, config
        self.artifacts, self.plan, self.backend = artifacts, plan, backend
        self.scratch = tempfile.TemporaryDirectory(prefix="grader-worker-")
        self.root = Path(self.scratch.name)
        self.build_dir = self.root / "build"
        self.build_dir.mkdir()
        self.teacher = self.root / "teacher"
        assignment = store.get("submission", submission)["data"]["assignment_id"]
        course = isinstance(config.suite, TestSuite)
        if course:
            shutil.copytree(
                store.root / "assignments" / assignment / "teacher_assets", self.teacher
            )
        else:
            self.teacher.mkdir()
        # Mutable only to the trusted coordinator; bwrap always mounts this tree read-only.
        self.teacher.chmod(0o700)
        for directory in self.teacher.rglob("*"):
            if directory.is_dir():
                directory.chmod(0o700)
        identity = store.list("identity_map", submission)[0]["data"]
        self.anonymizer = Anonymizer(
            store.get("submission", submission)["data"]["group_alias"], identity["replacements"]
        )
        self.paths = {a.relative_path: a.alias for a in artifacts}
        self.model_path = (
            f"/teacher/{config.suite.reference_model}"
            if course and config.suite.reference_model
            else ""
        )
        self.calibrated: dict[str, Action] = {}
        self.calibration_runs: list[str] = []
        self.built = False

    def close(self):
        self.scratch.cleanup()

    def sanitize(self, text: str) -> str:
        text = self.anonymizer.apply(text)
        for original in sorted(self.paths, key=len, reverse=True):
            text = text.replace(original, self.paths[original])
        return text.replace(str(self.root), "<worker>")

    def record_run(
        self, result: RunResult, phase: str, files: dict[str, bytes] | None = None
    ) -> RunResult:
        result = RunResult.model_validate(json.loads(self.sanitize(result.model_dump_json())))
        directory = self.store.root / "runs" / result.id
        directory.mkdir()
        result.log_path = (directory / "run.json").relative_to(self.store.root).as_posix()
        (directory / "run.json").write_text(result.model_dump_json(indent=2))
        for name, data in (files or {}).items():
            # Student model/prediction files remain evidence; do not execute them.
            (directory / f"{name}.txt").write_text(
                self.sanitize(data.decode("utf-8", errors="replace"))
            )
        for p in directory.iterdir():
            p.chmod(0o444)
        self.store.put(
            "run_attempt",
            {**result.model_dump(mode="json"), "phase": phase},
            self.submission,
            result.id,
        )
        self.store.put(
            "evidence",
            {
                "kind": "run",
                "path": result.log_path,
                "strength": "direct",
                "hash": digest(result.model_dump(mode="json")),
                "run_id": result.id,
            },
            self.submission,
            f"evidence_{result.id}",
        )
        return result

    def build(self) -> tuple[bool, str | None]:
        source_root = self.store.root / "extracted" / self.submission
        for a in self.artifacts:
            if a.role == "source":
                dest = self.build_dir / a.relative_path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source_root / a.relative_path, dest)
        by_alias = {a.alias: a for a in self.artifacts}
        last = None
        for target in self.plan.targets:
            sources = ["/work/" + by_alias[a].relative_path for a in target.sources]
            argv = ["/usr/bin/gcc", f"-std={target.std}", *target.flags]
            include_dirs = {str(Path(s).parent) for s in sources}
            include_dirs.update(
                str(Path(a.relative_path).parent)
                for a in self.artifacts
                if a.role == "source" and a.relative_path.endswith(".h")
            )
            for parent in sorted(include_dirs):
                argv += ["-I", parent]
            argv += [*sources, "-o", "/work/program", *(f"-l{lib}" for lib in target.libs)]
            limits = self.config.policy.limits.model_copy(
                update={
                    "wall_seconds": self.config.policy.compile_seconds,
                    "cpu_seconds": self.config.policy.compile_seconds,
                }
            )
            result = self.backend.run(
                RunSpec(argv, self.build_dir, self.teacher, limits, compile=True)
            )
            last = self.record_run(result, "build")
            if result.infra_error or result.timed_out or result.output_limited:
                return False, "INFRA_ERROR"
            if result.exit_code == 0 and (self.build_dir / "program").is_file():
                self.built = True
                return True, None
            if re.search(r"(?:windows|conio)\.h.*No such file", result.stderr, re.I):
                compat = self.build_dir / "compat"
                compat.mkdir(exist_ok=True)
                for name in ("windows.h", "conio.h"):
                    (compat / name).write_text(
                        "/* Empty compatibility header; no platform APIs emulated. */\n"
                    )
                retry = self.backend.run(
                    RunSpec(
                        [
                            *argv[: -len(target.libs) or None],
                            "-I",
                            "compat",
                            *(f"-l{lib}" for lib in target.libs),
                        ],
                        self.build_dir,
                        self.teacher,
                        limits,
                        compile=True,
                    )
                )
                self.record_run(retry, "build_compatibility_header")
                if retry.exit_code == 0:
                    self.built = True
                    return True, "COMPAT_HEADER_USED"
                return False, "PLATFORM_DEPENDENCY"
        if last is not None:
            return False, "BUILD_FAILED"
        return False, "ADAPTER_BLOCKED"

    def steps_for(
        self, action: Action, values: dict[str, str], stack: set[str] | None = None
    ) -> list[InputStep]:
        steps = []
        for cap in action.requires:
            choices = self.plan.capabilities.get(cap, [])
            dependency = self.calibrated.get(cap)
            if dependency is None or dependency.mode != "menu":
                dependency = next((a for a in choices if a.mode == "menu"), None)
            if dependency is None or dependency.mode != "menu":
                raise ValueError("menu prerequisite unavailable")
            steps += self.steps_for(dependency, values, (stack or set()) | {cap})
        steps += [s.model_copy(update={"send": s.send.format_map(values)}) for s in action.steps]
        return steps

    def execute(
        self,
        action: Action,
        asset: str,
        phase: str,
        model: str | None = None,
        prefix: list[InputStep] | None = None,
    ) -> tuple[RunResult, dict[str, bytes]]:
        with tempfile.TemporaryDirectory(dir=self.root, prefix="session-") as tmp:
            work = Path(tmp)
            shutil.copyfile(self.build_dir / "program", work / "program")
            (work / "program").chmod(0o500)
            (work / "tmp").mkdir()
            values = {
                "csv_path": f"/teacher/{asset}",
                "model_path": model or self.model_path,
                "out_model_path": "/work/tmp/model.txt",
                "out_predictions_path": "/work/tmp/predictions.csv",
            }
            if action.mode == "cli":
                argv, steps = ["/work/program", *(a.format_map(values) for a in action.argv)], []
            else:
                argv = ["/work/program"]
                steps = [*(prefix or []), *self.steps_for(action, values)]
                quit_action = next(
                    (a for a in self.plan.capabilities.get("quit", []) if a.mode == "menu"), None
                )
                if quit_action:
                    steps += self.steps_for(quit_action, values)
            result = self.backend.run(
                RunSpec(argv, work, self.teacher, self.config.policy.limits, steps)
            )
            files = {}
            for name, filename in (
                ("out_model_path", "model.txt"),
                ("out_predictions_path", "predictions.csv"),
            ):
                p = work / "tmp" / filename
                if (
                    p.is_file()
                    and not p.is_symlink()
                    and p.resolve().is_relative_to(work)
                    and p.stat().st_size <= self.config.policy.limits.file_mb * 1024**2
                ):
                    files[name] = p.read_bytes()
            return self.record_run(result, phase, files), files

    def numeric(self, result: RunResult, files: dict[str, bytes], name: str) -> list[float]:
        try:
            return [
                float(v)
                for v in extract_values(
                    self.plan, name, result.stdout + "\n" + result.stderr, files
                )
            ]
        except (ValueError, TypeError):
            return []
        except TimeoutError:
            result.infra_error = "extractor regex timeout"
            return []

    def positive(
        self, result: RunResult, files: dict[str, bytes], count: int, predictions: bool = False
    ) -> bool:
        if (
            result.infra_error
            or result.timed_out
            or result.signal
            or result.output_limited
            or result.interaction_error
            or result.exit_code != 0
        ):
            return False
        values = self.numeric(result, files, "probabilities" if predictions else "sample_count")
        if not predictions and not values:
            extractor = self.plan.extractors.get("sample_count")
            if (
                extractor
                and extractor.kind == "regex"
                and extractor.pattern
                and "\\\\" in extractor.pattern
            ):
                corrected = extractor.pattern
                for token in "dDsSwWbB":
                    corrected = corrected.replace("\\\\" + token, "\\" + token)
                candidate = self.plan.model_copy(deep=True)
                candidate.extractors["sample_count"].pattern = corrected
                try:
                    observed = [
                        float(v)
                        for v in extract_values(
                            candidate, "sample_count", result.stdout + "\n" + result.stderr, files
                        )
                    ]
                except (ValueError, TimeoutError):
                    observed = []
                # Repair only after the independent valid input proves the expected count.
                if count in observed:
                    before = {k: v.model_dump() for k, v in self.plan.extractors.items()}
                    for item in self.plan.extractors.values():
                        if item.kind == "regex" and item.pattern:
                            for token in "dDsSwWbB":
                                item.pattern = item.pattern.replace("\\\\" + token, "\\" + token)
                    self.store.put(
                        "adapter_plan",
                        {
                            "plan": self.plan.model_dump(mode="json"),
                            "normalization": "double_escaped_regex",
                            "calibration_run": result.id,
                        },
                        self.submission,
                    )
                    self.store.audit(
                        "adapter.normalize_regex",
                        self.submission,
                        "system",
                        "valid teacher input proved sample count",
                        before,
                        {k: v.model_dump() for k, v in self.plan.extractors.items()},
                    )
                    values = observed
        if predictions:
            return len(values) == count and all(math.isfinite(v) and 0 <= v <= 1 for v in values)
        return count in values

    def calibrate(self) -> list[dict]:
        feedback = []
        valid_count = self.row_count(self.config.suite.calibration_asset)
        pred_count = self.row_count(self.config.suite.prediction_asset)
        for cap in ("load_dataset", "validate"):
            for candidate in self.plan.capabilities.get(cap, []):
                try:
                    result, files = self.execute(
                        candidate, self.config.suite.calibration_asset, f"calibrate:{cap}"
                    )
                except ValueError:
                    continue
                self.calibration_runs.append(result.id)
                feedback.append(
                    {
                        "capability": cap,
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "run_id": result.id,
                    }
                )
                if self.positive(result, files, valid_count):
                    self.calibrated[cap] = candidate
                    break
        model_candidates = [self.model_path] if self.model_path else []
        if self.plan.model_artifact:
            a = next(a for a in self.artifacts if a.alias == self.plan.model_artifact)
            shutil.copyfile(
                self.store.root / "extracted" / self.submission / a.relative_path,
                self.teacher / "submission_model.txt",
            )
            model_candidates.append("/teacher/submission_model.txt")
        for model in model_candidates:
            self.model_path = model
            for candidate in self.plan.capabilities.get("predict_batch", []):
                try:
                    result, files = self.execute(
                        candidate, self.config.suite.prediction_asset, "calibrate:predict_batch"
                    )
                except ValueError:
                    continue
                self.calibration_runs.append(result.id)
                feedback.append(
                    {
                        "capability": "predict_batch",
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "run_id": result.id,
                    }
                )
                if self.positive(result, files, pred_count, predictions=True):
                    self.calibrated["predict_batch"] = candidate
                    break
            if "predict_batch" in self.calibrated:
                break
        if "predict_batch" in self.calibrated:
            for candidate in self.plan.capabilities.get("save_model", []):
                try:
                    result, files = self.execute(
                        candidate, self.config.suite.calibration_asset, "calibrate:save_model"
                    )
                except ValueError:
                    continue
                self.calibration_runs.append(result.id)
                feedback.append(
                    {
                        "capability": "save_model",
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "run_id": result.id,
                    }
                )
                if files.get("out_model_path") and result.exit_code == 0 and not result.timed_out:
                    saved = self.teacher / "calibration_saved.txt"
                    saved.write_bytes(files["out_model_path"])
                    reload, outputs = self.execute(
                        self.calibrated["predict_batch"],
                        self.config.suite.prediction_asset,
                        "calibrate:load_saved_model",
                        "/teacher/calibration_saved.txt",
                    )
                    self.calibration_runs.append(reload.id)
                    if self.positive(reload, outputs, pred_count, predictions=True):
                        self.calibrated["save_model"] = candidate
                        menu_load = next(
                            (
                                a
                                for a in self.plan.capabilities.get("load_model", [])
                                if a.mode == "menu"
                            ),
                            None,
                        )
                        if menu_load:
                            self.calibrated["load_model"] = menu_load
                        break
            load = next(
                (a for a in self.plan.capabilities.get("load_model", []) if a.mode == "menu"), None
            )
            if load:
                values = {
                    "model_path": self.model_path,
                    "csv_path": f"/teacher/{self.config.suite.calibration_asset}",
                    "out_model_path": "/work/tmp/model.txt",
                    "out_predictions_path": "/work/tmp/predictions.csv",
                }
                for candidate in self.plan.capabilities.get("predict_without_model", []):
                    if candidate.mode != "menu" or "load_model" in candidate.requires:
                        continue
                    try:
                        result, files = self.execute(
                            candidate,
                            self.config.suite.calibration_asset,
                            "calibrate:prediction_menu_positive",
                            prefix=self.steps_for(load, values),
                        )
                    except ValueError:
                        continue
                    feedback.append(
                        {
                            "capability": "predict_without_model_positive",
                            "stdout": result.stdout,
                            "stderr": result.stderr,
                            "run_id": result.id,
                        }
                    )
                    self.calibration_runs.append(result.id)
                    probabilities = self.numeric(result, files, "probabilities") or self.numeric(
                        result, files, "menu_probabilities"
                    )
                    if (
                        result.exit_code == 0
                        and not any(
                            (
                                result.infra_error,
                                result.timed_out,
                                result.signal,
                                result.interaction_error,
                                result.output_limited,
                            )
                        )
                        and probabilities
                        and all(math.isfinite(v) and 0 <= v <= 1 for v in probabilities)
                    ):
                        self.calibrated["predict_without_model"] = candidate
                        break
        return feedback

    def row_count(self, asset: str) -> int:
        with (self.teacher / asset).open() as file:
            return sum(1 for _ in csv.DictReader(file))

    def trace_judgment(
        self, provider: Provider | None, result: RunResult, case, files: dict[str, bytes]
    ) -> tuple[Status, str, str]:
        if provider is None:
            return Status.REVIEW, "确定性信号不足，需要轨迹复核", "deterministic"
        payload = {
            "expectation": case.title,
            "expected_behavior": case.expected,
            "expected_count": case.expected_count,
            "acceptance_criteria": {
                "count": "读取的有效样本数必须等于 expected_count。",
                "reject": "拒绝非法输入，或跳过非法行并明确提示；非法行不能参与训练或评价。",
                "model_unavailable": "未加载模型时不输出预测数值，并明确提示模型不可用。"
                "错误提示可以写入 stdout 或 stderr，二者同等有效；"
                "菜单返回或正常退出（exit_code=0）不构成失败。",
            }.get(case.expected, "按冻结测试要求判断，证据不足用 REVIEW。"),
            "invalid_rows_policy": self.config.suite.invalid_rows_policy,
            "input": (self.teacher / case.asset).read_text()
            if case.asset and (self.teacher / case.asset).exists()
            else "不存在的路径",
            "stdout": result.stdout,
            "stderr": result.stderr,
            "output_files": {
                k: self.sanitize(v.decode("utf-8", errors="replace")) for k, v in files.items()
            },
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "probabilities": self.numeric(result, files, "probabilities"),
        }
        try:
            judgment = provider.complete(
                "oracle",
                "只按提供的 expected_behavior 与 acceptance_criteria 判定已校准程序。"
                "不得增加界面美观、友好程度、仅限 stdout 提示、特定措辞或退出码等额外评分要求。"
                "不得把非零退出码本身当成拒绝的充分证据。PASS/FAIL 必须引用输出原文；"
                "证据不足用 REVIEW。非法行可以拒绝整文件或跳过并明确提示，但不能参与训练或评价。",
                payload,
                TraceJudgment,
            )
        except LLMError:
            return Status.REVIEW, "轨迹判断服务不可用", "deterministic"
        transcript = result.stdout + "\n" + result.stderr
        if not judgment.excerpts or not all(
            excerpt and excerpt in transcript for excerpt in judgment.excerpts
        ):
            return Status.REVIEW, "轨迹判断引文无法回查", "llm_grounded"
        return Status(judgment.status), judgment.rationale, "llm_grounded"

    def test(self, provider: Provider | None) -> list[TestResult]:
        results = []
        for case in self.config.suite.cases:
            if case.expected == "roundtrip":
                results.append(self.roundtrip(case))
                continue
            action = self.calibrated.get(case.capability)
            if action is None:
                results.append(
                    TestResult(
                        id=case.id,
                        title=case.title,
                        status=Status.REVIEW,
                        attribution="adapter",
                        reason="能力没有通过正向校准",
                        tier=case.tier,
                    )
                )
                continue
            result, files = self.execute(
                action, case.asset or self.config.suite.calibration_asset, f"test:{case.id}"
            )
            refs = [f"evidence_{result.id}"]
            asset = self.teacher / (case.asset or "missing.csv")
            evidence = {
                "kind": "teacher_input",
                "path": f"teacher/{case.asset}",
                "strength": "direct",
                "hash": digest(asset.read_bytes()) if asset.exists() else digest("missing-path"),
                "test_id": case.id,
            }
            refs.append(self.store.put("evidence", evidence, self.submission))
            status, attribution, oracle, reason = (
                Status.REVIEW,
                "undetermined",
                "deterministic",
                "证据不足",
            )
            probabilities = self.numeric(result, files, "probabilities") or self.numeric(
                result, files, "menu_probabilities"
            )
            counts = self.numeric(result, files, "sample_count")
            try:
                error_values = extract_values(
                    self.plan, "errors", result.stdout + "\n" + result.stderr, files
                )
            except TimeoutError:
                error_values = []
                result.infra_error = "extractor regex timeout"
            if result.infra_error:
                status, attribution, reason = Status.INFRA_ERROR, "infra", result.infra_error
            elif result.interaction_error:
                status, attribution, reason = Status.REVIEW, "adapter", "交互步骤未完成"
            elif result.timed_out or result.signal or result.output_limited:
                status, attribution, reason = (
                    Status.FAIL,
                    "student",
                    "已校准程序超时、崩溃或持续刷屏",
                )
            elif case.expected == "count":
                status = Status.PASS if case.expected_count in counts else Status.FAIL
                attribution, reason = (
                    "student",
                    f"独立读取计数 {counts}，期望 {case.expected_count}",
                )
            elif case.expected == "model_unavailable":
                if probabilities:
                    status, attribution, reason = Status.FAIL, "student", "无模型状态仍输出预测数值"
                elif extract_values(
                    self.plan, "model_errors", result.stdout + "\n" + result.stderr, files
                ):
                    status, attribution, reason = (
                        Status.PASS,
                        "student",
                        "已校准预测入口报告模型不可用，未输出预测",
                    )
                else:
                    status, reason, oracle = self.trace_judgment(provider, result, case, files)
                    attribution = "student" if status != Status.REVIEW else "undetermined"
            elif case.expected == "reject":
                valid_rows = self.valid_rows(case.asset) if asset.exists() else 0
                accepted = (
                    any(count > valid_rows for count in counts) or len(probabilities) > valid_rows
                )
                if accepted:
                    status, attribution, reason = (
                        Status.FAIL,
                        "student",
                        "非法行被计入有效样本或产生预测",
                    )
                elif (
                    error_values
                    and result.exit_code is not None
                    and not probabilities
                    and (result.exit_code != 0 or not counts or max(counts) <= valid_rows)
                ):
                    status, attribution, reason = (
                        Status.PASS,
                        "student",
                        "明确报告输入错误，未观察到非法行被接受",
                    )
                else:
                    status, reason, oracle = self.trace_judgment(provider, result, case, files)
                    attribution = "student" if status != Status.REVIEW else "undetermined"
            results.append(
                TestResult(
                    id=case.id,
                    title=case.title,
                    status=status,
                    attribution=attribution,
                    oracle=oracle,
                    reason=reason,
                    evidence_refs=refs,
                    run_ids=[result.id],
                    observed={"counts": counts, "probabilities": probabilities},
                    tier=case.tier,
                )
            )
        return results

    def valid_rows(self, asset: str) -> int:
        count = 0
        with (self.teacher / asset).open() as file:
            for row in csv.DictReader(file):
                try:
                    values = [
                        float(row[k])
                        for k in (
                            "file_size",
                            "string_count",
                            "entropy",
                            "byte_00_ratio",
                            "byte_ff_ratio",
                            "label",
                        )
                    ]
                    if (
                        all(math.isfinite(v) for v in values)
                        and values[0] >= 0
                        and values[1] >= 0
                        and 0 <= values[3] <= 1
                        and 0 <= values[4] <= 1
                        and values[5] in {0, 1}
                    ):
                        count += 1
                except (ValueError, TypeError, KeyError):
                    pass
        return count

    def roundtrip(self, case) -> TestResult:
        prediction, save = self.calibrated.get("predict_batch"), self.calibrated.get("save_model")
        if prediction is None or save is None:
            return TestResult(
                id=case.id,
                title=case.title,
                status=Status.REVIEW,
                attribution="adapter",
                reason="保存或预测能力未校准",
                tier=case.tier,
            )
        runs = []
        before, first = self.execute(prediction, case.asset, "test:CORE-08:before")
        runs.append(before)
        saving, saved = self.execute(save, self.config.suite.calibration_asset, "test:CORE-08:save")
        runs.append(saving)
        if not saved.get("out_model_path"):
            return TestResult(
                id=case.id,
                title=case.title,
                status=Status.FAIL,
                attribution="student",
                reason="已校准保存路径没有生成模型",
                run_ids=[r.id for r in runs],
                evidence_refs=[f"evidence_{r.id}" for r in runs],
            )
        (self.teacher / "roundtrip.txt").write_bytes(saved["out_model_path"])
        after, second = self.execute(
            prediction, case.asset, "test:CORE-08:after", "/teacher/roundtrip.txt"
        )
        runs.append(after)
        p1, p2 = (
            self.numeric(before, first, "probabilities"),
            self.numeric(after, second, "probabilities"),
        )
        labels1, labels2 = (
            self.numeric(before, first, "labels"),
            self.numeric(after, second, "labels"),
        )
        count = self.row_count(case.asset)
        infra = any(r.infra_error for r in runs)
        valid = all(
            not (r.timed_out or r.signal or r.interaction_error or r.output_limited)
            and r.exit_code == 0
            for r in runs
        )
        complete = len(p1) == len(p2) == len(labels1) == len(labels2) == count and all(
            math.isfinite(v) and 0 <= v <= 1 for v in p1 + p2
        )
        match = (
            complete
            and max(abs(a - b) for a, b in zip(p1, p2, strict=True))
            <= self.config.suite.probability_abs
            and labels1 == labels2
        )
        status = (
            Status.INFRA_ERROR
            if infra
            else Status.REVIEW
            if not complete
            else Status.PASS
            if valid and match
            else Status.FAIL
        )
        return TestResult(
            id=case.id,
            title=case.title,
            status=status,
            attribution="infra"
            if infra
            else "undetermined"
            if status == Status.REVIEW
            else "student",
            reason="系统独立保存并启动新进程，在不同取值范围的数据集上比较概率和标签",
            run_ids=[r.id for r in runs],
            evidence_refs=[f"evidence_{r.id}" for r in runs],
            observed={
                "p_before": p1,
                "p_after": p2,
                "labels_before": labels1,
                "labels_after": labels2,
                "tolerance": self.config.suite.probability_abs,
            },
            tier=case.tier,
        )
