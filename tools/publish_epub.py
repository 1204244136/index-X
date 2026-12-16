#!/usr/bin/env python3
r"""Publish changed EPUB/ files to OneDrive and overwrite them into the cache.

This is the reverse of tools/publish.py (Flow C): you edited files directly
inside EPUB/ and now want to push those edits back out. For each affected
(Chinese) book the tool:

  1. packages the EPUB/ book directory into a .epub (packed-epubs/chinese-text/)
  2. uploads it to OneDrive (某系列\X系列\EPUB) and updates pull-state.tsv so
     the next pull.ps1 run does not re-extract the old file over your edits
  3. incrementally overwrites the changed files into the cache
     (.cache/epub-work/chinese-text/), including deletions

Only books/files that actually changed (vs manifest.json) are touched. EPUB/
only mirrors chinese-text books, so this flow is Chinese-only.

Usage:
    python tools/publish_epub.py --dry-run          # preview
    python tools/publish_epub.py                    # pack + upload + overwrite cache
    python tools/publish_epub.py --pattern "*S1_01*"
    python tools/publish_epub.py --force            # treat all EPUB files as changed (full mirror)
    python tools/publish_epub.py --no-upload        # only overwrite cache + update manifest
                                                    # (automatic on prerelease/* branches)
    python tools/publish_epub.py --overwrite-cache  # clobber un-published cache edits
    python tools/publish_epub.py --only-books "chinese-text/【S1_01】..."  # restrict books
"""

from __future__ import annotations

import argparse
import fnmatch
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
    scan_epub,
)
from package_cache_epubs import package_book, PackageError  # noqa: E402
from sync_lock import SyncLockBusy, cache_lock  # noqa: E402
from sync_core import (  # noqa: E402
    ONEDRIVE_DEFAULTS,
    SIDE_LABELS,
    STATUS_LABELS,
    detect_changes,
    enforce_upload_block,
    find_conflicts,
    initialize_preview,
    japanese_reference,
    missing_baseline_sides,
    publication_scope,
    sync_file_changes,
    upload_book,
)

REPO_ROOT = TOOLS_DIR.parent
DEFAULT_CACHE = REPO_ROOT / ".cache" / "epub-work"
DEFAULT_EPUB = REPO_ROOT / "EPUB"


