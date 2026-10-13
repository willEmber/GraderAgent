import io
import json
import time
import zipfile

import pytest
from conftest import synthetic
from fastapi.testclient import TestClient

from grader.api import create_app
from grader.config import init_config
from grader.store import Store

ACCOUNT = ("teacher", "correct horse")


@pytest.fixture
def client(course, tmp_path):
    store, _, _ = course
    with TestClient(create_app(store, ACCOUNT, tmp_path / "configs")) as c:
        login = c.post("/api/v1/login", json={"username": ACCOUNT[0], "password": ACCOUNT[1]})
        c.headers["Authorization"] = f"Bearer {login.json()['token']}"
        yield c


def finish(client, job):
    for _ in range(600):
        job = client.get(f"/api/v1/jobs/{job['id']}").json()
        if job["state"] in {"done", "error"}:
            return job
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_login_is_required_and_unknown_records_are_404(client):
    assert client.get("/api/v1/overview", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/v1/overview", headers={"Authorization": "Bearer x"}).status_code == 401
    assert client.get("/api/v1/session").json()["username"] == ACCOUNT[0]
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

    open_row = client.get(f"/api/v1/batches/{batch}/grades").json()["rows"][0]
    # Open items do not block ranking, but the total stays undetermined and is flagged.
    assert open_row["rank"] == 1 and open_row["total"] is None and open_row["provisional"]
    assert open_row["ranking_score"] == open_row["resolved_points"]
    item = detail["scores"][0]
    url = f"{base}/scores/{item['id']}"
    assert client.post(url, json={"score": 1, "actor": "T1"}).status_code == 422
    assert client.post(url, json={"score": 999, "actor": "T1", "reason": "r"}).status_code == 409
    # Neither approval nor export is gated on open items; the export states what is unfinished.
    files = client.post(f"/api/v1/batches/{batch}/export", json={"actor": "T1"}).json()
    assert "grades.csv" in {f["name"] for f in files}
    header, line = (
        client.get(f"/api/v1/batches/{batch}/export/grades.csv").text.lstrip("\ufeff").splitlines()
    )
    exported = dict(zip(header.split(","), line.split(","), strict=True))
    assert exported["confirmed"] == "False" and int(exported["unscored_items"]) > 0
    assert client.get(base).json()["status"] == "NEEDS_REVIEW"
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
    grades = client.get(f"/api/v1/batches/{batch}/grades").json()
    row = grades["rows"][0]
    assert row["rank"] == 1 and row["total"] == 100 and grades["stats"]["average"] == 100
    assert not row["provisional"] and grades["stats"]["provisional"] == 0
    assert [c["id"] for c in grades["categories"]] == [c["id"] for c in row["categories"]]
    assert all(
        c["resolved"] and c["points"] == m["max_score"]
        for c, m in zip(row["categories"], grades["categories"], strict=True)
    )
    assert row["categories"][0]["items"][0]["teacher_reason"] == "TEST_ONLY"
    assert client.post(f"{base}/approve", json={"actor": "T1"}).json()["status"] == "APPROVED"
    assert client.post(url, json={"score": 1, "actor": "T1", "reason": "r"}).status_code == 409
    files = client.post(f"/api/v1/batches/{batch}/export", json={"actor": "T1"}).json()
    assert "grades.csv" in {f["name"] for f in files}
    grades_csv = client.get(f"/api/v1/batches/{batch}/export/grades.csv").text
    assert "测试甲 2026123456" in grades_csv and "G001" not in grades_csv
    assert client.get(f"/api/v1/batches/{batch}/export/..%2Fgrader.db").status_code == 404
    actions = {a["action"] for a in client.get(f"{base}/audit").json()}
    assert {"review.set", "review.approve", "export"} <= actions
    overview = client.get("/api/v1/overview").json()
    assert overview["status_counts"] == {"EXPORTED": 1} and overview["average_total"] == 100


def test_materials_stay_anonymized_and_members_are_named(client, course, tmp_path):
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
        [listing, texts, client.get(f"{base}/stages").json()],
        ensure_ascii=False,
    )
    assert "G001_P" in report["text"]
    for secret in ("测试甲", "2026123456", "relative_path", "input_name", str(tmp_path)):
        assert secret not in blob
    # The roster read from the report names the submission; local paths still stay private.
    detail = client.get(base).json()
    assert detail["label"] == "测试甲"
    assert [(m["name"], m["student_id"], m["key"]) for m in detail["members"]] == [
        ("测试甲", "2026123456", "2026123456")
    ]
    for secret in ("relative_path", "input_name", str(tmp_path)):
        assert secret not in json.dumps(detail, ensure_ascii=False)
    row = client.get(f"/api/v1/batches/{batch}/grades").json()["rows"][0]
    assert row["label"] == "测试甲" and row["members"][0]["student_id"] == "2026123456"
    edited = client.post(
        f"{base}/members",
        json={
            "actor": "T1",
            "members": [*detail["members"], {"name": "测试乙", "student_id": "2026123457"}],
            "class_name": "网安1班",
        },
    ).json()
    assert edited["label"] == "测试甲、测试乙" and edited["class_name"] == "网安1班"
    bad = {"actor": "T1", "members": [{"name": " ", "student_id": "1"}]}
    assert client.post(f"{base}/members", json=bad).status_code == 409
    assert client.get(f"{base}/artifacts/A9999.c").status_code == 404


def packed(text: str) -> bytes:
    blob = io.BytesIO()
    with zipfile.ZipFile(blob, "w") as archive:
        archive.writestr("代码/main.c", text)
    return blob.getvalue()


