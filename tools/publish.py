#!/usr/bin/env python3
"""Publish changed cache files to EPUB/ and OneDrive (incremental).

Workflow:
  1. ./tools/pull.ps1           -- extract changed OneDrive EPUBs to cache + update manifest
  2. (tool-produced cache changes; agent text edits belong in EPUB/)
  3. python tools/publish.py     -- detect changes, sync EPUB/, package, upload

Only books with changed files (vs the manifest) are processed, and only the
changed files are written into EPUB/; a full directory rebuild happens only
with --force. OneDrive upload granularity is one .epub per changed book.
Books removed entirely from the cache (e.g. the S5 omnibus volumes after
being split into individual works) are retired instead of re-packaged:
their EPUB/ directory, OneDrive .epub and pull-state record are deleted,
and the manifest baseline drops the book on success.

Usage:
    python tools/publish.py --dry-run
    python tools/publish.py
    python tools/publish.py --side chinese --pattern "*S1_01*"
    python tools/publish.py --force          # treat all files as changed (full rebuild)
    python tools/publish.py --no-upload      # skip OneDrive upload
    python tools/publish.py --sync-only      # only sync changed files to EPUB/, no packaging/upload
    python tools/publish.py --only-books "chinese-text/【S1_01】..."  # restrict to these books
"""

from __future__ import annotations

import argparse
import fnmatch
import shutil
import sys
from pathlib import Path
TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from publish_preflight import validate_publication  # noqa: E402
from file_transaction import rollback_paths  # noqa: E402
from manifest import (  # noqa: E402
    load_manifest,
    load_stat_cache,
    merge_book_records,
    parse_book_path,
    save_manifest,
    scan_cache,
)
from package_cache_epubs import package_book, PackageError  # noqa: E402
from sync_lock import SyncLockBusy, cache_lock  # noqa: E402
from sync_core import (  # noqa: E402
    ONEDRIVE_DEFAULTS,
    PULL_STATE_FILENAME,
    SIDE_DIRECTORIES,
    SIDE_LABELS,
    STATUS_LABELS,
    detect_changes,
    enforce_upload_block,
    missing_baseline_sides,
    publication_scope,
    remove_pull_state_record,
    sync_file_changes,
    upload_book,
)

REPO_ROOT = TOOLS_DIR.parent
DEFAULT_CACHE = REPO_ROOT / ".cache" / "epub-work"
DEFAULT_EPUB = REPO_ROOT / "EPUB"

SIDE_MAP = {
    "chinese": "chinese-text",
    "japanese": "japanese-text",
}


def sync_book_changes(
    book_key: str,
    file_changes: dict[str, str],
    cache_root: Path,
    epub_root: Path,
    full_mirror: bool = False,
) -> tuple[int, int]:
    """Write only changed files of one Chinese cache book into EPUB/.

    Incremental mode touches exactly the files listed in file_changes:
    added/modified are copied, deleted are removed, emptied directories are
    pruned. Files that did not change are never rewritten.
    Full mirror mode (--force) rebuilds the whole book directory from cache.
    Returns (files_copied, files_deleted).
    """
    side, book = book_key.split("/", 1)
    if side != "chinese-text":
        return 0, 0

    return sync_file_changes(
        cache_root / book_key,
        epub_root / book,
        file_changes,
        full_mirror=full_mirror,
    )


