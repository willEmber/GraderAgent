from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from sqlalchemy import select

from grader.domain import digest
from grader.store import Store
from grader.tasks import adopt_version

CHILD_TABLES = (
    "identity_map",
    "artifact",
    "stage_run",
    "adapter_plan",
    "run_attempt",
    "test_result",
    "finding",
    "evidence",
    "rubric_score",
    "audit_event",
    "student_contribution",
)


def inspect_workspace(root: Path) -> dict:
    root = root.resolve()
    with closing(sqlite3.connect((root / "grader.db").as_uri() + "?mode=ro", uri=True)) as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        integrity = conn.execute("PRAGMA quick_check").fetchone()[0]
        records = {
            name: {
                id: json.loads(data) for id, data in conn.execute(f'SELECT id,data FROM "{name}"')
            }
            for name in ("assignment", "batch", "submission")
        }
        ownership = (
            dict(conn.execute("SELECT submission_id,batch_id FROM batch_submission"))
            if "batch_submission" in tables
            else {}
        )
        linked_versions = (
            {r[0] for r in conn.execute("SELECT version_id FROM task_version")}
            if "task_version" in tables
            else set()
        )
        foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
    used = defaultdict(list)
    issues = []
    for batch, data in records["batch"].items():
        if data["assignment_id"] not in records["assignment"]:
            issues.append({"id": batch, "code": "unknown_version"})
        for id in data["submission_ids"]:
            used[id].append(batch)
            submission = records["submission"].get(id)
            if submission is None or submission["assignment_id"] != data["assignment_id"]:
                issues.append({"id": id, "code": "invalid_batch_reference", "batch_id": batch})
    for id, data in records["assignment"].items():
        if digest(data["config"]) != data["config_hash"]:
            issues.append({"id": id, "code": "config_hash_mismatch"})
        assets = data["config"].get("assets", {})
        asset_root = root / "assignments" / id / "teacher_assets"
        for name, checksum in assets.items():
            asset = asset_root / name
            if (
                not asset.resolve().is_relative_to(asset_root.resolve())
                or not asset.is_file()
                or digest(asset.read_bytes()) != checksum
            ):
                issues.append({"id": id, "code": "missing_or_changed_teacher_asset"})
                break
    by_hash = {}
    for id, data in records["submission"].items():
        path = root / data["original"]
        if path not in by_hash:
            by_hash[path] = (
                digest(path.read_bytes())
                if path.resolve().is_relative_to((root / "originals").resolve()) and path.is_file()
                else None
            )
        if by_hash[path] != data["archive_hash"]:
            issues.append({"id": id, "code": "missing_or_changed_original"})
        if "UNSAFE_ARCHIVE" not in data["flags"] and not (root / "extracted" / id).is_dir():
            issues.append({"id": id, "code": "missing_extracted_files"})
    return {
        "integrity": integrity,
        "foreign_key_issues": len(foreign_keys),
        "issues": issues,
        "versions": len(records["assignment"]),
        "batches": len(records["batch"]),
        "submissions": len(records["submission"]),
        "shared_submissions": [id for id, batches in used.items() if len(batches) > 1],
        "unbatched_submissions": [id for id in records["submission"] if not used[id]],
        "unlinked_versions": sorted(set(records["assignment"]) - linked_versions),
        "unlinked_submissions": [
            id for id, scoped in used.items() if len(scoped) != 1 or ownership.get(id) != scoped[0]
        ],
    }


