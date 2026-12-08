from __future__ import annotations

import hashlib
import json
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def digest(value: Any) -> str:
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode())


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Status(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    REVIEW = "REVIEW"
    NOT_RUN = "NOT_RUN"
    INFRA_ERROR = "INFRA_ERROR"


class Citation(Model):
    artifact: str
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)
    excerpt: str = Field(min_length=1)

    @model_validator(mode="after")
    def ordered(self):
        if self.end_line < self.start_line:
            raise ValueError("citation line range is reversed")
        return self


class Artifact(Model):
    id: str
    relative_path: str
    alias: str
    sha256: str
    media_type: str
    role: Literal[
        "source", "build", "report", "ai_record", "data", "model", "log", "binary", "image", "other"
    ]
    encoding: str | None = None
    extraction_status: str = "indexed"
    text: str | None = None
    derived_hash: str | None = None
    sections: list[dict[str, Any]] = Field(default_factory=list)


class BuildTarget(Model):
    id: str
    sources: list[str] = Field(min_length=1)
    std: Literal["c99", "c11", "c17"] = "c11"
    flags: list[str] = Field(default_factory=lambda: ["-O2", "-Wall", "-Wextra"])
    libs: list[Literal["m"]] = Field(default_factory=lambda: ["m"])
    citations: list[Citation] = Field(min_length=1)

    @field_validator("libs", mode="before")
    @classmethod
    def canonical_libraries(cls, value):
        if isinstance(value, list):
            return ["m" if item == "-lm" else item for item in value]
        return value


class InputStep(Model):
    send: str
    expect: str | None = None
    timeout: float = Field(default=2, gt=0, le=30)


class Action(Model):
    mode: Literal["cli", "menu"]
    argv: list[str] = Field(default_factory=list)
    steps: list[InputStep] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_mode(self):
        if self.mode == "cli" and (not self.argv or self.steps or self.requires):
            raise ValueError("CLI actions require argv, without menu prerequisites")
        if self.mode == "menu" and (not self.steps or self.argv):
            raise ValueError("menu actions require steps, without argv")
        return self


class Extractor(Model):
    kind: Literal["regex", "csv"] = "regex"
    pattern: str | None = None
    group: int = Field(default=1, ge=0)
    path: str | None = None
    column: str | None = None


class AdapterPlan(Model):
    targets: list[BuildTarget]
    capabilities: dict[str, list[Action]]
    extractors: dict[str, Extractor]
    model_artifact: str | None = None
    unsupported: dict[str, str] = Field(default_factory=dict)
    uncertainties: list[str] = Field(default_factory=list)


class ExtractorRepair(Model):
    extractors: dict[str, Extractor]


class Finding(Model):
    criterion_id: str
    level: Literal["full", "mostly", "partial", "absent", "insufficient_evidence"]
    rationale: str
    citations: list[Citation] = Field(default_factory=list)
    checked_artifacts: list[str] = Field(default_factory=list)
    verified: bool = False


class ReviewResponse(Model):
    findings: list[Finding]
    optional_records: dict[str, str] = Field(default_factory=dict)


class TraceJudgment(Model):
    status: Literal["PASS", "FAIL", "REVIEW"]
    rationale: str
    excerpts: list[str]


class Limits(Model):
    wall_seconds: float = Field(default=10, gt=0, le=120)
    cpu_seconds: int = Field(default=5, ge=1, le=120)
    memory_mb: int = Field(default=512, ge=32, le=4096)
    file_mb: int = Field(default=16, ge=1, le=100)
    output_bytes: int = Field(default=1024 * 1024, ge=1024, le=10 * 1024 * 1024)
    open_files: int = Field(default=64, ge=16, le=256)


class RunResult(Model):
    id: str
    argv: list[str]
    exit_code: int | None
    signal: int | None = None
    timed_out: bool = False
    output_limited: bool = False
    interaction_error: bool = False
    infra_error: str | None = None
    stdout: str = ""
    stderr: str = ""
    transcript: list[dict[str, Any]] = Field(default_factory=list)
    duration: float
    limits: Limits
    backend: str = "bwrap"
    toolchain: str = ""
    seccomp: bool = True
    log_path: str = ""


