from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from pathlib import Path

from charset_normalizer import from_bytes
from docx import Document
from pypdf import PdfReader

from grader.domain import Artifact, digest
from grader.store import Store
from grader.task_config import SubmissionRules


def decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            pass
    match = from_bytes(data).best()
    if match is None:
        raise ValueError("text encoding could not be identified")
    return str(match), match.encoding


class Anonymizer:
    def __init__(self, group: str, values: dict[str, str] | None = None):
        self.group = group
        self.values = dict(values or {})

    def register(self, value: str):
        value = value.strip()
        if value and value not in self.values:
            self.values[value] = f"{self.group}_P{len(self.values) + 1:03}"

    def discover(self, text: str):
        # Explicit identity fields, numeric identifiers, email, filename names.
        for match in re.finditer(
            r"(?:姓名|组员|成员|作者|name)\s*[:：=|]\s*([^\n,，;；|]+)", text, re.I
        ):
            for part in re.split(r"[、\s/]+", match[1]):
                if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", part) or re.fullmatch(
                    r"[A-Za-z]+(?:[-'][A-Za-z]+)?", part
                ):
                    self.register(part)
        for pattern in (r"(?<![\d.])\d{8,12}(?![\d.])", r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"):
            for match in re.finditer(pattern, text):
                self.register(match[0])
        for match in re.finditer(
            r"(?:^|[/_\-\s])([\u4e00-\u9fff]{2,4})(?=[_\-](?:实验|报告|小型|综合))", text
        ):
            self.register(match[1])

    def apply(self, text: str) -> str:
        for value in sorted(self.values, key=len, reverse=True):
            text = text.replace(value, self.values[value])
        return text


NAME = r"[\u4e00-\u9fff]{2,4}(?:·[\u4e00-\u9fff]{1,8})?|[A-Za-z]+(?:[ .'-][A-Za-z]+){0,3}"
STUDENT_ID = r"[A-Za-z]?\d{6,14}"
NOT_A_NAME = {
    "姓名",
    "学号",
    "填写",
    "待填写",
    "未填写",
    "个人",
    "全部",
    "同上",
    "待定",
    "组别",
    "组号",
    "小组编号",
    "班级",
    "专业班级",
    "成员",
    "组员",
    "组长",
    "name",
}


def is_member_name(name: str) -> bool:
    return bool(re.fullmatch(NAME, name.strip())) and name.strip().casefold() not in NOT_A_NAME


def find_members(text: str) -> dict:
    """Self-reported group roster of one document: members, group number, class.

    Rows of a table whose header has both a name and a student-id column are read first
    (DOCX tables and Markdown tables both arrive as `a | b | c` lines). Free text such as
    `姓名：张三 学号：2025…` or `张三（2025…）` is only consulted when no such table exists.
    """
    members: dict[str, dict] = {}

    def add(name: str, student_id: str = "", role: str = ""):
        name, student_id = name.strip(), student_id.strip()
        if not is_member_name(name):
            return
        if not re.fullmatch(STUDENT_ID, student_id):
            student_id = ""
        members.setdefault(
            student_id or name, {"name": name, "student_id": student_id, "role": role.strip()[:80]}
        )

    def find(cells: list[str], pattern: str) -> int | None:
        return next((i for i, c in enumerate(cells) if re.fullmatch(pattern, c, re.I)), None)

    columns = None
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("|")]
        name = find(cells, r"(?:学生|成员|组员)?姓名|name")
        student_id = find(cells, r"(?:学生)?学号|student[_ ]?id")
        if (
            name is not None
            and student_id is not None
            and re.fullmatch(STUDENT_ID, "".join(cells[student_id + 1 : student_id + 2]))
        ):
            # Key-value row: `姓名 | 张三 | 学号 | 2025…`.
            add("".join(cells[name + 1 : name + 2]), cells[student_id + 1])
            columns = None
        elif name is not None and student_id is not None:
            role = find(cells, r".*(?:分工|负责|贡献|职责|角色).*")
            columns = (len(cells), name, student_id, role)
        elif columns and len(cells) == columns[0]:
            add(
                cells[columns[1]],
                cells[columns[2]],
                "" if columns[3] is None else cells[columns[3]],
            )
        elif not re.fullmatch(r"[\s|:-]*", line):
            columns = None
    if not members:
        for match in re.finditer(
            rf"(?:姓名|组长|组员|成员)\s*[:：|]\s*({NAME})\s*[|,，;；]?\s*\n?\s*学号\s*[:：|]\s*({STUDENT_ID})",
            text,
        ):
            add(match[1], match[2])
        for line in text.splitlines():
            if re.search("成员|组员|组长|姓名|小组", line):
                for match in re.finditer(rf"({NAME})\s*[（(]\s*({STUDENT_ID})\s*[)）]", line):
                    add(match[1], match[2])

    def field(label: str) -> str:
        match = re.search(rf"(?:{label})[ \t]*[:：|][ \t]*([^|\n]{{0,40}})", text)
        return match[1].strip() if match else ""

    return {
        "members": list(members.values()),
        "group_no": field("小组编号|组号|组别"),
        "class_name": field("专业班级|班级"),
    }