def retire_removed_book(
    book_key: str,
    cache_root: Path,
    epub_root: Path,
    onedrive_dirs: dict[str, Path | None],
    no_upload: bool = False,
    sync_only: bool = False,
) -> tuple[bool, str]:
    """清理一本已从缓存整体移除的书（拆分、改名等场景）。

    不再打包：缓存目录已不存在，打包必然失败。清理动作：
    - 中文侧删除 EPUB/ 下的归档目录（删除传播）；
    - OneDrive 上旧 `<书名>.epub` 一并删除（不再期望以该书形式分发，
      如 S5 外典合订卷已拆分为独立作品）；
    - pull-state 记录同步移除。
    外部目标先校验；归档、外部 EPUB 与 pull-state 的删除共用回滚边界。
    成功返回后，批次清单会移除该书记录，
    变更列表不再反复出现。
    """
    side, book = book_key.split("/", 1)
    removed: list[str] = []

    dest = None
    if not sync_only and not no_upload:
        onedrive_dir = onedrive_dirs.get(side)
        if onedrive_dir is None:
            return False, "未配置 OneDrive 目录；若只需本地同步请显式使用 --no-upload"
        if not onedrive_dir.is_dir():
            return False, f"OneDrive 目录不存在: {onedrive_dir}"
        dest = onedrive_dir / f"{book}.epub"

    epub_book_dir = epub_root / book if side == "chinese-text" else None
    targets = [cache_root / PULL_STATE_FILENAME]
    if epub_book_dir is not None:
        targets.append(epub_book_dir)
    if dest is not None:
        targets.append(dest)
    try:
        with rollback_paths(targets):
            if epub_book_dir is not None and epub_book_dir.is_dir():
                shutil.rmtree(epub_book_dir)
                removed.append(f"EPUB/{book}")
            if dest is not None and dest.is_file():
                dest.unlink()
                removed.append(f"OneDrive:{dest.name}")
            if remove_pull_state_record(cache_root, book_key):
                removed.append("pull-state")
    except OSError as exc:
        return False, f"清理失败 {book_key}: {exc}"

    detail = "、".join(removed) if removed else "无残留产物"
    print(f"  [清理] {book}: {detail}")
    return True, ""


