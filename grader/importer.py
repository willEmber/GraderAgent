from __future__ import annotations

import io
import os
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from sqlalchemy import select

from grader.domain import PolicyConfig, digest
from grader.store import Store, new_id


class UnsafeArchive(ValueError):
    pass


def active_submissions(batch: dict) -> list[str]:
    picks = set(batch.get("effective_submissions", {}).values())
    alternatives = set(batch.get("alternate_submissions", []))
    return [id for id in batch["submission_ids"] if id in picks or id not in alternatives]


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


def import_submission(
    store: Store,
    assignment: str,
    source: Path,
    policy: PolicyConfig,
    *,
    batch: str | None = None,
    upload_key: str | None = None,
    owner_key: str | None = None,
    allow_duplicate: bool = False,
    document_formats: set[str] | None = None,
) -> str:
    source = source.resolve()
    if source == store.root or source in store.root.parents:
        raise UnsafeArchive("input directory would include the grader workspace")
    if not source.exists():
        raise ValueError("input path does not exist")
    with tempfile.TemporaryDirectory(prefix="grader-import-") as scratch:
        archive = Path(scratch) / "input.zip"
        material_hash = None
        if source.is_dir():
            canonical_directory(source, archive, policy)
        elif source.is_file():
            if source.stat().st_size > policy.max_archive_mb * 1024**2:
                raise UnsafeArchive("archive size exceeded")
            suffix = source.suffix.lower().lstrip(".")
            if suffix in (document_formats or set()):
                if source.stat().st_size > policy.max_file_mb * 1024**2:
                    raise UnsafeArchive("file quota exceeded")
                content = source.read_bytes()
                check_document(suffix, content)
                material_hash = digest([suffix, digest(content)])
                name = safe_name(source.name, policy)
                with zipfile.ZipFile(archive, "w") as wrapper:
                    wrapper.writestr(zipfile.ZipInfo(name), content)
            elif document_formats is not None and suffix != "zip":
                raise ValueError("此作业不接收该文件格式")
            else:
                shutil.copyfile(source, archive)
        else:
            raise UnsafeArchive("input is not a file/directory")
        if archive.stat().st_size > policy.max_archive_mb * 1024**2:
            raise UnsafeArchive("archive size exceeded")
        blob = archive.read_bytes()
    sha = digest(blob)
    material_hash = material_hash or sha
    with store.write() as conn:
        if batch:
            scope = store.get("batch", batch)["data"]
            if scope["assignment_id"] != assignment:
                raise ValueError("批次与作业版本不匹配")
            candidates = [store.get("submission", id) for id in scope["submission_ids"]]
            receipts = store.upload_receipts
            if upload_key:
                received = (
                    conn.execute(
                        select(receipts).where(
                            receipts.c.batch_id == batch,
                            receipts.c.upload_key == upload_key,
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if received:
                    if (
                        received["material_hash"] != material_hash
                        or received["owner_key"] != owner_key
                    ):
                        raise ValueError("上传重试编号已用于不同的材料或提交人")
                    return received["submission_id"]
        else:
            candidates = [
                r for r in store.list("submission", assignment) if not r["data"].get("batch_id")
            ]
        for row in candidates:
            data = row["data"]
            same = data.get("material_hash", data["archive_hash"]) == material_hash
            if upload_key and data.get("upload_key") == upload_key:
                if not same or data.get("owner_key") != owner_key:
                    raise ValueError("上传重试编号已用于不同的材料或提交人")
                return row["id"]
        for row in candidates:
            data = row["data"]
            same = data.get("material_hash", data["archive_hash"]) == material_hash
            if same and owner_key == data.get("owner_key") and (owner_key or not allow_duplicate):
                if batch and upload_key:
                    conn.execute(
                        receipts.insert().values(
                            batch_id=batch,
                            upload_key=upload_key,
                            submission_id=row["id"],
                            material_hash=material_hash,
                            owner_key=owner_key,
                        )
                    )
                return row["id"]
        id = record_submission(
            store,
            assignment,
            source.name,
            policy,
            blob,
            sha,
            material_hash,
            batch,
            upload_key,
            owner_key,
        )
        if batch:
            conn.execute(
                store.batch_submissions.insert().values(
                    submission_id=id,
                    batch_id=batch,
                    material_hash=material_hash,
                    owner_key=owner_key,
                    upload_key=upload_key,
                )
            )
            if upload_key:
                conn.execute(
                    receipts.insert().values(
                        batch_id=batch,
                        upload_key=upload_key,
                        submission_id=id,
                        material_hash=material_hash,
                        owner_key=owner_key,
                    )
                )
            scope["submission_ids"].append(id)
            if owner_key:
                picks = scope.setdefault("effective_submissions", {})
                if owner_key in picks:
                    scope.setdefault("alternate_submissions", []).append(id)
                else:
                    picks[owner_key] = id
            store.update("batch", batch, scope)
        return id


def check_document(suffix: str, content: bytes):
    valid = bool(content)
    if suffix == "pdf":
        valid = content.startswith(b"%PDF")
    elif suffix == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                archive.getinfo("word/document.xml")
                archive.getinfo("[Content_Types].xml")
        except (zipfile.BadZipFile, KeyError):
            valid = False
    elif suffix in {"md", "txt"}:
        valid = (
            valid and b"\0" not in content and not content.startswith((b"MZ", b"\x7fELF", b"PK"))
        )
    if not valid:
        raise ValueError("文件内容与所选文档格式不符")


def record_submission(
    store: Store,
    assignment: str,
    input_name: str,
    policy: PolicyConfig,
    blob: bytes,
    sha: str,
    material_hash: str,
    batch: str | None,
    upload_key: str | None,
    owner_key: str | None,
) -> str:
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
        "batch_id": batch,
        "material_hash": material_hash,
        "upload_key": upload_key,
        "owner_key": owner_key,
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
        "identity_map", {"group_alias": alias, "input_name": input_name, "replacements": {}}, id
    )
    store.audit("submission.import", id, "local", "immutable submission archive", after=sha)
    return id


def reuse_batch(store: Store, source_batch: str, version: str, name: str, actor: str) -> str:
    from grader.config import frozen

    config = frozen(store, version)
    with store.write():
        source = store.get("batch", source_batch)["data"]
        id = store.put(
            "batch",
            {
                "assignment_id": version,
                "name": name,
                "created_by": actor,
                "submission_ids": [],
                "import_errors": [],
                "source_batch_id": source_batch,
            },
            version,
        )
        for origin in active_submissions(source):
            old = store.get("submission", origin)["data"]
            key = old.get("owner_key")
            copied = import_submission(
                store,
                version,
                store.root / old["original"],
                config.policy,
                batch=id,
                owner_key=key,
                upload_key=origin,
                allow_duplicate=not key,
            )
            record = store.get("submission", copied)["data"]
            if not record.get("origin_submission_id"):
                record["origin_submission_id"] = origin
                store.update("submission", copied, record)
                source_identity = store.list("identity_map", origin)[0]["data"]
                identity = store.list("identity_map", copied)[0]
                store.update(
                    "identity_map",
                    identity["id"],
                    source_identity
                    | {
                        "group_alias": record["group_alias"],
                        "replacements": {},
                    },
                )
                store.audit("submission.copy", copied, actor, "复用历史收件", before=origin)
        return id
