#!/usr/bin/env python3
"""Generate and load the EPUB cache manifest (SHA-256 file hashes).

Used by pull.ps1 (after extraction) and publish.py (for change detection).
Run directly to (re)generate the manifest:

    python tools/manifest.py
    python tools/manifest.py --cache path/to/cache
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from path_safety import EXTRACT_DIR_PREFIX, is_extract_artifact  # noqa: E402
from file_transaction import atomic_write_bytes  # noqa: E402
from sync_lock import SyncLockBusy, cache_lock  # noqa: E402

_HASH_PARALLEL_THRESHOLD = 200

REPO_ROOT = TOOLS_DIR.parent
DEFAULT_CACHE = REPO_ROOT / ".cache" / "epub-work"
MANIFEST_FILENAME = "manifest.json"
SIDE_DIRECTORIES = ("chinese-text", "japanese-text")
_BOOK_KEY_RE = re.compile(r"^(chinese-text|japanese-text)/[^/\\]+$")
RACY_MARGIN_NS = 2_000_000_000


def compute_hash(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _stat_cached_hash(
    path: Path,
    rel_key: str,
    stat_cache: dict[str, list] | None,
    cutoff_ns: int,
    out_stats: dict[str, list] | None,
) -> str:
    st = path.stat()
    mtime_ns = st.st_mtime_ns
    size = st.st_size
    if stat_cache is not None and cutoff_ns > 0:
        entry = stat_cache.get(rel_key)
        if (
            isinstance(entry, (list, tuple))
            and len(entry) == 3
            and entry[0] == mtime_ns
            and entry[1] == size
            and isinstance(entry[2], str)
            and mtime_ns <= cutoff_ns - RACY_MARGIN_NS
        ):
            if out_stats is not None:
                out_stats[rel_key] = [mtime_ns, size, entry[2]]
            return entry[2]
    digest = compute_hash(path)
    if out_stats is not None:
        out_stats[rel_key] = [mtime_ns, size, digest]
    return digest


def _iter_book_files(book_dir: Path, rel_prefix: str):
    """Stack-walk a book directory via os.scandir, pruning .extract-* subtrees."""
    stack: list[tuple[Path, str]] = [(book_dir, rel_prefix)]
    while stack:
        current_dir, prefix = stack.pop()
        with os.scandir(current_dir) as it:
            for entry in it:
                name = entry.name
                if name.casefold().startswith(EXTRACT_DIR_PREFIX):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append((Path(entry.path), f"{prefix}{name}/"))
                elif entry.is_file(follow_symlinks=False):
                    yield Path(entry.path), f"{prefix}{name}", entry.stat(follow_symlinks=False)


def _hash_pending_files(
    to_hash: list[tuple[str, Path, int, int]],
    files: dict[str, str],
    out_stats: dict[str, list] | None,
) -> None:
    if not to_hash:
        return
    if len(to_hash) >= _HASH_PARALLEL_THRESHOLD:
        workers = min(8, os.cpu_count() or 1)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            digests = list(pool.map(compute_hash, (item[1] for item in to_hash)))
    else:
        digests = [compute_hash(item[1]) for item in to_hash]
    for (rel_key, _path, mtime_ns, size), digest in zip(to_hash, digests):
        files[rel_key] = digest
        if out_stats is not None:
            out_stats[rel_key] = [mtime_ns, size, digest]


def collect_book_stats(root: Path, book_key: str, *, is_epub_root: bool = False) -> dict[str, list]:
    """扫描单本书（或镜像写入后）的 `(mtime_ns, size, sha256)` 缓存条目。"""
    side, book_name = book_key.split("/", 1)
    book_dir = (root / book_name) if is_epub_root else (root / side / book_name)
    stats: dict[str, list] = {}
    if not book_dir.is_dir():
        return stats
    prefix = f"chinese-text/{book_name}/" if is_epub_root else f"{side}/{book_name}/"
    for path, key, st in _iter_book_files(book_dir, prefix):
        stats[key] = [st.st_mtime_ns, st.st_size, compute_hash(path)]
    return stats


def _has_book_files(directory: Path, extract_root: Path) -> bool:
    if not directory.is_dir() or is_extract_artifact(directory, root=extract_root):
        return False
    for _path, _rel, _st in _iter_book_files(directory, ""):
        return True
    return False


def existing_book_keys(
    cache_root: Path, epub_root: Path, candidates: set[str]
) -> set[str]:
    """Return subset of candidate 'side/book' keys present in cache or EPUB/."""
    found: set[str] = set()
    for key in candidates:
        side, _, book = key.partition("/")
        if not book or side not in SIDE_DIRECTORIES:
            continue
        if _has_book_files(cache_root / side / book, cache_root / side):
            found.add(key)
            continue
        if side == "chinese-text" and _has_book_files(epub_root / book, epub_root):
            found.add(key)
    return found


def scan_cache(
    cache_root: Path,
    *,
    sides: tuple[str, ...] | None = None,
    pattern: str = "*",
    only_books: set[str] | None = None,
    stat_cache: dict[str, list] | None = None,
    stat_cutoff_ns: int = 0,
    out_stats: dict[str, list] | None = None,
) -> dict[str, str]:
    """Walk chinese-text/ and japanese-text/, return {posix_rel_path: sha256}."""
    files: dict[str, str] = {}
    to_hash: list[tuple[str, Path, int, int]] = []
    target_sides = SIDE_DIRECTORIES if sides is None else sides
    pattern_cf = pattern.casefold()
    eff_cutoff = min(time.time_ns(), stat_cutoff_ns) if stat_cutoff_ns > 0 else 0
    for side in target_sides:
        side_root = cache_root / side
        if not side_root.is_dir():
            continue
        with os.scandir(side_root) as it:
            for entry in it:
                book_name = entry.name
                if book_name.casefold().startswith(EXTRACT_DIR_PREFIX):
                    continue
                if not entry.is_dir():
                    continue
                if only_books is not None and f"{side}/{book_name}" not in only_books:
                    continue
                if pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern_cf):
                    continue
                for path, rel, st in _iter_book_files(Path(entry.path), f"{side}/{book_name}/"):
                    if stat_cache is None and out_stats is None:
                        to_hash.append((rel, path, st.st_mtime_ns, st.st_size))
                        continue
                    mtime_ns, size = st.st_mtime_ns, st.st_size
                    if stat_cache is not None and eff_cutoff > 0:
                        cached = stat_cache.get(rel)
                        if (
                            isinstance(cached, (list, tuple))
                            and len(cached) == 3
                            and cached[0] == mtime_ns
                            and cached[1] == size
                            and isinstance(cached[2], str)
                            and mtime_ns <= eff_cutoff - RACY_MARGIN_NS
                        ):
                            files[rel] = cached[2]
                            if out_stats is not None:
                                out_stats[rel] = [mtime_ns, size, cached[2]]
                            continue
                    to_hash.append((rel, path, mtime_ns, size))
    _hash_pending_files(to_hash, files, out_stats)
    return files


def scan_epub(
    epub_root: Path,
    *,
    pattern: str = "*",
    only_books: set[str] | None = None,
    stat_cache: dict[str, list] | None = None,
    stat_cutoff_ns: int = 0,
    out_stats: dict[str, list] | None = None,
) -> dict[str, str]:
    """Walk EPUB/ and return {manifest-style key: sha256}.

    EPUB/ stores one directory per (Chinese) book, so every file maps to the
    'chinese-text/<book>/<rel>' key used by manifest.json / publish.py.
    """
    files: dict[str, str] = {}
    to_hash: list[tuple[str, Path, int, int]] = []
    pattern_cf = pattern.casefold()
    eff_cutoff = min(time.time_ns(), stat_cutoff_ns) if stat_cutoff_ns > 0 else 0
    book_entries = sorted(
        (entry for entry in os.scandir(epub_root)
         if not entry.name.casefold().startswith(EXTRACT_DIR_PREFIX) and entry.is_dir()),
        key=lambda e: e.name,
    )
    for entry in book_entries:
        book_name = entry.name
        if only_books is not None and f"chinese-text/{book_name}" not in only_books:
            continue
        if pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern_cf):
            continue
        for path, key, st in _iter_book_files(Path(entry.path), f"chinese-text/{book_name}/"):
            if stat_cache is None and out_stats is None:
                to_hash.append((key, path, st.st_mtime_ns, st.st_size))
                continue
            mtime_ns, size = st.st_mtime_ns, st.st_size
            if stat_cache is not None and eff_cutoff > 0:
                cached = stat_cache.get(key)
                if (
                    isinstance(cached, (list, tuple))
                    and len(cached) == 3
                    and cached[0] == mtime_ns
                    and cached[1] == size
                    and isinstance(cached[2], str)
                    and mtime_ns <= eff_cutoff - RACY_MARGIN_NS
                ):
                    files[key] = cached[2]
                    if out_stats is not None:
                        out_stats[key] = [mtime_ns, size, cached[2]]
                    continue
            to_hash.append((key, path, mtime_ns, size))
    _hash_pending_files(to_hash, files, out_stats)
    return files


def load_stat_cache(cache_root: Path) -> tuple[dict[str, list], dict[str, list], int]:
    """读取 manifest.json 内嵌的 stat_cache，返回 (cache_stats, epub_stats, saved_at_ns)。"""
    manifest_path = cache_root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {}, {}, 0
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}, 0
    sc = data.get("stat_cache")
    if not isinstance(sc, dict):
        return {}, {}, 0
    saved_at = sc.get("saved_at_ns", 0)
    if not isinstance(saved_at, int) or saved_at <= 0:
        return {}, {}, 0
    c_stats = sc.get("cache")
    e_stats = sc.get("epub")
    return (
        dict(c_stats) if isinstance(c_stats, dict) else {},
        dict(e_stats) if isinstance(e_stats, dict) else {},
        saved_at,
    )


def save_manifest(
    cache_root: Path,
    files: dict[str, str] | None = None,
    *,
    cache_stats: dict[str, list] | None = None,
    epub_stats: dict[str, list] | None = None,
    touched_books: set[str] | None = None,
) -> tuple[int, Path]:
    computed_cache_stats: dict[str, list] | None = cache_stats
    if files is None:
        computed_cache_stats = {}
        files = scan_cache(cache_root, out_stats=computed_cache_stats)

    old_cache_stats, old_epub_stats, _ = load_stat_cache(cache_root)
    valid_keys = set(files)
    if computed_cache_stats is not None:
        if touched_books is not None:
            merged_cache = {
                k: v for k, v in old_cache_stats.items()
                if k in valid_keys and (
                    (p := parse_book_path(k)) is None or f"{p[0]}/{p[1]}" not in touched_books
                )
            }
            merged_cache.update({k: v for k, v in computed_cache_stats.items() if k in valid_keys})
        else:
            merged_cache = {k: v for k, v in computed_cache_stats.items() if k in valid_keys}
    else:
        merged_cache = {k: v for k, v in old_cache_stats.items() if k in valid_keys}

    if epub_stats is not None:
        if touched_books is not None:
            merged_epub = {
                k: v for k, v in old_epub_stats.items()
                if k in valid_keys and (
                    (p := parse_book_path(k)) is None or f"{p[0]}/{p[1]}" not in touched_books
                )
            }
            merged_epub.update({k: v for k, v in epub_stats.items() if k in valid_keys})
        else:
            merged_epub = {k: v for k, v in epub_stats.items() if k in valid_keys}
    else:
        merged_epub = {k: v for k, v in old_epub_stats.items() if k in valid_keys}

    manifest = {
        "version": 1,
        "generated_at": datetime.now().isoformat(),
        "files": files,
        "stat_cache": {
            "saved_at_ns": time.time_ns(),
            "cache": merged_cache,
            "epub": merged_epub,
        },
    }
    manifest_path = cache_root / MANIFEST_FILENAME
    atomic_write_bytes(manifest_path, json.dumps(
        manifest, ensure_ascii=False, indent=2).encode("utf-8"))
    return len(files), manifest_path


def load_manifest(cache_root: Path) -> dict[str, str] | None:
    manifest_path = cache_root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return None
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    return data.get("files", {})


def parse_book_path(rel_path: str) -> tuple[str, str, str] | None:
    parts = rel_path.split("/", 2)
    if len(parts) < 3:
        return None
    return parts[0], parts[1], parts[2]


def merge_book_records(
    baseline: dict[str, str], current: dict[str, str], selected: set[str]
) -> dict[str, str]:
    """Replace the selected books' records with their current file hashes."""
    def in_scope(path: str) -> bool:
        parts = parse_book_path(path)
        return parts is not None and f"{parts[0]}/{parts[1]}" in selected

    result = {path: digest for path, digest in baseline.items() if not in_scope(path)}
    result.update((path, digest) for path, digest in current.items() if in_scope(path))
    return result


