#!/usr/bin/env python3
"""基于 Git 变更特征的机械化改动风险分档引擎（G0/G1/G2/G3，只读、只升不降）。

本模块供 `publish_preflight.py` 与 `publish_auto.py` 复用，不提供独立 CLI 入口。
"""
from __future__ import annotations

import difflib
import html
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from epub_ids import book_id
from xhtml_text import strip_ruby_annotations

Tier = Literal["G0", "G1", "G2", "G3"]

_RULINGS_OR_HABITS_DOCS = frozenset({
    "docs/translation-name-rulings.md",
})
_MAPPING_DOCS = frozenset({
    "docs/illustration-text-mapping.md",
    "docs/illustration-text-mapping.tsv",
})
_IMAGE_PACKAGING_RE = re.compile(r"-(?:Cover|Back_cover|Illustrations|Manga)\.xhtml$", re.I)
_HEADING_RE = re.compile(r"<h[1-3]\b", re.I)
_RUBY_TAG_RE = re.compile(r"<(/?)(ruby|rt|rp)\b", re.I)
_STRUCTURAL_TAG_RE = re.compile(r"<(/?)([a-zA-Z][\w:-]*)([^>]*)>")
_ATTR_RE = re.compile(
    r"""\b(class|id|href|src|epub:type|data-[a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.I,
)
_ALL_TAGS_RE = re.compile(r"<[^>]+>")
_STRUCTURAL_TAG_NAMES = frozenset({
    "html", "head", "body", "title", "link", "meta",
    "h1", "h2", "h3", "p", "div", "br", "hr",
    "img", "svg", "image", "ul", "ol", "li", "a",
})
_QUOTE_CHARS_RE = re.compile(r"[「」『』]")
_NESTED_QUOTE_RE = re.compile(r"[『』]")

_DIFF_OLD_RE = re.compile(r"^--- a/(.+)$")
_DIFF_NEW_RE = re.compile(r"^\+\+\+ b/(.+)$")
_DIFF_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


@dataclass(frozen=True)
class TierAssessment:
    """工作区改动风险分档结果与后续引导清单。"""

    tier: Tier
    ref: str
    epub_books: tuple[str, ...]
    work_ids: tuple[str, ...]
    epub_files: tuple[str, ...]
    non_epub_files: tuple[str, ...]
    changed_lines: int
    reasons: tuple[str, ...]
    extra_checks: tuple[str, ...]
    soft_escalation_hint: str
    touched_docs: bool
    touched_rulings_or_habits: bool
    touched_mapping_doc: bool
    touched_opf: bool
    touched_images: bool
    touched_tools: bool
    touched_typeset: bool


def extract_structural_skeleton(line: str) -> tuple[str, ...]:
    """提取单行结构标签与关键属性骨架；纯文字与 `<b>`/`<i>` 变化不改变骨架。"""
    tokens: list[str] = []
    for match in _STRUCTURAL_TAG_RE.finditer(line):
        slash, raw_name, raw_attrs = match.groups()
        name = raw_name.casefold()
        if name not in _STRUCTURAL_TAG_NAMES:
            continue
        if slash:
            tokens.append(f"/{name}")
            continue
        attrs: list[str] = []
        for am in _ATTR_RE.finditer(raw_attrs):
            key = am.group(1).casefold()
            val = am.group(2) if am.group(2) is not None else (am.group(3) or "")
            attrs.append(f"{key}={val}")
        attrs.sort()
        self_closing = "/" if raw_attrs.rstrip().endswith("/") else ""
        if attrs:
            tokens.append(f"{name}[{','.join(attrs)}]{self_closing}")
        else:
            tokens.append(f"{name}{self_closing}")
    return tuple(tokens)


def extract_ruby_skeleton(line: str) -> tuple[str, ...]:
    """提取 `<ruby>`/`<rt>`/`<rp>` 开闭骨架，用于检测注音增删改。"""
    return tuple(
        f"{'/' if slash else ''}{name.casefold()}"
        for slash, name in _RUBY_TAG_RE.findall(line)
    )


def _plain_line(line: str) -> str:
    without_ruby = strip_ruby_annotations(line)
    plain = _ALL_TAGS_RE.sub("", without_ruby)
    return html.unescape(plain).strip()


def _plural_person_changed(old: str, new: str) -> bool:
    """比较「们」前一字，避免同行删去另一处「你们」时抵消新增称呼。"""
    if old.count("我们") + old.count("咱们") <= new.count("我们") + new.count("咱们"):
        return False
    return bool(Counter(re.findall(r"[^我咱]们", new)) - Counter(re.findall(r"[^我咱]们", old)))


def _parse_status_z(raw: bytes) -> list[tuple[str, str]]:
    """解析 `git status --porcelain=v1 -z` 输出。"""
    items: list[tuple[str, str]] = []
    parts = raw.split(b"\0")
    idx = 0
    while idx < len(parts):
        entry = parts[idx]
        idx += 1
        if not entry:
            continue
        text = entry.decode("utf-8", errors="replace")
        if len(text) < 4:
            continue
        xy = text[:2]
        path = text[3:].replace("\\", "/")
        items.append((xy, path))
        if "R" in xy or "C" in xy:
            # `-z` 下 R/C 后紧跟一条 NUL 分隔的旧路径，须跳过以免被当作新记录。
            idx += 1
    return items


def _parse_diff_hunks(diff_text: str) -> dict[str, list[tuple[int, int, list[tuple[int, str]], list[tuple[int, str]]]]]:
    """解析 `git diff -U0` 的各文件 hunk。

    返回 `{rel_path: [(old_start, new_start, [(old_ln, old_line), ...], [(new_ln, new_line), ...]), ...]}`。
    """
    files: dict[str, list[tuple[int, int, list[tuple[int, str]], list[tuple[int, str]]]]] = {}
    cur_file: str | None = None
    pending_old: str | None = None
    cur_hunk: tuple[int, int, list[tuple[int, str]], list[tuple[int, str]]] | None = None
    old_ln = 0
    new_ln = 0

    def flush_hunk() -> None:
        nonlocal cur_hunk
        if cur_file is not None and cur_hunk is not None:
            files.setdefault(cur_file, []).append(cur_hunk)
            cur_hunk = None

    for line in diff_text.splitlines():
        if line.startswith("diff --git "):
            flush_hunk()
            cur_file = None
            pending_old = None
            continue
        if line.startswith("--- "):
            m_old = _DIFF_OLD_RE.match(line)
            pending_old = m_old.group(1).rstrip("\t") if m_old else None
            continue
        m_new = _DIFF_NEW_RE.match(line)
        if m_new or line.rstrip("\t") == "+++ /dev/null":
            flush_hunk()
            cur_file = (m_new.group(1).rstrip("\t") if m_new else (pending_old or "")).replace("\\", "/")
            pending_old = None
            continue
        m_hunk = _DIFF_HUNK_RE.match(line)
        if m_hunk and cur_file is not None:
            flush_hunk()
            old_start = int(m_hunk.group(1))
            new_start = int(m_hunk.group(3))
            cur_hunk = (old_start, new_start, [], [])
            old_ln = old_start
            new_ln = new_start
            continue
        if cur_hunk is None:
            continue
        if line.startswith("-") and not line.startswith("---"):
            cur_hunk[2].append((old_ln, line[1:]))
            old_ln += 1
        elif line.startswith("+") and not line.startswith("+++"):
            cur_hunk[3].append((new_ln, line[1:]))
            new_ln += 1
        elif line.startswith(" "):
            old_ln += 1
            new_ln += 1

    flush_hunk()
    return files


def _book_rel_from_epub(rel_path: str, epub_prefix: str) -> tuple[str, str] | None:
    """将仓库相对路径映射为 `(book_dir_name, in_book_rel_path)`。"""
    prefix = epub_prefix.strip("/").replace("\\", "/")
    if prefix:
        marker = prefix + "/"
        if not rel_path.startswith(marker):
            return None
        sub = rel_path[len(marker):]
    else:
        sub = rel_path
    parts = [p for p in sub.split("/") if p]
    if len(parts) < 2:
        return None
    return parts[0], "/".join(parts[1:])


def _is_doc_path(rel_path: str) -> bool:
    return (
        rel_path in {"AGENTS.md", "README.md", "tools/README.md"}
        or rel_path.startswith("docs/")
        or rel_path.startswith(".agents/")
    )


def classify_changes(
    status_entries: list[tuple[str, str]],
    diff_text: str,
    *,
    ref: str = "HEAD",
    epub_prefix: str = "EPUB",
    book_filter: set[str] | None = None,
) -> TierAssessment:
    """根据状态清单与 unified diff 纯函数判定改动风险档位（只升不降）。"""
    all_changed_paths: list[str] = []
    status_by_path: dict[str, str] = {}
    for xy, path in status_entries:
        norm_path = path.replace("\\", "/")
        if norm_path not in status_by_path:
            all_changed_paths.append(norm_path)
        status_by_path[norm_path] = xy

    hunks_by_file = _parse_diff_hunks(diff_text)
    for path in hunks_by_file:
        if path not in status_by_path:
            all_changed_paths.append(path)
            status_by_path[path] = " M"

    epub_files: list[str] = []
    non_epub_files: list[str] = []
    books_seen: dict[str, str | None] = {}
    touched_opf = False
    touched_images = False
    touched_docs = False
    touched_rulings_or_habits = False
    touched_mapping_doc = False
    touched_tools = False
    touched_typeset = False
    touched_typeset_jsx_or_rules = False

    prefix = epub_prefix.strip("/").replace("\\", "/")
    epub_marker = (prefix + "/") if prefix else ""

    for path in all_changed_paths:
        if epub_marker and path.startswith(epub_marker):
            mapped = _book_rel_from_epub(path, prefix)
            if mapped is None:
                # EPUB/ 顶层直接落盘的异常文件同样归入范围并触发重档。
                epub_files.append(path)
                continue
            book_dir, _ = mapped
            book_key = f"chinese-text/{book_dir}"
            if book_filter is not None and book_key not in book_filter:
                continue
            epub_files.append(path)
            books_seen[book_key] = book_id(book_dir)
        else:
            non_epub_files.append(path)
            if path in _RULINGS_OR_HABITS_DOCS:
                touched_rulings_or_habits = True
            if path in _MAPPING_DOCS:
                touched_mapping_doc = True
            if _is_doc_path(path):
                touched_docs = True
            if path.startswith("tools/"):
                touched_tools = True
            if path.startswith("typeset/"):
                touched_typeset = True
                if path.endswith(".jsx") or path == "typeset/data/rules_config.json":
                    touched_typeset_jsx_or_rules = True

    epub_books = tuple(sorted(books_seen))
    work_ids = tuple(sorted({wid for wid in books_seen.values() if wid}))

    if not epub_files:
        reasons: list[str] = []
        extra_checks: list[str] = []
        if not non_epub_files:
            reasons.append("工作区无版本化改动")
        else:
            if touched_tools:
                reasons.append("仅涉及 tools/ 维护工具或测试")
                extra_checks.append("python tools/tests/run_tests.py（及修改模块的定向单测）")
                extra_checks.append("python tools/check_project_docs.py")
            if touched_typeset:
                reasons.append("涉及 typeset/ 彩插模块")
                if touched_typeset_jsx_or_rules:
                    extra_checks.append("python typeset/scripts/workflow.py build")
                extra_checks.append("python -m unittest discover -s typeset/scripts/tests -p \"test_*.py\"")
            if touched_docs:
                reasons.append("涉及规范、文档或 skill")
                doc_cmd = "python tools/check_project_docs.py"
                if doc_cmd not in extra_checks:
                    extra_checks.append(doc_cmd)
                if touched_rulings_or_habits:
                    extra_checks.append("python tools/check_speech_habits.py")
            if touched_mapping_doc:
                reasons.append("涉及插图文字映射表（docs/illustration-text-mapping.md/.tsv）")
                extra_checks.append("python tools/check_illustration_mapping.py")
            if not reasons:
                reasons.append("仅涉及非 EPUB/ 仓库文件（如 CI 工作流、site/ 或配置）")
        return TierAssessment(
            tier="G0",
            ref=ref,
            epub_books=(),
            work_ids=(),
            epub_files=(),
            non_epub_files=tuple(sorted(non_epub_files)),
            changed_lines=0,
            reasons=tuple(reasons),
            extra_checks=tuple(dict.fromkeys(extra_checks)),
            soft_escalation_hint="",
            touched_docs=touched_docs,
            touched_rulings_or_habits=touched_rulings_or_habits,
            touched_mapping_doc=touched_mapping_doc,
            touched_opf=False,
            touched_images=False,
            touched_tools=touched_tools,
            touched_typeset=touched_typeset,
        )

    g3_reasons: list[str] = []
    g2_reasons: list[str] = []
    person_changes: list[str] = []
    changed_lines = 0
    quote_lines_changed = 0
    touched_note_or_intro = False
    touched_intro = False
    touched_packaging_or_container = False

    for path in epub_files:
        xy = status_by_path.get(path, " M")
        if any(flag in xy for flag in ("A", "D", "R", "C", "?")):
            g3_reasons.append(f"存在新增／删除／重命名或未追踪文件：{path}（{xy.strip() or '?'}）")

        mapped = _book_rel_from_epub(path, prefix)
        if mapped is None:
            g3_reasons.append(f"EPUB/ 顶层异常文件：{path}")
            continue
        _book_dir, in_book = mapped
        lower_in_book = in_book.casefold()
        fname = Path(in_book).name

        if lower_in_book == "oebps/content.opf":
            touched_opf = True
        if lower_in_book.startswith("oebps/images/") or Path(fname).suffix.casefold() in {
            ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".svg",
        }:
            touched_images = True

        is_text_xhtml = (
            lower_in_book.startswith("oebps/text/")
            and lower_in_book.endswith(".xhtml")
        )
        if not is_text_xhtml:
            touched_packaging_or_container = True
            g3_reasons.append(f"改动了容器／元数据／样式／图片或包装文件：{path}")
            continue
        if _IMAGE_PACKAGING_RE.search(fname):
            touched_packaging_or_container = True
            g3_reasons.append(f"改动了图片包装页：{path}")
            continue
        if fname.endswith("-Note.xhtml"):
            touched_note_or_intro = True
        if fname.endswith("-Introduction.xhtml"):
            touched_note_or_intro = True
            touched_intro = True

        hunks = hunks_by_file.get(path)
        if hunks is None:
            # 若 status 显示有改但 diff 无文本 hunk（如仅属性/意外无差异或编码异常），保守升档。
            if xy.strip():
                g3_reasons.append(f"无法提取文本 diff hunk（保守升档）：{path}")
            continue

        for _old_start, _new_start, old_items, new_items in hunks:
            changed_lines += max(len(old_items), len(new_items))
            if len(old_items) != len(new_items):
                g3_reasons.append(f"物理行数发生增删（-{len(old_items)}/+{len(new_items)}）：{path}")
                continue

            for (old_ln, old_line), (new_ln, new_line) in zip(old_items, new_items):
                if old_ln <= 5 or new_ln <= 5:
                    g3_reasons.append(f"改动了固定行模板 L1–L5 槽位：{path}:{new_ln}")
                if _HEADING_RE.search(old_line) or _HEADING_RE.search(new_line):
                    g3_reasons.append(f"改动了章节标题行（<h1>–<h3>）：{path}:{new_ln}")
                if extract_structural_skeleton(old_line) != extract_structural_skeleton(new_line):
                    g3_reasons.append(f"改动了结构标签或属性骨架：{path}:{new_ln}")

                if extract_ruby_skeleton(old_line) != extract_ruby_skeleton(new_line):
                    g2_reasons.append(f"存在 <ruby>/<rt> 注音结构变化：{path}:{new_ln}")

                old_plain = _plain_line(old_line)
                new_plain = _plain_line(new_line)
                if _plural_person_changed(old_plain, new_plain):
                    person_changes.append(f"{fname}:{new_ln}")
                if abs(len(old_plain) - len(new_plain)) >= 6:
                    g2_reasons.append(
                        f"单行纯文本长度变化较大（{len(old_plain)}→{len(new_plain)} 字）：{path}:{new_ln}"
                    )
                elif old_plain != new_plain:
                    ratio = difflib.SequenceMatcher(None, old_plain, new_plain).ratio()
                    if ratio < 0.75:
                        g2_reasons.append(
                            f"单行文本改写幅度较大（相似度 {ratio:.2f}）：{path}:{new_ln}"
                        )

                if _NESTED_QUOTE_RE.search(old_line) or _NESTED_QUOTE_RE.search(new_line):
                    g2_reasons.append(f"涉及嵌套引述符『』：{path}:{new_ln}")
                if _QUOTE_CHARS_RE.search(old_line) or _QUOTE_CHARS_RE.search(new_line):
                    quote_lines_changed += 1

    if person_changes:
        g2_reasons.append(f"第一人称复数减少且新增其他复数称呼（{len(person_changes)} 行）")
    if len(epub_books) >= 2:
        g2_reasons.append(f"跨卷修改（共 {len(epub_books)} 本书）")
    if changed_lines > 5:
        g2_reasons.append(f"改动正文行数超过轻改阈值（共 {changed_lines} 行 > 5 行）")
    if len(epub_files) >= 3:
        g2_reasons.append(f"单轮涉及 {len(epub_files)} 个正文文件（≥ 3 个）")
    if quote_lines_changed >= 2:
        g2_reasons.append(f"涉及多行对话引号文本（{quote_lines_changed} 行 ≥ 2 行）")
    if touched_note_or_intro:
        g2_reasons.append("涉及译注页（*-Note.xhtml）或简介页（*-Introduction.xhtml）")
    if touched_rulings_or_habits:
        g2_reasons.append("同批修改了译名裁定表")
    if touched_mapping_doc:
        g2_reasons.append("同批修改了插图文字映射表")

    if g3_reasons:
        tier: Tier = "G3"
        reasons = tuple(dict.fromkeys(g3_reasons))
    elif g2_reasons:
        tier = "G2"
        reasons = tuple(dict.fromkeys(g2_reasons))
    else:
        tier = "G1"
        reasons = (
            f"单本 {len(epub_files)} 个正文文件、{changed_lines} 行纯行内文字订正（无结构／注音／大幅改写信号）",
        )

    extra_checks_list: list[str] = []
    book_flags = " ".join(f"--book {wid}" for wid in work_ids)
    if tier in ("G2", "G3"):
        if person_changes:
            extra_checks_list.append("回查第一人称复数的说话人及同伴：" + "、".join(person_changes))
        if book_flags:
            extra_checks_list.append(f"python tools/check_echo.py {book_flags}（核对卷内呼应与术语多译）")
        if touched_intro:
            extra_checks_list.append("人工核对对应卷 content.opf 同文简介是否同步")
        if tier == "G3":
            if touched_packaging_or_container or len(epub_files) >= 5:
                extra_checks_list.append("python tools/check_epub_validity.py <书目录> --structural --strict（calibre 结构复核）")
            if touched_images:
                extra_checks_list.append("python tools/compare_epub_images.py --root EPUB ...（核对图片一一对应）")
            if len(epub_files) >= 5 or any("A" in status_by_path.get(p, "") or "?" in status_by_path.get(p, "") for p in epub_files):
                for wid in work_ids:
                    extra_checks_list.append(f"python tools/check_translation_spec.py --pattern \"*{wid}*\"（审阅 warning 级提示）")

    soft_hint = ""
    if tier == "G1":
        wid_hint = work_ids[0] if work_ids else "<作品号>"
        soft_hint = (
            "[G1 软升级自检] 若本次改动涉及角色称谓、专名／店名、固定口癖或被后文引用的台词，"
            f"须人为升格按 G2 核查同卷复现（rg 或 python tools/check_echo.py --book {wid_hint}）。"
        )

    return TierAssessment(
        tier=tier,
        ref=ref,
        epub_books=epub_books,
        work_ids=work_ids,
        epub_files=tuple(sorted(epub_files)),
        non_epub_files=tuple(sorted(non_epub_files)),
        changed_lines=changed_lines,
        reasons=reasons,
        extra_checks=tuple(dict.fromkeys(extra_checks_list)),
        soft_escalation_hint=soft_hint,
        touched_docs=touched_docs,
        touched_rulings_or_habits=touched_rulings_or_habits,
        touched_mapping_doc=touched_mapping_doc,
        touched_opf=touched_opf,
        touched_images=touched_images,
        touched_tools=touched_tools,
        touched_typeset=touched_typeset,
    )


def assess_git_changes(
    repo_root: Path,
    ref: str = "HEAD",
    epub_root: Path | None = None,
    *,
    book_filter: set[str] | None = None,
) -> TierAssessment:
    """读取工作区相对 `ref` 的 Git 变更并输出风险分档。"""
    resolved_repo = repo_root.resolve()
    epub_prefix = "EPUB"
    if epub_root is not None:
        try:
            epub_prefix = epub_root.resolve().relative_to(resolved_repo).as_posix()
        except ValueError:
            epub_prefix = "EPUB"

    status_proc = subprocess.run(
        ["git", "-C", str(resolved_repo), "-c", "core.quotePath=false", "status", "--porcelain=v1",
         "--untracked-files=all", "-z"],
        capture_output=True,
    )
    if status_proc.returncode != 0:
        err = status_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git status 失败（exit={status_proc.returncode}）：{err}")

    diff_proc = subprocess.run(
        ["git", "-C", str(resolved_repo), "-c", "core.quotePath=false", "diff", "-U0", "--no-color", ref],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if diff_proc.returncode != 0:
        raise RuntimeError(f"git diff 失败（exit={diff_proc.returncode}）：{diff_proc.stderr.strip()}")

    return classify_changes(
        _parse_status_z(status_proc.stdout),
        diff_proc.stdout,
        ref=ref,
        epub_prefix=epub_prefix,
        book_filter=book_filter,
    )


def format_assessment(assessment: TierAssessment) -> list[str]:
    """将分档结果格式化为终端诊断行。"""
    tier_labels = {
        "G0": "G0（非 EPUB 改动）",
        "G1": "G1（轻改动：单本行内微修）",
        "G2": "G2（中改动：术语／通校／多行文本）",
        "G3": "G3（重改动：结构／容器／图片／新增删）",
    }
    lines = [f"改动分档：{tier_labels[assessment.tier]}（基线 {assessment.ref}）"]
    if assessment.epub_books:
        lines.append(
            f"  EPUB 范围：{len(assessment.epub_books)} 本 / {len(assessment.epub_files)} 个文件 / {assessment.changed_lines} 行"
        )
        for book in assessment.epub_books:
            lines.append(f"    - {book}")
    if assessment.non_epub_files:
        lines.append(f"  非 EPUB 改动：{len(assessment.non_epub_files)} 个文件")
    for reason in assessment.reasons[:8]:
        lines.append(f"  依据：{reason}")
    if len(assessment.reasons) > 8:
        lines.append(f"  ……另有 {len(assessment.reasons) - 8} 条触发依据")
    for check in assessment.extra_checks:
        lines.append(f"  [附加核对] {check}")
    if assessment.soft_escalation_hint:
        lines.append(f"  {assessment.soft_escalation_hint}")
    return lines
