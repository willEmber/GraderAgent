import io
import stat
import zipfile

import pytest

from grader.domain import PolicyConfig
from grader.importer import UnsafeArchive, import_submission, inspect_zip
from grader.policy import PolicyError, validate_plan, validate_template


def archive(name, content=b"ok", mode=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
        info = zipfile.ZipInfo(name)
        if mode:
            info.external_attr = mode << 16
        z.writestr(info, content)
    return stream.getvalue()


@pytest.mark.parametrize(
    "name", ["../outside", "/etc/passwd", "C:/secret", "a/../../secret", r"a\..\secret", "a/./file"]
)
def test_traversal_rejected(name):
    with pytest.raises(UnsafeArchive):
        inspect_zip(archive(name), PolicyConfig(version="test"))


@pytest.mark.parametrize("mode", [stat.S_IFLNK | 0o777, stat.S_IFCHR | 0o600, stat.S_IFIFO | 0o600])
def test_links_and_special_entries_rejected(mode):
    with pytest.raises(UnsafeArchive):
        inspect_zip(archive("link", b"/etc/passwd", mode), PolicyConfig(version="test"))


def test_archive_bomb_and_nested_quota():
    with pytest.raises(UnsafeArchive):
        inspect_zip(
            archive("large", b"a" * 10000), PolicyConfig(version="test", max_extracted_mb=0)
        )


def test_nul_in_original_zip_name_rejected():
    info = zipfile.ZipInfo("safe")
    info.orig_filename = "safe\0../escape"
    from grader.importer import archive_name, safe_name

    with pytest.raises(UnsafeArchive):
        safe_name(archive_name(info), PolicyConfig(version="test"))


def test_path_collision_rejected_before_extraction():
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("a", b"file")
        z.writestr("a/b", b"nested")
    with pytest.raises(UnsafeArchive):
        inspect_zip(data.getvalue(), PolicyConfig(version="test"))
    with pytest.raises(UnsafeArchive):
        inspect_zip(
            archive("nested.zip", archive("deep.zip", archive("x"))),
            PolicyConfig(version="test", max_nested=1),
        )


def test_chinese_nested_names_and_original_retention(course, tmp_path):
    store, assignment, config = course
    payload = archive("中文目录/内部.zip", archive("深层/报告.md", "报告原文".encode()))
    path = tmp_path / "提交.zip"
    path.write_bytes(payload)
    id = import_submission(store, assignment, path, config.policy)
    record = store.get("submission", id)["data"]
    assert (store.root / record["original"]).read_bytes() == payload
    assert (
        store.root / "extracted" / id / "中文目录/内部.zip.contents/深层/报告.md"
    ).read_text() == "报告原文"
    assert (store.root / record["original"]).stat().st_mode & 0o222 == 0
    assert import_submission(store, assignment, path, config.policy) == id


def test_unsafe_package_kept_but_not_extracted(course, tmp_path):
    store, assignment, config = course
    p = tmp_path / "unsafe.zip"
    p.write_bytes(archive("../escape"))
    id = import_submission(store, assignment, p, config.policy)
    record = store.get("submission", id)["data"]
    assert record["flags"] == ["UNSAFE_ARCHIVE"]
    assert (store.root / record["original"]).exists()
    assert not (store.root / "extracted" / id).exists()
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize(
    "value",
    [
        "{API_KEY}",
        "{csv_path.__class__}",
        "{csv_path!r}",
        "{csv_path:>20}",
        "/etc/passwd",
        "../out",
        "@flags",
        "a\nb",
    ],
)
def test_untrusted_template_rejected(value):
    with pytest.raises(PolicyError):
        validate_template(value)


@pytest.mark.parametrize(
    "flag",
    [
        "-fplugin=/tmp/a.so",
        "-Wl,-rpath,/tmp",
        "-specs=a",
        "-B/tmp",
        "@args",
        "-o/etc/passwd",
        "-include/etc/passwd",
    ],
)
def test_compiler_extensions_rejected(course, tmp_path, flag):
    from conftest import synthetic

    _, _, artifacts, plan = synthetic(tmp_path, course)
    plan.targets[0].flags = [flag]
    with pytest.raises(PolicyError):
        validate_plan(plan, artifacts, course[2].suite.capabilities)


def test_precompiled_binary_cannot_be_a_source(course, tmp_path):
    from conftest import synthetic

    _, _, artifacts, plan = synthetic(tmp_path, course)
    artifacts[0].role = "binary"
    plan.targets[0].sources = [artifacts[0].alias]
    with pytest.raises(PolicyError):
        validate_plan(plan, artifacts, course[2].suite.capabilities)


def test_math_library_flag_is_safely_canonicalized(course, tmp_path):
    from conftest import synthetic

    from grader.domain import BuildTarget

    _, _, artifacts, plan = synthetic(tmp_path, course)
    data = plan.targets[0].model_dump()
    data["libs"] = ["-lm"]
    plan.targets[0] = BuildTarget.model_validate(data)
    assert plan.targets[0].libs == ["m"]
    validate_plan(plan, artifacts, course[2].suite.capabilities)


def test_invalid_adapter_quote_remains_blocked_and_feedback_contains_actual_source(
    course, tmp_path
):
    from conftest import synthetic

    _, _, artifacts, plan = synthetic(tmp_path, course)
    citation = plan.targets[0].citations[0]
    citation.start_line = citation.end_line = 1
    citation.excerpt = "invented source text"
    source = next(a for a in artifacts if a.alias == citation.artifact)
    with pytest.raises(PolicyError, match="invalid citations") as error:
        validate_plan(plan, artifacts, course[2].suite.capabilities)
    assert "actual_lines" in str(error.value)
    assert source.text.splitlines()[0] in str(error.value)
