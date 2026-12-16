#!/usr/bin/env python3
"""统一发布入口：判别改动出现在哪一处，再选择对应的发布方向。

三份副本各有固定角色（见 AGENTS.md「数据流与编辑边界」），对应三个发布方向：

- 流程 A：OneDrive 有外部更新 -> 解压回缓存并同步 EPUB/（pull.ps1 -SyncToEpub，不打包上传）
- 流程 B：缓存有未发布修改   -> 打包上传 OneDrive + 同步 EPUB/（publish.py）
- 流程 C：EPUB/ 有改动       -> 打包上传 OneDrive + 增量覆盖缓存（publish_epub.py）

预发布分支只执行本卷流程 C，禁用 OneDrive 并使用独立缓存。

本工具与 manifest.json 基线比对，判断改动只出现在哪一处，再调用上述既有工具，
因此日常只需记住这一条命令。判定口径：

- 只有一侧有改动时直接按该侧方向发布；两侧改动的书互不相交时两个方向都会执行。
- 同一本书两侧都有改动但缓存内容已经包含在 EPUB/ 中时，按流程 C 推进清单；
  缓存仍有 EPUB/ 未包含的内容时默认停止，用 --from 决定以哪一侧为准。
- OneDrive 的 .epub 与 pull-state.tsv 不一致（外部更新）时报告并提示流程 A；
  若这本同时还存在缓存未发布修改，视为副本已分叉，同样停止并交人工决定。

Usage:
    python tools/publish_auto.py                      # 自动判别并发布
    python tools/publish_auto.py --dry-run            # 只预览方向、书籍与文件差异
    python tools/publish_auto.py --from epub          # 冲突书以 EPUB/ 为准（流程 C）
    python tools/publish_auto.py --from onedrive      # 以 OneDrive 为准（流程 A）
    python tools/publish_auto.py --side chinese --pattern "*S1_01*"
"""

from __future__ import annotations

import argparse
import contextvars
import fnmatch
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal, NamedTuple

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from change_tier import assess_git_changes  # noqa: E402
from manifest import existing_book_keys, load_manifest, load_stat_cache, scan_cache, scan_epub  # noqa: E402
from sync_lock import SyncLockBusy, cache_lock, lock_environment  # noqa: E402
from sync_core import (  # noqa: E402
    ONEDRIVE_DEFAULTS,
    SIDE_DIRECTORIES,
    SIDE_LABELS,
    STATUS_LABELS,
    UNIX_TO_DOTNET_TICKS_OFFSET,
    detect_changes,
    find_conflicts,
    initialize_preview,
    missing_baseline_sides,
    onedrive_book_matches_cache,
    onedrive_book_matches_dir,
    publication_scope,
    read_pull_state,
    upload_block_reason,
)

REPO_ROOT = TOOLS_DIR.parent
DEFAULT_CACHE = REPO_ROOT / ".cache" / "epub-work"
DEFAULT_EPUB = REPO_ROOT / "EPUB"

SIDE_MAP = {"chinese": "chinese-text", "japanese": "japanese-text"}
# `--only-books` 的 side 前缀：正式目录名与 `--side` 简写都收，统一归一化成目录名。
# 只写简写会被当成不存在的键而把范围判空，因此这里显式建表并在解析时校验。
SIDE_PREFIXES: dict[str, str] = {
    **{side: side for side in SIDE_DIRECTORIES},
    **SIDE_MAP,
}
DIRECTION_LABELS = {
    "A": "流程 A：OneDrive -> 缓存 + EPUB/",
    "B": "流程 B：缓存 -> EPUB/ + OneDrive",
    "C": "流程 C：EPUB/ -> OneDrive + 缓存",
}


class PublicationStep(NamedTuple):
    direction: Literal["A", "B", "C"]
    argv: tuple[str, ...]


class PlanDiagnostic(NamedTuple):
    stream: Literal["stdout", "stderr"]
    text: str


class PublicationPlan(NamedTuple):
    """本次调用的完整计划；预览模式、命令与诊断均在准备时固定。"""

    status: Literal["ready", "blocked", "noop"]
    preview: bool
    steps: tuple[PublicationStep, ...]
    diagnostics: tuple[PlanDiagnostic, ...]


