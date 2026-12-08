from __future__ import annotations

import csv
import io
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from docx import Document
from fastapi.testclient import TestClient
from pypdf import PdfWriter

from grader.api import create_app
from grader.domain import Status
from grader.domain import TestResult as CaseResult
from grader.llm import ReplayProvider
from grader.migration import inspect_workspace, migrate_workspace
from grader.pipeline import Pipeline, create_batch
from grader.reviewer import delete_submission
from grader.scoring import score_task
from grader.store import Store
from grader.tasks import add_task, freeze_task, inspect_draft, save_draft, template

ACCOUNT = ("teacher", "example-password")


def report_config():
    data = template("materials", "实验记录")
    data["instructions"] = "描述实验条件与测量结果，并回答现场提问。"
    data["rubric"]["max_points"] = 20
    data["rubric"]["categories"][0]["items"][0]["criteria"][0]["levels"].insert(
        1, {"id": "measurements_only", "points": 6, "description": "记录了测量值"}
    )
    data["rubric"]["categories"].append(
        {
            "id": "discussion",
            "title": "交流",
            "items": [
                {
                    "id": "talk",
                    "title": "现场交流",
                    "criteria": [
                        {"id": "oral", "title": "回答追问", "source": "teacher_only", "points": 10},
                    ],
                }
            ],
        }
    )
    return data


def replay(level: str = "measurements_only", *, excerpt: str = "测量值是 12.4。"):
    return ReplayProvider(
        {
            "review": {
                "findings": [
                    {
                        "criterion_id": "analysis",
                        "level": level,
                        "rationale": "记录了数值。",
                        "citations": [
                            {
                                "artifact": "A0001.md",
                                "start_line": 1,
                                "end_line": 1,
                                "excerpt": excerpt,
                            }
                        ],
                        "checked_artifacts": ["A0001.md"],
                    }
                ]
            }
        }
    )


def authorized(client):
    response = client.post(
        "/api/v1/login", json=dict(zip(("username", "password"), ACCOUNT, strict=True))
    )
    client.headers["Authorization"] = "Bearer " + response.json()["token"]


def publish(store, payload):
    draft = add_task(store, payload["title"], "teacher")
    id = draft["task_id"]
    draft = save_draft(store, id, draft["revision"], "teacher", payload=payload)
    return id, draft["revision"], freeze_task(store, id, draft["revision"], "teacher")


