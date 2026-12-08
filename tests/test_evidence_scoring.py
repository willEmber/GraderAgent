import json

from grader.domain import Artifact, Citation, Finding, ReviewResponse, Status
from grader.domain import TestResult as Result
from grader.evidence import align_citation, verify_citation, verify_finding
from grader.indexer import Anonymizer, find_members, llm_artifacts
from grader.review import review_evidence
from grader.scoring import score, total


def artifact(id="A0001.c", role="source", text="first line\nimplemented here\nthird line"):
    return Artifact(
        id=id,
        alias=id,
        relative_path="private_name/file.c",
        sha256="abc",
        media_type="text/plain",
        role=role,
        text=text,
    )


def test_quote_must_match_declared_lines():
    a = artifact()
    good = Citation(artifact=a.alias, start_line=2, end_line=2, excerpt="implemented here")
    assert verify_citation(good, [a])
    assert not verify_citation(good.model_copy(update={"start_line": 1, "end_line": 1}), [a])
    f = Finding(
        criterion_id="code",
        level="full",
        rationale="claim",
        citations=[good.model_copy(update={"excerpt": "invented"})],
    )
    checked = verify_finding(f, [a], ["source"])
    assert checked.level == "insufficient_evidence" and not checked.verified


def test_unique_original_quote_can_correct_line_numbers_without_changing_text():
    a = artifact(text="header\n  int unique(void) {\n    return 42;\n  }\nfooter")
    quote = Citation(
        artifact=a.alias,
        start_line=1,
        end_line=1,
        excerpt="int unique(void) { return 42; }",
    )
    corrected = align_citation(quote, [a])
    assert corrected.start_line == 2 and corrected.end_line == 4
    assert corrected.excerpt == quote.excerpt
    assert verify_citation(corrected, [a])
    assert quote.start_line == quote.end_line == 1
    finding = verify_finding(
        Finding(criterion_id="code", level="full", rationale="evidence", citations=[quote]),
        [a],
        ["source"],
    )
    assert finding.verified and finding.citations == [corrected]
    assert "1-1 -> 2-4" in finding.rationale


def test_ambiguous_or_invented_quotes_are_never_relocated():
    a = artifact(text="header\nreturn 0;\nreturn 0;\nfooter")
    for excerpt in ("return 0;", "return 99;"):
        quote = Citation(artifact=a.alias, start_line=1, end_line=1, excerpt=excerpt)
        assert align_citation(quote, [a]) == quote
        assert not verify_citation(quote, [a])
    wrong_file = Citation(artifact="A9999.c", start_line=1, end_line=1, excerpt="footer")
    assert align_citation(wrong_file, [a]) == wrong_file


def test_review_batches_bound_output_and_cover_every_relevant_line(course):
    rubric = course[2].rubric
    artifacts = [
        artifact("A0001.c", "source", "\n".join(f"source line {i}" for i in range(600))),
        artifact("A0002.md", "report", "\n".join(f"report line {i}" for i in range(600))),
        artifact("A0003.md", "ai_record", "AI record evidence"),
    ]
    seen = {}

    class Provider:
        model = "coverage-test"

        def complete(self, stage, system, payload, schema):
            assert stage == "review" and len(payload["criteria"]) <= 4
            if any(c["id"] == "team_docs" for c in payload["criteria"]):
                assert "不能因为无法观察答辩" in system
            findings = []
            for criterion in payload["criteria"]:
                covered = seen.setdefault(criterion["id"], set())
                for fragment in payload["artifacts"]:
                    assert fragment["role"] in criterion["roles"]
                    covered.update((fragment["artifact"], line["n"]) for line in fragment["lines"])
                fragment = payload["artifacts"][0]
                line = fragment["lines"][0]
                findings.append(
                    Finding(
                        criterion_id=criterion["id"],
                        level="full",
                        rationale="quoted evidence",
                        citations=[
                            Citation(
                                artifact=fragment["artifact"],
                                start_line=line["n"],
                                end_line=line["n"],
                                excerpt=line["text"],
                            )
                        ],
                    )
                )
            return ReviewResponse(findings=findings)

    findings, _, error = review_evidence(Provider(), artifacts, rubric, {}, 4000)
    assert not error and all(f.verified for f in findings)
    for category in rubric.categories:
        for item in category.items:
            for criterion in item.criteria:
                if criterion.source == "finding":
                    expected = {
                        (a.alias, n)
                        for a in artifacts
                        if a.role in criterion.roles
                        for n in range(1, len(a.text.splitlines()) + 1)
                    }
                    assert seen[criterion.id] == expected