def publish_book(
    book_key: str,
    file_changes: dict[str, str],
    cache_root: Path,
    epub_root: Path,
    onedrive_dirs: dict[str, Path | None],
    no_upload: bool = False,
    sync_only: bool = False,
    full_mirror: bool = False,
    *,
    skip_validate: bool = False,
) -> tuple[bool, str]:
    """Publish a single changed book. Returns (success, error_message)."""
    side, book = book_key.split("/", 1)
    book_dir = cache_root / book_key
    if not book_dir.is_dir():
        # 整本书已从缓存移除（全部文件为 deleted）：走清理路径而非打包。
        return retire_removed_book(
            book_key,
            cache_root,
            epub_root,
            onedrive_dirs,
            no_upload=no_upload,
            sync_only=sync_only,
        )
    packed_epub = cache_root / "packed-epubs" / side / f"{book}.epub"

    if not sync_only and not no_upload:
        onedrive_dir = onedrive_dirs.get(side)
        if onedrive_dir is None:
            return False, "未配置 OneDrive 目录；若只需本地同步请显式使用 --no-upload"
        if not onedrive_dir.is_dir():
            return False, f"OneDrive 目录不存在: {onedrive_dir}"

    # 1. Package first, so a packaging error cannot leave EPUB/ half-updated
    if not sync_only:
        try:
            size = (
                package_book(book_dir, packed_epub, skip_validate=True)
                if skip_validate
                else package_book(book_dir, packed_epub)
            )
        except (OSError, PackageError) as exc:
            return False, f"打包失败 {book_key}: {exc}"
        print(f"  [打包] {side}/{book}.epub ({size:,} bytes)")

    # 2. Sync only changed files to EPUB/ (Chinese only). Keep a book-level
    # snapshot so a later upload failure cannot leave local output committed.
    if side == "chinese-text":
        try:
            with rollback_paths([epub_root / book]):
                copied, deleted = sync_book_changes(
                    book_key, file_changes, cache_root, epub_root, full_mirror
                )
                if full_mirror:
                    print(f"  [EPUB/] {book}: 已全量重建 {copied} 个文件")
                elif copied or deleted:
                    parts = [f"写入 {copied} 个文件"]
                    if deleted:
                        parts.append(f"删除 {deleted} 个文件")
                    print(f"  [EPUB/] {book}: " + "，".join(parts))

                if not sync_only and not no_upload:
                    onedrive_dir = onedrive_dirs.get(side)
                    if onedrive_dir:
                        dest = onedrive_dir / f"{book}.epub"
                        upload_book(packed_epub, dest, cache_root, book_key)
                        print(f"  [上传] -> {dest}")
        except OSError as exc:
            return False, f"同步或上传失败 {book_key}: {exc}"
    elif not sync_only and not no_upload:
        onedrive_dir = onedrive_dirs.get(side)
        if onedrive_dir:
            dest = onedrive_dir / f"{book}.epub"
            try:
                upload_book(packed_epub, dest, cache_root, book_key)
            except OSError as exc:
                return False, f"上传失败 {book_key}: {exc}"
            print(f"  [上传] -> {dest}")

    return True, ""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Publish changed cache files to EPUB/ and OneDrive.",
    )
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--epub", type=Path, default=DEFAULT_EPUB)
    parser.add_argument(
        "--side", choices=("all", "chinese", "japanese"), default="all"
    )
    parser.add_argument(
        "--pattern", default="*", help="filter book names (case-insensitive glob)"
    )
    parser.add_argument("--dry-run", action="store_true", help="preview without writing")
    parser.add_argument(
        "--force", action="store_true", help="treat all files as changed"
    )
    parser.add_argument(
        "--no-upload", action="store_true", help="skip OneDrive upload (prerelease worktrees cannot use this direction)"
    )
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="only sync changed files into EPUB/ and update the manifest "
        "(no packaging, no upload)",
    )
    parser.add_argument(
        "--only-books",
        default="",
        help="comma-separated 'side/book' keys; only process these books",
    )
    parser.add_argument(
        "--chinese-onedrive",
        type=Path,
        default=ONEDRIVE_DEFAULTS["chinese-text"],
    )
    parser.add_argument(
        "--japanese-onedrive",
        type=Path,
        default=ONEDRIVE_DEFAULTS["japanese-text"],
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, prefetched: dict | None = None) -> int:
    configure_output()
    args = parse_args(argv)
    if args.dry_run or not args.cache.is_dir():
        return _publish(args, prefetched=prefetched)
    try:
        with cache_lock(args.cache):
            return _publish(args, prefetched=prefetched)
    except SyncLockBusy as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1


def _filter_scoped(
    mapping: dict[str, object],
    sides: tuple[str, ...],
    pattern: str,
    wanted: set[str] | None,
) -> dict[str, object]:
    pattern_cf = pattern.casefold()
    out: dict[str, object] = {}
    for path, val in mapping.items():
        parts = parse_book_path(path)
        if parts is None:
            continue
        side_dir, book_name, _ = parts
        if side_dir not in sides:
            continue
        if wanted is not None and f"{side_dir}/{book_name}" not in wanted:
            continue
        if pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern_cf):
            continue
        out[path] = val
    return out


