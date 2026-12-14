#!/usr/bin/env python3
"""Change detection, tree mirroring, upload and pull-state helpers."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from file_transaction import atomic_write_bytes, rollback_paths
from manifest import parse_book_path
from path_safety import is_extract_artifact
from sync_lock import cache_lock


STATUS_LABELS = {"added": "新增", "modified": "修改", "deleted": "删除"}
PULL_STATE_FILENAME = "pull-state.tsv"
UNIX_TO_DOTNET_TICKS_OFFSET = 621355968000000000
ONEDRIVE_DEFAULTS = {
    "chinese-text": Path.home() / "OneDrive" / "某系列" / "X系列" / "EPUB",
    "japanese-text": Path.home() / "OneDrive" / "某系列" / "日文原文",
}

# 预发布分支上的成品只留在本地：流程 B/C 自动跳过 OneDrive 上传（等价 --no-upload）。
PRERELEASE_BRANCH_PREFIX = "prerelease/"

SIDE_DIRECTORIES = ("chinese-text", "japanese-text")
SIDE_LABELS = {"chinese-text": "中文", "japanese-text": "日文"}
EPUB_TEXT_SUFFIXES = frozenset({".xhtml", ".html", ".xml", ".opf", ".ncx", ".css", ".svg"})


def read_pull_state(cache_root: Path) -> dict[str, tuple[str, str]]:
    state_path = cache_root / PULL_STATE_FILENAME
    records: dict[str, tuple[str, str]] = {}
    if not state_path.is_file():
        return records
    for line in state_path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split("\t")
        if len(parts) == 4:
            records[f"{parts[0]}/{parts[1]}"] = (parts[2], parts[3])
    return records


def update_pull_state_record(
    cache_root: Path, book_key: str, mtime_ticks: int, size: int
) -> None:
    with cache_lock(cache_root):
        _update_pull_state_record(cache_root, book_key, mtime_ticks, size)


def _update_pull_state_record(
    cache_root: Path, book_key: str, mtime_ticks: int, size: int
) -> None:
    state_path = cache_root / PULL_STATE_FILENAME
    records = read_pull_state(cache_root)
    records[book_key] = (str(mtime_ticks), str(size))
    lines = []
    for key, (ticks, length) in sorted(records.items()):
        side, book = key.split("/", 1)
        lines.append(f"{side}\t{book}\t{ticks}\t{length}\n")
    atomic_write_bytes(state_path, "".join(lines).encode("utf-8"))


def current_git_branch(path: Path) -> str | None:
    """返回 path 所在 Git 工作区的当前分支名。

    非 Git 目录、游离 HEAD 或 git 不可用时返回 None。
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(path), "symbolic-ref", "--short", "-q", "HEAD"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def upload_block_reason(epub_root: Path) -> str | None:
    """EPUB/ 所在工作区处于预发布分支时返回阻断上传的原因，否则返回 None。

    按 EPUB/ 目录而非工具目录判定，使指向仓库外暂存目录的调用不受影响。
    """
    branch = current_git_branch(epub_root)
    if branch and branch.startswith(PRERELEASE_BRANCH_PREFIX):
        return f"当前分支 {branch} 是预发布分支（{PRERELEASE_BRANCH_PREFIX}*）"
    return None


def enforce_upload_block(epub_root: Path, no_upload: bool) -> bool:
    """预发布分支上强制跳过 OneDrive 上传；返回生效的 no_upload。

    已显式 --no-upload 时不重复提示。
    """
    if no_upload:
        return True
    reason = upload_block_reason(epub_root)
    if reason is None:
        return False
    print(f"[上传阻断] {reason}：本次不上传 OneDrive，只更新本地缓存与清单。")
    return True


def upload_book(packed_epub: Path, destination: Path, cache_root: Path, book_key: str) -> None:
    """Copy a packaged book, then record the uploaded file's timestamp and size.

    The caller owns direction, preflight checks and logging. Failed copies must
    never advance pull-state; errors propagate so the manifest is not advanced.
    """
    with cache_lock(cache_root):
        _upload_book(packed_epub, destination, cache_root, book_key)


def _upload_book(packed_epub: Path, destination: Path, cache_root: Path, book_key: str) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    state_path = cache_root / PULL_STATE_FILENAME
    fd, name = tempfile.mkstemp(
        prefix=".extract-upload-",
        suffix=".tmp",
        dir=destination.parent,
    )
    os.close(fd)
    temporary = Path(name)
    try:
        shutil.copy2(packed_epub, temporary)
        with rollback_paths([destination, state_path]):
            os.replace(temporary, destination)
            stat = destination.stat()
            update_pull_state_record(
                cache_root, book_key,
                stat.st_mtime_ns // 100 + UNIX_TO_DOTNET_TICKS_OFFSET,
                stat.st_size,
            )
    finally:
        temporary.unlink(missing_ok=True)


