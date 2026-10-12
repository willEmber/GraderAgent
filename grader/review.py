from __future__ import annotations

import json

from grader.domain import Artifact, Finding, ReviewResponse, Rubric
from grader.evidence import verify_finding
from grader.indexer import llm_artifacts
from grader.llm import LLMError, Provider

REVIEW_PROMPT = """你是证据审查员，按提供准则判断档位，不计算任何分数。
full/mostly/partial/absent 必须有材料原文引文，且判断范围与引文相符。
材料不足用 insufficient_evidence，不以缺文件断定未完成。
absent 必须列出 checked_artifacts，证明检查全部相关材料。
学生日志、截图、“全部通过”是自述，不能当作教师独立测试。
训练、指标与混淆矩阵是选做，不因缺少而降低基础档位。
个人答辩只能教师评，不判断答辩表现。A/B 诊断至少完整完成一种即满足要求。
记录提示词、取舍理由、验证方式、复现定位与回归证据。
给定的是完整材料的一个分段；只判断该段能证明的内容，不能声称检查过其他分段。
checked_artifacts 填实际读取的 artifact 别名，引用其原始行号。
每个准则只输出一条 Finding，每条最多两个引文，每个引文通常只需 1–3 行原文；不要长段复制材料。
只回答本次 criteria 中的准则，rationale 尽量不超过 150 汉字，选做记录用简短说明。
"""


def review_chunks(artifacts: list[Artifact], max_chars: int) -> list[list[dict]]:
    chunks, current, size = [], [], 0
    # Keep all lines, split long files, preserve original line numbers; no sampling/truncation.
    for artifact in llm_artifacts(artifacts):
        lines = artifact.pop("lines")
        fragments = []
        fragment, length = [], 0
        for line in lines:
            cost = len(json.dumps(line, ensure_ascii=False))
            if fragment and length + cost > max_chars // 2:
                fragments.append({**artifact, "lines": fragment})
                fragment, length = [], 0
            fragment.append(line)
            length += cost
        fragments.append({**artifact, "lines": fragment})
        for fragment in fragments:
            cost = len(json.dumps(fragment, ensure_ascii=False))
            if current and size + cost > max_chars:
                chunks.append(current)
                current, size = [], 0
            current.append(fragment)
            size += cost
    if current:
        chunks.append(current)
    return chunks


def review_evidence(
    provider: Provider | None,
    artifacts: list[Artifact],
    rubric: Rubric,
    execution: dict,
    max_chars: int,
) -> tuple[list[Finding], dict, bool]:
    criteria = [
        c
        for category in rubric.categories
        for item in category.items
        for c in item.criteria
        if c.source == "finding"
    ]
    relevant = [a for a in artifacts if a.role in {r for c in criteria for r in c.roles}]
    output: dict[str, list[Finding]] = {c.id: [] for c in criteria}
    optional, error = {}, False
    # Batch by evidence roles, then by criteria. A full-material request with all
    # criteria exceeded the provider's output budget on real submissions. Splitting
    # criteria bounds response size without dropping any relevant material lines.
    groups: dict[tuple[str, ...], list] = {}
    for criterion in criteria:
        groups.setdefault(tuple(sorted(criterion.roles)), []).append(criterion)
    requests = []
    for roles, group in groups.items():
        material_chunks = review_chunks([a for a in relevant if a.role in roles], max_chars)
        for start in range(0, len(group), 4):
            selected = group[start : start + 4]
            requests.extend((selected, chunk) for chunk in material_chunks)
    for selected, chunk in requests:
        if provider is None:
            error = True
            break
        try:
            mixed_items = [
                item
                for category in rubric.categories
                for item in category.items
                if any(c.id in {x.id for x in selected} for c in item.criteria)
                and any(c.source == "teacher_only" for c in item.criteria)
            ]
            system = REVIEW_PROMPT
            if mixed_items:
                system += (
                    "\n本次涉及含教师专评部分的子项：上传材料准则只评价分工与材料质量。"
                    "答辩及个人现场表现由独立 teacher_only 准则评分，"
                    "不能因为无法观察答辩而降低任何本次 finding 的档位。"
                )
            response = provider.complete(
                "review",
                system,
                {
                    "criteria": [c.model_dump() for c in selected],
                    "artifacts": chunk,
                    "teacher_execution": execution,
                    "optional_records": rubric.optional_records,
                },
                ReviewResponse,
            )
        except LLMError:
            error = True
            continue
        chunk_ids = {a["artifact"] for a in chunk}
        selected_ids = {c.id for c in selected}
        for finding in response.findings:
            if finding.criterion_id not in selected_ids:
                continue
            # The provider cannot claim coverage of files never sent in this request.
            finding.checked_artifacts = [a for a in finding.checked_artifacts if a in chunk_ids]
            output[finding.criterion_id].append(finding)
        optional.update(
            {k: v for k, v in response.optional_records.items() if k in rubric.optional_records}
        )
    findings = []
    rank = {"full": 4, "mostly": 3, "partial": 2, "absent": 1, "insufficient_evidence": 0}
    for criterion in criteria:
        candidates = output[criterion.id]
        if not candidates:
            findings.append(
                Finding(
                    criterion_id=criterion.id,
                    level="insufficient_evidence",
                    rationale="没有有效审查响应",
                )
            )
            continue
        # Validate quotes before selecting a level; invalid positive claims cannot eclipse valid ones.
        validated = [
            verify_finding(f, artifacts, []) if f.level != "absent" else f for f in candidates
        ]
        best = max(validated, key=lambda f: rank[f.level])
        merged = best.model_copy(
            update={
                "citations": [c for f in validated for c in f.citations],
                "checked_artifacts": sorted({a for f in candidates for a in f.checked_artifacts}),
            }
        )
        if error and merged.level == "absent":
            merged.level = "insufficient_evidence"
        findings.append(verify_finding(merged, artifacts, criterion.roles))
    return findings, optional, error