def _publish(args: argparse.Namespace, *, prefetched: dict | None = None) -> int:
    cache = args.cache.resolve()
    epub_root = args.epub.resolve()
    try:
        sync_scope = publication_scope(args, "B")
        sync_scope.select({k.strip() for k in args.only_books.split(",") if k.strip()})
    except (OSError, ValueError) as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1

    if not cache.is_dir():
        print(f"错误: 缓存目录不存在: {cache}", file=sys.stderr)
        return 1
    if not epub_root.is_dir():
        print(f"错误: EPUB 目录不存在: {epub_root}", file=sys.stderr)
        return 1

    onedrive_dirs: dict[str, Path | None] = {
        "chinese-text": args.chinese_onedrive.resolve() if args.chinese_onedrive else None,
        "japanese-text": args.japanese_onedrive.resolve() if args.japanese_onedrive else None,
    }
    if not args.sync_only:
        args.no_upload = enforce_upload_block(epub_root, args.no_upload)

    # Load manifest (baseline for change detection)
    baseline = load_manifest(cache)
    # --force changes detection, not the already-published records of books
    # outside this invocation's scope.
    published_baseline = baseline or {}
    if baseline is None:
        if args.force:
            print("警告: 未找到清单，--force 模式将处理所有文件。", file=sys.stderr)
            baseline = {}
        else:
            print(
                "错误: 未找到清单。请先运行 pull.ps1，或使用 --force 处理所有文件。",
                file=sys.stderr,
            )
            return 1
    elif args.force:
        print("警告: --force 模式，忽略已有清单，处理所有文件。", file=sys.stderr)
        baseline = {}

    # Pre-flight: 某一侧基线整侧缺失时，该侧所有文件都会被判成 added，发布会把
    # 整侧重新打包并重传。先报错，避免这种静默的全量重发；
    # 首次向已有归档引入单侧选书的 --sync-only 不受整侧基线限制。
    if baseline and not (args.sync_only and args.only_books):
        scope = SIDE_DIRECTORIES if args.side == "all" else (SIDE_MAP[args.side],)
        missing = missing_baseline_sides(cache, baseline, scope)
        if missing:
            labels = "、".join(f"{SIDE_LABELS[m]}（{m}）" for m in missing)
            print(
                f"错误: 清单基线缺少整侧记录: {labels}。"
                "该侧全部文件都会被判为新增，发布将重新打包并重传整侧。",
                file=sys.stderr,
            )
            print(
                "  修复: python tools/manifest.py --cache "
                f"{cache} --update-books "
                + " ".join(f"{m}/<书籍名>" for m in missing)
                + "（确认该侧缓存已是已发布状态后再重建基线）",
                file=sys.stderr,
            )
            print("  若确实要整侧重发，使用 --force。", file=sys.stderr)
            return 1

    # Scan current cache state
    sides = SIDE_DIRECTORIES if args.side == "all" else (SIDE_MAP[args.side],)
    wanted = (
        {item.strip() for item in args.only_books.split(",") if item.strip()}
        if args.only_books
        else None
    )
    scoped = args.side != "all" or args.pattern != "*" or wanted is not None
    print("扫描缓存...")
    cache_stats: dict[str, list] = {}
    if (
        prefetched is not None
        and not args.force
        and prefetched.get("cache_root") == cache
        and prefetched.get("cache_current") is not None
    ):
        current = _filter_scoped(prefetched["cache_current"], sides, args.pattern, wanted)
        if prefetched.get("cache_stats") is not None:
            cache_stats = _filter_scoped(prefetched["cache_stats"], sides, args.pattern, wanted)
    else:
        cached_c, _, cutoff_ns = load_stat_cache(cache)
        current = (
            scan_cache(
                cache,
                sides=sides,
                pattern=args.pattern,
                only_books=wanted,
                stat_cache=cached_c,
                stat_cutoff_ns=cutoff_ns,
                out_stats=cache_stats,
            )
            if scoped
            else scan_cache(
                cache,
                stat_cache=cached_c,
                stat_cutoff_ns=cutoff_ns,
                out_stats=cache_stats,
            )
        )
    print(f"  当前缓存: {len(current)} 个文件")
    print(f"  清单基线: {len(baseline)} 个文件")

    pattern = args.pattern.casefold()
    if scoped:
        scoped_baseline: dict[str, str] = {}
        for path, digest in baseline.items():
            side_prefix, sep, rest = path.partition("/")
            if not sep or "/" not in rest:
                continue
            book_name = rest.split("/", 1)[0]
            book_key = f"{side_prefix}/{book_name}"
            if args.side != "all" and side_prefix != SIDE_MAP[args.side]:
                continue
            if args.pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern):
                continue
            if wanted is not None and book_key not in wanted:
                continue
            scoped_baseline[path] = digest
    else:
        scoped_baseline = baseline

    # Detect changes
    changes = {k: v for k, v in detect_changes(current, scoped_baseline).items() if sync_scope.permits(k)}

    if not changes:
        print("\n没有检测到变更。")
        return 0

    # Filter by side
    if args.side != "all":
        side_dir = SIDE_MAP[args.side]
        changes = {
            k: v for k, v in changes.items() if k.startswith(side_dir + "/")
        }

    # Filter by pattern (match book name = second path component)
    changes = {
        k: v
        for k, v in changes.items()
        if fnmatch.fnmatch(k.split("/", 1)[1].casefold(), pattern)
    }

    # Restrict to explicitly listed books (pull.ps1 -SyncToEpub uses this)
    if args.only_books:
        changes = {k: v for k, v in changes.items() if k in (wanted or set())}
        if not changes:
            print("\n没有检测到变更（--only-books 范围内）。")
            return 0

    if not changes:
        print("\n没有检测到变更（已应用筛选条件）。")
        return 0

    # Print detected changes
    print(f"\n== 检测到 {len(changes)} 本书籍有变更 ==")
    for book_key in sorted(changes.keys()):
        file_changes = changes[book_key]
        side, book = book_key.split("/", 1)
        side_label = "中文" if side == "chinese-text" else "日文"
        print(f"\n  {side_label} {book}:")
        for file_in_book, status in sorted(file_changes.items()):
            print(f"    {STATUS_LABELS[status]}: {file_in_book}")

    if args.dry_run:
        print("\n[dry-run] 未执行任何操作。")
        return 0

    print("\n== 发布前只读预检 ==")
    removed_books = {
        key for key, files in changes.items()
        if files and all(status == "deleted" for status in files.values())
        and not (cache / key).exists() and not (cache / key).is_symlink()
    }
    validation_keys = [key for key in changes if key not in removed_books]
    if not validate_publication(cache / "chinese-text", cache / "japanese-text", validation_keys,
                                allow_removed=not validation_keys):
        print(
            "错误: 发布预检未通过，已停止同步、打包与上传。",
            file=sys.stderr,
        )
        return 1

    # Publish each changed book
    print("\n== 发布 ==")
    successful: set[str] = set()
    failed: list[tuple[str, str]] = []

    for book_key in sorted(changes.keys()):
        success, msg = publish_book(
            book_key,
            changes[book_key],
            cache,
            epub_root,
            onedrive_dirs,
            no_upload=args.no_upload,
            sync_only=args.sync_only,
            full_mirror=args.force,
            skip_validate=True,
        )
        if success:
            successful.add(book_key)
        else:
            failed.append((book_key, msg))
            print(f"  [失败] {msg}", file=sys.stderr)

    # Update manifest for successful books only (failed books stay "changed")
    if successful:
        print("\n== 更新清单 ==")
        epub_stats_written: dict[str, list] = {}
        for path_key, digest in current.items():
            parts = parse_book_path(path_key)
            if parts is None:
                continue
            side_dir, book_name, rel = parts
            if side_dir != "chinese-text" or f"{side_dir}/{book_name}" not in successful:
                continue
            dst_file = epub_root / book_name / rel
            if dst_file.is_file():
                st = dst_file.stat()
                epub_stats_written[path_key] = [st.st_mtime_ns, st.st_size, digest]
        save_manifest(
            cache,
            merge_book_records(published_baseline, current, successful),
            cache_stats=cache_stats or None,
            epub_stats=epub_stats_written or None,
            touched_books=successful,
        )
        print(f"  已更新 {len(successful)} 本书的清单记录。")

    # Summary
    print("\n== 完成 ==")
    print(f"  成功: {len(successful)} 本")
    if failed:
        print(f"  失败: {len(failed)} 本")
        for book_key, msg in failed:
            print(f"    {book_key}: {msg}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