class _PlanBuilder:
    def __init__(self, preview: bool):
        self.preview = preview
        self.diagnostics: list[PlanDiagnostic] = []

    def emit(self, text: str, *, error: bool = False) -> None:
        self.diagnostics.append(PlanDiagnostic("stderr" if error else "stdout", text))

    def extend(self, messages: tuple[str, ...]) -> None:
        for message in messages:
            self.emit(message)

    def finish(
        self, status: Literal["ready", "blocked", "noop"],
        steps: tuple[PublicationStep, ...] = (),
    ) -> PublicationPlan:
        if (status == "ready") != bool(steps):
            raise ValueError("Only ready publication plans may contain commands")
        return PublicationPlan(status, self.preview, steps, tuple(self.diagnostics))

    def ready(
        self, commands: list[tuple[str, list[str]]], *, forced: bool = False,
    ) -> PublicationPlan:
        steps = tuple(PublicationStep(direction, tuple(argv)) for direction, argv in commands)
        self.emit("\n== 发布计划 ==")
        for step in steps:
            scope = ("全量重做（--force）" if forced else
                     "OneDrive 外部更新" if step.direction == "A" else "本地改动")
            if step.direction in ("B", "C") and "--no-upload" in step.argv:
                scope += "，跳过 OneDrive 上传"
            self.emit(f"  [{DIRECTION_LABELS[step.direction]}] {scope}")
        return self.finish("ready", steps)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="统一发布入口：判别改动位置并选择发布方向。",
    )
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--epub", type=Path, default=DEFAULT_EPUB)
    parser.add_argument(
        "--from",
        dest="source",
        choices=("auto", "cache", "epub", "onedrive"),
        default="auto",
        help="冲突时以哪一份副本为准（默认 auto：冲突即停止并报告）",
    )
    parser.add_argument(
        "--side", choices=("all", "chinese", "japanese"), default="all"
    )
    parser.add_argument(
        "--pattern", default="*", help="按书名筛选（不区分大小写的通配符）"
    )
    parser.add_argument(
        "--only-books",
        default="",
        help=(
            "逗号分隔的 'side/书目录'，只处理这些书；"
            "side 取 chinese-text／japanese-text（也接受 chinese／japanese 简写）"
        ),
    )
    parser.add_argument(
        "--from-git",
        action="store_true",
        help="自动从工作区相对 HEAD 的 EPUB/ 改动识别要发布的书籍（与 --only-books 互斥）",
    )
    parser.add_argument("--dry-run", action="store_true", help="只预览，不执行任何写入")
    parser.add_argument(
        "--no-upload", action="store_true",
        help="跳过 OneDrive 上传（prerelease/* 分支上自动启用）",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略清单基线，按 --from 指定的方向全量重做",
    )
    parser.add_argument(
        "--overwrite-cache",
        action="store_true",
        help="流程 C / 流程 A 允许覆盖缓存中目标侧未包含的修改",
    )
    parser.add_argument(
        "--chinese-onedrive", type=Path, default=ONEDRIVE_DEFAULTS["chinese-text"]
    )
    parser.add_argument(
        "--japanese-onedrive", type=Path, default=ONEDRIVE_DEFAULTS["japanese-text"]
    )
    return parser.parse_args(argv)


# ---------------------------------------------------------------- 筛选与展示


def onedrive_epub_path(source_dirs: dict[str, Path | None], book_key: str) -> Path:
    """`side/book` → OneDrive 上的 `.epub` 路径（目录缺失时返回不可命中的路径）。"""
    side, book = book_key.split("/", 1)
    directory = source_dirs.get(side)
    if directory is None:
        return Path("/nonexistent") / f"{book}.epub"
    return directory / f"{book}.epub"


def in_scope(book_key: str, args: argparse.Namespace) -> bool:
    """与 --side / --pattern / --only-books 完全一致地判断一本书是否在本次范围内。"""
    side, book = book_key.split("/", 1)
    scope = getattr(args, "sync_scope", None)
    if scope and not scope.permits(book_key):
        return False
    if args.side != "all" and side != SIDE_MAP[args.side]:
        return False
    if not fnmatch.fnmatch(book.casefold(), args.pattern.casefold()):
        return False
    requested = getattr(args, "only_books_scope", None)
    if requested is None:
        requested = parse_only_books(args.only_books)
    if requested and book_key not in requested:
        return False
    return True


def parse_only_books(raw: str) -> set[str]:
    """解析逗号分隔的 `side/书目录`，返回归一化后的书键集合。

    side 接受缓存侧目录名（`chinese-text`／`japanese-text`）与 `--side` 简写
    （`chinese`／`japanese`）。无法识别的前缀或缺失 `side/` 结构一律抛
    ValueError——这些写法会让范围判空，静默退化比报错更难排查。
    """
    books: set[str] = set()
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        side, sep, book = item.partition("/")
        if not sep or not book.strip():
            raise ValueError(f"项缺少 'side/书目录' 结构：{item!r}")
        prefix = SIDE_PREFIXES.get(side.strip())
        if prefix is None:
            allowed = "／".join(SIDE_PREFIXES)
            raise ValueError(
                f"side 前缀 {side.strip()!r} 无法识别（可用：{allowed}）：{item!r}"
            )
        books.add(f"{prefix}/{book.strip()}")
    return books


def book_keys(scanned: dict[str, str]) -> set[str]:
    """把 `scan_cache`／`scan_epub` 的 `side/书目录/文件` 键归约成书键集合。"""
    keys: set[str] = set()
    for rel_path in scanned:
        parts = rel_path.split("/", 2)
        if len(parts) >= 2:
            keys.add(f"{parts[0]}/{parts[1]}")
    return keys


def summarize(file_changes: dict[str, str]) -> str:
    counts = {"added": 0, "modified": 0, "deleted": 0}
    for status in file_changes.values():
        counts[status] += 1
    return "、".join(
        f"{STATUS_LABELS[status]} {counts[status]}"
        for status in ("added", "modified", "deleted")
        if counts[status]
    )