def remove_pull_state_record(cache_root: Path, book_key: str) -> bool:
    """从 pull-state.tsv 移除一本书的记录；返回是否实际移除。

    用于书籍已从缓存整体删除（如外典合订卷拆分、目录改名）后，
    同步清理拉取状态记录。
    """
    if not cache_root.is_dir():
        return False
    with cache_lock(cache_root):
        return _remove_pull_state_record(cache_root, book_key)


def _remove_pull_state_record(cache_root: Path, book_key: str) -> bool:
    state_path = cache_root / PULL_STATE_FILENAME
    if not state_path.is_file():
        return False
    side, book = book_key.split("/", 1)
    removed = False
    kept: list[str] = []
    for line in state_path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[0] == side and parts[1] == book:
            removed = True
            continue
        kept.append(line)
    if removed:
        atomic_write_bytes(state_path, "".join(f"{line}\n" for line in kept).encode("utf-8"))
    return removed


def missing_baseline_sides(
    cache_root: Path,
    baseline: dict[str, str],
    sides: tuple[str, ...] = SIDE_DIRECTORIES,
) -> list[str]:
    """返回「缓存里有书、基线里却一条记录都没有」的侧。

    某一侧的清单记录整侧缺失时，`detect_changes` 会把该侧每个文件都判成
    `added`——发布于是把整侧重新打包并重传，内容却没有任何变化。该状态意味着
    基线从未建立，或缓存被 `pull.ps1` 之外的途径整批替换过，必须在发布前修复
    （用 `python tools/manifest.py --update-books` 重建该侧基线）。
    缓存里本来就没有书的侧不算缺失。
    """
    missing: list[str] = []
    for side in sides:
        root = cache_root / side
        if not root.is_dir() or not any(p.is_dir() for p in root.iterdir()):
            continue
        prefix = side + "/"
        if not any(path.startswith(prefix) for path in baseline):
            missing.append(side)
    return missing


def _hash_book_bytes(rel_path: str, data: bytes, *, ignore_text_eol: bool) -> str:
    if ignore_text_eol and Path(rel_path).suffix.lower() in EPUB_TEXT_SUFFIXES:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def onedrive_book_matches_dir(
    epub_path: Path,
    book_dir: Path,
    *,
    ignore_text_eol: bool = False,
) -> bool | None:
    """OneDrive 的 `.epub` 解包后是否与目标书目录内容等价。

    `ignore_text_eol=True` 时仅对 `.gitattributes` 规定的 EPUB 文本后缀忽略
    CRLF/LF 差异；`mimetype` 与图片等二进制资源始终按原始字节严格比对。
    读不了包（文件缺失、不是合法 ZIP）时返回 `None`。
    """
    if not epub_path.is_file() or not book_dir.is_dir():
        return None
    try:
        with zipfile.ZipFile(epub_path) as archive:
            packed = {
                info.filename: _hash_book_bytes(
                    info.filename, archive.read(info), ignore_text_eol=ignore_text_eol,
                )
                for info in archive.infolist()
                if not info.is_dir() and info.filename
            }
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return None
    current: dict[str, str] = {}
    for path in book_dir.rglob("*"):
        if not path.is_file() or is_extract_artifact(path, root=book_dir):
            continue
        rel_path = path.relative_to(book_dir).as_posix()
        current[rel_path] = _hash_book_bytes(
            rel_path, path.read_bytes(), ignore_text_eol=ignore_text_eol,
        )
    return packed == current


def onedrive_book_matches_cache(
    epub_path: Path,
    book_dir: Path,
    *,
    ignore_text_eol: bool = False,
) -> bool | None:
    """OneDrive 的 `.epub` 解包后是否与缓存里同一本书内容等价。"""
    return onedrive_book_matches_dir(
        epub_path, book_dir, ignore_text_eol=ignore_text_eol,
    )


def detect_changes(
    current: dict[str, str], baseline: dict[str, str]
) -> dict[str, dict[str, str]]:
    changes: dict[str, dict[str, str]] = {}
    for path, hash_value in current.items():
        parsed = parse_book_path(path)
        if parsed is None:
            continue
        side, book, file_in_book = parsed
        if path not in baseline:
            status = "added"
        elif baseline[path] != hash_value:
            status = "modified"
        else:
            continue
        changes.setdefault(f"{side}/{book}", {})[file_in_book] = status

    for path in baseline.keys() - current.keys():
        parsed = parse_book_path(path)
        if parsed is None:
            continue
        side, book, file_in_book = parsed
        changes.setdefault(f"{side}/{book}", {})[file_in_book] = "deleted"
    return changes