def test_web_authoring_and_versioned_document_grades(tmp_path):
    store = Store(tmp_path / "workspace")
    app = create_app(store, ACCOUNT, tmp_path / "no_default")
    with TestClient(app) as client:
        authorized(client)
        task = client.post(
            "/api/v1/tasks", json={"title": "实验记录", "template_id": "materials"}
        ).json()
        base = f"/api/v1/tasks/{task['task_id']}"
        invalid = client.post(f"{base}/versions", json={"expected_revision": task["revision"]})
        assert (
            invalid.status_code == 422
            and invalid.json()["errors"][0]["field_path"] == "instructions"
        )
        saved = client.put(
            f"{base}/draft", json={"expected_revision": 1, "payload": report_config()}
        )
        assert saved.json()["revision"] == 2
        assert (
            client.put(f"{base}/draft", json={"expected_revision": 1, "payload": {}}).status_code
            == 409
        )
        data = {"expected_revision": 2}
        assert client.post(f"{base}/draft/validate", json=data).json()["valid"]
        version = client.post(f"{base}/versions", json=data).json()
        assert version["version"] == "v1" and version["max_points"] == 20
        assert client.post(f"{base}/versions", json=data).json() == version
        b = client.post(
            f"{base}/batches", json={"version_id": version["id"], "name": "一班"}
        ).json()
        b2 = client.post(
            f"{base}/batches", json={"version_id": version["id"], "name": "二班"}
        ).json()
        bb = f"/api/v1/batches/{b['id']}"
        files = {"files": ("报告.md", "测量值是 12.4。\n".encode())}
        options = {"metadata": json.dumps([{"upload_key": "upload_1", "owner_key": "student1"}])}
        one = client.post(f"{bb}/submissions", files=files, data=options).json()
        submission = one["outcomes"][0]["id"]
        duplicate = client.post(f"{bb}/submissions", files=files, data=options).json()
        assert duplicate["outcomes"] == [{"outcome": "duplicate", "id": submission}]
        conflict = client.post(
            f"{bb}/submissions", files={"files": ("报告.md", "其他测量值".encode())}, data=options
        )
        assert conflict.json()["outcomes"][0]["outcome"] == "rejected"
        other = client.post(
            f"/api/v1/batches/{b2['id']}/submissions", files=files, data=options
        ).json()
        assert other["outcomes"][0]["id"] != submission
        assert (
            client.post(
                "/api/v1/homework/upload", files=files, data={"actor": "teacher"}
            ).status_code
            == 409
        )
        scored = Pipeline(store, replay()).run_submission(submission)
        assert scored["pending_max_points"] == 10 and scored["scores"][0]["resolved_points"] == 6
        assert scored["findings"][0]["level"] == "measurements_only"
        assert scored["proposed_total"] is None and not scored["flags"]
        assert {r["data"]["stage"] for r in store.list("stage_run", submission)} == {
            "index",
            "review",
            "score",
        }
        assert client.get("/api/v1/overview").json()["average_total"] is None
        assert client.get(f"/api/v1/overview?batch_id={b['id']}").json()["average_total"] == 6
        dest = f"/api/v1/submissions/{submission}"
        official = {"actor": "alias", "format": "csv", "purpose": "official"}
        blocked = client.post(f"{bb}/export", json=official)
        assert blocked.status_code == 409 and blocked.json()["affected_ids"] == [submission]
        manual = {
            "points": 7.25,
            "reason": "已现场确认",
            "expected_result_revision": scored["result_revision"],
        }
        applied = client.put(f"{dest}/criteria/oral/score", json=manual)
        assert applied.json()["proposed_total"] == 13.25
        assert client.put(f"{dest}/criteria/oral/score", json=manual).status_code == 409
        assert (
            client.post(f"{dest}/approve", json={"actor": "spoof"}).json()["reviewer"] == "teacher"
        )
        exported = client.post(f"{bb}/export", json=official).json()
        assert exported == client.post(f"{bb}/export", json=official).json()
        export_id = exported[0]["export_id"]
        download = f"{bb}/exports/{export_id}/grades.csv"
        result = next(csv.DictReader(io.StringIO(client.get(download).text.lstrip("\ufeff"))))
        assert result["final_score"] == "13.25" and result["max_points"] == "20.0"
        draft_payload = report_config()
        draft_payload["instructions"] += "加一段误差解释。"
        client.put(f"{base}/draft", json={"expected_revision": 2, "payload": draft_payload})
        new = client.post(f"{base}/versions", json={"expected_revision": 3}).json()
        assert new["version"] == "v2" and new["config_hash"] != version["config_hash"]
        repeated = client.post(
            f"{base}/batches",
            json={
                "version_id": new["id"],
                "name": "一班重评",
                "source_batch_id": b["id"],
            },
        ).json()
        assert repeated["submissions"][0]["status"] == "IMPORTED"
        assert repeated["submissions"][0]["id"] != submission
        assert client.get(dest).json()["proposed_total"] == 13.25
        client.post(f"{dest}/return", json={"actor": "teacher", "reason": "补核"})
        assert client.get(download).status_code == 409
        assert client.get(f"/api/v1/batches/{b2['id']}/grades").json()["stats"]["ranked"] == 0


