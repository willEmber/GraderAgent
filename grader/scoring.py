from __future__ import annotations

from grader.domain import Finding, Rubric, Score, Status, TestResult


def score(
    rubric: Rubric,
    tests: list[TestResult],
    findings: list[Finding],
    finding_evidence: dict[str, list[str]],
) -> list[Score]:
    test_map = {t.id: t for t in tests}
    finding_map = {f.criterion_id: f for f in findings}
    scores = []
    for category in rubric.categories:
        for item in category.items:
            points, unresolved, refs, reasons, forced_review = 0.0, False, [], [], False
            for criterion in item.criteria:
                amount = None
                criterion_refs = []
                if criterion.source == "teacher_only":
                    reasons.append(f"{criterion.id}: 由教师填写")
                elif criterion.source == "tests":
                    cases = [test_map.get(id) for id in criterion.cases]
                    if all(c is not None and c.status in {Status.PASS, Status.FAIL} for c in cases):
                        amount = (
                            criterion.points
                            * sum(c.status == Status.PASS for c in cases)
                            / len(cases)
                        )
                        criterion_refs = [ref for c in cases for ref in c.evidence_refs]
                        forced_review |= any(
                            c.status == Status.FAIL and c.oracle == "llm_grounded" for c in cases
                        )
                        reasons.append(
                            f"{criterion.id}: {sum(c.status == Status.PASS for c in cases)}/{len(cases)} 教师测试通过"
                        )
                    else:
                        reasons.append(f"{criterion.id}: 测试尚未可靠判定")
                else:
                    finding = finding_map.get(criterion.id)
                    if finding and finding.verified and finding.level in rubric.levels:
                        amount = criterion.points * rubric.levels[finding.level]
                        criterion_refs = finding_evidence.get(criterion.id, [])
                        reasons.append(f"{criterion.id}: {finding.level}；{finding.rationale}")
                    else:
                        reasons.append(f"{criterion.id}: 证据不足")
                if amount is not None and amount < criterion.points and not criterion_refs:
                    amount = None
                    reasons.append(f"{criterion.id}: 扣分缺少证据，拒绝评分")
                if amount is None:
                    unresolved = True
                else:
                    points += amount
                refs.extend(criterion_refs)
            assert 0 <= points <= item.max_score + 1e-8
            scores.append(
                Score(
                    id=item.id,
                    title=item.title,
                    category=category.id,
                    max_score=item.max_score,
                    suggested_score=None if unresolved else round(points, 4),
                    resolved_points=round(points, 4),
                    reason="；".join(reasons),
                    evidence_refs=sorted(set(refs)),
                    review_status="NEEDS_REVIEW"
                    if unresolved or forced_review
                    else "READY_FOR_REVIEW",
                )
            )
    return scores


def provisional(scores: list[Score]) -> float:
    """Points settled so far; items nobody has scored yet contribute only their settled part."""
    return round(
        sum(
            s.teacher_score
            if s.teacher_score is not None
            else s.suggested_score
            if s.suggested_score is not None
            else s.resolved_points
            for s in scores
        ),
        4,
    )


def total(scores: list[Score]) -> float | None:
    values = [s.teacher_score if s.teacher_score is not None else s.suggested_score for s in scores]
    if any(v is None for v in values):
        return None
    result = round(sum(values), 4)
    if not 0 <= result <= 100:
        raise ValueError("total outside 0..100")
    return result