def describe_book(book_key: str) -> str:
    side, book = book_key.split("/", 1)
    return f"{SIDE_LABELS[side]} {book}"


def _delta_messages(
    title: str, changes: dict[str, dict[str, str]], verbose: bool,
) -> tuple[str, ...]:
    if not changes:
        return (f"  {title}：无改动",)
    messages = [f"  {title}：{len(changes)} 本"]
    for book_key in sorted(changes):
        messages.append(f"    {describe_book(book_key)}：{summarize(changes[book_key])}")
        if verbose:
            for file_in_book, status in sorted(changes[book_key].items()):
                messages.append(f"      {STATUS_LABELS[status]}: {file_in_book}")
    return tuple(messages)


def display_command(cmd: list[str]) -> str:
    return " ".join(f'"{part}"' if " " in part else part for part in cmd)


# ------------------------------------------------------------ OneDrive 侧检测


def detect_onedrive_drift(
    cache_root: Path,
    source_dirs: dict[str, Path | None],
    args: argparse.Namespace,
) -> tuple[list[str], list[str]]:
    """比对 pull-state.tsv 与 OneDrive 的 .epub，返回（有外部更新的书, 说明行）。

    与 pull.ps1 使用同一判定：OneDrive 文件的 mtime ticks 与 size 与状态记录不同，
    即视为该侧有外部更新（pull.ps1 下次运行会重新解压这本书）。
    """
    records = read_pull_state(cache_root)
    drifted: list[str] = []
    notes: list[str] = []
    for side in SIDE_DIRECTORIES:
        source = source_dirs.get(side)
        if source is None:
            continue
        if not source.is_dir():
            notes.append(f"未找到 OneDrive 目录（{SIDE_LABELS[side]}）：{source}，跳过流程 A 检测")
            continue
        for epub_file in sorted(source.glob("*.epub")):
            book_key = f"{side}/{epub_file.stem}"
            if not in_scope(book_key, args):
                continue
            stat = epub_file.stat()
            ticks = str(stat.st_mtime_ns // 100 + UNIX_TO_DOTNET_TICKS_OFFSET)
            record = records.get(book_key)
            if record is None:
                drifted.append(book_key)
            elif record != (ticks, str(stat.st_size)):
                drifted.append(book_key)
    return drifted, notes


# -------------------------------------------------------------------- 命令构造


def find_powershell() -> str | None:
    for name in ("pwsh", "powershell"):
        found = shutil.which(name)
        if found:
            return found
    return None


def build_pull_command(
    args: argparse.Namespace, cache: Path, epub_root: Path, dry_run: bool
) -> list[str] | None:
    host = find_powershell()
    if host is None:
        return None
    cmd = [
        host,
        "-NoProfile",
        "-File",
        str(TOOLS_DIR / "pull.ps1"),
        "-SyncToEpub",
        "-CacheDirectory",
        str(cache),
        "-EpubDirectory",
        str(epub_root),
    ]
    if args.side != "all":
        cmd += ["-Side", args.side]
    if args.pattern != "*":
        cmd += ["-Pattern", args.pattern]
    if args.only_books_scope:
        cmd += ["-OnlyBooks", ",".join(sorted(args.only_books_scope))]
    if args.force:
        cmd.append("-Force")
    if args.overwrite_cache:
        cmd.append("-OverwriteCache")
    if dry_run:
        cmd.append("-WhatIf")
    if args.chinese_onedrive.resolve() != ONEDRIVE_DEFAULTS["chinese-text"].resolve():
        cmd += ["-ChineseSourceDirectory", str(args.chinese_onedrive.resolve())]
    if args.japanese_onedrive.resolve() != ONEDRIVE_DEFAULTS["japanese-text"].resolve():
        cmd += ["-JapaneseSourceDirectory", str(args.japanese_onedrive.resolve())]
    return cmd


def build_publish_command(
    args: argparse.Namespace, cache: Path, epub_root: Path, books: list[str]
) -> list[str]:
    cmd = [
        sys.executable,
        str(TOOLS_DIR / "publish.py"),
        "--cache",
        str(cache),
        "--epub",
        str(epub_root),
        "--only-books",
        ",".join(books),
        "--side",
        args.side,
        "--chinese-onedrive",
        str(args.chinese_onedrive.resolve()),
        "--japanese-onedrive",
        str(args.japanese_onedrive.resolve()),
    ]
    if args.no_upload:
        cmd.append("--no-upload")
    if args.force:
        cmd.append("--force")
    return cmd


def build_reverse_command(
    args: argparse.Namespace, cache: Path, epub_root: Path, books: list[str]
) -> list[str]:
    cmd = [
        sys.executable,
        str(TOOLS_DIR / "publish_epub.py"),
        "--cache",
        str(cache),
        "--epub",
        str(epub_root),
        "--only-books",
        ",".join(books),
        "--chinese-onedrive",
        str(args.chinese_onedrive.resolve()),
    ]
    if args.no_upload:
        cmd.append("--no-upload")
    if args.force:
        cmd.append("--force")
    if args.overwrite_cache:
        cmd.append("--overwrite-cache")
    return cmd


_PREFETCHED_SCAN: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "publish_auto_prefetched_scan", default=None,
)


