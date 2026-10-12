from __future__ import annotations

import io
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from grader.domain import PolicyConfig, digest
from grader.store import Store, new_id


class UnsafeArchive(ValueError):
    pass


def archive_name(info: zipfile.ZipInfo) -> str:
    original_name = info.orig_filename
    if info.flag_bits & 0x800:
        return original_name
    raw = original_name.encode("cp437")
    for encoding in ("utf-8", "gbk", "cp437"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise UnsafeArchive("undecodable ZIP filename")


def safe_name(name: str, policy: PolicyConfig) -> str:
    if "\0" in name or "\\" in name or ":" in name or name.startswith("/"):
        raise UnsafeArchive("absolute/ambiguous archive path")
    p = PurePosixPath(name)
    if (
        not p.parts
        or any(x in {"..", "."} for x in name.rstrip("/").split("/"))
        or len(p.parts) > policy.max_depth
    ):
        raise UnsafeArchive("archive path traversal/depth exceeded")
    return p.as_posix()


def canonical_directory(source: Path, destination: Path, policy: PolicyConfig):
    count = size = 0
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for directory, dirs, files in os.walk(source, followlinks=False):
            for name in sorted(dirs + files):
                p = Path(directory) / name
                mode = p.lstat().st_mode
                relative = p.relative_to(source).as_posix()
                safe_name(relative, policy)
                if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                    raise UnsafeArchive("directory contains symlink or special file")
                if p.is_dir():
                    continue
                count += 1
                length = p.stat().st_size
                size += length
                if (
                    count > policy.max_files
                    or length > policy.max_file_mb * 1024**2
                    or size > policy.max_extracted_mb * 1024**2
                ):
                    raise UnsafeArchive("directory import quota exceeded")
                info = zipfile.ZipInfo(relative, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o444) << 16
                with p.open("rb") as src, archive.open(info, "w") as dst:
                    shutil.copyfileobj(src, dst)
            dirs.sort()


def inspect_zip(blob: bytes, policy: PolicyConfig) -> list[tuple[str, bytes]]:
    """Validate the complete recursive tree before writing any extracted file."""
    files: list[tuple[str, bytes]] = []
    names: set[str] = set()
    total = entries = 0

    def inspect(data: bytes, prefix: str = "", level: int = 0):
        nonlocal total, entries
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise UnsafeArchive("invalid ZIP") from exc
        with archive:
            infos = archive.infolist()
            compressed = sum(i.compress_size for i in infos)
            uncompressed = sum(i.file_size for i in infos)
            if (
                uncompressed > policy.max_extracted_mb * 1024**2
                or uncompressed > max(compressed, 1) * policy.max_ratio
            ):
                raise UnsafeArchive("archive size/compression ratio exceeded")
            for info in infos:
                entries += 1
                name = safe_name(prefix + archive_name(info), policy)
                mode = info.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if kind not in {0, stat.S_IFREG, stat.S_IFDIR} or info.flag_bits & 1:
                    raise UnsafeArchive("link/special/encrypted archive entry")
                if info.file_size > policy.max_file_mb * 1024**2 or entries > policy.max_files:
                    raise UnsafeArchive("file quota exceeded")
                if name in names:
                    raise UnsafeArchive("duplicate archive path")
                names.add(name)
                if info.is_dir():
                    continue
                total += info.file_size
                if total > policy.max_extracted_mb * 1024**2:
                    raise UnsafeArchive("recursive extraction quota exceeded")
                content = archive.read(info)
                files.append((name, content))
                if name.lower().endswith(".zip"):
                    if level >= policy.max_nested:
                        raise UnsafeArchive("nested ZIP depth exceeded")
                    inspect(content, name + ".contents/", level + 1)

    inspect(blob)
    for name, _ in files:
        parents = PurePosixPath(name).parents
        if any(str(parent) in {f for f, _ in files} for parent in parents if str(parent) != "."):
            raise UnsafeArchive("file/directory path collision")
    return files


def import_submission(store: Store, assignment: str, source: Path, policy: PolicyConfig) -> str:
    source = source.resolve()
    if source == store.root or source in store.root.parents:
        raise UnsafeArchive("input directory would include the grader workspace")
    if not source.exists():
        raise ValueError("input path does not exist")
    with tempfile.TemporaryDirectory(prefix="grader-import-") as scratch:
        archive = Path(scratch) / "input.zip"
        if source.is_dir():
            canonical_directory(source, archive, policy)
        elif source.is_file():
            if source.stat().st_size > policy.max_archive_mb * 1024**2:
                raise UnsafeArchive("archive size exceeded")
            shutil.copyfile(source, archive)
        else:
            raise UnsafeArchive("input is not a file/directory")
        if archive.stat().st_size > policy.max_archive_mb * 1024**2:
            raise UnsafeArchive("archive size exceeded")
        blob = archive.read_bytes()
    sha = digest(blob)
    for row in store.list("submission", assignment):
        if row["data"]["archive_hash"] == sha:
            return row["id"]
    original = store.root / "originals" / f"{sha}.zip"
    if not original.exists():
        original.write_bytes(blob)
        original.chmod(0o444)
    id = new_id("submission")
    # Numbered past the highest alias in use, so a deletion never makes two groups share one.
    taken = [int(row["data"]["group_alias"][1:]) for row in store.list("submission")]
    alias = f"G{max(taken, default=0) + 1:03}"
    data = {
        "archive_hash": sha,
        "group_alias": alias,
        "status": "IMPORTED",
        "flags": [],
        "assignment_id": assignment,
        "original": original.relative_to(store.root).as_posix(),
        "privacy": "heuristic_anonymization; roster recommended",
    }
    try:
        entries = inspect_zip(blob, policy)
        root = store.root / "extracted" / id
        root.mkdir()
        for name, content in entries:
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(content)
            dest.chmod(0o444)
        for p in sorted(root.rglob("*"), reverse=True):
            if p.is_dir():
                p.chmod(0o555)
        root.chmod(0o555)
    except (UnsafeArchive, zipfile.BadZipFile, RuntimeError) as exc:
        data.update(status="NEEDS_REVIEW", flags=["UNSAFE_ARCHIVE"], import_error=str(exc))
    store.put("submission", data, assignment, id)
    store.put(
        "identity_map", {"group_alias": alias, "input_name": source.name, "replacements": {}}, id
    )
    store.audit("submission.import", id, "local", "immutable submission archive", after=sha)
    return id
