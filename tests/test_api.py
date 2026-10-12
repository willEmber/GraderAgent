import io
import json
import time
import zipfile

import pytest
from conftest import synthetic
from fastapi.testclient import TestClient

from grader.api import create_app

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(course, tmp_path):
    store, _, _ = course
    with TestClient(create_app(store, TOKEN, tmp_path / "configs"), headers=AUTH) as c:
        yield c


def finish(client, job):
    for _ in range(600):
        job = client.get(f"/api/v1/jobs/{job['id']}").json()
        if job["state"] in {"done", "error"}:
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_token_is_required_and_unknown_records_are_404(client):
    assert client.get("/api/v1/overview", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/v1/overview", headers={"Authorization": "Bearer x"}).status_code == 401
    assert client.get("/api/v1/overview").json()["counts"]["submissions"] == 0
    assert client.get("/api/v1/submissions/nope").status_code == 404
    assert client.get("/api/v1/nope").status_code == 404


def test_offline_job_review_gate_and_export(client, course, tmp_path):
    store, assignment, _ = course
    batch, submission, _, _ = synthetic(tmp_path, course, "obscure")
    assert client.post(f"/api/v1/batches/{batch}/run", json={"offline": True}).status_code == 422
    job = finish(
        client,
        client.post(f"/api/v1/batches/{batch}/run", json={"offline": True, "actor": "T1"}).json(),
    )
    assert job["state"] == "done"
    assert [s["stage"] for s in job["submissions"][0]["stages"]] == [
        "index",
        "interpret",
        "execute",
        "review",
        "score",
    ]
    assert all(s["state"] == "complete" for s in job["submissions"][0]["stages"])
    # A second identical run reuses every stage.
    again = finish(
        client,
        client.post(f"/api/v1/batches/{batch}/run", json={"offline": True, "actor": "T1"}).json(),
    )
    assert {s["state"] for s in again["submissions"][0]["stages"]} == {"cached"}

    base = f"/api/v1/submissions/{submission}"
    detail = client.get(base).json()
    assert detail["status"] == "NEEDS_REVIEW" and detail["proposed_total"] is None
    assert detail["manual_review_reasons"]
    assert client.get(f"/api/v1/batches/{batch}").json()["submissions"][0]["unresolved_items"] > 0

    item = detail["scores"][0]
    url = f"{base}/scores/{item['id']}"
    assert client.post(url, json={"score": 1, "actor": "T1"}).status_code == 422
    assert client.post(url, json={"score": 999, "actor": "T1", "reason": "r"}).status_code == 409
    assert client.post(f"{base}/approve", json={"actor": "T1"}).status_code == 409
    assert client.post(f"/api/v1/batches/{batch}/export", json={"actor": "T1"}).status_code == 409
    for score in detail["scores"]:
        updated = client.post(
            f"{base}/scores/{score['id']}",
            json={"score": score["max_score"], "actor": "T1", "reason": "TEST_ONLY"},
        ).json()
    assert updated["proposed_total"] == 100
    # The automatic suggestion is never overwritten by the teacher score.
    assert [s["suggested_score"] for s in updated["scores"]] == [
        s["suggested_score"] for s in detail["scores"]
    ]
    assert client.post(f"{base}/approve", json={"actor": "T1"}).json()["status"] == "APPROVED"
    assert client.post(url, json={"score": 1, "actor": "T1", "reason": "r"}).status_code == 409
    files = client.post(f"/api/v1/batches/{batch}/export", json={"actor": "T1"}).json()
    assert "grades.csv" in {f["name"] for f in files}
    assert "G001" in client.get(f"/api/v1/batches/{batch}/export/grades.csv").text
    assert client.get(f"/api/v1/batches/{batch}/export/..%2Fgrader.db").status_code == 404
    actions = {a["action"] for a in client.get(f"{base}/audit").json()}
    assert {"review.set", "review.approve", "export"} <= actions
    overview = client.get("/api/v1/overview").json()
    assert overview["status_counts"] == {"EXPORTED": 1} and overview["average_total"] == 100


def test_responses_use_aliases_only(client, course, tmp_path):
    batch, submission, _, _ = synthetic(tmp_path, course, "obscure")
    finish(
        client,
        client.post(f"/api/v1/batches/{batch}/run", json={"offline": True, "actor": "T1"}).json(),
    )
    base = f"/api/v1/submissions/{submission}"
    listing = client.get(f"{base}/artifacts").json()
    texts = [client.get(f"{base}/artifacts/{a['alias']}").json() for a in listing]
    report = next(t for t in texts if "实验报告" in (t["text"] or ""))
    blob = json.dumps(
        [listing, texts, client.get(base).json(), client.get(f"{base}/stages").json()],
        ensure_ascii=False,
    )
    assert "G001_P" in report["text"]
    for secret in ("测试甲", "2026123456", "relative_path", "input_name", str(tmp_path)):
        assert secret not in blob
    assert client.get(f"{base}/artifacts/A9999.c").status_code == 404


def test_upload_creates_batch_and_rejects_other_files(client, course):
    store, assignment, _ = course
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("代码/main.c", "int main(void) { return 0; }\n")
    form = {"assignment_id": assignment, "actor": "T1"}
    created = client.post(
        "/api/v1/batches",
        data=form,
        files=[("files", ("第一组.zip", blob.getvalue(), "application/zip"))],
    )
    assert created.status_code == 200 and created.json()["submission_count"] == 1
    assert not any((store.root / "uploads").iterdir())
    rejected = client.post(
        "/api/v1/batches",
        data=form,
        files=[("files", ("x.exe", b"MZ", "application/octet-stream"))],
    )
    assert rejected.status_code == 409
    assert len(client.get("/api/v1/batches").json()) == 1
    assert client.post("/api/v1/assignments/validate").json()["valid"] is True
    assert (
        client.post("/api/v1/assignments/freeze", json={"actor": "T1"}).json()["id"] == assignment
    )