def _resolve_git_root(epub_root: Path) -> Path:
    resolved = epub_root.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            return candidate
    return REPO_ROOT


def run_command(cmd: list[str]) -> int:
    print(f"\n$ {display_command(cmd)}")
    if cmd and cmd[0] == sys.executable and len(cmd) >= 2:
        script_path = Path(cmd[1]).resolve()
        if script_path == (TOOLS_DIR / "publish.py").resolve():
            import publish
            return publish.main(cmd[2:], prefetched=_PREFETCHED_SCAN.get())
        if script_path == (TOOLS_DIR / "publish_epub.py").resolve():
            import publish_epub
            return publish_epub.main(cmd[2:], prefetched=_PREFETCHED_SCAN.get())
    # 流程 A 等外部子进程可能修改磁盘状态，立即作废预扫描缓存。
    _PREFETCHED_SCAN.set(None)
    return subprocess.run(cmd, check=False, env=lock_environment()).returncode


# ---------------------------------------------------------------------- 主流程


def _conflict_messages(conflicts: list[str], cache_changes, epub_changes) -> tuple[str, ...]:
    messages: list[str] = []
    messages.append("\n== 冲突：同一本书在缓存与 EPUB/ 两侧都有改动 ==")
    for book_key in conflicts:
        messages.append(f"  {describe_book(book_key)}")
        messages.append(f"    缓存：{summarize(cache_changes.get(book_key, {}))}")
        messages.append(f"    EPUB/：{summarize(epub_changes.get(book_key, {}))}")
    messages.append("\n  两侧内容不一致，未自动选择方向。请确认以哪一侧为准后重跑：")
    messages.append("    以缓存为准  ：python tools/publish_auto.py --from cache")
    messages.append(
        "    以 EPUB/ 为准：python tools/publish_auto.py --from epub --overwrite-cache"
        "（会丢弃缓存中这些书的未发布修改）"
    )
    return tuple(messages)


def _diverged_messages(diverged: list[str], cache_changes, epub_changes) -> tuple[str, ...]:
    messages: list[str] = []
    messages.append("\n== OneDrive 与本地对同一本书都有改动 ==")
    epub_only = True
    has_cache = False
    for book_key in diverged:
        sides: list[str] = []
        if book_key in cache_changes:
            sides.append("缓存")
            has_cache = True
            epub_only = False
        if book_key in epub_changes:
            sides.append("EPUB/")
        side_label = f"（本地改动在 {'、'.join(sides)}）" if sides else ""
        messages.append(f"  {describe_book(book_key)}{side_label}")
    messages.append(
        "\n  这些书的 OneDrive .epub 已被外部更新（pull-state 不一致），"
        "本地也有未发布修改；两份副本已分叉，未自动选择方向。请确认以哪一份为准后重跑："
    )
    if epub_only and any(book_key in epub_changes for book_key in diverged):
        messages.append(
            "    以本地为准：python tools/publish_auto.py --from epub"
            "（发布 EPUB/ 内容，覆盖 OneDrive 上的外部更新）"
        )
        messages.append(
            "    以 OneDrive 为准：python tools/publish_auto.py --from onedrive --overwrite-cache"
            "（拉取前仍须先保全或合入 EPUB/ 中的未发布修改）"
        )
    elif has_cache and any(book_key in epub_changes and book_key not in cache_changes for book_key in diverged):
        messages.append(
            "    以本地为准：python tools/publish_auto.py --from cache / --from epub"
            "（按各书本地改动所在侧分批发布，覆盖 OneDrive 上的外部更新）"
        )
        messages.append(
            "    以 OneDrive 为准：python tools/publish_auto.py --from onedrive --overwrite-cache"
            "（会丢弃缓存中这些书的未发布修改，EPUB/ 未发布修改仍受保护）"
        )
    else:
        messages.append(
            "    以本地为准：python tools/publish_auto.py --from cache"
            "（发布本地内容，覆盖 OneDrive 上的外部更新）"
        )
        messages.append(
            "    以 OneDrive 为准：python tools/publish_auto.py --from onedrive --overwrite-cache"
            "（会丢弃缓存中这些书的未发布修改）"
        )
    return tuple(messages)


