#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日文原文对应行定位与提取工具（原子模块）。

职责：
  给定作品号（如 S3_03）、中文文件名（如 S3_03-04_Chapter2.xhtml）与行号，
  在日文缓存目录（.cache/epub-work/japanese-text/）中定位对应文件并提取该行纯文本（自动剥除 <rt>/<rp> 注音）。

用法：
    # 作为 CLI：
    python tools/japanese_lookup.py S3_03 S3_03-04_Chapter2.xhtml 55
    python tools/japanese_lookup.py S3_03 04 55

    # 作为 Python 模块：
    from japanese_lookup import JapaneseSourceLookup
    lookup = JapaneseSourceLookup(repo_root)
    text = lookup.get_line("S3_03", "S3_03-04_Chapter2.xhtml", 55)
"""
from __future__ import annotations

import argparse
import html
import os
import re
import sys
from collections.abc import Iterator
from pathlib import Path

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

sys.path.insert(0, os.path.join(REPO_ROOT, "tools"))
if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from xhtml_text import TAG as _TAG_PATTERN, strip_rt_and_tags  # noqa: E402
from epub_ids import header_of, historical_work_id  # noqa: E402
from sync_core import japanese_reference  # noqa: E402

DEFAULT_JP_BASE = str(japanese_reference(Path(REPO_ROOT)))


_RUBY_PATTERN = re.compile(r"<ruby\b[^>]*>(.*?)</ruby>", re.I | re.S)
_RT_PATTERN = re.compile(r"<rt\b[^>]*>(.*?)</rt>", re.I | re.S)


def _clean_text(s: str) -> str:
    return html.unescape(_TAG_PATTERN.sub("", s)).strip()


def render_ruby_to_markup(inner: str) -> str:
    """把 <ruby> 的 inner 渲染为汉化组标准的 |基文[注音] 格式。

    - <rt> 内容（支持多段拼接）提取为 [注音]；<rp> 丢弃；
    - 无 <rt> 或注音为空时只输出基文；
    - 汉化组与项目规约标准记号：|基文[注音]（参考 docs/translation-spec.md §3.1）。
    """
    annos = [_clean_text(m.group(1)) for m in _RT_PATTERN.finditer(inner)]
    base = strip_rt_and_tags(inner)
    if not annos:
        return base
    anno = "".join(annos)
    if not base:
        return anno
    if not anno:
        return base
    return f"|{base}[{anno}]"


def to_ruby_markup(html_text: str) -> str:
    """将 HTML 中的 <ruby> 结构转换为汉化组标准的 |基文[注音] 格式，并剥除其它 HTML 标签。"""
    text = _RUBY_PATTERN.sub(lambda m: render_ruby_to_markup(m.group(1)), html_text)
    text = _TAG_PATTERN.sub("", text)
    return html.unescape(text).strip()


def strip_ruby_markup(text: str) -> str:
    """把 |基文[注音] 记号快速剥除注文，还原为纯基文。"""
    return re.sub(r"\|([^|\[\n]+)\[[^\]\n]*\]", r"\1", text)


def _format_line(raw: str, mode: str) -> str:
    if mode == "markup":
        return to_ruby_markup(raw)
    return strip_rt_and_tags(raw) if mode == "strip" else raw.strip()


def work_directories(base: Path, work: str) -> list[Path]:
    """按完整作品号匹配当前和历史书目录名。"""
    if not base.is_dir():
        return []
    want = work.upper()
    return [entry for entry in sorted(base.iterdir())
            if entry.is_dir() and historical_work_id(entry.name) == want]


def source_candidates(base: Path, headers: set[str]) -> Iterator[tuple[str, Path]]:
    """列出匹配表头的文件。检索可展示多个候选，冻结时须额外检查唯一性。"""
    base = base.resolve()
    if not base.is_dir():
        raise ValueError(f"源目录不存在：{base}")
    if not headers:
        return
    for path in sorted(base.rglob("*.xhtml")):
        header = header_of(path.name)
        if header is None or header not in headers:
            continue
        resolved = path.resolve()
        if not resolved.is_relative_to(base):
            raise ValueError(f"源文件经过链接逃逸源目录：{path}")
        yield header, resolved


def source_index(base: Path, headers: set[str]) -> dict[str, Path]:
    """为冻结取证建立单侧严格索引，拒绝重复表头。"""
    result: dict[str, Path] = {}
    for header, path in source_candidates(base, headers):
        if header in result:
            raise ValueError(f"同侧重复表头 {header}：{result[header]} / {path}")
        result[header] = path
    return result


class JapaneseSourceLookup:
    """日文原文章节文件与行内容查询器（带内存行缓存）。"""

    def __init__(self, repo_root: str = REPO_ROOT, jp_base_dir: str = DEFAULT_JP_BASE) -> None:
        self.repo_root = repo_root
        self.jp_base_dir = jp_base_dir
        self._work_dir_cache: dict[str, Path | None] = {}
        self._file_lines_cache: dict[str, list[str]] = {}

    def find_work_dir(self, work: str) -> Path | None:
        """根据作品号（如 S3_03）查找对应的日文解包目录。"""
        if work in self._work_dir_cache:
            return self._work_dir_cache[work]

        target_dir = None
        candidates = work_directories(Path(self.jp_base_dir), work)
        if len(candidates) == 1:
            item_xhtml = candidates[0] / "item" / "xhtml"
            target_dir = item_xhtml if item_xhtml.is_dir() else candidates[0]

        self._work_dir_cache[work] = target_dir
        return target_dir

    @staticmethod
    def resolve_jp_filename(work: str, file_or_seq: str) -> str:
        """根据中文文件名或内容序号，返回对应的日文文件名（如 S3_03-04.xhtml）。"""
        # 数字内容序按共享表头解析；稳定名称文件保留原有大小写与拼写。
        header = header_of(file_or_seq)
        if header and header.rsplit("-", 1)[-1].isdigit():
            return f"{header}.xhtml"

        # 如果只给了纯数字如 04 或 4
        m_num = re.match(r"^0*(\d+)$", file_or_seq.strip())
        if m_num:
            seq_num = int(m_num.group(1))
            return f"{work}-{seq_num:02d}.xhtml"

        return file_or_seq

    @staticmethod
    def source_path(work_dir: Path, jp_name: str) -> Path:
        """优先直取规范文件名，缺失时只接受表头唯一的候选。"""
        direct = work_dir / jp_name
        header = header_of(jp_name)
        if direct.is_file() or not header:
            return direct
        matches = [path for _, path in source_candidates(work_dir, {header})]
        return matches[0] if len(matches) == 1 else direct

    def get_lines(self, work: str, file_or_seq: str) -> list[str]:
        """获取指定日文文件的全部原始行（行缓存）。"""
        work_dir = self.find_work_dir(work)
        if not work_dir:
            return []

        jp_name = self.resolve_jp_filename(work, file_or_seq)
        cache_key = f"{work}:{jp_name}"
        if cache_key in self._file_lines_cache:
            return self._file_lines_cache[cache_key]

        target_file = self.source_path(work_dir, jp_name)
        if not target_file.is_file():
            self._file_lines_cache[cache_key] = []
            return []

        try:
            with open(target_file, "r", encoding="utf-8-sig", errors="replace") as f:
                lines = f.readlines()
        except OSError:
            lines = []

        self._file_lines_cache[cache_key] = lines
        return lines

    def get_line(
        self,
        work: str,
        file_or_seq: str,
        line_num: int,
        strip_ruby: bool = True,
        ruby_mode: str | None = None,
    ) -> str | None:
        """获取指定行（1-based）的内容。超出范围或文件不存在返回 None。

        `ruby_mode` 选项：
          - "markup": 将 <ruby> 结构转为汉化组标准的 |基文[注音] 格式，剥除其它标签（复审/对照推荐）
          - "strip": 彻底剥除注音与所有 HTML 标签，返回干净基文纯文本
          - "raw": 保留原始 HTML
        未显式指定 `ruby_mode` 时，遵循向后兼容参数 `strip_ruby`（True 走 strip，False 走 raw）。
        """
        lines = self.get_lines(work, file_or_seq)
        if not lines or line_num < 1 or line_num > len(lines):
            return None

        if ruby_mode not in ("markup", "strip", "raw"):
            ruby_mode = "strip" if strip_ruby else "raw"
        return _format_line(lines[line_num - 1], ruby_mode)


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="查询日文缓存中对应行文本（支持汉化组 |基文[注音] 记号）")
    parser.add_argument("work", help="作品号，如 S3_03")
    parser.add_argument("file", help="中文文件名或内容序，如 S3_03-04_Chapter2.xhtml 或 04")
    parser.add_argument("line", type=int, help="行号（1-based）")
    parser.add_argument(
        "--mode",
        choices=["markup", "strip", "raw"],
        default="markup",
        help="注音呈现模式：markup (|基文[注音], 默认), strip (剥除注音), raw (原始HTML)",
    )
    parser.add_argument("--raw", action="store_true", help="保留完整 HTML 标签（等价于 --mode raw）")
    parser.add_argument("--strip", action="store_true", help="彻底剥除注音（等价于 --mode strip）")
    parser.add_argument("--jp-base", default=DEFAULT_JP_BASE, help="日文解包缓存基础目录")
    args = parser.parse_args(argv)

    if args.line < 1:
        parser.error("行号必须大于零（从 1 开始）")
    if not Path(args.jp_base).is_dir():
        print(f"[错误] 日文参考目录不存在：{args.jp_base}；"
              "请自行提供已解包的日文工作源，并用 --jp-base 指定参考根目录", file=sys.stderr)
        return 2

    mode = args.mode
    if args.raw:
        mode = "raw"
    elif args.strip:
        mode = "strip"

    lookup = JapaneseSourceLookup(REPO_ROOT, args.jp_base)
    try:
        work_dir = lookup.find_work_dir(args.work)
        if work_dir is None:
            print(f"[错误] 日文参考中缺少作品 {args.work} 或目录重复；请核对 --jp-base 与完整作品号", file=sys.stderr)
            return 2
        source = lookup.source_path(work_dir, lookup.resolve_jp_filename(args.work, args.file))
        if not source.is_file():
            print(f"[错误] 日文参考文件不存在：{source}；请核对文件名/内容序与 --jp-base", file=sys.stderr)
            return 2
        with source.open(encoding="utf-8-sig") as stream:
            lines = stream.readlines()
        text = _format_line(lines[args.line - 1], mode) if args.line <= len(lines) else None
    except (OSError, ValueError) as exc:
        print(f"[错误] 日文原文查询未完成：{exc}", file=sys.stderr)
        return 2
    if text is None:
        print(f"[未找到] 作品 {args.work} 文件 {args.file} 第 {args.line} 行", file=sys.stderr)
        return 1

    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
