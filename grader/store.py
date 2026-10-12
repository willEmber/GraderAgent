from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, Column, MetaData, String, Table, create_engine, event, select

TABLES = (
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
)


def now() -> str:
    return datetime.now(UTC).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


class Store:
    """Versioned JSON records in named SQLite tables; append-only execution/audit history."""

    def __init__(self, workspace: Path):
        self.root = workspace.resolve()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.root.chmod(0o700)
        for d in ("originals", "extracted", "derived", "runs", "exports", "assignments"):
            (self.root / d).mkdir(exist_ok=True, mode=0o700)
        self.engine = create_engine(f"sqlite:///{self.root / 'grader.db'}")

        @event.listens_for(self.engine, "connect")
        def pragmas(connection, _):
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=5000")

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
        metadata.create_all(self.engine)
        (self.root / "grader.db").chmod(0o600)

    def put(
        self, table: str, data: dict[str, Any], parent: str | None = None, id: str | None = None
    ) -> str:
        id = id or new_id(table)
        with self.engine.begin() as conn:
            conn.execute(
                self.tables[table]
                .insert()
                .values(id=id, parent_id=parent, created_at=now(), data=data)
            )
        return id

    def get(self, table: str, id: str) -> dict[str, Any]:
        with self.engine.connect() as conn:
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
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(query).mappings()]

    def update(self, table: str, id: str, data: dict[str, Any]):
        if table in {"audit_event", "run_attempt", "llm_call", "stage_run", "assignment"}:
            raise ValueError(f"{table} is immutable")
        with self.engine.begin() as conn:
            result = conn.execute(
                self.tables[table].update().where(self.tables[table].c.id == id).values(data=data)
            )
            if not result.rowcount:
                raise ValueError(f"unknown {table}: {id}")

    def delete(self, table: str, id: str):
        with self.engine.begin() as conn:
            conn.execute(self.tables[table].delete().where(self.tables[table].c.id == id))

    def purge(self, parent: str):
        """Drop every record kept under a parent, history included; used only by deletion."""
        with self.engine.begin() as conn:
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
        with self.engine.begin() as conn:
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