def prepare_plan(args: argparse.Namespace) -> PublicationPlan:
    """只读观察副本并生成完整命令与诊断，不输出、不执行子命令。"""
    builder = _PlanBuilder(args.dry_run)
    cache = args.cache.resolve()
    epub_root = args.epub.resolve()

    try:
        requested = parse_only_books(args.only_books)
    except ValueError as exc:
        builder.emit(f"错误: --only-books {exc}", error=True)
        builder.emit(
            f"  正确写法：--only-books \"chinese-text/书目录\""
            f"（side 可用 {'／'.join(SIDE_PREFIXES)}）",
            error=True,
        )
        return builder.finish('blocked')
    if getattr(args, "from_git", False):
        if requested:
            builder.emit("错误: --from-git 与 --only-books 不能同时使用；共享工作区请显式使用 --only-books。", error=True)
            return builder.finish('blocked')
        try:
            assessment = assess_git_changes(_resolve_git_root(epub_root), epub_root=epub_root)
        except RuntimeError as exc:
            builder.emit(f"错误: --from-git {exc}", error=True)
            return builder.finish('blocked')
        if not assessment.epub_books:
            builder.emit("\n--from-git：工作区相对 HEAD 无 EPUB/ 书籍改动，无需发布。")
            return builder.finish('noop')
        requested = set(assessment.epub_books)
        builder.emit(f"  --from-git 识别：命中 {len(requested)} 本（{', '.join(sorted(requested))}）")
    try:
        scope = args.sync_scope = publication_scope(args, "auto")
        requested = scope.select(requested)
    except (OSError, ValueError) as exc:
        builder.emit(f"[阻断] {exc}", error=True)
        return builder.finish('blocked')
    args.only_books_scope = requested

    if args.force and args.source == "auto":
        builder.emit(
            "错误: --force 需要配合 --from 指定方向（cache / epub / onedrive）；"
            "忽略基线后没有可判别的改动位置。",
            error=True,
        )
        return builder.finish('blocked')
    if not cache.is_dir() and not (scope.preview and args.dry_run and not cache.exists()):
        builder.emit(f"错误: 缓存目录不存在: {cache}", error=True)
        return builder.finish('blocked')
    if not epub_root.is_dir():
        builder.emit(f"错误: EPUB 目录不存在: {epub_root}", error=True)
        return builder.finish('blocked')

    block = None if args.no_upload else upload_block_reason(epub_root)
    if block:
        builder.emit(f"[上传阻断] {block}：自动追加 --no-upload，只更新本地缓存与清单。")
        args.no_upload = True

    if scope.preview:
        if not args.no_upload:
            args.no_upload = True
        args.side = "chinese"
    elif scope.excluded and not requested and args.side != "japanese":
        builder.emit("  正式同步排除预发布中文卷：" + "、".join(sorted(scope.excluded)))
    source_dirs: dict[str, Path | None] = {
        "chinese-text": args.chinese_onedrive,
        "japanese-text": args.japanese_onedrive,
    }

    # 清单基线：改动判别的唯一参照
    baseline = load_manifest(cache)
    if baseline is None:
        if scope.preview and not any((cache / "chinese-text").glob("*")):
            baseline = {}
        elif args.force:
            builder.emit("警告: 未找到清单，--force 模式按方向全量重做。", error=True)
            baseline = {}
        else:
            builder.emit(
                "错误: 未找到清单。请先运行 ./tools/pull.ps1，或使用 --force --from 指定方向。",
                error=True,
            )
            return builder.finish('blocked')
    elif args.force:
        builder.emit("警告: --force 模式，忽略已有清单。", error=True)
        baseline = {}

    # 与 publish.py / publish_epub.py 同一项前置检查：某一侧基线整侧缺失时，
    # 该侧全部文件都会被判成新增。这里先拦，避免把整侧误判成一个方向的改动。
    scope_sides = SIDE_DIRECTORIES if args.side == "all" else (SIDE_MAP[args.side],)
    if baseline:
        missing = missing_baseline_sides(cache, baseline, scope_sides)
        if missing:
            labels = "、".join(f"{SIDE_LABELS[m]}（{m}）" for m in missing)
            builder.emit(
                f"错误: 清单基线缺少整侧记录: {labels}。"
                "该侧全部文件都会被判为新增，无法判别真实改动位置。",
                error=True,
            )
            builder.emit(
                "  修复: python tools/manifest.py --cache "
                f"{cache} --update-books "
                + " ".join(f"{m}/<书籍名>" for m in missing)
                + "（确认该侧缓存已是已发布状态后再重建基线）",
                error=True,
            )
            builder.emit("  若确实要整侧重发，使用 --force --from cache。", error=True)
            return builder.finish('blocked')

    if requested:
        known = existing_book_keys(cache, epub_root, requested)
        missing_books = sorted(requested - known)
        if missing_books:
            builder.emit(
                "错误: --only-books 指定的书籍在缓存与 EPUB/ 中都不存在：", error=True
            )
            for book_key in missing_books:
                builder.emit(f"  {book_key}", error=True)
            builder.emit(
                "  书目录名须与缓存侧目录逐字一致（含全角【】与空格）；"
                "不要写成仅书名或截断的作品号。",
                error=True,
            )
            return builder.finish('blocked')
        builder.emit(f"  范围限定：--only-books 命中 {len(requested)} 本")

    only_books = requested or None
    scoped = args.side != "all" or args.pattern != "*" or only_books is not None
    builder.emit("扫描缓存与 EPUB/ ...")
    cached_c, cached_e, cutoff_ns = load_stat_cache(cache)
    cache_stats_out: dict[str, list] = {}
    epub_stats_out: dict[str, list] = {}
    if scoped:
        cache_current = scan_cache(
            cache,
            sides=scope_sides,
            pattern=args.pattern,
            only_books=only_books,
            stat_cache=cached_c,
            stat_cutoff_ns=cutoff_ns,
            out_stats=cache_stats_out,
        )
        epub_current = (
            {}
            if args.side == "japanese"
            else scan_epub(
                epub_root,
                pattern=args.pattern,
                only_books=only_books,
                stat_cache=cached_e,
                stat_cutoff_ns=cutoff_ns,
                out_stats=epub_stats_out,
            )
        )
    else:
        cache_current = scan_cache(
            cache,
            stat_cache=cached_c,
            stat_cutoff_ns=cutoff_ns,
            out_stats=cache_stats_out,
        )
        epub_current = scan_epub(
            epub_root,
            stat_cache=cached_e,
            stat_cutoff_ns=cutoff_ns,
            out_stats=epub_stats_out,
        )
    if not args.dry_run and not args.force:
        _PREFETCHED_SCAN.set({
            "cache_root": cache,
            "epub_root": epub_root,
            "cache_current": cache_current,
            "epub_current": epub_current,
            "cache_stats": cache_stats_out,
            "epub_stats": epub_stats_out,
        })
    else:
        _PREFETCHED_SCAN.set(None)
    builder.emit(f"  缓存 {len(cache_current)} 个文件 | EPUB/ {len(epub_current)} 个文件"
          f" | 清单基线 {len(baseline)} 个文件")

    if args.force:
        return _prepare_forced(args, cache, epub_root, cache_current, epub_current, builder)

    if scoped:
        cache_baseline: dict[str, str] = {}
        epub_baseline: dict[str, str] = {}
        for path, digest in baseline.items():
            parts = path.split("/", 2)
            if len(parts) < 3:
                continue
            book_key = f"{parts[0]}/{parts[1]}"
            if not in_scope(book_key, args):
                continue
            cache_baseline[path] = digest
            if parts[0] == "chinese-text":
                epub_baseline[path] = digest
    else:
        cache_baseline = baseline
        epub_baseline = baseline

    cache_changes = {
        key: value
        for key, value in detect_changes(cache_current, cache_baseline).items()
        if in_scope(key, args)
    }
    # EPUB/ 只镜像中文书；日文条目不在反向发布范围内。
    epub_changes = {
        key: value
        for key, value in detect_changes(epub_current, epub_baseline).items()
        if key.startswith("chinese-text/") and in_scope(key, args)
    }

    drifted, drift_notes = ([], []) if scope.preview else detect_onedrive_drift(cache, source_dirs, args)
    overlap = set(cache_changes) & set(epub_changes)
    conflict_details = {
        book_key: find_conflicts(
            book_key, cache_current, epub_current, baseline
        )
        for book_key in overlap
    }
    conflicts = sorted(
        book_key for book_key, details in conflict_details.items() if details
    )
    converged = sorted(overlap - set(conflicts))
    # 分叉：OneDrive 的 .epub 被外部更新，而本地对同一本书也有未发布改动。
    # 例外 1：已完成的拉取——缓存内容就是新拉进来的 OneDrive 内容（解压成功但清单基线
    #   与 pull-state 未推进，如 -SyncToEpub 的下游门禁失败），补跑一次流程 A 即可。
    # 例外 2：外部已双端同步——本机缓存保持滞后且无未发布改动，而 EPUB/（经 Git）与
    #   OneDrive（经云盘）已在另一环境同步成等价内容，只需流程 A 刷新本机缓存与基线。
    touched = set(drifted) & (set(cache_changes) | set(epub_changes))
    completed_pull = sorted(
        book_key for book_key in touched
        if book_key not in epub_changes
        and onedrive_book_matches_cache(
            onedrive_epub_path(source_dirs, book_key),
            cache / book_key,
            ignore_text_eol=True,
        ) is True
    )
    synced_externally = sorted(
        book_key for book_key in (touched - set(completed_pull))
        if book_key.startswith("chinese-text/")
        and book_key in epub_changes
        and book_key not in cache_changes
        and onedrive_book_matches_dir(
            onedrive_epub_path(source_dirs, book_key),
            epub_root / book_key.split("/", 1)[1],
            ignore_text_eol=True,
        ) is True
    )
    diverged = sorted(touched - set(completed_pull) - set(synced_externally))

    builder.emit("\n== 改动判别 ==")
    builder.extend(_delta_messages("缓存有未发布修改", cache_changes, args.dry_run))
    builder.extend(_delta_messages("EPUB/ 有改动", epub_changes, args.dry_run))
    if drifted:
        builder.emit(f"  OneDrive 有外部更新（pull-state 不一致）：{len(drifted)} 本")
        for book_key in drifted:
            builder.emit(f"    {describe_book(book_key)}")
    else:
        builder.emit("  预发布仅在本地同步，未查询 OneDrive。" if scope.preview else
                     "  OneDrive 有外部更新（pull-state 不一致）：无")
    if converged:
        builder.emit(
            f"  同一本书两侧都有改动，但缓存侧内容已包含在 EPUB/ 中："
            f"{len(converged)} 本"
        )
        for book_key in converged:
            builder.emit(f"    {describe_book(book_key)}")
    if completed_pull:
        builder.emit(
            f"  已完成的拉取（缓存内容与 OneDrive 新内容一致，只缺基线推进）："
            f"{len(completed_pull)} 本"
        )
        for book_key in completed_pull:
            builder.emit(f"    {describe_book(book_key)}")
    if synced_externally:
        builder.emit(
            f"  外部已双端同步（OneDrive 与 EPUB/ 内容一致，仅本机缓存与基线滞后）："
            f"{len(synced_externally)} 本"
        )
        for book_key in synced_externally:
            builder.emit(f"    {describe_book(book_key)}")
    for note in drift_notes:
        builder.emit(f"  提示: {note}")

    # 冲突：同一本书两侧都有改动，且缓存侧仍有 EPUB/ 未包含的内容。
    if conflicts and args.source == "auto":
        builder.extend(_conflict_messages(conflicts, cache_changes, epub_changes))
        return builder.finish('blocked')
    if conflicts and args.source == "epub" and not args.overwrite_cache:
        builder.emit(
            "\n错误: 已指定以 EPUB/ 为准，但这些书的缓存里还有未发布修改，"
            "反向覆盖会丢失它们。",
            error=True,
        )
        for book_key in conflicts:
            builder.emit(f"  {describe_book(book_key)}", error=True)
        builder.emit(
            "  确认要丢弃缓存修改时加上 --overwrite-cache；"
            "或先用 --from cache 把缓存修改发布出去。",
            error=True,
        )
        return builder.finish('blocked')

    # 分叉：OneDrive 与本地对同一本书都有改动
    if diverged and args.source == "auto":
        builder.extend(_diverged_messages(diverged, cache_changes, epub_changes))
        return builder.finish('blocked')
    if diverged and args.source == "onedrive" and not args.overwrite_cache:
        builder.extend(_diverged_messages(diverged, cache_changes, epub_changes))
        return builder.finish('blocked')

    if conflicts:
        if args.source == "cache":
            builder.emit(
                f"\n  冲突书共 {len(conflicts)} 本，以缓存为准：缓存内容将覆盖 EPUB/ 中对应文件。"
            )
        elif args.source == "epub":
            builder.emit(
                f"\n  冲突书共 {len(conflicts)} 本，以 EPUB/ 为准：EPUB/ 内容将覆盖缓存（含未发布修改）。"
            )

    # 方向分配：非冲突书按检测结果各自归位，冲突书按 --from 决定归属。
    # --from cache：冲突书只走流程 B（缓存覆盖 EPUB/），不再反向覆盖缓存。
    # --from epub ：冲突书只走流程 C（EPUB/ 覆盖缓存，需 --overwrite-cache）。
    cache_books = set(cache_changes)
    epub_books = set(epub_changes)
    if args.source in ("auto", "epub"):
        # 重叠书中没有缓存独占内容时，流程 C 只会复制相同内容或补入
        # EPUB/ 独有改动，不会丢失缓存修改。
        cache_books -= overlap
    elif args.source == "cache":
        epub_books -= overlap
    elif args.source == "onedrive":
        if cache_books or epub_books:
            builder.emit(
                f"\n  注意: --from onedrive 只执行流程 A，本地 {len(cache_books)} 本缓存改动与 "
                f"{len(epub_books)} 本 EPUB/ 改动本次不发布，仍保持未发布状态。"
            )
        cache_books, epub_books = set(), set()
    cache_books, epub_books = sorted(cache_books), sorted(epub_books)
    if scope.preview and cache_books:
        builder.emit("[阻断] 预发布缓存有独立改动，不能反写归档。请先核对本卷差异。", error=True)
        return builder.finish("blocked")

    # 流程 A 只在 auto / --from onedrive 下执行：显式指定本地方向时不做隐式的反向拉取。
    commands: list[tuple[str, list[str]]] = []
    run_pull = bool(drifted) and args.source in ("auto", "onedrive")

    if completed_pull:
        if run_pull:
            # 流程 A 会重新解压这些书并推进清单基线与 pull-state，内容不再变化；
            # 不需要再按流程 B 打包上传一遍。
            cache_books = [key for key in cache_books if key not in set(completed_pull)]
        else:
            builder.emit(
                f"\n  提示: {len(completed_pull)} 本已完成的拉取只缺基线推进，"
                "本次方向不会执行流程 A；请用 ./tools/pull.ps1 补齐基线。"
            )
    if synced_externally:
        if run_pull:
            # OneDrive 与 EPUB/ 已一致，仅需流程 A 刷新本机缓存、清单与 pull-state；
            # 不需要按流程 C 重打包上传。
            epub_books = [key for key in epub_books if key not in set(synced_externally)]
        else:
            builder.emit(
                f"\n  提示: {len(synced_externally)} 本已在外部双端同步，仅本机缓存与基线滞后；"
                "运行流程 A 即可直接刷新。"
            )
    if run_pull:
        pull_command = build_pull_command(args, cache, epub_root, args.dry_run)
        if pull_command is None:
            builder.emit(
                "错误: 未找到 pwsh/powershell，无法执行流程 A；"
                "请手动运行 ./tools/pull.ps1 -SyncToEpub。",
                error=True,
            )
            return builder.finish('blocked')
        commands.append(("A", pull_command))
    if cache_books:
        commands.append(("B", build_publish_command(args, cache, epub_root, cache_books)))
    if epub_books:
        commands.append(
            ("C", build_reverse_command(args, cache, epub_root, epub_books))
        )

    if drifted and args.source in ("cache", "epub"):
        builder.emit(
            f"\n  提示: OneDrive 有 {len(drifted)} 本外部更新。"
            "先发布本地改动，再运行 ./tools/pull.ps1 -SyncToEpub 拉回；"
            "或直接用 python tools/publish_auto.py --from onedrive。"
        )

    if not commands:
        if drifted:
            builder.emit(
                f"\n没有检测到需要发布的本地改动；OneDrive 有 {len(drifted)} 本外部更新，"
                "用 --from onedrive 执行流程 A 拉回。"
            )
        else:
            builder.emit("\n没有检测到需要发布的内容。")
        return builder.finish('noop')

    return builder.ready(commands)