def update_manifest_books(
    cache_root: Path,
    book_keys: list[str],
    files: dict[str, str],
    *,
    out_stats: dict[str, list] | None = None,
) -> None:
    """Re-hash only the given 'side/book' directories in place.

    Entries of those books are removed and rescanned; every other entry is
    left untouched so that unpublished cache edits keep their old baseline.
    """
    for key in book_keys:
        if not _BOOK_KEY_RE.fullmatch(key) or key.endswith(("/.", "/..")):
            raise ValueError(f"非法书籍键：{key}")
    selected = set(book_keys)
    current: dict[str, str] = {}
    for key in sorted(selected):
        book_dir = cache_root / key
        if not book_dir.is_dir():
            continue
        if is_extract_artifact(book_dir, root=cache_root):
            continue
        for path, rel, st in _iter_book_files(book_dir, f"{key}/"):
            digest = compute_hash(path)
            current[rel] = digest
            if out_stats is not None:
                out_stats[rel] = [st.st_mtime_ns, st.st_size, digest]
    updated = merge_book_records(files, current, selected)
    files.clear()
    files.update(updated)


def main() -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="生成 EPUB 缓存清单（SHA-256 文件哈希）。")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument(
        "--update-books",
        nargs="+",
        metavar="SIDE/BOOK",
        help="仅更新指定书籍目录的哈希（如 chinese-text/【S1_01】…），保留其他清单记录",
    )
    args = parser.parse_args()
    cache = args.cache.resolve()
    if not cache.is_dir():
        print(f"[错误] 缓存目录不存在：{cache}", file=sys.stderr)
        return 1

    try:
        if (REPO_ROOT / ".git").is_file() and not cache.is_relative_to(REPO_ROOT / ".cache"):
            raise ValueError("联接工作树只能更新自己的缓存清单")
        with cache_lock(cache):
            if args.update_books:
                files = load_manifest(cache)
                if files is None:
                    print("[警告] 未找到清单，仅为指定书籍建立基线。", file=sys.stderr)
                    files = {}
                stats: dict[str, list] = {}
                update_manifest_books(cache, args.update_books, files, out_stats=stats)
                print(f"已更新清单中的 {len(args.update_books)} 本书")
                count, path = save_manifest(
                    cache, files, cache_stats=stats, touched_books=set(args.update_books),
                )
            else:
                count, path = save_manifest(cache)
    except SyncLockBusy as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 1
    print(f"清单：{path}（{count} 个文件）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