def send(client, *archives):
    return client.post(
        "/api/v1/homework/upload",
        data={"actor": "T1"},
        files=[("files", (name, blob, "application/zip")) for name, blob in archives],
    )


def test_upload_appends_to_one_list_and_rejects_other_files(client, course):
    store, assignment, _ = course
    assert client.get("/api/v1/homework").json() == {"batch": None, "ready": True}
    first, second = packed("int main(void) { return 0; }\n"), packed("int main(void) {}\n")
    created = send(client, ("第一组.zip", first)).json()
    assert created["batch"]["submission_count"] == 1
    assert [o["outcome"] for o in created["outcomes"]] == ["added"]
    assert not any((store.root / "uploads").iterdir())
    again = send(client, ("第一组.zip", first), ("第二组.zip", second)).json()
    assert [o["outcome"] for o in again["outcomes"]] == ["duplicate", "added"]
    assert again["batch"]["id"] == created["batch"]["id"]
    assert [s["label"] for s in again["batch"]["submissions"]] == ["第一组", "第二组"]
    rejected = client.post(
        "/api/v1/homework/upload",
        data={"actor": "T1"},
        files=[("files", ("x.exe", b"MZ", "application/octet-stream"))],
    )
    assert rejected.status_code == 409
    assert len(store.list("batch")) == 1
    assert client.post("/api/v1/assignments/validate").json()["valid"] is True
    assert (
        client.post("/api/v1/assignments/freeze", json={"actor": "T1"}).json()["id"] == assignment
    )


def test_delete_erases_a_submission_and_reupload_starts_over(client, course):
    store, _, _ = course
    first, second = packed("int main(void) { return 0; }\n"), packed("int main(void) {}\n")
    view = send(client, ("第一组.zip", first), ("第二组.zip", second)).json()
    batch = view["batch"]["id"]
    gone, kept = (s["id"] for s in view["batch"]["submissions"])
    job = client.post(f"/api/v1/batches/{batch}/run", json={"offline": True, "actor": "T1"}).json()
    assert finish(client, job)["state"] == "done"
    client.post(f"/api/v1/batches/{batch}/export", json={"actor": "T1"})
    record = store.get("submission", gone)["data"]
    runs = [row["id"] for row in store.list("run_attempt", gone)]
    assert store.list("stage_run", gone) and (store.root / "extracted" / gone).is_dir()

    assert client.post(f"/api/v1/submissions/{gone}/delete", json={}).status_code == 422
    after = client.post(f"/api/v1/submissions/{gone}/delete", json={"actor": "T1"}).json()
    assert [s["id"] for s in after["batch"]["submissions"]] == [kept]
    assert after["batch"]["exports"] == []
    assert client.get(f"/api/v1/submissions/{gone}").status_code == 404
    assert (
        client.post(f"/api/v1/submissions/{gone}/delete", json={"actor": "T1"}).status_code == 404
    )
    for table in ("stage_run", "artifact", "identity_map", "rubric_score", "audit_event"):
        assert store.list(table, gone) == []
    assert not (store.root / "extracted" / gone).exists()
    assert not (store.root / record["original"]).exists()
    assert not any((store.root / "runs" / run).exists() for run in runs)
    assert not list((store.root / "exports" / "drafts").glob(f"{gone}.*"))
    assert (store.root / "extracted" / kept).is_dir()
    assert store.list("stage_run", kept)
    deleted = [a for a in store.list("audit_event") if a["data"]["action"] == "submission.delete"]
    assert deleted[0]["data"]["before"]["archive_hash"] == record["archive_hash"]

    again = send(client, ("第一组.zip", first)).json()
    assert [o["outcome"] for o in again["outcomes"]] == ["added"]
    fresh = again["batch"]["submissions"][-1]
    assert fresh["id"] != gone and fresh["status"] == "IMPORTED" and fresh["tests"] == {}
    aliases = [row["data"]["group_alias"] for row in store.list("submission")]
    assert len(set(aliases)) == 2


def test_only_the_latest_batch_survives_a_restart(course, tmp_path):
    store, _, _ = course
    _, old, _, _ = synthetic(tmp_path, course, "cli")
    batch, kept, _, _ = synthetic(tmp_path, course, "menu")
    create_app(store, ACCOUNT, tmp_path / "configs")
    assert [row["id"] for row in store.list("batch")] == [batch]
    assert [row["id"] for row in store.list("submission")] == [kept]
    assert not (store.root / "extracted" / old).exists()


def test_empty_workspace_enables_the_configuration_on_start(tmp_path):
    init_config(tmp_path / "configs")
    store = Store(tmp_path / "workspace")
    create_app(store, ACCOUNT, tmp_path / "configs")
    create_app(store, ACCOUNT, tmp_path / "configs")
    assert len(store.list("assignment")) == 1
    # A broken or missing configuration must not keep the server from starting.
    empty = Store(tmp_path / "other")
    create_app(empty, ACCOUNT, tmp_path / "missing")
    assert empty.list("assignment") == []


def test_wrong_password_is_rejected_then_throttled_and_logout_ends_session(client):
    wrong = {"username": ACCOUNT[0], "password": "nope"}
    assert (
        client.post("/api/v1/login", json={"username": "x", "password": ACCOUNT[1]}).status_code
        == 401
    )
    for _ in range(4):
        assert client.post("/api/v1/login", json=wrong).status_code == 401
    good = {"username": ACCOUNT[0], "password": ACCOUNT[1]}
    assert client.post("/api/v1/login", json=good).status_code == 429
    assert client.post("/api/v1/logout").json() == {"ok": True}
    assert client.get("/api/v1/overview").status_code == 401
