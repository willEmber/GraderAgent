from __future__ import annotations

from grader.domain import CriterionScore, Finding, Rubric, Score, Status, TestResult
from grader.task_config import TaskItem, TaskRubric, cents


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


def total(scores: list[Score], max_points: float = 100) -> float | None:
    values = [s.teacher_score if s.teacher_score is not None else s.suggested_score for s in scores]
    if any(v is None for v in values):
        return None
    result = round(sum(values), 4)
    if not 0 <= result <= max_points:
        raise ValueError("总分超出作业满分")
    return result


def summarize_item(
    item: TaskItem,
    category: str,
    criteria: list[CriterionScore],
    override: float | None = None,
) -> Score:
    settled, pending, suggested, evidence = 0, 0, 0, set()
    for c in criteria:
        evidence.update(c.evidence_refs)
        if c.teacher_points is None:
            settled += cents(c.resolved_points)
            pending += cents(c.pending_max_points)
        else:
            settled += cents(c.teacher_points)
        if c.suggested_points is not None:
            suggested += cents(c.suggested_points)
    fully_automatic = all(c.suggested_points is not None for c in criteria)
    teacher_completed = pending == 0 and any(c.teacher_points is not None for c in criteria)
    review = pending or any(c.needs_recheck for c in criteria)
    return Score(
        id=item.id,
        title=item.title,
        category=category,
        max_score=item.max_score,
        suggested_score=suggested / 100 if fully_automatic else None,
        teacher_score=override
        if override is not None
        else settled / 100
        if teacher_completed
        else None,
        resolved_points=settled / 100,
        pending_max_points=0 if override is not None else pending / 100,
        evidence_refs=sorted(evidence),
        reason="；".join(f"{c.id}: {c.reason}" for c in criteria),
        review_status="NEEDS_REVIEW" if review else "READY_FOR_REVIEW",
        criteria=criteria,
    )


def score_task(
    rubric: TaskRubric,
    tests: list[TestResult],
    findings: list[Finding],
    evidence: dict[str, list[str]],
) -> list[Score]:
    test_map = {t.id: t for t in tests}
    finding_map = {f.criterion_id: f for f in findings}
    scores = []
    for category in rubric.categories:
        for item in category.items:
            results = []
            for criterion in item.criteria:
                result = CriterionScore(
                    id=criterion.id,
                    max_points=criterion.points,
                    pending_max_points=criterion.points,
                    reason="待教师填写",
                )
                if criterion.source == "tests":
                    settled = pending = 0
                    for id, points in criterion.case_points.items():
                        case = test_map.get(id)
                        amount = None
                        if case and case.evidence_refs and case.status == Status.PASS:
                            amount = points
                        elif (
                            case
                            and case.evidence_refs
                            and case.status == Status.FAIL
                            and case.attribution == "student"
                            and case.oracle == "deterministic"
                        ):
                            amount = 0
                        result.cases[id] = amount
                        if amount is None:
                            pending += cents(points)
                        else:
                            settled += cents(amount)
                        if case:
                            result.evidence_refs.extend(case.evidence_refs)
                    result.resolved_points, result.pending_max_points = settled / 100, pending / 100
                    result.reason = f"用例已确定 {result.resolved_points:g} 分"
                elif criterion.source == "finding":
                    finding = finding_map.get(criterion.id)
                    levels = {level.id: level.points for level in criterion.levels}
                    refs = evidence.get(criterion.id, [])
                    result.reason = finding.rationale if finding else "没有足够材料证据"
                    if finding and finding.verified and finding.level in levels and refs:
                        result.resolved_points = levels[finding.level]
                        result.pending_max_points = 0
                        result.evidence_refs = refs
                if not result.pending_max_points:
                    result.suggested_points = result.resolved_points
                results.append(result)
            scores.append(summarize_item(item, category.id, results))
    return scores