def _prepare_forced(
    args: argparse.Namespace,
    cache: Path,
    epub_root: Path,
    cache_current: dict[str, str],
    epub_current: dict[str, str],
    builder: _PlanBuilder,
) -> PublicationPlan:
    """--force：忽略基线，只按 --from 指定方向全量重做。"""
    def books_of(paths: dict[str, str]) -> list[str]:
        keys = {path.split("/", 2)[0] + "/" + path.split("/", 2)[1] for path in paths
                if len(path.split("/", 2)) == 3}
        return sorted(key for key in keys if in_scope(key, args))

    if args.source == "cache":
        books = books_of(cache_current)
        if not books:
            builder.emit("\n没有检测到需要发布的内容（范围内没有书籍）。")
            return builder.finish('noop')
        commands = [("B", build_publish_command(args, cache, epub_root, books))]
    elif args.source == "epub":
        books = books_of({k: v for k, v in epub_current.items()
                          if k.startswith("chinese-text/")})
        if not books:
            builder.emit("\n没有检测到需要发布的内容（范围内没有书籍）。")
            return builder.finish('noop')
        commands = [("C", build_reverse_command(args, cache, epub_root, books))]
    else:
        pull_command = build_pull_command(args, cache, epub_root, args.dry_run)
        if pull_command is None:
            builder.emit(
                "错误: 未找到 pwsh/powershell，无法执行流程 A；"
                "请手动运行 ./tools/pull.ps1 -SyncToEpub -Force。",
                error=True,
            )
            return builder.finish('blocked')
        commands = [("A", pull_command)]

    return builder.ready(commands, forced=True)


