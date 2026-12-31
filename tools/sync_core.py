#!/usr/bin/env python3
"""Change detection, tree mirroring, upload and pull-state helpers."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

if __package__:
    from .epub_ids import S6_DATE, book_id
    from .file_transaction import atomic_write_bytes, rollback_paths
    from .manifest import parse_book_path
    from .path_safety import EXTRACT_DIR_PREFIX, is_extract_artifact
    from .sync_lock import cache_lock
else:
    from epub_ids import S6_DATE, book_id
    from file_transaction import atomic_write_bytes, rollback_paths
    from manifest import parse_book_path
    from path_safety import EXTRACT_DIR_PREFIX, is_extract_artifact
    from sync_lock import cache_lock


STATUS_LABELS = {"added": "新增", "modified": "修改", "deleted": "删除"}
PULL_STATE_FILENAME = "pull-state.tsv"
UNIX_TO_DOTNET_TICKS_OFFSET = 621355968000000000
ONEDRIVE_DEFAULTS = {
    "chinese-text": Path.home() / "OneDrive" / "某系列" / "X系列" / "EPUB",
    "japanese-text": Path.home() / "OneDrive" / "某系列" / "日文原文",
}

# 预发布仅允许本卷流程 C，由本模块统一判定同步范围与参考路径。
PRERELEASE_BRANCH_PREFIX = "prerelease/"
LOCAL_CACHE_REL = Path(".cache/epub-work")
CATALOG_DATA_PATH = "site/catalog-data.js"
CATALOG_PREFIX = "window.INDEX_X_CATALOG = "
WORK_ID_RE = re.compile(rf"(?:S[1-4]_[0-9]{{2}}|S5_[0-9]{{2}}_[0-9]{{2}}|{S6_DATE})", re.ASCII)
_CATALOG_ID_RE = re.compile(rf"(?:S0_00|{WORK_ID_RE.pattern})", re.ASCII)
REPO_ROOT = Path(__file__).resolve().parents[1]

SIDE_DIRECTORIES = ("chinese-text", "japanese-text")
SIDE_MAP = {"chinese": "chinese-text", "japanese": "japanese-text"}
SIDE_PREFIXES: dict[str, str] = {
    **{side: side for side in SIDE_DIRECTORIES},
    **SIDE_MAP,
}
SIDE_LABELS = {"chinese-text": "中文", "japanese-text": "日文"}
EPUB_TEXT_SUFFIXES = frozenset({".xhtml", ".html", ".xml", ".opf", ".ncx", ".css", ".svg"})


def parse_only_books(raw: str, *, allow_empty: bool = False) -> list[str]:
    """解析逗号分隔的 `side/书目录`，保序去重并归一化 side 前缀。"""
    keys: list[str] = []
    seen: set[str] = set()
    for item in raw.split(","):
        entry = item.strip()
        if not entry:
            continue
        side, sep, book = entry.partition("/")
        if not sep or not book.strip():
            raise ValueError(f"项缺少 'side/书目录' 结构：{entry!r}")
        prefix = SIDE_PREFIXES.get(side.strip())
        if prefix is None:
            allowed = "／".join(SIDE_PREFIXES)
            raise ValueError(f"side 前缀 {side.strip()!r} 无法识别（可用：{allowed}）：{entry!r}")
        normalized = f"{prefix}/{book.strip()}"
        if normalized not in seen:
            seen.add(normalized)
            keys.append(normalized)
    if not keys and not allow_empty:
        raise ValueError("不能为空")
    return keys


@dataclass(frozen=True)
class SyncScope:
    """预发布仅允许本卷流程 C；正式范围仅剔除未入库的预发布中文卷。"""
    excluded: frozenset[str] = frozenset()
    preview: str | None = None

    def permits(self, key: str) -> bool:
        if self.preview:
            return key == self.preview
        side, _, directory = key.partition("/")
        return side != "chinese-text" or book_id(directory) not in self.excluded

    def select(self, requested: set[str]) -> set[str]:
        wrong = sorted(k for k in requested if not self.permits(k))
        if wrong:
            raise ValueError("选书超出当前分支同步范围，预发布卷仅在自己的工作树同步：" + "、".join(wrong))
        return {self.preview} if self.preview else requested


def validate_work_entry(key: str, directory: str) -> None:
    """只接受单个完整目录名，不能把登记值解释为路径、选书列表或通配模式。"""
    if (not isinstance(key, str) or not WORK_ID_RE.fullmatch(key)
            or not isinstance(directory, str) or not directory.startswith(f"【{key}】")
            or not directory[len(key) + 2:].strip() or directory.endswith((" ", "."))
            or re.search(r'[\x00-\x1f<>:"/\\|?*,]', directory)):
        raise ValueError(f"无效的预发布作品号或书目录：{key!r} / {directory!r}")


def load_catalog_data(root: Path) -> dict | None:
    """读取并校验 site/catalog-data.js；文件缺失时返回 None，损坏则阻断。"""
    path = root / CATALOG_DATA_PATH
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"{CATALOG_DATA_PATH} 不是普通文件")
    raw = path.read_text(encoding="utf-8").rstrip()
    if not raw.startswith(CATALOG_PREFIX) or not raw.endswith(";"):
        raise ValueError(f"{CATALOG_DATA_PATH} 的格式有误")
    try:
        data = json.loads(raw[len(CATALOG_PREFIX):-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"{CATALOG_DATA_PATH} JSON 解析失败：{exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("books"), list):
        raise ValueError(f"{CATALOG_DATA_PATH} 缺少有效的 books 列表")
    seen: set[str] = set()
    for entry in data["books"]:
        if not isinstance(entry, dict):
            raise ValueError(f"{CATALOG_DATA_PATH} 包含无效书目条目")
        uid = entry.get("id")
        if not isinstance(uid, str) or not _CATALOG_ID_RE.fullmatch(uid) or uid in seen:
            raise ValueError(f"{CATALOG_DATA_PATH} 存在无效或重复作品号：{uid!r}")
        seen.add(uid)
    return data


def preview_books(root: Path) -> dict[str, str]:
    """从 site/catalog-data.js 提取预发布登记：{作品号: 完整书目录名}。"""
    data = load_catalog_data(root)
    if data is None:
        return {}
    books: dict[str, str] = {}
    for entry in data["books"]:
        if "preview" in entry and not isinstance(entry["preview"], bool):
            raise ValueError(f"{CATALOG_DATA_PATH} 中 {entry['id']} 的 preview 标记必须为布尔值")
        if entry.get("preview") is not True:
            continue
        uid = entry["id"]
        if entry.get("status") != "pending":
            raise ValueError(f"{CATALOG_DATA_PATH} 中 {uid} 同时标为已成品与预发布")
        title = entry.get("title")
        if not isinstance(title, str):
            raise ValueError(f"{CATALOG_DATA_PATH} 中 {uid} 缺少书名")
        directory = f"【{uid}】{title}"
        validate_work_entry(uid, directory)
        books[uid] = directory
    return books


def preview_book_ids(root: Path) -> set[str]:
    return set(preview_books(root))


def japanese_reference(root: Path, cache: Path | None = None) -> Path:
    """联接工作树可只读复用主检出的日文源，不共用中文缓存或同步清单。"""
    if cache is not None:
        return cache / "japanese-text"
    relative = LOCAL_CACHE_REL / "japanese-text"
    local = root / relative
    if local.is_dir() or not (root / ".git").is_file():
        return local
    try:
        common = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8").strip()
    except (OSError, subprocess.SubprocessError):
        return local
    shared = Path(common).parent / relative
    return shared if shared.is_dir() else local


def _git_repo_root(path: Path) -> Path | None:
    return next((p for p in (path, *path.parents) if (p / ".git").exists()), None)


def _is_production_path(path: Path) -> bool:
    resolved = path.resolve()
    return (any(p.casefold() == "onedrive" or p.casefold().startswith("onedrive - ")
                for p in resolved.parts)
            or any(resolved.is_relative_to(Path(location).resolve())
                   for var in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
                   if (location := os.environ.get(var)))
            or any(resolved.is_relative_to(p.resolve()) for p in ONEDRIVE_DEFAULTS.values()))


def _git_stdout(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=False,
        timeout=15,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} 失败")
    return result.stdout.decode("utf-8").rstrip("\n")


def _archived_ids(root: Path, rev: str) -> set[str]:
    names = _git_stdout(root, "ls-tree", "-z", "-d", "--name-only", rev, "EPUB/").split("\0")
    ids: set[str] = set()
    for path in filter(None, names):
        key = book_id(path.removeprefix("EPUB/"))
        if not key or key in ids:
            raise ValueError(f"归档作品号缺失或重复：{path}")
        ids.add(key)
    return ids


def _unreleased_ids(root: Path) -> frozenset[str]:
    reserved = preview_book_ids(root)
    branches = _git_stdout(root, "for-each-ref", "--format=%(refname:strip=3)", "refs/heads/" + PRERELEASE_BRANCH_PREFIX)
    pending = {name for name in branches.splitlines() if WORK_ID_RE.fullmatch(name)} - reserved
    if pending:
        master = _git_stdout(root, "for-each-ref", "--format=%(objectname)", "refs/heads/master")
        if master:
            pending -= _archived_ids(root, master)
    return frozenset(reserved | pending)


def _preview_scope(root: Path, cache: Path, wid: str) -> SyncScope:
    if not (root / ".git").is_file():
        raise ValueError("预发布同步须使用独立 Git worktree，禁止在主检出沿用正式缓存")
    directory = preview_books(root).get(wid)
    if directory is None:
        raise ValueError(f"预发布分支 {wid} 尚未在 {CATALOG_DATA_PATH} 登记，不能确定本卷同步范围")
    master = _git_stdout(root, "for-each-ref", "--format=%(objectname)", "refs/heads/master")
    if master and wid in _archived_ids(root, master):
        raise ValueError(f"{wid} 已正式入库，请在 master 维护，旧分支仅供追溯")
    if not cache.is_relative_to(root / ".cache") or cache == root / ".cache" or _is_production_path(cache):
        raise ValueError("预发布缓存必须位于本卷工作树自己的 .cache 子目录")
    for sub in ("chinese-text", "packed-epubs", "packed-epubs/chinese-text", "manifest.json",
                f"chinese-text/{directory}", f"packed-epubs/chinese-text/{directory}.epub"):
        if (cache / sub).resolve() != cache / sub:
            raise ValueError(f"预发布缓存不能经链接写入其他位置：{sub}")
    book = root / "EPUB" / directory
    if not book.is_dir() or book.resolve() != book:
        raise ValueError(f"本卷归档缺失或为链接：{directory}")
    return SyncScope(preview=f"chinese-text/{directory}")


def inspect_scope(
    epub: Path,
    cache: Path,
    *,
    mode: str,
    destinations: tuple[Path, ...] = (),
) -> SyncScope:
    """检查归档、缓存所属工作树及同步授权；非生产目录仍支持外部暂存和离线测试。"""
    epub = epub.resolve()
    cache = cache.resolve()
    root = _git_repo_root(epub)
    owner = _git_repo_root(cache)
    if owner and owner != root:
        raise ValueError("缓存与归档属于不同的 Git 工作树，禁止交叉同步")
    branch = current_git_branch(root) if root else None
    if root != REPO_ROOT and (REPO_ROOT / ".git").is_file():
        caller = current_git_branch(REPO_ROOT)
        if caller and caller.startswith(PRERELEASE_BRANCH_PREFIX):
            raise ValueError("预发布工作树不能代其他工作树执行同步")
    if branch and branch.startswith(PRERELEASE_BRANCH_PREFIX):
        if mode not in ("auto", "C") or epub != root / "EPUB":
            raise ValueError("预发布工作树仅允许流程 C 从本卷归档更新独立缓存，禁止拉取和反写归档")
        return _preview_scope(root, cache, branch.removeprefix(PRERELEASE_BRANCH_PREFIX))
    if root and not branch:
        raise ValueError("Git 工作树分支未知或 HEAD 游离，禁止同步")
    if any(_is_production_path(path) for path in destinations) and (
        branch != "master" or epub != root / "EPUB"
    ):
        raise ValueError("只有 master 正式归档可上传 OneDrive，暂存验证请使用隔离输出目录")
    return SyncScope(_unreleased_ids(root)) if root else SyncScope()


def publication_scope(args: argparse.Namespace, mode: str) -> SyncScope:
    sides = getattr(args, "side", "chinese")
    destinations = []
    if not (args.no_upload or getattr(args, "sync_only", False)):
        for side in ("chinese", "japanese"):
            path = getattr(args, side + "_onedrive", None)
            if path and sides in ("all", side):
                destinations.append(path)
    scope = inspect_scope(args.epub, args.cache, mode=mode, destinations=tuple(destinations))
    if scope.preview and (sides == "japanese" or getattr(args, "source", "auto") not in ("auto", "epub")):
        raise ValueError("预发布工作树仅允许本卷中文归档执行流程 C")
    return scope


def initialize_preview(args: argparse.Namespace, mode: str) -> None:
    """首次真实执行时才创建独立缓存根，随后由原同步锁保护扫描与写入。"""
    if not args.dry_run and not args.cache.exists() and publication_scope(args, mode).preview:
        args.cache.mkdir(parents=True, exist_ok=True)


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
    """返回预发布分支的本地镜像提示。正式目标授权由 inspect_scope 单独判定。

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
    current_files: dict[str, tuple[Path, int]] = {}
    stack: list[tuple[Path, str]] = [(book_dir, "")]
    while stack:
        cur, prefix = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                name = entry.name
                if name.casefold().startswith(EXTRACT_DIR_PREFIX):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append((Path(entry.path), f"{prefix}{name}/"))
                elif entry.is_file(follow_symlinks=False):
                    current_files[f"{prefix}{name}"] = (Path(entry.path), entry.stat(follow_symlinks=False).st_size)
    try:
        with zipfile.ZipFile(epub_path) as archive:
            zip_infos = {
                info.filename: info
                for info in archive.infolist()
                if not info.is_dir() and info.filename
            }
            if zip_infos.keys() != current_files.keys():
                return False
            for rel_path, info in zip_infos.items():
                local_path, local_size = current_files[rel_path]
                is_text = ignore_text_eol and os.path.splitext(rel_path)[1].lower() in EPUB_TEXT_SUFFIXES
                if not is_text and info.file_size != local_size:
                    return False
                packed_hash = _hash_book_bytes(
                    rel_path, archive.read(info), ignore_text_eol=ignore_text_eol,
                )
                local_hash = _hash_book_bytes(
                    rel_path, local_path.read_bytes(), ignore_text_eol=ignore_text_eol,
                )
                if packed_hash != local_hash:
                    return False
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return None
    return True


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
    destination_resolved = destination_book_dir.resolve()
    if (source_book_dir.is_relative_to(destination_resolved)
            or destination_resolved.is_relative_to(source_book_dir)):
        raise OSError("Source and destination books must not overlap")
    for name, status in file_changes.items():
        relative = Path(name)
        if (relative.is_absolute()
                or not (source_book_dir / relative).resolve().is_relative_to(source_book_dir)
                or not (destination_book_dir / relative).resolve().is_relative_to(
                    destination_resolved)):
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