def publish_book_reverse(
    book_key: str,
    file_changes: dict[str, str],
    epub_root: Path,
    cache_root: Path,
    onedrive_dir: Path | None,
    no_upload: bool = False,
    full_mirror: bool = False,
    *,
    skip_validate: bool = False,
) -> tuple[bool, str]:
    """Publish one book whose EPUB/ files changed. Returns (success, error)."""
    side, book = book_key.split("/", 1)
    epub_book_dir = epub_root / book
    packed_epub = cache_root / "packed-epubs" / side / f"{book}.epub"

    if not no_upload:
        if onedrive_dir is None:
            return False, "未配置 OneDrive 目录；若只需回写缓存请显式使用 --no-upload"
        if not onedrive_dir.is_dir():
            return False, f"OneDrive 目录不存在: {onedrive_dir}"

    # 1. Package first, so a packaging error cannot touch the cache/upload.
    if not epub_book_dir.is_dir():
        if all(status == "deleted" for status in file_changes.values()):
            return False, (
                f"整本已从 EPUB/ 删除，无法自动打包上传 {book_key}；"
                "请手动同步缓存与 OneDrive（或恢复该目录后重跑）。"
            )
        return False, f"EPUB/ 书籍目录不存在: {epub_book_dir}"
    try:
        size = (
            package_book(epub_book_dir, packed_epub, skip_validate=True)
            if skip_validate
            else package_book(epub_book_dir, packed_epub)
        )
    except (OSError, PackageError) as exc:
        return False, f"打包失败 {book_key}: {exc}"
    print(f"  [打包] {side}/{book}.epub ({size:,} bytes)")

    # 2. Mirror EPUB/ into the cache first. The mirror is atomic; a later
    #    upload failure restores the previous cache book.
    try:
        with rollback_paths([cache_root / book_key]):
            copied, deleted = sync_file_changes(
                epub_book_dir,
                cache_root / book_key,
                file_changes,
                full_mirror=full_mirror,
            )
            if full_mirror:
                print(f"  [缓存] {book}: 已全量重建 {copied} 个文件")
            elif copied or deleted:
                parts = [f"覆盖 {copied} 个文件"]
                if deleted:
                    parts.append(f"删除 {deleted} 个文件")
                print(f"  [缓存] {book}: " + "，".join(parts))

            # 3. Upload to OneDrive, then keep pull-state in sync so the next
            #    pull.ps1 does not re-extract the old file over the cache.
            if not no_upload and onedrive_dir:
                dest = onedrive_dir / f"{book}.epub"
                upload_book(packed_epub, dest, cache_root, book_key)
                print(f"  [上传] -> {dest}")
    except OSError as exc:
        return False, f"同步或上传失败 {book_key}: {exc}"
    return True, ""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Publish changed EPUB/ files to OneDrive and overwrite them into the cache.",
    )
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--epub", type=Path, default=DEFAULT_EPUB)
    parser.add_argument(
        "--pattern", default="*", help="filter book names (case-insensitive glob)"
    )
    parser.add_argument("--dry-run", action="store_true", help="preview without writing")
    parser.add_argument(
        "--force",
        action="store_true",
        help="treat all EPUB/ files as changed and rebuild affected cache books fully",
    )
    parser.add_argument(
        "--no-upload", action="store_true", help="skip the OneDrive upload (automatic on prerelease/* branches)"
    )
    parser.add_argument(
        "--overwrite-cache",
        action="store_true",
        help="rebuild affected cache books from EPUB/, discarding cache-only edits",
    )
    parser.add_argument(
        "--only-books",
        default="",
        help="comma-separated 'chinese-text/[book]' keys; only process these books",
    )
    parser.add_argument(
        "--chinese-onedrive",
        type=Path,
        default=ONEDRIVE_DEFAULTS["chinese-text"],
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, *, prefetched: dict | None = None) -> int:
    configure_output()
    args = parse_args(argv)
    try:
        initialize_preview(args, "C")
    except (OSError, ValueError) as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1
    if args.dry_run or not args.cache.is_dir():
        return _publish(args, prefetched=prefetched)
    try:
        with cache_lock(args.cache):
            return _publish(args, prefetched=prefetched)
    except SyncLockBusy as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1


def _filter_epub_scoped(
    mapping: dict[str, object],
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
        if side_dir != "chinese-text":
            continue
        if wanted is not None and f"chinese-text/{book_name}" not in wanted:
            continue
        if pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern_cf):
            continue
        out[path] = val
    return out