class TestResult(Model):
    id: str
    title: str
    status: Status
    attribution: Literal["student", "adapter", "upstream", "infra", "undetermined"]
    oracle: Literal["deterministic", "llm_grounded"] = "deterministic"
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    run_ids: list[str] = Field(default_factory=list)
    observed: dict[str, Any] = Field(default_factory=dict)
    tier: str = "core"


class CriterionScore(Model):
    id: str
    max_points: float
    resolved_points: float = 0
    pending_max_points: float
    suggested_points: float | None = None
    teacher_points: float | None = None
    teacher_reason: str | None = None
    teacher_evidence_refs: list[str] = Field(default_factory=list)
    needs_recheck: bool = False
    reason: str
    evidence_refs: list[str] = Field(default_factory=list)
    cases: dict[str, float | None] = Field(default_factory=dict)


class Score(Model):
    id: str
    title: str
    category: str
    max_score: float
    suggested_score: float | None
    resolved_points: float = 0
    teacher_score: float | None = None
    reason: str
    evidence_refs: list[str]
    review_status: Literal["NEEDS_REVIEW", "READY_FOR_REVIEW", "APPROVED"]
    criteria: list[CriterionScore] = Field(default_factory=list)
    pending_max_points: float | None = None


Points = Annotated[float, Field(gt=0, le=100)]


class Criterion(Model):
    id: str
    title: str
    points: Points
    source: Literal["tests", "finding", "teacher_only"]
    cases: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=lambda: ["source", "report", "ai_record"])


class RubricItem(Model):
    id: str
    title: str
    max_score: Points
    criteria: list[Criterion] = Field(min_length=1)

    @model_validator(mode="after")
    def total(self):
        if abs(sum(c.points for c in self.criteria) - self.max_score) > 1e-8:
            raise ValueError(f"criterion points do not sum to {self.id}")
        return self


class Category(Model):
    id: str
    title: str
    max_score: Points
    items: list[RubricItem] = Field(min_length=1)

    @model_validator(mode="after")
    def total(self):
        if abs(sum(i.max_score for i in self.items) - self.max_score) > 1e-8:
            raise ValueError(f"item points do not sum to {self.id}")
        return self


class Rubric(Model):
    version: str
    draft: bool = True
    levels: dict[str, float] = Field(
        default_factory=lambda: {"full": 1, "mostly": 0.75, "partial": 0.4, "absent": 0}
    )
    categories: list[Category]
    optional_records: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def structure(self):
        expected = {"C_DATA": 25, "PREDICT": 25, "AI": 20, "TESTING": 20, "SAFETY_TEAM": 10}
        if {c.id: c.max_score for c in self.categories} != expected or len(self.categories) != 5:
            raise ValueError("course category weights must be 25/25/20/20/10")
        ids = [x.id for c in self.categories for i in c.items for x in [i, *i.criteria]]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate rubric IDs")
        if set(self.levels) != {"full", "mostly", "partial", "absent"} or any(
            not 0 <= v <= 1 for v in self.levels.values()
        ):
            raise ValueError("invalid level scale")
        return self


class TestCase(Model):
    id: str
    title: str
    capability: str
    asset: str | None = None
    expected: Literal["count", "reject", "model_unavailable", "roundtrip"]
    expected_count: int | None = None
    tier: Literal["core", "basic_extra", "extended"] = "core"


class TestSuite(Model):
    version: str
    capabilities: list[str]
    calibration_asset: str
    prediction_asset: str
    reference_model: str | None = None
    probability_abs: float = Field(default=1e-6, gt=0)
    invalid_rows_policy: Literal["reject_or_skip", "reject_file"] = "reject_or_skip"
    cases: list[TestCase]

    @model_validator(mode="after")
    def references(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("duplicate test IDs")
        if any(c.capability not in self.capabilities for c in self.cases):
            raise ValueError("unknown test capability")
        return self


class PolicyConfig(Model):
    version: str
    max_archive_mb: int = 200
    max_extracted_mb: int = 500
    max_file_mb: int = 100
    max_files: int = 5000
    max_ratio: int = 100
    max_depth: int = 20
    max_nested: int = 2
    compile_seconds: int = 30
    limits: Limits = Field(default_factory=Limits)
    llm_attempts: int = Field(default=3, ge=1, le=5)
    context_chars: int = Field(default=90000, ge=4000)
    adapter_revisions: int = Field(default=2, ge=0, le=2)