def clone_submission(store: Store, origin: str, batch: str, data: dict) -> tuple[str, dict]:
    id = f"submission_{digest([origin, batch])[:16]}"
    mapping = {origin: id}
    children = {table: store.list(table, origin) for table in CHILD_TABLES}
    for table, rows in children.items():
        for row in rows:
            new = f"{table}_{digest([row['id'], batch])[:16]}"
            if table == "evidence" and row["data"].get("kind") == "run":
                run = mapping.get(row["data"]["run_id"])
                if run:
                    new = f"evidence_{run}"
            mapping[row["id"]] = new

    def rewrite(value):
        if isinstance(value, dict):
            return {key: rewrite(part) for key, part in value.items()}
        if isinstance(value, list):
            return [rewrite(part) for part in value]
        if isinstance(value, str):
            return "/".join(mapping.get(part, part) for part in value.split("/"))
        return value

    def copy_directory(source: Path, target: Path):
        if source.is_dir() and not target.exists():
            with tempfile.TemporaryDirectory(dir=target.parent) as scratch:
                copied = Path(scratch) / "tree"
                shutil.copytree(source, copied, symlinks=True)
                mode = copied.stat().st_mode & 0o777
                copied.chmod(mode | 0o700)
                copied.replace(target)
                target.chmod(mode)

    copy_directory(store.root / "extracted" / origin, store.root / "extracted" / id)
    result = rewrite(data) | {"batch_id": batch, "origin_submission_id": origin}
    store.put("submission", result, result["assignment_id"], id)
    with store.write() as conn:
        for table, rows in children.items():
            for row in rows:
                if table == "run_attempt":
                    copy_directory(
                        store.root / "runs" / row["id"], store.root / "runs" / mapping[row["id"]]
                    )
                conn.execute(
                    store.tables[table]
                    .insert()
                    .values(
                        id=mapping[row["id"]],
                        parent_id=id,
                        created_at=row["created_at"],
                        data=rewrite(row["data"]),
                    )
                )
    store.audit("submission.migrate", id, "local", "从共享的旧收件创建独立记录", before=origin)
    return id, result


def migrate_workspace(root: Path) -> dict:
    before = inspect_workspace(root)
    if before["issues"] or before["integrity"] != "ok" or before["foreign_key_issues"]:
        raise ValueError("旧工作区存在缺件或引用异常，请先查看迁移盘点")
    store = Store(root)
    with store.write() as conn:
        for row in store.list("assignment"):
            adopt_version(store, row["id"])
        batches = store.list("batch")
        known = {id for batch in batches for id in batch["data"]["submission_ids"]}
        for row in store.list("submission"):
            if row["id"] in known:
                continue
            version = row["data"]["assignment_id"]
            batch_id = f"batch_{digest(['unbatched', version])[:16]}"
            unbatched = next((batch for batch in batches if batch["id"] == batch_id), None)
            if unbatched is None:
                payload = {
                    "assignment_id": version,
                    "name": "历史未归档",
                    "submission_ids": [],
                    "import_errors": [],
                    "created_by": "local",
                }
                store.put("batch", payload, version, batch_id)
                unbatched = store.get("batch", batch_id)
                batches.append(unbatched)
            unbatched["data"]["submission_ids"].append(row["id"])
        relation = store.batch_submissions
        ownership = {
            s: b for s, b in conn.execute(select(relation.c.submission_id, relation.c.batch_id))
        }
        updates = 0
        for batch in batches:
            linked = []
            for id in batch["data"]["submission_ids"]:
                data = store.get("submission", id)["data"]
                if ownership.get(id) != batch["id"]:
                    if id in ownership:
                        id, data = clone_submission(store, id, batch["id"], data)
                    else:
                        data["batch_id"] = batch["id"]
                        store.update("submission", id, data)
                    checksum = data.get("material_hash", data["archive_hash"])
                    conn.execute(
                        relation.insert().values(
                            submission_id=id,
                            batch_id=batch["id"],
                            upload_key=data.get("upload_key"),
                            owner_key=data.get("owner_key"),
                            material_hash=checksum,
                        )
                    )
                    ownership[id] = batch["id"]
                    updates += 1
                linked.append(id)
            current = store.get("batch", batch["id"])["data"]
            if linked != current["submission_ids"]:
                store.update("batch", batch["id"], current | {"submission_ids": linked})
        if updates or before["unlinked_versions"]:
            store.audit(
                "workspace.migrate_tasks",
                "workspace",
                "local",
                "建立作业和批次归属",
                after={"linked_submissions": updates},
            )
    return inspect_workspace(root)
