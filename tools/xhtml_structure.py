"""Shared physical-line structure and conservative bilingual pairing."""
from __future__ import annotations

import os
import re
from pathlib import Path

from alignment_rules import (MANUAL_ALIGNMENT_HEADERS, NON_PAIR_WORK_IDS, PAIR_RULES,
                             READ_ONLY_PAIR_HEADERS, TEXTUAL_IMAGE_HEADERS, pairing_header_of)
from epub_ids import book_id, japanese_book_id, is_packaging_header

BR_ONLY = re.compile(r"^\s*<br\s*/?>\s*$", re.I)
BLANK = re.compile(r"^\s*$")
BODY_RE = re.compile(r"<body\b", re.I)
PB_RE = re.compile(r"\bclass\s*=\s*(['\"])(?:[^'\"]*\s)?pb(?:\s[^'\"]*)?\1")

_BR_STRIPPED_RE = re.compile(r"^<br\s*/?>$", re.I)
_CLOSE_RE = re.compile(r"^</(?:body|html)\b", re.I)
_H1_RE = re.compile(r"<h1\b", re.I)
_H2_RE = re.compile(r"<h2\b", re.I)
_IMG_RE = re.compile(r"<(?:img|svg)\b|data-image-continuation=", re.I)
_INLINE_GLYPH_RE = re.compile(r"gaiji|height-2em", re.I)
_SPECIAL_INLINE_RE = re.compile(r"<(?:body|h1|h2|img|svg)\b|data-image-continuation=", re.I)
_BLOCK_TAG_RE = re.compile(r"^</?(div|ul|ol|li|p|hr|table|blockquote)\b", re.I)


def body_start(lines: list[str]) -> int:
    return next((i for i, line in enumerate(lines) if BODY_RE.search(line)), 2)


def line_kind(line: str) -> str:
    stripped = line.strip()
    if not stripped:
        return "blank"
    if stripped[0] == "<" and stripped[1:2] in ("b", "B") and _BR_STRIPPED_RE.match(stripped):
        return "br"
    if _SPECIAL_INLINE_RE.search(stripped):
        if BODY_RE.search(stripped):
            return "head"
        if stripped.startswith("</") and _CLOSE_RE.match(stripped):
            return "close"
        if _H1_RE.search(stripped):
            return "h1"
        if _H2_RE.search(stripped):
            return "h2"
        if _IMG_RE.search(stripped) and not _INLINE_GLYPH_RE.search(stripped):
            return "img"
    elif stripped.startswith("</") and _CLOSE_RE.match(stripped):
        return "close"
    match = _BLOCK_TAG_RE.match(stripped)
    if match:
        return match.group(1).lower()
    return "other"


_JP_RIGHT = re.compile(r'<p class="align-end">(.+)</p>')
_CN_RIGHT = re.compile(r'<div class="right"><p class="in0">(.+)</p>(</div>)?')
_NESTED_BLOCK = re.compile(r'</?(?:div|p|h[1-6]|ul|ol|li|hr|table|blockquote|body|html|br|img|svg)\b', re.I)


def _right_wrapper_lines(japanese: list[str], chinese: list[str]) -> set[int]:
    """仅允许同行闭合的单段包装，或在文件末尾紧邻 body 闭合的包装。"""
    allowed = set()
    for i, (j, c) in enumerate(zip(japanese, chinese), 1):
        jp = _JP_RIGHT.fullmatch(j.strip())
        if not jp:
            continue
        cn = _CN_RIGHT.fullmatch(c.strip())
        if not cn or _NESTED_BLOCK.search(jp[1]) or _NESTED_BLOCK.search(cn[1]):
            continue
        if cn[2]:
            allowed.add(i)
        elif (i == len(chinese) - 1 and japanese[i].strip() == "</body></html>"
              and chinese[i].strip() == "</div></body></html>"):
            allowed.update((i, i + 1))
    return allowed


def pair_structure_problems(japanese: list[str], chinese: list[str], *, header: str = "") -> list[str]:
    """只读检查可传完整表头以核准包装差异。默认严格比较原始行类型。"""
    if len(japanese) != len(chinese):
        return [f"行数不同：JP {len(japanese)} / CN {len(chinese)}"]
    rule = PAIR_RULES.get(header)
    if rule and rule != "right-wrapper":
        return [f"配对例外 {rule}，无法按原行号核验"]
    allowed = _right_wrapper_lines(japanese, chinese) if rule else set()
    problems: list[str] = []
    for i, (j, c) in enumerate(zip(japanese, chinese), 1):
        jk = line_kind(j)
        ck = line_kind(c)
        if jk != ck and i not in allowed:
            problems.append(f"L{i} 行类型错位：JP {jk} / CN {ck}")
        if rule and bool(PB_RE.search(j)) != bool(PB_RE.search(c)):
            problems.append(f"L{i} 分页位置不一致")
    return problems