def _publish(args: argparse.Namespace, *, prefetched: dict | None = None) -> int:
    cache = args.cache.resolve()
    epub_root = args.epub.resolve()

    try:
        scope = publication_scope(args, "C")
        wanted = scope.select({k.strip() for k in args.only_books.split(",") if k.strip()}) or None
    except (OSError, ValueError) as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1
    if not cache.is_dir() and not (scope.preview and args.dry_run and not cache.exists()):
        print(f"错误: 缓存目录不存在: {cache}", file=sys.stderr)
        return 1
    if not epub_root.is_dir():
        print(f"错误: EPUB 目录不存在: {epub_root}", file=sys.stderr)
        return 1

    onedrive_dir = args.chinese_onedrive.resolve() if args.chinese_onedrive else None
    args.no_upload = enforce_upload_block(epub_root, args.no_upload) or bool(scope.preview)

    # Baseline = manifest.json, which records the last-published cache/EPUB state.
    baseline = load_manifest(cache)
    # A forced rebuild must retain the published baseline of unselected books.
    published_baseline = baseline or {}
    if baseline is None:
        if scope.preview and not any((cache / "chinese-text").glob("*")):
            baseline = {}
        elif args.force:
            print("警告: 未找到清单，--force 模式将把 EPUB/ 全部视为变更。", file=sys.stderr)
            baseline = {}
        else:
            print(
                "错误: 未找到清单。请先运行 pull.ps1 建立基线，或使用 --force。",
                file=sys.stderr,
            )
            return 1
    elif args.force:
        print("警告: --force 模式，忽略已有清单，按整本全量重建缓存。", file=sys.stderr)
        baseline = {}

    # Pre-flight: 中文基线整侧缺失时 EPUB/ 会被判成全部新增，反向发布会把整侧
    # 重新打包上传。先报错。
    if baseline:
        missing = missing_baseline_sides(cache, baseline, ("chinese-text",))
        if missing:
            labels = "、".join(f"{SIDE_LABELS[m]}（{m}）" for m in missing)
            print(
                f"错误: 清单基线缺少整侧记录: {labels}。"
                "EPUB/ 会被判为全部新增，反向发布将重传整侧。",
                file=sys.stderr,
            )
            print(
                "  修复: python tools/manifest.py --cache "
                f"{cache} --update-books "
                + " ".join(f"{m}/<书籍名>" for m in missing)
                + "（确认缓存已是已发布状态后再重建基线）",
                file=sys.stderr,
            )
            print("  若确实要整本重发，使用 --force。", file=sys.stderr)
            return 1

    # Scan EPUB/ as the current (user-edited) state.
    scoped = args.pattern != "*" or wanted is not None
    print("扫描 EPUB/ ...")
    epub_stats: dict[str, list] = {}
    cached_c, cached_e, cutoff_ns = ({}, {}, 0)
    use_prefetched = (
        prefetched is not None
        and not args.force
        and prefetched.get("cache_root") == cache
        and prefetched.get("epub_root") == epub_root
        and prefetched.get("epub_current") is not None
    )
    if use_prefetched:
        current = _filter_epub_scoped(prefetched["epub_current"], args.pattern, wanted)
        if prefetched.get("epub_stats") is not None:
            epub_stats = _filter_epub_scoped(prefetched["epub_stats"], args.pattern, wanted)
    else:
        cached_c, cached_e, cutoff_ns = load_stat_cache(cache)
        current = (
            scan_epub(
                epub_root,
                pattern=args.pattern,
                only_books=wanted,
                stat_cache=cached_e,
                stat_cutoff_ns=cutoff_ns,
                out_stats=epub_stats,
            )
            if scoped
            else scan_epub(
                epub_root,
                stat_cache=cached_e,
                stat_cutoff_ns=cutoff_ns,
                out_stats=epub_stats,
            )
        )
    print(f"  EPUB/: {len(current)} 个文件")
    print(f"  清单基线: {len(baseline)} 个文件")

    # Detect changes; EPUB/ only mirrors chinese-text, so drop anything else
    # (e.g. japanese-text entries from the baseline must not be treated as
    # deletions).
    pattern = args.pattern.casefold()
    scoped_baseline: dict[str, str] = {}
    for path, digest in baseline.items():
        if not path.startswith("chinese-text/"):
            continue
        rest = path.removeprefix("chinese-text/")
        if "/" not in rest:
            continue
        book_name = rest.split("/", 1)[0]
        if args.pattern != "*" and not fnmatch.fnmatch(book_name.casefold(), pattern):
            continue
        if wanted is not None and f"chinese-text/{book_name}" not in wanted:
            continue
        scoped_baseline[path] = digest
    changes = detect_changes(current, scoped_baseline)
    changes = {k: v for k, v in changes.items() if k.startswith("chinese-text/") and scope.permits(k)}

    if not changes:
        print("\n没有检测到变更。")
        return 0

    # Filter by pattern (book name = second path component).
    changes = {
        k: v
        for k, v in changes.items()
        if fnmatch.fnmatch(k.split("/", 1)[1].casefold(), pattern)
    }

    # Restrict to explicitly listed books.
    if args.only_books:
        changes = {k: v for k, v in changes.items() if k in (wanted or set())}
        if not changes:
            print("\n没有检测到变更（--only-books 范围内）。")
            return 0

    if not changes:
        print("\n没有检测到变更（已应用筛选条件）。")
        return 0

    # Safety: refuse (by default) to overwrite cache files that have their own
    # un-published edits, unless the user explicitly opts in.
    conflicted: dict[str, list[str]] = {}
    if not args.force and not args.overwrite_cache:
        if use_prefetched and prefetched.get("cache_current") is not None:
            cache_current = _filter_epub_scoped(
                prefetched["cache_current"], "*", set(changes)
            )
        else:
            if not cached_c and cutoff_ns == 0:
                cached_c, _, cutoff_ns = load_stat_cache(cache)
            cache_current = scan_cache(
                cache,
                sides=("chinese-text",),
                only_books=set(changes),
                stat_cache=cached_c,
                stat_cutoff_ns=cutoff_ns,
            )
        print(f"  缓存: {len(cache_current)} 个文件")
        for book_key in sorted(changes):
            conflicts = find_conflicts(
                book_key, cache_current, current, baseline
            )
            if conflicts:
                conflicted[book_key] = conflicts
        if conflicted:
            print("\n== 检测到缓存未发布修改（反向覆盖会丢失这些修改）==")
            for book_key, conflicts in conflicted.items():
                print(f"\n  {book_key}:")
                for entry in conflicts:
                    print(f"    {entry}")

    # Print detected changes.
    print(f"\n== 检测到 {len(changes)} 本书籍在 EPUB/ 中有变更 ==")
    for book_key in sorted(changes):
        file_changes = changes[book_key]
        _, book = book_key.split("/", 1)
        print(f"\n  中文 {book}:")
        for file_in_book, status in sorted(file_changes.items()):
            print(f"    {STATUS_LABELS[status]}: {file_in_book}")

    if args.dry_run:
        print("\n[dry-run] 未执行任何操作。")
        return 0

    # Drop conflicting books unless the user opted in to overwrite them.
    if conflicted and not args.overwrite_cache:
        print(
            "\n默认跳过以上冲突书籍。"
            "请先运行 publish.py 提交缓存修改，或使用 --overwrite-cache 强制覆盖。"
        )
        for book_key in conflicted:
            changes.pop(book_key, None)
        if not changes:
            print("\n没有可发布的书籍（全部因冲突被跳过）。")
            return 1

    print("\n== 发布前只读预检（EPUB/ 中文 + 缓存日文）==")
    jp_root = japanese_reference(epub_root.parent) if scope.preview else cache / "japanese-text"
    if scope.preview and not jp_root.exists():
        jp_root = None
    if not validate_publication(epub_root, jp_root, list(changes)):
        print("错误: 发布预检未通过，已停止打包、上传与缓存覆盖。", file=sys.stderr)
        return 1

    print(
        "\n== 发布（EPUB/ -> 缓存，跳过 OneDrive 上传）=="
        if args.no_upload
        else "\n== 发布（EPUB/ -> OneDrive + 缓存）=="
    )
    successful: set[str] = set()
    failed: list[tuple[str, str]] = [
        (book_key, "缓存存在未发布修改，已跳过") for book_key in sorted(conflicted)
    ]

    for book_key in sorted(changes):
        success, msg = publish_book_reverse(
            book_key,
            changes[book_key],
            epub_root,
            cache,
            onedrive_dir,
            no_upload=args.no_upload,
            full_mirror=args.force or args.overwrite_cache,
            skip_validate=True,
        )
        if success:
            successful.add(book_key)
        else:
            failed.append((book_key, msg))
            print(f"  [失败] {msg}", file=sys.stderr)

    # Update the manifest only for fully successful books; failed books stay
    # "changed" and are retried on the next run.
    if successful:
        print("\n== 更新清单 ==")
        cache_stats_written: dict[str, list] = {}
        for path_key, digest in current.items():
            parts = parse_book_path(path_key)
            if parts is None:
                continue
            side_dir, book_name, rel = parts
            if f"{side_dir}/{book_name}" not in successful:
                continue
            dst_file = cache / side_dir / book_name / rel
            if dst_file.is_file():
                st = dst_file.stat()
                cache_stats_written[path_key] = [st.st_mtime_ns, st.st_size, digest]
        save_manifest(
            cache,
            merge_book_records(published_baseline, current, successful),
            cache_stats=cache_stats_written or None,
            epub_stats=epub_stats or None,
            touched_books=successful,
        )
        print(f"  已更新 {len(successful)} 本书的清单记录。")

    print("\n== 完成 ==")
    print(f"  成功: {len(successful)} 本")
    if failed:
        print(f"  失败: {len(failed)} 本")
        for book_key, msg in failed:
            print(f"    {book_key}: {msg}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