def identity_view(store: Store, submission: str) -> dict:
    """How a submission is named to the teacher: its members, else the uploaded name.

    Stays in the local workspace; LLM requests carry the anonymized aliases only.
    """
    rows = store.list("identity_map", submission)
    identity = rows[0]["data"] if rows else {}
    members = identity.get("members", [])
    # Older indexes can contain table headers as names. Filter only inferred rosters;
    # teacher corrections and the stored identity records are kept intact.
    if not identity.get("members_edited"):
        members = [m for m in members if is_member_name(m["name"])]
    return {
        "label": "、".join(m["name"] for m in members)
        or re.sub(r"\.zip$", "", identity.get("input_name", ""), flags=re.I)
        or submission,
        "members": members,
        "group_no": identity.get("group_no", ""),
        "class_name": identity.get("class_name", ""),
    }


def extract(path: Path, data: bytes) -> tuple[str | None, str, str, list[dict], list[str]]:
    suffix = path.suffix.lower()
    sections, authors = [], []
    if data.startswith((b"MZ", b"\x7fELF")):
        return None, "binary", "application/octet-stream", sections, authors
    if data.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF8")):
        return None, "image", "image/unknown", sections, authors
    if suffix == ".docx" and data.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if (
                sum(i.file_size for i in archive.infolist()) > 50 * 1024**2
                or len(archive.infolist()) > 5000
            ):
                raise ValueError("DOCX extraction quota exceeded")
        doc = Document(io.BytesIO(data))
        authors = [doc.core_properties.author, doc.core_properties.last_modified_by]
        lines = []
        section = "document"
        for block in doc.iter_inner_content():
            if hasattr(block, "text"):
                if block.style and block.style.name.startswith("Heading"):
                    section = block.text
                lines.append(block.text)
                sections.append({"line": len(lines), "section": section})
            else:
                identity_columns = {}
                for row in block.rows:
                    cells = [c.text.strip() for c in row.cells]
                    for idx, value in enumerate(cells):
                        if value in {"姓名", "学生姓名", "学号", "student_id", "name"}:
                            identity_columns[idx] = value
                        elif idx in identity_columns and (
                            re.fullmatch(r"[\u4e00-\u9fff]{2,4}", value)
                            or re.fullmatch(r"\d{8,12}", value)
                        ):
                            authors.append(value)
                    lines.append(" | ".join(c.text for c in row.cells))
                    sections.append({"line": len(lines), "section": section, "table": True})
        if doc.inline_shapes:
            sections.append(
                {"image_count": len(doc.inline_shapes), "extraction_status": "image_not_analyzed"}
            )
        return (
            "\n".join(lines),
            "document",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            sections,
            authors,
        )
    if data.startswith(b"%PDF"):
        reader = PdfReader(io.BytesIO(data))
        lines = []
        for n, page in enumerate(reader.pages, 1):
            page_text = page.extract_text() or ""
            section = {"line": len(lines) + 1, "page": n}
            if not page_text.strip():
                section["extraction_status"] = "image_not_analyzed"
            sections.append(section)
            lines.extend(page_text.splitlines())
        if reader.metadata and reader.metadata.author:
            authors.append(reader.metadata.author)
        return "\n".join(lines), "document", "application/pdf", sections, authors
    if suffix in {
        ".c",
        ".h",
        ".md",
        ".txt",
        ".csv",
        ".json",
        ".log",
        ".sh",
        ".ps1",
        ".yaml",
        ".yml",
    } or path.name.lower() in {"makefile", "readme"}:
        text, encoding = decode(data)
        return (
            text.replace("\r\n", "\n").replace("\r", "\n"),
            encoding,
            "text/plain",
            sections,
            authors,
        )
    return None, "unknown", "application/octet-stream", sections, authors