def header_index(
    directory: Path,
    *,
    include_packaging: bool = False,
    headers_cache: dict[tuple[Path, bool], dict[str, Path]] | None = None,
) -> dict[str, Path]:
    if headers_cache is not None:
        cache_key = (directory, include_packaging)
        cached = headers_cache.get(cache_key)
        if cached is not None:
            return cached
    found: list[tuple[str, Path]] = []
    stack: list[tuple[Path, str]] = [(directory, "")]
    while stack:
        cur, rel_prefix = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                name = entry.name
                if entry.is_dir(follow_symlinks=False):
                    stack.append((Path(entry.path), f"{rel_prefix}{name}/"))
                elif name.casefold().endswith(".xhtml") and entry.is_file():
                    found.append((f"{rel_prefix}{name}", Path(entry.path)))
    found.sort(key=lambda item: item[0])
    index: dict[str, Path] = {}
    for _rel, path in found:
        header = pairing_header_of(path.name)
        if path.name.casefold() == "nav.xhtml" or not header or (is_packaging_header(header) and not include_packaging):
            continue
        if header in index:
            raise ValueError(f"同侧重复表头 {header}：{index[header]} / {path}")
        index[header] = path
    if headers_cache is not None:
        headers_cache[(directory, include_packaging)] = index
    return index


def books_by_id(base: Path, work_ids: set[str] | None = None) -> dict[str, Path]:
    books = {}
    for directory in sorted(base.iterdir()):
        wid = book_id(directory.name) if directory.is_dir() else None
        if not wid:
            continue
        if work_ids is not None and wid not in work_ids:
            continue
        if wid in books:
            raise ValueError(f"同侧重复作品号 {wid}：{books[wid]} / {directory}")
        books[wid] = directory
    return books


def iter_content_pairs(root: Path, jp_root: Path, only_book: str | None = None,
                       *, require_reference: bool = False):
    """Yield reviewed pairs; repair callers require every selected source unit.

    The complete scope is checked before yielding so an unavailable reference
    cannot leave an earlier Chinese file partially repaired.
    """
    selected = {only_book.upper()} if only_book else None
    cn_books = books_by_id(root, selected)
    jp_ids = {japanese_book_id(wid) for wid in selected} if selected else None
    jp_books = books_by_id(jp_root, jp_ids)
    if require_reference and not cn_books:
        raise ValueError("没有匹配的中文作品；请核对 --root 与 --book")
    pairs = []
    missing = []
    for wid, cn_dir in sorted(cn_books.items(), key=lambda item: item[0] or ""):
        if not wid or wid in NON_PAIR_WORK_IDS or (only_book and wid != only_book.upper()):
            continue
        cn_by = header_index(cn_dir)
        if not cn_by:
            has_packaging = any(
                is_packaging_header(pairing_header_of(path.name))
                for path in cn_dir.rglob("*.xhtml") if path.name.casefold() != "nav.xhtml")
            if not has_packaging:
                missing.append(f"{wid}: 没有可识别的正文文件，未执行配对修复")
            continue
        eligible = {h: p for h, p in cn_by.items()
                    if h not in MANUAL_ALIGNMENT_HEADERS
                    and h not in TEXTUAL_IMAGE_HEADERS and h not in READ_ONLY_PAIR_HEADERS}
        jp_dir = jp_books.get(japanese_book_id(wid))
        if jp_dir is None:
            if eligible:
                missing.append(f"{wid}: 缺日文参考作品")
            continue
        jp_by = header_index(jp_dir)
        missing.extend(f"{wid}/{header}: 缺日文参考文件" for header in sorted(eligible.keys() - jp_by.keys()))
        for header in sorted(eligible.keys() & jp_by.keys()):
            if require_reference:
                for side, path in (("中文", cn_by[header]), ("日文", jp_by[header])):
                    try:
                        source = path.read_text(encoding="utf-8-sig")
                    except (OSError, UnicodeError) as exc:
                        missing.append(f"{wid}/{header}: {side}文件无法读取：{exc}")
                    else:
                        if not source.strip():
                            missing.append(f"{wid}/{header}: {side}文件内容为空，未执行配对修复")
            pairs.append((wid, header, jp_by[header], cn_by[header]))
    if require_reference and missing:
        raise ValueError("配对修复未完成：" + "；".join(missing)
                         + "。请补齐 --jp-root 的对应工作源；单侧模板处理请用 normalize_single.py")
    yield from pairs
