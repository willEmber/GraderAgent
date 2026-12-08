from __future__ import annotations

import shutil
from pathlib import Path

from grader.domain import AdapterPlan, Artifact, Status, TestResult, digest
from grader.sandbox import BwrapBackend, RunSpec, SandboxError
from grader.store import Store
from grader.task_config import PublishedTask, integer_sequence
from grader.tasks import case_text
from grader.testing import Executor


def outputs_match(comparator: str, expected: str, actual: str) -> bool:
    if comparator == "integer_sequence":
        try:
            return integer_sequence(actual) == integer_sequence(expected)
        except ValueError:
            return False
    return actual.replace("\r\n", "\n").replace("\r", "\n") == expected.replace(
        "\r\n", "\n"
    ).replace("\r", "\n")


def run_stdio(
    store: Store,
    submission: str,
    config: PublishedTask,
    artifacts: list[Artifact],
    plan: AdapterPlan,
    assets_root: Path,
) -> dict:
    def unavailable(reason, flag, attribution="upstream", refs=()):
        status = Status.INFRA_ERROR if attribution == "infra" else Status.NOT_RUN
        return {
            "tests": [
                TestResult(
                    id=c.id,
                    title=c.title or c.id,
                    status=status,
                    attribution=attribution,
                    reason=reason,
                    tier=c.tier,
                    evidence_refs=list(refs),
                ).model_dump(mode="json")
                for c in config.suite.cases
            ],
            "flags": [flag],
            "retryable": attribution == "infra",
        }

    if len(plan.targets) != 1:
        return unavailable(
            "发现多个 C 程序入口，请教师选择" if plan.targets else "没有可编译的 C 程序入口",
            "AMBIGUOUS_ENTRY" if plan.targets else "MISSING_SOURCE",
        )
    executor = None
    try:
        backend = BwrapBackend()
        executor = Executor(store, submission, config, artifacts, plan, backend)
        built, flag = executor.build()
        if not built:
            refs = [
                f"evidence_{r['id']}"
                for r in store.list("run_attempt", submission)
                if r["data"]["phase"] == "build"
            ]
            return unavailable(
                "构建环境暂不可用" if flag == "INFRA_ERROR" else "无法完成构建，请查看编译记录",
                flag or "BUILD_FAILED",
                "infra" if flag == "INFRA_ERROR" else "upstream",
                refs[-1:],
            )
        assets = {name: (assets_root / name).read_bytes() for name in config.assets}
        tests = []
        for index, case in enumerate(config.suite.cases):
            stdin, expected = case_text(case, assets)
            work = executor.root / f"test-{index}"
            work.mkdir()
            shutil.copyfile(executor.build_dir / "program", work / "program")
            (work / "program").chmod(0o500)
            try:
                result = backend.run(
                    RunSpec(
                        ["/work/program"],
                        work,
                        executor.teacher,
                        config.policy.limits,
                        stdin=stdin.encode("utf-8"),
                    )
                )
            except (SandboxError, OSError):
                tests.append(
                    TestResult(
                        id=case.id,
                        title=case.title or case.id,
                        tier=case.tier,
                        status=Status.INFRA_ERROR,
                        attribution="infra",
                        reason="执行环境暂不可用",
                    )
                )
                continue
            recorded = executor.record_run(result, f"test:{case.id}")
            if result.infra_error:
                status, attribution, reason = Status.INFRA_ERROR, "infra", "执行环境暂不可用"
            elif result.timed_out or result.output_limited:
                status, attribution, reason = (
                    Status.REVIEW,
                    "undetermined",
                    "程序超出运行限制，待复核",
                )
            elif result.exit_code != 0:
                status, attribution, reason = Status.FAIL, "student", "程序未正常退出"
            elif outputs_match(config.suite.comparator, expected, result.stdout):
                status, attribution, reason = Status.PASS, "student", "输出符合预期"
            else:
                status, attribution, reason = Status.FAIL, "student", "输出与预期不一致"
            tests.append(
                TestResult(
                    id=case.id,
                    title=case.title or case.id,
                    tier=case.tier,
                    status=status,
                    attribution=attribution,
                    reason=reason,
                    evidence_refs=[f"evidence_{recorded.id}"],
                    run_ids=[recorded.id],
                    observed={
                        "stdin_hash": digest(stdin.encode()),
                        "expected_hash": digest(expected.encode()),
                        "expected_excerpt": executor.sanitize(expected[:300]),
                        "stdout_excerpt": recorded.stdout[:300],
                    },
                )
            )
        infra = any(t.status == Status.INFRA_ERROR for t in tests)
        return {
            "tests": [t.model_dump(mode="json") for t in tests],
            "flags": ["INFRA_ERROR"] if infra else [],
            "retryable": infra,
        }
    except (SandboxError, OSError):
        return unavailable("执行环境暂不可用", "INFRA_ERROR", "infra")
    finally:
        if executor:
            executor.close()
