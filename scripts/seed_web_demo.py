"""Build workspace/web-demo for front-end development. No live LLM, nothing here is a real grade.

Real samples replay the recorded adapter plans from check_samples.py and leave document
criteria unresolved. Synthetic variants additionally get clearly labelled fixture findings so
the UI has scored, partially scored and blocked submissions to render.
"""

import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from check_samples import recorded_plan  # noqa: E402
from conftest import synthetic  # noqa: E402

from grader.config import freeze, frozen  # noqa: E402
from grader.domain import TraceJudgment  # noqa: E402
from grader.exporter import draft_report  # noqa: E402
from grader.indexer import index_submission  # noqa: E402
from grader.llm import LLMError, ReplayProvider  # noqa: E402
from grader.pipeline import Pipeline, create_batch  # noqa: E402
from grader.reviewer import approve, set_score  # noqa: E402
from grader.store import Store  # noqa: E402

VARIANTS = ["cli", "menu", "multi", "invalid", "broken", "obscure"]
LEVELS = ["full", "full", "mostly", "mostly", "partial", "insufficient_evidence"]
NOTE = "【演示夹具，非真实审查结论】"


class FixtureProvider:
    """Deterministic stand-in for the review model; every rationale is labelled as a fixture."""

    model = "demo-fixture-v1"

    def __init__(self, plan, seed: str):
        self.plan, self.seed = plan, seed

    def complete(self, stage, system, payload, schema):
        if stage == "interpret":
            return schema.model_validate(self.plan.model_dump(mode="json"))
        if stage == "oracle":
            return schema.model_validate(
                TraceJudgment(
                    status="PASS", rationale=NOTE, excerpts=["ERROR model unavailable"]
                ).model_dump()
            )
        if stage != "review":
            raise LLMError(f"no fixture response for {stage}")
        findings = []
        for criterion in payload["criteria"]:
            pick = hashlib.sha256(f"{self.seed}:{criterion['id']}".encode()).digest()[0]
            level = LEVELS[pick % len(LEVELS)]
            artifact = next(
                (a for a in payload["artifacts"] if a["role"] in criterion["roles"] and a["lines"]),
                None,
            )
            if artifact is None or level == "insufficient_evidence":
                continue
            line = next(x for x in artifact["lines"] if x["text"].strip())
            findings.append(
                {
                    "criterion_id": criterion["id"],
                    "level": level,
                    "rationale": f"{NOTE}档位由夹具按固定规则生成，仅用于界面开发。",
                    "citations": [
                        {
                            "artifact": artifact["artifact"],
                            "start_line": line["n"],
                            "end_line": line["n"],
                            "excerpt": line["text"],
                        }
                    ],
                    "checked_artifacts": [a["artifact"] for a in payload["artifacts"]],
                }
            )
        return schema.model_validate({"findings": findings})


def main():
    root = Path("workspace/web-demo")
    if root.exists():
        for path in root.rglob("*"):
            if not path.is_symlink():
                path.chmod(0o700)
        shutil.rmtree(root)
    store = Store(root)
    assignment = freeze(store, Path("configs/course"))
    with tempfile.TemporaryDirectory(prefix="grader-demo-") as tmp:
        tmp = Path(tmp)
        # A scratch store yields the synthetic sources and their recorded plans; artifact
        # aliases depend only on sorted paths, so the plans stay valid in the demo store.
        scratch = Store(tmp / "scratch")
        scratch_assignment = freeze(scratch, Path("configs/course"))
        course = (scratch, scratch_assignment, frozen(scratch, scratch_assignment))
        plans, sources = {}, []
        for variant in VARIANTS:
            (tmp / variant).mkdir()
            _, _, _, plans[variant] = synthetic(tmp / variant, course, variant)
            sources.append(next(p for p in (tmp / variant).iterdir() if p.is_dir()))
        samples = [Path("学生1_小型恶意代码识别器"), Path("学生2_实验报告和数据")]
        batch = create_batch(store, assignment, [*samples, *sources])
        ids = store.get("batch", batch)["data"]["submission_ids"]
        for n, submission in enumerate(ids):
            if n < len(samples):
                artifacts, _ = index_submission(store, submission)
                provider = ReplayProvider(
                    {
                        "interpret": recorded_plan(artifacts).model_dump(mode="json"),
                        "review": {"findings": []},
                    }
                )
            else:
                variant = VARIANTS[n - len(samples)]
                provider = FixtureProvider(plans[variant], variant)
            output = Pipeline(store, provider).run_batch(batch, only=submission)[0]
            draft_report(store, submission)
            print(output["group_alias"], output["status"], output.get("flags"), flush=True)
    # One synthetic submission is fully reviewed so the approved state is visible.
    target = ids[len(samples)]
    for score in store.get("submission", target)["data"]["scores"]:
        if score["suggested_score"] is None:
            set_score(
                store,
                target,
                score["id"],
                round(score["max_score"] * 0.8, 1),
                "DEMO_ONLY_REVIEWER",
                "演示占位值，非正式成绩",
            )
    approve(store, target, "DEMO_ONLY_REVIEWER")
    print("batch", batch)


if __name__ == "__main__":
    main()