def test_previews_are_isolated_and_material_evidence_is_verified(tmp_path):
    store = Store(tmp_path / "workspace")
    with TestClient(create_app(store, ACCOUNT, tmp_path / "no_default")) as client:
        authorized(client)
        id, revision, version = publish(store, report_config())
        sample = tmp_path / "报告.md"
        sample.write_text("测量值是 12.4。\n", encoding="utf-8")
        response = client.post(
            f"/api/v1/tasks/{id}/previews",
            data={"expected_revision": revision, "offline": True},
            files={"file": (sample.name, sample.read_bytes())},
        )
        assert response.status_code == 202
        for _ in range(100):
            preview = client.get(f"/api/v1/previews/{response.json()['id']}").json()
            if preview.get("result"):
                break
            time.sleep(0.05)
        assert preview["result"]["pending_max_points"] == 20
        assert not store.list("submission") and not store.list("batch")
        batch = create_batch(store, version["id"], [sample])
        id = store.get("batch", batch)["data"]["submission_ids"][0]
        output = Pipeline(store, replay(excerpt="捏造的引文")).run_submission(id)
        assert output["findings"][0]["level"] == "insufficient_evidence"
        assert output["pending_max_points"] == 20


def test_document_formats_and_a_maximum_above_100(tmp_path):
    store = Store(tmp_path / "workspace")
    payload = report_config()
    item = payload["rubric"]["categories"][1]["items"][0]["criteria"][0]
    item["points"] = 110
    payload["rubric"]["max_points"] = 120
    _, _, version = publish(store, payload)
    document = Document()
    document.add_paragraph("测量值是 12.4。")
    found = tmp_path / "report.docx"
    document.save(found)
    scanning = tmp_path / "paper.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.write(scanning)
    batch = create_batch(store, version["id"], [found, scanning])
    with TestClient(create_app(store, ACCOUNT, tmp_path / "empty")) as client:
        authorized(client)
        sub, scanned = store.get("batch", batch)["data"]["submission_ids"]
        result = Pipeline(store, None).run_submission(sub)
        Pipeline(store, None).run_submission(scanned)
        assert client.get(f"/api/v1/submissions/{sub}/artifacts").json()[0]["lines"] == 1
        assert "MISSING_MATERIAL" in client.get(f"/api/v1/submissions/{scanned}").json()["flags"]
        for i, points in enumerate([10, 110]):
            response = client.put(
                f"/api/v1/submissions/{sub}/criteria/{['analysis', 'oral'][i]}/score",
                json={
                    "points": points,
                    "reason": "核实",
                    "expected_result_revision": result["result_revision"] + i,
                },
            )
            assert response.is_success
        assert response.json()["proposed_total"] == 120
        assert (
            client.post(
                f"/api/v1/submissions/{sub}/personal",
                json={
                    "actor": "teacher",
                    "student_alias": "one",
                    "adjustment": 1,
                    "reason": "超上限",
                },
            ).status_code
            == 409
        )


def test_one_effective_submission_per_owner_and_multiple_retry_keys(tmp_path):
    store = Store(tmp_path / "workspace")
    _, _, version = publish(store, report_config())
    batch = create_batch(store, version["id"], [])
    base = f"/api/v1/batches/{batch}"
    with TestClient(create_app(store, ACCOUNT, tmp_path / "no_default")) as client:
        authorized(client)

        def send(key, text):
            return client.post(
                f"{base}/submissions",
                data={"metadata": json.dumps([{"upload_key": key, "owner_key": "one"}])},
                files={"files": ("样例.md", text.encode())},
            ).json()["outcomes"][0]

        first = send("a", "版本一")["id"]
        assert send("duplicate", "版本一") == {"outcome": "duplicate", "id": first}
        assert send("duplicate", "版本二")["outcome"] == "rejected"
        second = send("b", "版本二")["id"]
        assert second != first
        assert [r["id"] for r in client.get(f"{base}/grades").json()["rows"]] == [first]
        assert client.put(f"{base}/active-submission", json={"submission_id": second}).is_success
        assert [r["id"] for r in client.get(f"{base}/grades").json()["rows"]] == [second]
        assert client.get(base).json()["active_count"] == 1
        assert client.get(base).json()["submission_count"] == 2


