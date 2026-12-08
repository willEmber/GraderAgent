import re
from itertools import islice

from grader.domain import Artifact, Citation, Finding, digest


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def verify_citation(citation: Citation, artifacts: list[Artifact]) -> bool:
    artifact = next((a for a in artifacts if a.alias == citation.artifact), None)
    if artifact is None or artifact.text is None:
        return False
    lines = artifact.text.splitlines()
    if citation.end_line > len(lines):
        return False
    fragment = "\n".join(lines[citation.start_line - 1 : citation.end_line])
    excerpt = normalize(citation.excerpt)
    return bool(excerpt) and excerpt in normalize(fragment)


def align_citation(citation: Citation, artifacts: list[Artifact]) -> Citation:
    """Correct a location only when the unchanged quote uniquely matches original text."""
    if verify_citation(citation, artifacts):
        return citation
    artifact = next((a for a in artifacts if a.alias == citation.artifact), None)
    if artifact is None or artifact.text is None:
        return citation
    words = citation.excerpt.split()
    if not words:
        return citation
    pattern = r"\s+".join(re.escape(word) for word in words)
    matches = list(islice(re.finditer(pattern, artifact.text), 2))
    if len(matches) != 1:
        return citation
    match = matches[0]
    return citation.model_copy(
        update={
            "start_line": artifact.text.count("\n", 0, match.start()) + 1,
            "end_line": artifact.text.count("\n", 0, match.end() - 1) + 1,
        }
    )


def verify_finding(
    finding: Finding, artifacts: list[Artifact], relevant_roles: list[str]
) -> Finding:
    aligned = [align_citation(c, artifacts) for c in finding.citations]
    changes = [
        f"{before.artifact}:{before.start_line}-{before.end_line} -> {after.start_line}-{after.end_line}"
        for before, after in zip(finding.citations, aligned, strict=True)
        if before != after
    ]
    valid = [c for c in aligned if verify_citation(c, artifacts)]
    relevant = [a for a in artifacts if a.role in relevant_roles]
    covered = all(
        a.text is not None
        and a.alias in finding.checked_artifacts
        and not any(s.get("extraction_status") == "image_not_analyzed" for s in a.sections)
        for a in relevant
    )
    finding = finding.model_copy(update={"citations": valid, "verified": bool(valid)})
    if changes:
        finding.rationale += "；原文唯一匹配校正引文行号：" + ", ".join(changes)
    if not valid or finding.level == "absent" and not covered:
        finding.level = "insufficient_evidence"
        finding.verified = False
        finding.rationale += "；引文或材料覆盖不足，转人工复核"
    return finding


def citation_evidence(citation: Citation, artifact: Artifact) -> dict:
    strength = (
        "direct"
        if artifact.role == "source"
        else "asserted"
        if artifact.role == "log"
        else "indirect"
    )
    return {
        "kind": artifact.role,
        "path": artifact.alias,
        "line_or_section": f"{citation.start_line}-{citation.end_line}",
        "content_excerpt": citation.excerpt,
        "strength": strength,
        "hash": digest(citation.model_dump()),
        "artifact_hash": artifact.sha256,
    }