def run_plan(plan: PublicationPlan) -> int:
    """只消费准备好的计划；不重新扫描、选择方向或构造命令。"""
    if plan.status not in {"ready", "blocked", "noop"} or ((plan.status == "ready") != bool(plan.steps)):
        raise ValueError("Invalid publication plan status or commands")
    for diagnostic in plan.diagnostics:
        print(diagnostic.text, file=sys.stderr if diagnostic.stream == "stderr" else sys.stdout)
    if plan.status == "blocked":
        return 1
    if plan.status == "noop":
        return 0
    if plan.preview:
        for step in plan.steps:
            print(f"\n[dry-run] 将执行:\n  $ {display_command(list(step.argv))}")
        print("\n[dry-run] 未执行任何操作。")
        return 0

    print("\n== 发布 ==")
    try:
        for step in plan.steps:
            if run_command(list(step.argv)) != 0:
                label = DIRECTION_LABELS[step.direction]
                print(f"  [失败] {label}", file=sys.stderr)
                print(f"\n== 完成 ==\n  失败: {label}")
                return 1
        print("\n== 完成 ==\n  全部方向执行成功。")
        return 0
    finally:
        _PREFETCHED_SCAN.set(None)


def main(argv: list[str] | None = None) -> int:
    configure_output()
    args = parse_args(argv)
    token = _PREFETCHED_SCAN.set(None)
    try:
        try:
            initialize_preview(args, "auto")
        except (OSError, ValueError) as exc:
            print(f"[阻断] {exc}", file=sys.stderr)
            return 1
        if args.dry_run or not args.cache.is_dir():
            return run_plan(prepare_plan(args))
        try:
            with cache_lock(args.cache):
                return run_plan(prepare_plan(args))
        except SyncLockBusy as exc:
            print(f"[阻断] {exc}", file=sys.stderr)
            return 1
    finally:
        _PREFETCHED_SCAN.reset(token)


if __name__ == "__main__":
    raise SystemExit(main())