def test_absence_requires_full_coverage_and_extraction():
    a = artifact()
    unread = artifact("A0002.c", text=None)
    f = Finding(
        criterion_id="code",
        level="absent",
        rationale="missing",
        checked_artifacts=[a.alias],
        citations=[Citation(artifact=a.alias, start_line=1, end_line=1, excerpt="first line")],
    )
    assert verify_finding(f, [a, unread], ["source"]).level == "insufficient_evidence"
    assert verify_finding(f, [a], ["source"]).level == "absent"


def test_unanalyzed_images_prevent_claiming_absence():
    a = artifact(role="report")
    a.sections = [{"extraction_status": "image_not_analyzed"}]
    finding = Finding(
        criterion_id="docs",
        level="absent",
        rationale="claim",
        checked_artifacts=[a.alias],
        citations=[Citation(artifact=a.alias, start_line=1, end_line=1, excerpt="first line")],
    )
    assert verify_finding(finding, [a], ["report"]).level == "insufficient_evidence"


def test_group_roster_is_read_from_report_layouts():
    table = find_members(
        "小组编号 | 7 | 指导教师 | 某教师\n专业班级 | 网安1班 | 实验日期 | 2026\n"
        "序号 | 姓名 | 学号 | 负责模块 / 个人贡献\n"
        "1 | 测试甲 | 2026123456 | 训练\n2 | 测试乙 | 2026123457 | 报告\n3 | 【填写】 | 【填写】 | \n"
        "诚信承诺\n成员姓名 | 负责模块 | 独立完成内容 | 本人确认\n【填写】 | 【填写】 | 【填写】 | 【签名】\n"
        "姓名 | 测试甲 | 学号 | 2026123456\n组别 |  | 负责模块 | 训练\n"
    )
    assert [(m["name"], m["student_id"], m["role"]) for m in table["members"]] == [
        ("测试甲", "2026123456", "训练"),
        ("测试乙", "2026123457", "报告"),
    ]
    assert (table["group_no"], table["class_name"]) == ("7", "网安1班")
    markdown = find_members("| 姓名 | 学号 |\n|---|---|\n| 测试甲 | 2026123456 |\n")
    assert [m["name"] for m in markdown["members"]] == ["测试甲"]
    inline = find_members("小组成员：测试甲（2026123456）、测试乙(2026123457)")
    assert [m["student_id"] for m in inline["members"]] == ["2026123456", "2026123457"]
    # Tables about anything else, and unfilled templates, name nobody.
    assert not find_members("name | value\nentropy | 7.5\n姓名 | 学号\n【填写】 | 【填写】")[
        "members"
    ]
    assert not find_members("姓名 | 学号\n组别 | \n班级 | \n待填写 | \n")["members"]


def test_anonymizer_does_not_disclose_paths_or_identity():
    anonymizer = Anonymizer("G001")
    text = "姓名：测试甲\n学号：2026123456\n邮箱 test@example.com"
    anonymizer.discover(text)
    redacted = anonymizer.apply(text)
    assert (
        "测试甲" not in redacted
        and "2026123456" not in redacted
        and "test@example.com" not in redacted
    )
    payload = json.dumps(llm_artifacts([artifact(text=redacted)]), ensure_ascii=False)
    assert "private_name" not in payload


def test_unresolved_total_is_null_and_defense_never_guessed(course):
    rubric = course[2].rubric
    tests = [
        Result(
            id=c.id,
            title=c.title,
            status=Status.PASS,
            attribution="student",
            reason="executed",
            evidence_refs=["run:1"],
        )
        for c in course[2].suite.cases
    ]
    findings = [
        Finding(criterion_id=c.id, level="full", rationale="grounded", verified=True)
        for cat in rubric.categories
        for item in cat.items
        for c in item.criteria
        if c.source == "finding"
    ]
    scores = score(rubric, tests, findings, {f.criterion_id: ["source:1"] for f in findings})
    assert total(scores) is None
    team = next(s for s in scores if s.id == "TEAM_DEFENSE")
    assert team.suggested_score is None and team.resolved_points == 2
    assert next(s for s in scores if s.id == "CSV_READ").suggested_score == 8


def test_deduction_requires_evidence_and_llm_fail_forces_review(course):
    rubric = course[2].rubric
    tests = [
        Result(
            id=c.id,
            title=c.title,
            status=Status.FAIL,
            attribution="student",
            reason="failure",
            oracle="llm_grounded",
        )
        for c in course[2].suite.cases
    ]
    findings = []
    scores = score(rubric, tests, findings, {})
    assert next(s for s in scores if s.id == "CSV_READ").suggested_score is None
    for result in tests:
        result.evidence_refs = ["run:1"]
    valid_findings = [
        Finding(criterion_id="read_code", level="full", rationale="code", verified=True)
    ]
    scores = score(rubric, tests, valid_findings, {"read_code": ["source:1"]})
    read = next(s for s in scores if s.id == "CSV_READ")
    assert read.suggested_score == 3 and read.review_status == "NEEDS_REVIEW"
