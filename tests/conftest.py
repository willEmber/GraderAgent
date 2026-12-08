from pathlib import Path

import pytest

from grader.config import freeze, frozen, init_config
from grader.domain import Action, AdapterPlan, BuildTarget, Citation, Extractor, InputStep
from grader.indexer import index_submission
from grader.pipeline import create_batch
from grader.sandbox import BwrapBackend, SandboxError
from grader.store import Store


@pytest.fixture
def course(tmp_path):
    directory = tmp_path / "configs"
    init_config(directory)
    store = Store(tmp_path / "workspace")
    assignment = freeze(store, directory)
    return store, assignment, frozen(store, assignment)


def synthetic(tmp_path, course, variant="cli"):
    store, assignment, config = course
    source = tmp_path / ("结构不同的工程_" + variant)
    (source / "code").mkdir(parents=True)
    original = Path("fixtures/synthetic/engine.c").read_text()
    prefix = (
        "#define MENU_ONLY\n"
        if variant == "menu"
        else "#define BAD_VALIDATION\n"
        if variant == "invalid"
        else ""
    )
    text = prefix + original
    if variant == "multi":
        text = '#include "another_name.h"\n' + text
        text = text.replace(
            "int main(int argc,char **argv) {",
            "int main(int argc,char **argv) {\n    if (unusual_helper() < 0) return 1;",
        )
        (source / "headers").mkdir()
        (source / "modules").mkdir()
        (source / "headers" / "another_name.h").write_text("int unusual_helper(void);\n")
        (source / "modules" / "unusual_helper.c").write_text(
            '#include "another_name.h"\nint unusual_helper(void) { return 0; }\n'
        )
    if variant == "broken":
        text += "\nthis is not valid C;\n"
    if variant == "obscure":
        text = "void obscure_entry(void) {}\n"
    (source / "code" / "different_name.c").write_text(text)
    (source / "实验报告.md").write_text(
        "# 实验报告\n姓名：测试甲\n学号：2026123456\n我们记录了复现、定位、修正与回归测试。\n"
    )
    (source / "AI交互.md").write_text("# AI 交互记录\n需求、实现、调试三类交互及采纳理由。\n")
    (source / "Makefile").write_text("all:\n\ttouch /tmp/grader-should-never-execute-makefile\n")
    batch = create_batch(store, assignment, [source])
    submission = store.get("batch", batch)["data"]["submission_ids"][0]
    artifacts, _ = index_submission(store, submission)
    c = next(a for a in artifacts if a.alias.endswith(".c"))

    def quote(fragment):
        index = c.text.index(fragment)
        line = c.text[:index].count("\n") + 1
        return Citation(artifact=c.alias, start_line=line, end_line=line, excerpt=fragment)

    cite = quote("int main") if variant != "obscure" else quote("void obscure_entry")
    capabilities = {}
    if variant != "obscure":
        if variant != "menu":
            read = Action(mode="cli", argv=["read", "{csv_path}"], citations=[quote('"read"')])
            predict = Action(
                mode="cli",
                argv=["infer", "{model_path}", "{csv_path}"],
                citations=[quote('"infer"')],
            )
        else:
            read = Action(
                mode="menu",
                steps=[InputStep(send="R"), InputStep(send="{csv_path}")],
                citations=[quote("command[0]=='R'")],
            )
            predict = Action(
                mode="menu",
                requires=["load_model", "load_dataset"],
                steps=[InputStep(send="P")],
                citations=[quote("command[0]=='P'")],
            )
        capabilities = {
            "load_dataset": [read],
            "validate": [read],
            "predict_batch": [predict],
            "load_model": [
                Action(
                    mode="menu",
                    steps=[InputStep(send="L"), InputStep(send="{model_path}")],
                    citations=[quote("command[0]=='L'")],
                )
            ],
            "save_model": [
                Action(
                    mode="menu",
                    requires=["load_model"],
                    steps=[InputStep(send="S"), InputStep(send="{out_model_path}")],
                    citations=[quote("command[0]=='S'")],
                )
            ],
            "predict_without_model": [
                Action(
                    mode="menu",
                    steps=[InputStep(send="R"), InputStep(send="{csv_path}"), InputStep(send="P")],
                    citations=[quote("command[0]=='P'")],
                )
            ],
            "quit": [
                Action(
                    mode="menu", steps=[InputStep(send="X")], citations=[quote("command[0]=='X'")]
                )
            ],
        }
    plan = AdapterPlan(
        targets=[
            BuildTarget(
                id="different_program",
                sources=[
                    c.alias,
                    *(a.alias for a in artifacts if a.alias != c.alias and a.alias.endswith(".c")),
                ],
                citations=[cite],
            )
        ],
        capabilities=capabilities,
        extractors={
            "sample_count": Extractor(pattern=r"N=(\d+)"),
            "probabilities": Extractor(kind="csv", path="stdout", column="probability"),
            "labels": Extractor(kind="csv", path="stdout", column="label"),
            "errors": Extractor(pattern=r"(ERROR [^\r\n]+)"),
        },
    )
    return batch, submission, artifacts, plan


@pytest.fixture
def sandbox_available(tmp_path):
    try:
        result = BwrapBackend().probe(tmp_path, tmp_path)
    except (SandboxError, OSError) as exc:
        pytest.skip(f"bubblewrap is unavailable: {type(exc).__name__}")
    if result.infra_error or result.exit_code != 0:
        pytest.skip("bubblewrap namespace unavailable under current runner permissions")