def stdio_payload():
    payload = template("c_stdio", "带符号整数排序")
    payload["instructions"] = "读整数，按规定输出升序。"
    payload["tests"] = {
        "comparator": "integer_sequence",
        "cases": [
            {"id": "pair", "stdin": "1 2\n", "expected_stdout": "1 2\n"},
            {"id": "negative", "stdin": "-1 2", "expected_stdout": "-1 2\n"},
            {"id": "empty", "stdin": "", "expected_stdout": ""},
        ],
    }
    criterion = payload["rubric"]["categories"][0]["items"][0]["criteria"][0]
    criterion["case_points"] = {"pair": 3, "negative": 4, "empty": 3}
    return payload


@pytest.mark.sandbox
def test_stdio_build_reads_until_eof_and_scores_by_case(tmp_path, sandbox_available):
    store = Store(tmp_path / "workspace")
    _, _, version = publish(store, stdio_payload())
    sample = tmp_path / "submitted.zip"
    with zipfile.ZipFile(sample, "w") as zip:
        zip.writestr(
            "src/main.c",
            """#include <stdio.h>
int main(void) {
    int n;
    while (scanf("%d", &n) == 1) printf("%d ", n < 0 ? 0 : n);
    return 0;
}
""",
        )
    batch = create_batch(store, version["id"], [sample])
    result = Pipeline(store, None).run_batch(batch)[0]
    assert [(x["id"], x["status"]) for x in result["tests"]] == [
        ("pair", "PASS"),
        ("negative", "FAIL"),
        ("empty", "PASS"),
    ]
    assert result["proposed_total"] == 6
    assert result["scores"][0]["criteria"][0]["cases"] == {"pair": 3, "negative": 0, "empty": 3}


def test_case_failures_and_infrastructure_have_distinct_score_outcomes():
    config = inspect_draft(stdio_payload(), {})
    results = [
        CaseResult(
            id="pair",
            title="pair",
            status=Status.PASS,
            attribution="student",
            reason="正确",
            evidence_refs=["pass"],
        ),
        CaseResult(
            id="negative",
            title="negative",
            status=Status.INFRA_ERROR,
            attribution="infra",
            reason="故障",
        ),
        CaseResult(
            id="empty",
            title="empty",
            status=Status.FAIL,
            attribution="student",
            reason="错误",
            evidence_refs=["fail"],
        ),
    ]
    item = score_task(config.rubric, results, [], {})[0]
    assert (
        item.suggested_score is None and item.resolved_points == 3 and item.pending_max_points == 4
    )
    assert item.criteria[0].cases == {"pair": 3, "negative": None, "empty": 0}


def test_publishing_is_idempotent_across_connections(tmp_path):
    store = Store(tmp_path / "workspace")
    draft = add_task(store, "实验记录", "teacher")
    id = draft["task_id"]
    save_draft(store, id, 1, "teacher", payload=report_config())
    stores = [Store(store.root), Store(store.root)]
    with ThreadPoolExecutor(max_workers=2) as executor:
        runs = [executor.submit(freeze_task, item, id, 2, "teacher") for item in stores]
        assert runs[0].result() == runs[1].result()
    assert len(store.list("assignment")) == 1


def test_migration_separates_shared_historical_submissions(course, tmp_path):
    store, version, _ = course
    directory = tmp_path / "code"
    directory.mkdir()
    (directory / "code.c").write_text("int main(void) { return 0; }")
    first = create_batch(store, version, [directory])
    initial = store.get("batch", first)["data"]
    id = initial["submission_ids"][0]
    second = store.put("batch", deepcopy(initial), version)
    assert inspect_workspace(store.root)["shared_submissions"] == [id]
    migrated = migrate_workspace(store.root)
    assert migrated["shared_submissions"] == [] and migrated["unlinked_submissions"] == []
    assert migrate_workspace(store.root) == migrated
    clone = store.get("batch", second)["data"]["submission_ids"][0]
    assert clone != id and store.get("submission", clone)["data"]["origin_submission_id"] == id
    original = store.get("submission", clone)["data"]["original"]
    delete_submission(store, id, "teacher")
    assert (store.root / original).is_file() and (store.root / "extracted" / clone).is_dir()
