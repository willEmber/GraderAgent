from __future__ import annotations

import fcntl
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    event,
    select,
)

TABLES = (
    "task",
    "task_draft",
    "assignment",
    "batch",
    "submission",
    "artifact",
    "stage_run",
    "llm_call",
    "adapter_plan",
    "run_attempt",
    "test_result",
    "finding",
    "evidence",
    "rubric_score",
    "audit_event",
    "identity_map",
    "student_contribution",
    "preview",
)


def now() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class SubmissionBusy(ValueError):
    pass


class Store:
    """Versioned JSON records in named SQLite tables; append-only execution/audit history."""

    def __init__(self, workspace: Path):
        self.root = workspace.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        for d in ("originals", "extracted", "derived", "runs", "exports", "assignments"):
            (self.root / d).mkdir(exist_ok=True, mode=0o700)
        self.engine = create_engine(f"sqlite:///{self.root / 'grader.db'}")
        self._transaction = ContextVar("grader_transaction", default=None)

        @event.listens_for(self.engine, "connect")
        def pragmas(connection, _):
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA foreign_keys=ON")

        metadata = MetaData()
        self.tables = {
            name: Table(
                name,
                metadata,
                Column("id", String, primary_key=True),
                Column("parent_id", String, index=True),
                Column("created_at", String, nullable=False),
                Column("data", JSON, nullable=False),
            )
            for name in TABLES
        }
        self.task_versions = Table(
            "task_version",
            metadata,
            Column("version_id", ForeignKey("assignment.id"), primary_key=True),
            Column("task_id", ForeignKey("task.id"), nullable=False),
            Column("version_no", Integer, nullable=False),
            Column("draft_revision", Integer),
            UniqueConstraint("task_id", "version_no"),
            UniqueConstraint("task_id", "draft_revision"),
        )
        self.batch_submissions = Table(
            "batch_submission",
            metadata,
            Column(
                "submission_id", ForeignKey("submission.id", ondelete="CASCADE"), primary_key=True
            ),
            Column("batch_id", ForeignKey("batch.id", ondelete="CASCADE"), nullable=False),
            Column("upload_key", String),
            Column("owner_key", String),
            Column("material_hash", String, nullable=False),
            UniqueConstraint("batch_id", "owner_key", "material_hash"),
        )
        self.upload_receipts = Table(
            "upload_receipt",
            metadata,
            Column("batch_id", ForeignKey("batch.id", ondelete="CASCADE"), primary_key=True),
            Column("upload_key", String, primary_key=True),
            Column(
                "submission_id", ForeignKey("submission.id", ondelete="CASCADE"), nullable=False
            ),
            Column("owner_key", String),
            Column("material_hash", String, nullable=False),
        )
        metadata.create_all(self.engine)
        (self.root / "grader.db").chmod(0o600)

    @contextmanager
    def write(self):
        """Serialize changes that read a record and update multiple rows together."""
        with self._connection(write=True) as conn:
            yield conn

    @contextmanager
    def lock_submission(self, id: str):
        if not re.fullmatch(r"submission_[0-9a-f]{16}", id):
            raise ValueError(f"unknown submission: {id}")
        root = self.root / "locks"
        root.mkdir(exist_ok=True, mode=0o700)
        with (root / id).open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SubmissionBusy("该提交正在批改或修改，请稍后再试") from None
            yield

    @contextmanager
    def _connection(self, *, write=False):
        active = self._transaction.get()
        if active is not None:
            yield active
            return
        with self.engine.connect() as conn:
            if not write:
                yield conn
                return
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            token = self._transaction.set(conn)
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
            finally:
                self._transaction.reset(token)

    def put(
        self, table: str, data: dict[str, Any], parent: str | None = None, id: str | None = None
    ) -> str:
        id = id or new_id(table)
        with self._connection(write=True) as conn:
            conn.execute(
                self.tables[table]
                .insert()
                .values(id=id, parent_id=parent, created_at=now(), data=data)
            )
        return id

    def get(self, table: str, id: str) -> dict[str, Any]:
        with self._connection() as conn:
            row = (
                conn.execute(select(self.tables[table]).where(self.tables[table].c.id == id))
                .mappings()
                .first()
            )
        if row is None:
            raise ValueError(f"unknown {table}: {id}")
        return dict(row)

    def list(self, table: str, parent: str | None = None) -> list[dict[str, Any]]:
        query = select(self.tables[table]).order_by(
            self.tables[table].c.created_at, self.tables[table].c.id
        )
        if parent is not None:
            query = query.where(self.tables[table].c.parent_id == parent)
        with self._connection() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    def update(self, table: str, id: str, data: dict[str, Any]):
        if table in {"audit_event", "run_attempt", "llm_call", "stage_run", "assignment"}:
            raise ValueError(f"{table} is immutable")
        with self._connection(write=True) as conn:
            result = conn.execute(
                self.tables[table].update().where(self.tables[table].c.id == id).values(data=data)
            )
            if not result.rowcount:
                raise ValueError(f"unknown {table}: {id}")

    def delete(self, table: str, id: str):
        with self._connection(write=True) as conn:
            conn.execute(self.tables[table].delete().where(self.tables[table].c.id == id))

    def purge(self, parent: str):
        """Drop every record kept under a parent, history included; used only by deletion."""
        with self._connection(write=True) as conn:
            for table in self.tables.values():
                conn.execute(table.delete().where(table.c.parent_id == parent))

    def audit(
        self,
        action: str,
        parent: str,
        actor: str,
        reason: str,
        before: Any = None,
        after: Any = None,
    ):
        return self.put(
            "audit_event",
            {
                "action": action,
                "actor": actor,
                "reason": reason,
                "time": now(),
                "before": before,
                "after": after,
            },
            parent,
        )

    def transition(
        self,
        table: str,
        id: str,
        data: dict,
        action: str,
        actor: str,
        reason: str,
        before=None,
        after=None,
    ):
        if table in {"audit_event", "assignment", "llm_call", "run_attempt", "stage_run"}:
            raise ValueError("immutable record")
        with self._connection(write=True) as conn:
            result = conn.execute(
                self.tables[table].update().where(self.tables[table].c.id == id).values(data=data)
            )
            if not result.rowcount:
                raise ValueError("unknown record")
            conn.execute(
                self.tables["audit_event"]
                .insert()
                .values(
                    id=new_id("audit"),
                    parent_id=id,
                    created_at=now(),
                    data={
                        "action": action,
                        "actor": actor,
                        "reason": reason,
                        "time": now(),
                        "before": before,
                        "after": after,
                    },
                )
            )
