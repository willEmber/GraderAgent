"""Reproducible real-sample sandbox regression with explicit recorded adapter fixtures.

These sample-specific interfaces live only in this regression script, never in the grader.
No LLM scores or document findings are fabricated. The default CLI remains live LLM-driven.
"""

from pathlib import Path

from grader.config import freeze
from grader.domain import Action, AdapterPlan, BuildTarget, Citation, Extractor, InputStep
from grader.exporter import draft_report
from grader.indexer import index_submission
from grader.llm import ReplayProvider
from grader.pipeline import Pipeline, create_batch
from grader.store import Store


def recorded_plan(artifacts):
    source = next(
        a
        for a in artifacts
        if a.role == "source"
        and "int main(int argc" in (a.text or "")
        and ("--evaluate" in a.text or "--eval" in a.text)
    )
    first = "--evaluate" in source.text

    def cite(fragment):
        index = source.text.index(fragment)
        line = source.text[:index].count("\n") + 1
        return Citation(
            artifact=source.alias,
            start_line=line,
            end_line=line + fragment.count("\n"),
            excerpt=fragment,
        )

    def menu(sends, fragment, requires=None):
        return Action(
            mode="menu",
            steps=[InputStep(send=s) for s in sends],
            requires=requires or [],
            citations=[cite(fragment)],
        )

    def cli(argv, fragment):
        return Action(mode="cli", argv=argv, citations=[cite(fragment)])

    load = menu(["1", "{csv_path}"], "case 1:")
    validate = (
        cli(["--evaluate", "{model_path}", "{csv_path}"], '"--evaluate"')
        if first
        else cli(["--validate", "{csv_path}"], '"--validate"')
    )
    predict = (
        cli(["--predict", "{model_path}", "{csv_path}"], '"--predict"')
        if first
        else cli(["--eval", "{csv_path}", "{model_path}", "{out_predictions_path}"], '"--eval"')
    )
    caps = {
        "load_dataset": [load],
        "validate": [validate],
        "predict_batch": [predict],
        "load_model": [menu(["3", "{model_path}"], "case 3:")],
        "save_model": [
            menu(
                ["7" if first else "6", "{out_model_path}"],
                "case 7:" if first else "case 6:",
                ["load_model"],
            )
        ],
        "predict_without_model": [
            menu(["1", "{csv_path}", "5" if first else "4"], "case 5:" if first else "case 4:")
        ],
        "quit": [menu(["0"], "if (action == 0) break;")],
    }
    count = (
        r"(?:DATASET[^\r\n]*?|METRICS[^\r\n]*?)count=(\d+)"
        if first
        else r"(?:已加载样本数: |ACCEPT: |SAMPLES=)(\d+)"
    )
    extractors = {
        "sample_count": Extractor(pattern=count),
        "probabilities": Extractor(
            kind="csv", path="stdout" if first else "{out_predictions_path}", column="probability"
        ),
        "labels": Extractor(
            kind="csv", path="stdout" if first else "{out_predictions_path}", column="pred_label"
        ),
        "model_errors": Extractor(pattern=r"(model unavailable|请先加载数据与模型，再执行预测。)"),
        "errors": Extractor(
            pattern=r"(ERROR[^\r\n]+)"
            if first
            else r"((?:REJECT:|读取失败:|数据加载失败:)[^\r\n]+)"
        ),
    }
    if not first:
        extractors["menu_probabilities"] = Extractor(pattern=r"概率=([0-9.eE+-]+)")
    return AdapterPlan(
        targets=[
            BuildTarget(
                id="sample_main", sources=[source.alias], citations=[cite("int main(int argc")]
            )
        ],
        capabilities=caps,
        extractors=extractors,
    )


def main():
    store = Store(Path("workspace/sample-regression"))
    assignment = freeze(store, Path("configs/course"))
    batch = create_batch(
        store, assignment, [Path("学生1_小型恶意代码识别器"), Path("学生2_实验报告和数据")]
    )
    for submission in store.get("batch", batch)["data"]["submission_ids"]:
        artifacts, _ = index_submission(store, submission)
        plan = recorded_plan(artifacts)
        provider = ReplayProvider(
            {"interpret": plan.model_dump(mode="json"), "review": {"findings": []}}
        )
        output = Pipeline(store, provider).run_submission(submission)
        print(output["group_alias"], [(t["id"], t["status"]) for t in output["tests"]], flush=True)
        print("report", draft_report(store, submission), flush=True)
        assert all(t["status"] == "PASS" for t in output["tests"]), output["tests"]
    print(
        "Real samples: 16 independent core tests passed; document scores intentionally unresolved."
    )


if __name__ == "__main__":
    main()
