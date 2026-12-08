from __future__ import annotations

import re
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, StringConstraints, computed_field, model_validator

from grader.domain import Model, PolicyConfig, TestSuite

Role = Literal["source", "report", "ai_record", "data", "log", "other"]
DocumentFormat = Literal["pdf", "docx", "md", "txt"]
FileFormat = Literal["pdf", "docx", "md", "txt", "c", "h", "csv", "json", "log"]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
CASE_BYTES = 64 * 1024


def cents(points: float) -> int:
    value = Decimal(str(points)) * 100
    if not value.is_finite() or value != int(value):
        raise ValueError("分值最多保留两位小数")
    return int(value)


def valid_precision(points: float) -> float:
    cents(points)
    return points


Points = Annotated[float, Field(gt=0, allow_inf_nan=False), AfterValidator(valid_precision)]
NonnegativePoints = Annotated[
    float, Field(ge=0, allow_inf_nan=False), AfterValidator(valid_precision)
]


def require_unique(values, label: str):
    if len(values) != len(set(values)):
        raise ValueError(f"{label}不能重复")


class Material(Model):
    role: Role
    title: Title
    formats: list[FileFormat] = Field(min_length=1)
    required: bool = True


class Level(Model):
    id: Identifier
    points: NonnegativePoints
    description: Description


class TaskCriterion(Model):
    id: Identifier
    title: Title
    points: Points
    source: Literal["tests", "finding", "teacher_only"]
    description: Description | None = None
    roles: list[Role] = Field(default_factory=list)
    levels: list[Level] = Field(default_factory=list, max_length=12)
    case_points: dict[Identifier, Points] = Field(default_factory=dict)

    @computed_field
    @property
    def cases(self) -> list[str]:
        return list(self.case_points)

    @model_validator(mode="after")
    def check_source(self):
        require_unique(self.roles, "证据角色")
        if self.source == "finding":
            if not self.roles or self.case_points or len(self.levels) < 2:
                raise ValueError("材料评阅须指定证据角色及至少两个评分档位")
            ids = [level.id for level in self.levels]
            require_unique(ids, "档位编号")
            if "insufficient_evidence" in ids:
                raise ValueError("证据不足是系统状态，请另选档位编号")
            points = [level.points for level in self.levels]
            if min(points) != 0 or max(points) != self.points:
                raise ValueError("档位分值必须覆盖零分和该准则的满分")
        elif self.levels or self.roles:
            raise ValueError("仅材料评阅可配置档位和证据角色")
        if self.source == "tests":
            if not self.case_points or sum(map(cents, self.case_points.values())) != cents(
                self.points
            ):
                raise ValueError("用例配分必须等于准则满分")
        elif self.case_points:
            raise ValueError("只有测试准则可绑定用例")
        return self


class TaskItem(Model):
    id: Identifier
    title: Title
    criteria: list[TaskCriterion] = Field(min_length=1)

    @computed_field
    @property
    def max_score(self) -> float:
        return sum(cents(c.points) for c in self.criteria) / 100


class TaskCategory(Model):
    id: Identifier
    title: Title
    items: list[TaskItem] = Field(min_length=1)

    @computed_field
    @property
    def max_score(self) -> float:
        return sum(cents(i.max_score) for i in self.items) / 100


class TaskRubric(Model):
    max_points: Points
    categories: list[TaskCategory] = Field(min_length=1)

    @computed_field
    @property
    def draft(self) -> bool:
        return False

    @model_validator(mode="after")
    def structure(self):
        ids = [
            id
            for group in self.categories
            for id in [group.id, *(x.id for i in group.items for x in [i, *i.criteria])]
        ]
        require_unique(ids, "分类、评分项或准则编号")
        if sum(cents(group.max_score) for group in self.categories) != cents(self.max_points):
            raise ValueError("准则分值总和必须等于作业满分")
        return self

    def criteria(self) -> list[TaskCriterion]:
        return [c for cat in self.categories for item in cat.items for c in item.criteria]


class SubmissionRules(Model):
    mode: Literal["individual", "group"] = "individual"
    materials: list[Material] = Field(default_factory=list)

    @model_validator(mode="after")
    def structure(self):
        require_unique([m.role for m in self.materials], "材料角色")
        return self

    @property
    def document_formats(self) -> set[str]:
        return {f for m in self.materials for f in m.formats if f in {"pdf", "docx", "md", "txt"}}


class IOCase(Model):
    id: Identifier
    title: Title | None = None
    stdin: str | None = Field(default=None, max_length=CASE_BYTES)
    input_asset: str | None = None
    expected_stdout: str | None = Field(default=None, max_length=CASE_BYTES)
    expected_asset: str | None = None
    tier: Literal["core", "extended"] = "core"

    @model_validator(mode="after")
    def content(self):
        if (self.stdin is None) == (self.input_asset is None):
            raise ValueError("请在内联输入和输入文件中选择一个")
        if (self.expected_stdout is None) == (self.expected_asset is None):
            raise ValueError("请在内联答案和答案文件中选择一个")
        return self


class IOSuite(Model):
    comparator: Literal["text_exact", "integer_sequence"] = "text_exact"
    cases: list[IOCase] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def case_ids(self):
        require_unique([c.id for c in self.cases], "用例编号")
        return self


def integer_sequence(text: str) -> list[int]:
    tokens = text.split()
    if any(not re.fullmatch(r"[+-]?[0-9]{1,100}", token) for token in tokens):
        raise ValueError("输出应为十进制整数序列")
    return [int(token) for token in tokens]


class TaskConfig(Model):
    schema_version: Literal[2] = 2
    title: Title
    instructions: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40000)
    ]
    specification_asset: str | None = None
    asset_provenance: Literal["teacher", "synthetic_development"] = "teacher"
    submission: SubmissionRules = Field(default_factory=SubmissionRules)
    runner: Literal["materials", "c_stdio", "legacy_c_project"] = "materials"
    rubric: TaskRubric
    tests: IOSuite | TestSuite = Field(default_factory=IOSuite)

    @model_validator(mode="after")
    def validate_references(self):
        if (self.runner == "legacy_c_project") != isinstance(self.tests, TestSuite):
            raise ValueError("测试配置必须与所选批改方式匹配")
        cases = {c.id: c for c in self.tests.cases}
        if self.runner == "materials" and cases:
            raise ValueError("文档评阅方式不执行程序测试")
        if self.runner == "c_stdio" and not cases:
            raise ValueError("请为标准输入输出题添加至少一个用例")
        roles = {m.role for m in self.submission.materials}
        if self.runner != "materials" and not any(
            m.role == "source" and "c" in m.formats and m.required
            for m in self.submission.materials
        ):
            raise ValueError("C 编程题须将 C 源码设为必交材料")
        for criterion in self.rubric.criteria():
            if set(criterion.roles) - roles:
                raise ValueError(f"{criterion.id} 引用了未声明的材料角色")
            if any(id not in cases or cases[id].tier == "extended" for id in criterion.cases):
                raise ValueError(f"{criterion.id} 引用了不存在或不参与计分的用例")
        return self


class PublishedTask(Model):
    task: TaskConfig
    assets: dict[str, str]
    runner_revision: Literal[1] = 1
    policy: PolicyConfig

    @property
    def rubric(self) -> TaskRubric:
        return self.task.rubric

    @property
    def suite(self) -> IOSuite | TestSuite:
        return self.task.tests

    @property
    def runner(self) -> str:
        return self.task.runner