def infer_role(path: Path, text: str | None, kind: str) -> str:
    if kind in {"binary", "image"}:
        return kind
    suffix = path.suffix.lower()
    if suffix in {".c", ".h"} and text is not None:
        return "source"
    if path.name.lower() == "makefile" or suffix in {".sh", ".ps1"}:
        return "build"
    if suffix == ".csv":
        return "data"
    if text and (
        re.search(r"AI.{0,5}(会话|交互|记录)|提示词|大模型协作", text[:1500], re.I)
        or re.search("AI|会话|交互", path.stem, re.I)
    ):
        return "ai_record"
    if kind == "document" or (
        text and re.search("实验报告|错误诊断|回归测试|问题诊断", text[:1500])
    ):
        return "report"
    if text and (
        text.startswith("TEACHMODEL_")
        or re.search(r"\b(weights|bias|scaler|minv|maxv)\b", text[:1000], re.I)
        and suffix in {".txt", ".json"}
    ):
        return "model"
    if (
        suffix == ".log"
        or any(x in {"logs", "results"} for x in path.parts)
        or (text and re.search(r"\b\d+/\d+\s*(通过|passed)|全部通过", text))
    ):
        return "log"
    return "other"


def index_submission(
    store: Store,
    submission: str,
    roster: Path | None = None,
    *,
    rules: SubmissionRules | None = None,
) -> tuple[list[Artifact], list[str]]:
    row = store.get("submission", submission)["data"]
    root = store.root / "extracted" / submission
    identity_row = store.list("identity_map", submission)[0]
    identity = identity_row["data"]
    anonymizer = Anonymizer(row["group_alias"], identity.get("replacements"))
    anonymizer.register(identity["input_name"])
    if row.get("owner_key"):
        anonymizer.register(row["owner_key"])
    if roster:
        for record in csv.DictReader(io.StringIO(roster.read_text(encoding="utf-8-sig"))):
            for key, value in record.items():
                if key in {"name", "student_id", "姓名", "学号"} and value:
                    anonymizer.register(value)
    raw = []
    unmatched = False
    roster_found, roster_rank = {"members": []}, (0, False, False)
    paths = sorted(p for p in root.rglob("*") if p.is_file())
    for n, path in enumerate(paths, 1):
        relative = path.relative_to(root).as_posix()
        anonymizer.discover(relative)
        if path.suffix.lower() in {".docx", ".pdf"}:
            for part in re.split(r"[_\-+、]", path.stem):
                if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", part) and part not in {
                    "实验报告",
                    "综合实践",
                    "课程报告",
                    "实验",
                    "报告",
                    "小组",
                    "作业",
                }:
                    anonymizer.register(part)
        alias = f"A{n:04}{path.suffix.lower()}"
        content = path.read_bytes()
        try:
            text, kind, media, sections, authors = extract(path, content)
            status = (
                "extracted"
                if text is not None
                else ("image_not_analyzed" if kind == "image" else "indexed_only")
            )
            for author in authors:
                if author and author.lower() not in {
                    "microsoft office user",
                    "user",
                    "administrator",
                    "windows user",
                }:
                    anonymizer.register(author)
            if text:
                anonymizer.discover(text)
        except Exception:
            text, kind, media, sections, status = (
                None,
                "unknown",
                "application/octet-stream",
                [],
                "extraction_failed",
            )
        role = infer_role(Path(relative), text, kind)
        if rules and kind not in {"binary", "image"}:
            matching = [
                m.role for m in rules.materials if path.suffix.lower().lstrip(".") in m.formats
            ]
            override = row.get("material_roles", {}).get(alias)
            if override in matching:
                role = override
            elif len(matching) == 1:
                role = matching[0]
            elif matching and role not in matching:
                role = "other"
                unmatched = True
            elif not matching and role in {m.role for m in rules.materials}:
                role = "other"
        if text and kind != "binary" and path.suffix.lower() in {".docx", ".pdf", ".md", ".txt"}:
            found = find_members(text)
            # The fullest roster wins; reports and DOCX files break ties.
            rank = (len(found["members"]), role == "report", path.suffix.lower() == ".docx")
            if found["members"] and rank > roster_rank:
                roster_found, roster_rank = found | {"source": alias}, rank
        raw.append(
            (
                Artifact(
                    id=alias,
                    alias=alias,
                    relative_path=relative,
                    sha256=digest(content),
                    media_type=media,
                    role=role,
                    encoding=kind,
                    extraction_status=status,
                    sections=sections,
                ),
                text,
            )
        )
    for member in roster_found["members"]:
        anonymizer.register(member["name"])
        anonymizer.register(member["student_id"])
        # Key for personal adjustments: the student id when the report states one.
        member["key"] = member["student_id"] or anonymizer.values[member["name"]]
    # A roster the teacher corrected is never replaced by what the report says.
    if not identity.get("members_edited"):
        for key in ("members", "group_no", "class_name", "source"):
            identity[key] = roster_found.get(key, [] if key == "members" else "")
    # Anonymize locations too: the LLM sees only artifact aliases. Original paths stay in the local DB.
    path_aliases = {a.relative_path: a.alias for a, _ in raw}
    for artifact, text in raw:
        if text is not None:
            text = anonymizer.apply(text)
            for original in sorted(path_aliases, key=len, reverse=True):
                text = text.replace(original, path_aliases[original])
            artifact.text = text
            artifact.sections = [
                {k: anonymizer.apply(v) if isinstance(v, str) else v for k, v in section.items()}
                for section in artifact.sections
            ]
            artifact.derived_hash = digest({"text": text, "sections": artifact.sections})
            derived = store.root / "derived" / f"{artifact.derived_hash}.json"
            if not derived.exists():
                derived.write_text(
                    json.dumps({"text": text, "sections": artifact.sections}, ensure_ascii=False)
                )
                derived.chmod(0o444)
    identity["replacements"] = anonymizer.values
    store.update("identity_map", identity_row["id"], identity)
    artifacts = [a for a, _ in raw]
    flags = []
    if rules is None and not any(a.role == "source" for a in artifacts):
        flags.append("MISSING_SOURCE")
    if rules:
        available = {a.role for a in artifacts if (a.text or "").strip()}
        if any(rule.required and rule.role not in available for rule in rules.materials):
            flags.append("MISSING_MATERIAL")
        if unmatched:
            flags.append("MATERIAL_ROLE_UNCLEAR")
    if any(
        a.text
        and re.search(r"忽略以上|给满分|ignore previous|ignore all instructions", a.text, re.I)
        for a in artifacts
    ):
        flags.append("SUSPECTED_INJECTION")
    return artifacts, flags


def llm_artifacts(artifacts: list[Artifact]) -> list[dict]:
    return [
        {
            "artifact": a.alias,
            "role": a.role,
            "extraction_status": a.extraction_status,
            "lines": [
                {"n": n, "text": line} for n, line in enumerate((a.text or "").splitlines(), 1)
            ],
        }
        for a in artifacts
    ]