def find_conflicts(
    book_key: str,
    cache_current: dict[str, str],
    epub_current: dict[str, str],
    baseline: dict[str, str],
) -> list[str]:
    """List cache edits that would be lost by an EPUB/ -> cache overwrite.

    A cache-vs-baseline change is not a conflict when EPUB/ already contains
    the same bytes. That happens when a one-off fix was applied to both copies
    without advancing manifest.json first.
    """
    prefix = book_key + "/"
    cache_book = {
        path.removeprefix(prefix): digest
        for path, digest in cache_current.items()
        if path.startswith(prefix)
    }
    epub_book = {
        path.removeprefix(prefix): digest
        for path, digest in epub_current.items()
        if path.startswith(prefix)
    }
    baseline_book = {
        path.removeprefix(prefix): digest
        for path, digest in baseline.items()
        if path.startswith(prefix)
    }
    conflicts: list[str] = []
    for file_in_book in sorted(cache_book.keys() | baseline_book.keys()):
        cache_hash = cache_book.get(file_in_book)
        baseline_hash = baseline_book.get(file_in_book)
        if cache_hash == baseline_hash:
            continue
        if cache_hash == epub_book.get(file_in_book):
            continue
        if baseline_hash is None:
            status = "added"
        elif cache_hash is None:
            status = "deleted"
        else:
            status = "modified"
        suffix = {
            "added": "（缓存有未发布新增）",
            "deleted": "（缓存有未发布删除）",
            "modified": "（缓存有未发布修改）",
        }[status]
        conflicts.append(f"{file_in_book} {suffix}")
    return conflicts


def sync_file_changes(
    source_book_dir: Path,
    destination_book_dir: Path,
    file_changes: dict[str, str],
    *,
    full_mirror: bool = False,
) -> tuple[int, int]:
    """Apply one book's explicit delta from source to destination.

    Missing added/modified sources are errors rather than silent skips, so a
    caller cannot advance its manifest after an incomplete mirror.
    """
    if not source_book_dir.is_dir():
        raise FileNotFoundError(f"源书籍目录不存在: {source_book_dir}")

    source_book_dir = source_book_dir.resolve()
    destination_book_dir = destination_book_dir.absolute()
    if (source_book_dir.is_relative_to(destination_book_dir.resolve())
            or destination_book_dir.resolve().is_relative_to(source_book_dir)):
        raise OSError("Source and destination books must not overlap")
    for name, status in file_changes.items():
        relative = Path(name)
        if (relative.is_absolute()
                or not (source_book_dir / relative).resolve().is_relative_to(source_book_dir)
                or not (destination_book_dir / relative).resolve().is_relative_to(
                    destination_book_dir.resolve())):
            raise OSError(f"Unsafe relative sync path: {name}")
        if status not in {"added", "modified", "deleted"}:
            raise ValueError(f"Unknown sync status: {status}")
        if status != "deleted" and not (source_book_dir / relative).is_file():
            raise FileNotFoundError(f"待同步源文件不存在: {source_book_dir / relative}")

    if not full_mirror:
        copied = deleted = 0
        with rollback_paths(destination_book_dir / name for name in file_changes):
            for name, status in file_changes.items():
                target = destination_book_dir / name
                if status == "deleted":
                    if target.is_file():
                        target.unlink()
                        deleted += 1
                else:
                    atomic_write_bytes(target, (source_book_dir / name).read_bytes())
                    copied += 1
        return copied, deleted

    destination_book_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(
        prefix=".extract-sync-",
        dir=destination_book_dir.parent,
    ))
    backup = staging / "previous"
    payload = staging / "payload"
    payload.mkdir()
    try:
        copied = 0
        for source in source_book_dir.rglob("*"):
            if not source.is_file() or is_extract_artifact(source.relative_to(source_book_dir)):
                continue
            if not source.resolve().is_relative_to(source_book_dir):
                raise OSError(f"Source resource escapes book: {source}")
            target = payload / source.relative_to(source_book_dir)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            copied += 1

        if destination_book_dir.exists():
            os.replace(destination_book_dir, backup)
        try:
            os.replace(payload, destination_book_dir)
        except BaseException:
            if backup.exists():
                try:
                    os.replace(backup, destination_book_dir)
                except OSError as exc:
                    raise OSError(f"Mirror rollback incomplete; recovery={backup}") from exc
            raise
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        return copied, 0
    finally:
        if not backup.exists():
            shutil.rmtree(staging, ignore_errors=True)
