import time

import pytest

from grader.domain import AdapterPlan, Extractor
from grader.testing import extract_values


def test_regex_execution_is_time_bounded():
    plan = AdapterPlan(
        targets=[], capabilities={}, extractors={"count": Extractor(pattern=r"(a|aa)+$")}
    )
    start = time.monotonic()
    with pytest.raises(TimeoutError):
        extract_values(plan, "count", "a" * 10000 + "!", {})
    assert time.monotonic() - start < 1


def test_csv_prediction_extractor_ignores_menu_and_echo():
    plan = AdapterPlan(
        targets=[],
        capabilities={},
        extractors={"probabilities": Extractor(kind="csv", path="stdout", column="probability")},
    )
    assert extract_values(
        plan,
        "probabilities",
        "choice> 5\nindex,probability,pred_label\n1,0.4,0\n2,0.8,1\n\nmenu again",
        {},
    ) == ["0.4", "0.8"]


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_anchored_regex_reads_prediction_rows_from_cli_and_pty(newline):
    plan = AdapterPlan(
        targets=[],
        capabilities={},
        extractors={"probabilities": Extractor(pattern=r"^\d+,\d+,([\d.]+),\d+$")},
    )
    transcript = newline.join(
        [
            "menu and table header",
            "1,0,0.4,0",
            "2,1,0.8,1",
            "next menu",
        ]
    )
    assert extract_values(plan, "probabilities", transcript, {}) == ["0.4", "0.8"]


def test_regex_repair_requires_observed_calibration_count(course, tmp_path):
    from conftest import synthetic

    from grader.domain import Limits, RunResult
    from grader.testing import Executor

    store, _, config = course
    _, submission, artifacts, plan = synthetic(tmp_path, course)
    plan.extractors["sample_count"].pattern = r"N=(\\d+)"
    executor = Executor(store, submission, config, artifacts, plan, None)
    try:
        result = RunResult(
            id="calibration_test",
            argv=["/work/program"],
            exit_code=0,
            duration=0,
            limits=Limits(),
            stdout="N=5",
        )
        assert not executor.positive(result, {}, 4)
        assert plan.extractors["sample_count"].pattern == r"N=(\\d+)"
        result.stdout = "N=4"
        assert executor.positive(result, {}, 4)
        assert plan.extractors["sample_count"].pattern == r"N=(\d+)"
        assert (
            store.list("audit_event", submission)[-1]["data"]["action"] == "adapter.normalize_regex"
        )
    finally:
        executor.close()
