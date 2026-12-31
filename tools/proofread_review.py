#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 git 提交里的译文改动片段化并按重要度分级。只读分析，不改 `EPUB/`、不改缓存正文。

用法：

    python tools/proofread_review.py b7515335 2d44cb26 821c46b9 7a218119
    python tools/proofread_review.py --worktree
    python tools/proofread_review.py b7515335 --path EPUB --out .cache/epub-work/proofread-review

产物（默认 `.cache/epub-work/proofread-review/`）：

- `changes.tsv`  全部片段，含原始分级、风险、日文及可核实的增删行数
- `semantic.tsv` 需要回原文判断的片段（`tiny` / `local` / `rewrite`）
- `spec.tsv`     规范确定性改动（`spec`）：可批量放行，不进 semantic
- `groups.txt`   语义级按「最小差异」聚类，样例只给差异上下文

分级口径：

- `spec`     改动由 `docs/translation-spec.md` 的规范条款决定，回原文也只会得到同一结论：
             `punct`（只动标点/空白）、`quote`（引号体例）、`glyph`（数字/字母全半角）、
             `particle`（整条独立的规范示例语气词）。**复核时不需要逐条回原文**。
- `tiny`     最小差异 <= 2 字 -> 虚词级微调（仍需回原文，但一眼能看完）
- `local`    最小差异 <= 12 字 -> 局部替换（术语、用词、数字）
- `rewrite`  最小差异 > 12 字，或某处整段增删（两侧片段数不等）-> 整句/整段重写

规范级只收可由文本形状确定的体例调整（见 `spec_kind`）。删除「儿」以及句内的语气词替换
需要区分实义词与语气表达，保留在 `semantic.tsv` 逐条判断。

日文列按表头与物理行定位，供初筛。冻结会话另行核对来源版本、配对和行数。

依赖：`epub_ids.work_id`（作品号解析）、`xhtml_text.text_of`（XHTML -> 纯文本）。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from xhtml_text import strip_rt_and_tags
from proofread_packets import REVIEW_HINT_FLAGS, minimal_diff, to_text
from epub_ids import header_of, is_packaging_header, work_id
from japanese_lookup import JapaneseSourceLookup, DEFAULT_JP_BASE, strip_ruby_markup
from speech_occurrences import compact, regression_hints, review_docs, verified_positions, without_registered_rule
from sync_core import japanese_reference
from audit_risk import (
    LARGE_CHANGE_CHARS,
    audit_risk_flags,
    large_change_delta,
    load_ruling_anchor_rules,
    load_ruling_terms,
)
from check_illustration_mapping import load_cn_anchors

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT_DIR = os.path.join(REPO_ROOT, ".cache", "epub-work", "proofread-review")

OCTAL_RE = re.compile(r"\\([0-7]{3})")
# hunk 头 `@@ -a,n +b,m @@`；`-U0` 下某侧只有一行时 git 省略 `,n`。
HUNK_RE = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")

# 标点/空白：两侧剥离后相同即视为「只改了标点排版」。
# 覆盖全角与半角标点、各类引号、破折号/波浪号/省略号/间隔号变体——
# 旧版只列了全角标点，半角标点与弯引号会漏判成 local（规范要求它们必须被改写，属于噪音）。
# **数字与字母不是标点**：旧版把它们也剥掉，会让「删掉/改掉数字」被静默判成 punct 放行，
# 而数字恰恰是事实性纠错的高发区。全半角写法差异另由 `glyph` 子类处理（见 spec_kind）。
PUNCT_RE = re.compile(
    r"[\s　"                    # 空白（含全角空格）
    r"!-/:-@\[-`{-~"            # ASCII 标点全体
    r"。，、！？；：「」『』（）〔〕【】〖〗〈〉《》"
    r"…⋯—–―−〜～·・‧•“”‘’〝〟﹁﹂‹›«»"
    r"]+"
)
# 全角 ASCII（数字、字母与标点）折成半角，用于识别「只差全半角写法」。
# 键必须是码位（int）——`str.translate` 传 dict 时按码位查表，用字符做键会静默不替换。
FULLWIDTH_FOLD = {c: c - 0xFEE0 for c in range(0xFF01, 0xFF5F)}
# 引号体例归一：把不同体例映射到同一对引号，用于识别「只换了引号」
QUOTE_FOLD = str.maketrans({"『": "「", "』": "」", "“": "「", "”": "」",
                            "‘": "『", "’": "』", "﹁": "「", "﹂": "」"})
# 规范示例语气词的确定性替换（`docs/translation-spec.md` 1.7）。
# 仅在整条文本是独立语气词时自动分级；句内替换仍需结合词义与原文判断。
SPEC_PARTICLES = frozenset({
    ("切", "啧"),        # チッ -> 啧，而不是「切」
    ("啊啦", ""),        # あら 不译「啊啦」
    ("呀嘞呀嘞", ""),     # やれやれ 不译「呀嘞呀嘞」
})

LONG_DIFF = 12  # 最小差异超过这个字数算整句/整段重写
TINY_DIFF = 2   # 最小差异不超过这个字数才可能算虚词级微调
CLIP_WIDTH = 14  # groups.txt 样例的差异上下文宽度（差异前后各留这么多字）

# 虚词级微调的白名单：**差异两侧的每个字都必须在这里**才算 tiny。
# 单看字数不行——「念动力 -> 念动能力」「第10位 -> 第位」的最小差异都只有 2 字，却是术语与
# 事实改动，降级成 tiny 会让复核者以为可以跳过。清单外一律按 local 处理（宁可多看一眼）。
TINY_WORDS = frozenset(
    "的地得了着过就也而都与和及又还才便却则即乃其之是在把被让给对向从由以为"
    "吗呢吧啊呀哇嘛哦喔嗯哎唉喂诶唔呃唷哟咯喽啦个些了"
)


# --------------------------------------------------------------------------
# git
# --------------------------------------------------------------------------

def git(repo: str, *args: str) -> str:
    cmd = ["git", "-c", "core.quotePath=false"] + list(args)
    p = subprocess.run(cmd, cwd=repo, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError("git %s 失败: %s"
                           % (" ".join(args), p.stderr.decode("utf-8", "replace")))
    return p.stdout.decode("utf-8", "replace")


def unquote_git_path(path: str) -> str:
    """还原 git 对路径的八进制转义（如 \\345\\210\\233）。

    git 按字节转义，还原后是 latin-1 码位串，需要再按 UTF-8 解码才是原字符。
    """
    if "\\" not in path:
        return path
    restored = OCTAL_RE.sub(lambda m: chr(int(m.group(1), 8)), path)
    try:
        return restored.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return restored


def parse_diff_file(line: str) -> str:
    """从 `diff --git` 行取出 b 侧路径。"""
    if ' "b/' in line:  # 路径含空格或非 ASCII 时 git 会加引号
        path = line.split(' "b/', 1)[1]
        path = path[:-1] if path.endswith('"') else path
    else:
        path = line.split(' b/', 1)[-1]
    return unquote_git_path(path)


# --------------------------------------------------------------------------
# 片段化
# --------------------------------------------------------------------------

def core_of(text: str) -> str:
    return PUNCT_RE.sub("", text)


def clip(text: str, frag: str, width: int = CLIP_WIDTH) -> str:
    """只截取差异点前后的上下文。

    样例里给整片段前 70 字等于把差异埋进长句里：复核者要逐字比对才能看出改了什么。
    这里定位最小差异在片段中的位置，只保留差异前后各 width 字。
    """
    if not text:
        return ""
    i = text.find(frag) if frag else -1
    if i < 0:  # 差异片段不在文本里（多段合并行）时退回截断
        return text[:width * 2] + ("…" if len(text) > width * 2 else "")
    s = max(0, i - width)
    e = min(len(text), i + len(frag) + width)
    return ("…" if s > 0 else "") + text[s:e] + ("…" if e < len(text) else "")


def parse_diff_rows(text: str, label: str, *, only_paths: set[str] | None = None) -> list[dict]:
    """解析 `git diff -U0`（普通 unified diff）为行级改动记录。

    行号：unified diff 的 `-` 行严格对应旧文件的一行、`+` 行严格对应新文件的一行，
    hunk 头 `@@ -a,n +b,m @@` 给出两侧起始行号，hunk 内按前缀递增即可让每行拿到
    自己的行号。

    为什么不用 `--word-diff`（两条路都试过，实测都不行）：

    - `plain`：用 `[-x-]`/`{+y+}` 标记行内变化，一个**物理行**可以同时含删除与新增
      片段，而且同一个**文件行**的内容会被拆到多个物理行。实测 `@@ -309,3 +309,3 @@`
      的 5 个物理行里，新 309 的内容分散在 phys#1 与 phys#3，中间夹着旧 310 的片段，
      按物理行递增必然错位。
    - `porcelain`：输出的是词级 run，不与文件行一一对应。实测 2 删 2 增的 hunk 里
      出现了一个 `+` 空 run（`-旧28 / ~ / -旧29 / + / +新28 / ~ / +新29 / ~`）。

    行级口径牺牲的只是「一行内多处独立改动拆成多条」，而分级、聚类与样例显示都基于
    `minimal_diff`（剥公共前后缀后取最小差异），不受影响；换来的是行号严格准确。

    每个 hunk 内 `-` 与 `+` 数量相同时逐条配对，取**新侧行号**（复核关心的是改动在
    当前文件里的位置，日文原文也按当前行号一一对应）；纯删除行没有新侧行号时退回旧侧
    行号。数量不同说明有整段增删，整段合并为一条，避免错位配对。
    """
    rows: list[dict] = []
    cur_file, work = "?", "-"
    old_no, new_no = 0, 0
    in_hunk = False
    olds: list[tuple[str, int]] = []
    news: list[tuple[str, int]] = []

    def flush() -> None:
        if not cur_file or (not olds and not news):
            return
        o_list = [to_text(x) for x, _ in olds]
        n_list = [to_text(x) for x, _ in news]
        if len(o_list) == len(n_list):
            pairs = [(o, n, nl or ol, old_m, new_m)
                     for o, n, (old_m, ol), (new_m, nl)
                     in zip(o_list, n_list, olds, news)]
            # 空标签等被过滤的物理行无法可靠分配给同一段中剩余的片段。
            measured = "2" if all(o or n for o, n, _, _, _ in pairs) else ""
        else:
            pairs = [(" ‖ ".join(o_list), " ‖ ".join(n_list),
                      news[0][1] if news else olds[0][1],
                      "\n".join(x for x, _ in olds),
                      "\n".join(x for x, _ in news))]
            measured = str(len(olds) + len(news))
        for old, new, ln, old_markup, new_markup in pairs:
            if not old and not new:
                continue
            rows.append({"commit": label, "file": cur_file, "work": work, "line": str(ln),
                         "old": old, "new": new,
                         "_aligned": len(olds) == len(news) and olds[0][1] == news[0][1],
                         "_old_markup": old_markup, "_new_markup": new_markup,
                         "diff_lines": measured if in_hunk else ""})

    for line in text.split("\n"):
        if line.startswith("diff --git"):
            flush()
            olds, news = [], []
            in_hunk = False
            path = parse_diff_file(line)
            cur_file = os.path.basename(path) if only_paths is None or path in only_paths else ""
            work = work_id(cur_file) or "-"
        elif line.startswith("@@"):
            flush()
            olds, news = [], []
            m = HUNK_RE.match(line)
            in_hunk = m is not None
            old_no, new_no = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        elif not in_hunk and line.startswith(("---", "+++", "index ")):
            continue
        elif line.startswith("-"):
            olds.append((line[1:], old_no))
            old_no += 1
        elif line.startswith("+"):
            news.append((line[1:], new_no))
            new_no += 1
        elif line.startswith(" "):  # `-U0` 下不出现；留作上下文行的行号对齐
            flush()
            olds, news = [], []
            old_no += 1
            new_no += 1
        elif line.startswith("\\"):
            continue
    flush()
    return rows


def collect(repo: str, commits: list[str], path: str, worktree: bool, *,
            ref: str = "HEAD", only_paths: set[str] | None = None) -> list[dict]:
    rows: list[dict] = []
    targets = ["worktree"] if worktree else commits
    for c in targets:
        if worktree:
            args = ["diff", "-U0", "--no-color", ref]
            label = "worktree"
        else:
            args = ["diff", "-U0", "--no-color", "%s~1" % c, c]
            label = c[:8]
        if path:
            args += ["--", path]
        rows.extend(parse_diff_rows(git(repo, *args), label, only_paths=only_paths))
    return rows


# --------------------------------------------------------------------------
# 分级
# --------------------------------------------------------------------------

def spec_kind(old: str, new: str) -> str:
    """规范确定性改动的子类；不属于规范级时返回空串。

    判据只认能确定性判定的形状，且要求**最小差异整体**落在规范条款内：
    只要差异里还掺着语义成分（改词、增删实义、改写句式），就交给 local / rewrite 由人工判断。
    """
    # 剥掉标点/空白后相同 -> 只动了标点排版
    if core_of(old) == core_of(new):
        # 差异只在引号体例（「」/『』/弯引号互相转写）时单列，便于按条款核对
        return "quote" if old.translate(QUOTE_FOLD) == new.translate(QUOTE_FOLD) else "punct"
    # 折成全半角后相同 -> 只差了全角/半角写法（数字、字母、标点）
    if core_of(old.translate(FULLWIDTH_FOLD)) == core_of(new.translate(FULLWIDTH_FOLD)):
        return "glyph"
    # 单字删除不能区分儿化音与「孤儿」「女儿」等实义成分，留在语义复核。
    # 语气词只认整条独立表达，不能把「切开」等词内替换判成体例调整。
    if (core_of(old), core_of(new)) in SPEC_PARTICLES:
        return "particle"
    return ""


def is_tiny_change(mo: str, mn: str) -> bool:
    """虚词级微调：差异不超过 TINY_DIFF 字，且两侧差异全是虚词/语气词字。"""
    if max(len(mo), len(mn)) > TINY_DIFF:
        return False
    return all(c in TINY_WORDS for c in mo + mn)


def grade(row: dict) -> tuple[str, str]:
    """返回 (级别, 规范子类)。规范级优先于幅度分级。"""
    old, new = row["old"], row["new"]
    kind = spec_kind(old, new)
    if kind:
        return "spec", kind
    mo, mn = minimal_diff(old, new)
    if is_tiny_change(mo, mn):
        return "tiny", ""
    return ("local", "") if len(mo) <= LONG_DIFF and len(mn) <= LONG_DIFF else ("rewrite", "")


def render_groups(rows: list[dict]) -> str:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    long_rows: list[tuple[dict, str, str]] = []
    for r in rows:
        mo, mn = minimal_diff(r["old"], r["new"])
        if len(mo) <= LONG_DIFF and len(mn) <= LONG_DIFF:
            groups[(mo, mn)].append(r)
        else:
            long_rows.append((r, mo, mn))

    out = []
    for (mo, mn), vs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        out.append("### [%s] -> [%s]   count=%d" % (mo, mn, len(vs)))
        for r in vs[:3]:
            out.append("    %s %s L%s | %s => %s"
                       % (r["commit"], r["file"], r["line"],
                          clip(r["old"], mo), clip(r["new"], mn)))
        out.append("")
    if long_rows:
        out.append("========== 整句/整段重写  count=%d ==========" % len(long_rows))
        for r, mo, mn in long_rows:
            out.append("%s\t%s\tL%s\t-%s\t+%s"
                       % (r["commit"], r["file"], r["line"],
                          clip(r["old"], mo), clip(r["new"], mn)))
    return "\n".join(out)


# --------------------------------------------------------------------------
# 输出
# --------------------------------------------------------------------------
# 输出与模块化增强（日文提取 + 风险审计）
# --------------------------------------------------------------------------

COLUMNS = ["commit", "work", "file", "line", "grade", "kind", "flags", "old", "new", "jp",
           "diff_lines"]


def _load_illustration_index(
    repo_root: str = REPO_ROOT,
    illustration_doc: str | None = None,
) -> dict[tuple[str, str, int], list[dict[str, str]]]:
    doc_path = illustration_doc or os.path.join(repo_root, "docs", "illustration-text-mapping.md")
    if not doc_path or not os.path.isfile(doc_path):
        return {}
    exact, _ranges, errors = load_cn_anchors(Path(doc_path))
    return {} if errors else exact


def _illustration_key(row: dict) -> tuple[str, str, int] | None:
    if not str(row.get("line", "")).isdigit():
        return None
    return row.get("work", ""), os.path.basename(row.get("file", "")), int(row["line"])


def enrich_rows(
    rows: list[dict],
    repo_root: str = REPO_ROOT,
    jp_base_dir: str = DEFAULT_JP_BASE,
    enable_jp: bool = True,
    enable_audit: bool = True,
    illustration_doc: str | None = None,
    *,
    cn_root: Path | None = None,
    check_illustrations: bool = True,
    cross_book: bool = True,
) -> None:
    """自动关联日文原文对应行，执行启发式语义与规范风险诊断。"""
    cn_anchors = (_load_illustration_index(repo_root, illustration_doc)
                  if enable_audit and check_illustrations else {})
    lookup = JapaneseSourceLookup(repo_root, jp_base_dir) if enable_jp else None
    # 裁定表登记的「成品旧译」纳入受控术语标记，全表锚点纳入回退检测，
    # 防止已裁定写法在外部校对中被静默改回却无风险标签。
    docs = Path(repo_root) / "docs"
    if enable_audit:
        try:
            docs = review_docs(Path(repo_root))
        except (ValueError, OSError) as exc:
            print(f"[口癖位置未核验] 共享资料定位失败，沿用本树资料：{exc}")
    rulings_path = str(docs / "translation-name-rulings.md")
    ruling_terms = load_ruling_terms(rulings_path) if enable_audit else []
    ruling_anchors = load_ruling_anchor_rules(rulings_path) if enable_audit else []
    notes = []
    works = {r["work"] for r in rows if r.get("work") not in (None, "", "-")
             and r.get("file") and not is_packaging_header(header_of(r["file"]))}
    positions = (verified_positions(docs, Path(jp_base_dir), works, notes)
                 if enable_audit and lookup else {})
    scoped_rules = {w: without_registered_rule(ruling_anchors, scopes) for w, scopes in positions.items()}
    registered = defaultdict(list)
    for work, scopes in positions.items():
        for groups in scopes.values():
            for (seq, line), group in groups.items():
                registered[work, seq, line].append(group)
    checked = 0
    for r in rows:
        # 1. 日文原文提取（保留汉化组标准 |基文[注音] 记号，兼顾基文与义训注音）
        jp_text = ""
        if lookup and r.get("work") and r.get("work") != "-" and r.get("file"):
            line_str = str(r.get("line", "")).strip()
            if line_str.isdigit():
                line_num = int(line_str)
                val = lookup.get_line(r["work"], r["file"], line_num, ruby_mode="markup")
                if val:
                    jp_text = val
        r["jp"] = jp_text

        # 2. 启发式风险标记
        flags = []
        details = []
        r.pop("risk_hints", None)
        r.pop("_illustration_matches", None)
        if enable_audit:
            aligned = r.get("_aligned", True)
            jp = strip_ruby_markup(jp_text) if aligned else ""
            work = r.get("work")
            seq = header_of(r["file"]) if jp and work in positions else None
            rules = ruling_anchors
            if seq and not is_packaging_header(seq):
                rules = scoped_rules[work]
                if groups := registered.get((work, seq, int(r["line"]))):
                    source = compact(jp)
                    old = strip_rt_and_tags(r.get("_old_markup", r.get("old", "")))
                    new = strip_rt_and_tags(r.get("_new_markup", r.get("new", "")))
                    for group in groups:
                        if group[0].jp != source:
                            anchor = group[0].anchor
                            notes.append(f"{seq}:{r['line']}「{anchor}」日文定位失效，沿用原规则")
                            rules = [*rules, *(rule for rule in ruling_anchors
                                               if rule["anchor"] == anchor and rule not in rules)]
                            continue
                        checked += len(group)
                        details.extend(regression_hints(old, new, group))
            flags = audit_risk_flags(
                r.get("old", ""),
                r.get("new", ""),
                jp,
                old_markup=r.get("_old_markup"),
                new_markup=r.get("_new_markup"),
                extra_terms=ruling_terms,
                ruling_anchors=rules,
                details_out=details,
            )
            if any(d["flag"] == "speech_regress" for d in details):
                flags.append("speech_regress")
            hints = [d for d in details if d["flag"] in REVIEW_HINT_FLAGS]
            if hints:
                r["risk_hints"] = json.dumps(hints, ensure_ascii=False)
        if cn_anchors and (key := _illustration_key(r)) in cn_anchors:
            flags.append("illustration_text")
            r["_illustration_matches"] = cn_anchors[key]
        r["flags"] = ",".join(flags)
    if positions:
        print(f"[口癖位置] 使用索引 {len(positions)} 本，改动触及登记 {checked} 处。")
    for note in dict.fromkeys(notes):
        print(f"[口癖位置未核验] {note}")
    if cn_root is not None and enable_audit and enable_jp:
        if not ruling_anchors:
            print("[裁定回退未核验] 未加载到裁定锚点。")
        _compare_echoes(rows, cn_root, Path(jp_base_dir), Path(rulings_path), cross_book=cross_book)


def _compare_echoes(rows: list[dict], cn: Path, jp: Path, rulings: Path, *, cross_book: bool) -> None:
    """按净差异或各次历史提交分别反查。跨卷位置只作为复核线索。"""
    from proofread_echo import compare_changes

    batches = defaultdict(list)
    skipped = 0
    for row in rows:
        seq = header_of(row["file"])
        if not seq or is_packaging_header(seq):
            continue
        if not row.get("_aligned") or not row.get("jp"):
            skipped += 1
            continue
        batches[row["commit"]].append(row)
    if skipped:
        print(f"[裁定与呼应未核验] {skipped} 处缺日文、增删行或行位已移动，须按上下文定位。")
    for label, batch in batches.items():
        try:
            hits, notes = compare_changes(batch, cn, jp, rulings, cross_book=cross_book)
        except (OSError, ValueError) as exc:
            print(f"[呼应变化未核验] {label}：{exc}")
            continue
        print(f"[呼应变化] {label} {notes[0]}")
        for note in dict.fromkeys(notes[1:]):
            print(f"  [未覆盖] {note}")
        for row in batch:
            descriptions = hits.get((header_of(row["file"]), int(row["line"])))
            if descriptions:
                hints = json.loads(row.get("risk_hints", "[]"))
                hints.extend({"flag": "echo_change", "desc": desc} for desc in descriptions)
                row["risk_hints"] = json.dumps(hints, ensure_ascii=False)
                row["flags"] = (row["flags"] + ",echo_change").lstrip(",")


def print_change_hints(rows: list[dict]) -> None:
    """输出落在本批改动上的依据；同一行命中多个信号只展示一次原文和差异。"""
    for row in rows:
        if not row.get("risk_hints"):
            continue
        print(f"[改动复核] {row['file']}:{row['line']}（{row['commit']}）")
        if row["jp"]:
            print(f"  原文  {row['jp']}")
        old, new = row["old"], row["new"]
        a, b = minimal_diff(old, new)
        print(f"  译文  {clip(old, a)} → {clip(new, b)}")
        for hint in json.loads(row["risk_hints"]):
            print(f"  [{hint['flag']}] {hint['desc']}")


def review_git_changes(repo: Path, cn: Path, jp: Path | None, ref: str,
                       files: tuple[str, ...], *, cross_book: bool = False) -> None:
    """只读复核预检选中的 XHTML 净改动。默认核查卷内与登记呼应，不改变发布判定。"""
    paths = {p for p in files if p.lower().endswith(".xhtml") and header_of(Path(p).name)}
    if not paths:
        return
    if jp is None:
        print("[裁定与呼应未核验] 单侧预检，未提供日文参考。")
        return
    relative = cn.resolve().relative_to(repo.resolve()).as_posix()
    rows = collect(str(repo), [], relative, True, ref=ref, only_paths=paths)
    missing = {Path(p).name for p in paths} - {r["file"] for r in rows}
    if missing:
        print(f"[裁定与呼应未核验] {len(missing)} 个文件无可比文本差异（含未跟踪文件）。")
    if not rows:
        return
    enrich_rows(rows, str(repo), str(jp), cn_root=cn, check_illustrations=False,
                cross_book=cross_book)
    print(f"[改动复核] 裁定或呼应提示 {sum(bool(r.get('risk_hints')) for r in rows)} 处，仅供人工判断。")
    print_change_hints(rows)


def write_tsv(path: str, rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        columns = COLUMNS + (["risk_hints"] if any(r.get("risk_hints") for r in rows) else [])
        writer = csv.DictWriter(f, columns, delimiter="\t", lineterminator="\n",
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


_SPEC_HIGH_RISK_FLAGS = REVIEW_HINT_FLAGS | frozenset({
    "bold_punct", "quote_nest",
    "illustration_text", "kanji", "negation", "number", "question",
})


def summarize(
    rows: list[dict],
    out_dir: str,
    *,
    enable_jp: bool = True,
    enable_audit: bool = True,
    repo_root: str = REPO_ROOT,
    illustration_doc: str | None = None,
) -> None:
    grades = Counter(r["grade"] for r in rows)
    kinds = Counter(r["kind"] for r in rows if r["grade"] == "spec")
    semantic = [r for r in rows if r["grade"] != "spec"]
    deltas = [large_change_delta(r["old"], r["new"]) for r in semantic]
    print("改动片段 %d 条 -> %s" % (len(rows), out_dir))
    for k in ("rewrite", "local", "tiny", "spec"):
        print("  %-8s %d" % (k, grades.get(k, 0)))
    if kinds:
        print("    规范级明细 %s" % " ".join("%s=%d" % (k, n) for k, n in kinds.most_common()))
    print(f"  明显增补(new-old>={LARGE_CHANGE_CHARS}) {sum(d > 0 for d in deltas)}（原始语义级）")
    print(f"  明显删减(old-new>={LARGE_CHANGE_CHARS}) {sum(d < 0 for d in deltas)}（原始语义级）")
    print("  需要回原文的片段 %d（semantic.tsv）" % len(semantic))

    # 日文原文覆盖统计
    jp_hits = sum(1 for r in rows if r.get("jp"))
    percent = jp_hits / len(rows) * 100 if rows else 0
    print("  已配对日文原文 %d/%d (%.1f%%)" % (jp_hits, len(rows), percent))
    if not enable_jp:
        print("  --no-jp：已禁用原文提取，日文侧未核验；本报告仅供改动分级与风险提示。")
    elif jp_hits < len(rows):
        print(f"  日文侧未核验片段 {len(rows) - jp_hits} 条；请用 --jp-base 指定已有日文参考，或显式 --no-jp 仅做分级。")
    if not enable_audit:
        print("  --no-audit：已禁用启发式风险诊断，风险项未诊断。")
    print("  分级和原文提取不代表语义复核通过。")
    print_change_hints(rows)

    # 高危风险标签统计
    all_flags = [f for r in rows for f in r.get("flags", "").split(",") if f]
    if all_flags:
        flag_counts = Counter(all_flags)
        print("  风险标记检出（全部片段，含规范级）:")
        for fl, cnt in flag_counts.most_common():
            print("    %-16s %d" % (fl, cnt))

    spec_high_risk = [
        r for r in rows
        if r["grade"] == "spec"
        and any(f in _SPEC_HIGH_RISK_FLAGS for f in r.get("flags", "").split(",") if f)
    ]
    if spec_high_risk:
        hit_counts = Counter(
            f for r in spec_high_risk
            for f in r.get("flags", "").split(",")
            if f in _SPEC_HIGH_RISK_FLAGS
        )
        detail = " ".join(f"{fl}={cnt}" for fl, cnt in hit_counts.most_common())
        print(f"  [R2 警示] spec 级含高危风险标记 {len(spec_high_risk)} 条（{detail}）；"
              "放行前须核实并按需升入 local")

    print("按作品：")
    for name, n in Counter(r["work"] for r in rows).most_common():
        print("  %-10s %d" % (name, n))
    illu_rows = [r for r in rows if "illustration_text" in r.get("flags", "").split(",")]
    if illu_rows:
        # 直接汇总已导出的 TSV 时没有内存中的命中详情，才需要重新查表。
        cn_anchors = (_load_illustration_index(repo_root, illustration_doc)
                      if any("_illustration_matches" not in r for r in illu_rows) else {})
        print(
            f"\n[插图文本联动提醒] 检出 {len(illu_rows)} 处改动命中彩色插图对应正文行"
            "（请同步更新 docs/illustration-text-mapping.tsv 对应正文行号／原句，如涉及待重嵌状态或清单请同步 .md，并在最终回复末尾额外提醒用户受影响的中文插图）："
        )
        for r in illu_rows:
            matched = r.get("_illustration_matches") or cn_anchors.get(_illustration_key(r), [])
            imgs = ", ".join(dict.fromkeys(m["中文图片"] for m in matched if m.get("中文图片") not in {"", "—"})) or "未关联图片名"
            img_txts = " / ".join(dict.fromkeys(m["中文图片文字"] for m in matched if m.get("中文图片文字") not in {"", "—"}))
            detail = f"｜图上「{img_txts}」" if img_txts else ""
            print(f"  - {r.get('work')} {imgs} ({os.path.basename(r.get('file', ''))}:{r.get('line')}){detail}")


def main(argv: list[str] | None = None) -> int:
    configure_output()
    p = argparse.ArgumentParser(
        description="把 git 提交里的译文改动片段化并按重要度分级（只读）")
    p.add_argument("commits", nargs="*", help="提交号；用 --worktree 时省略")
    p.add_argument("--worktree", action="store_true", help="分析未提交的工作区改动")
    p.add_argument("--path", default="EPUB", help="限制 diff 路径（默认 EPUB）")
    p.add_argument("--repo", default=REPO_ROOT, help="仓库根目录")
    p.add_argument("--out", default=DEFAULT_OUT_DIR, help="产物输出目录")
    p.add_argument("--no-jp", action="store_true", help="禁用日文原文自动提取")
    p.add_argument("--no-audit", action="store_true", help="禁用启发式风险诊断")
    p.add_argument("--jp-base", help="日文解包缓存基础路径，默认按 --repo 定位")
    args = p.parse_args(argv)

    if not args.worktree and not args.commits:
        p.error("至少给出一个提交号，或使用 --worktree")

    rows = collect(args.repo, args.commits, args.path, args.worktree)
    for r in rows:
        r["grade"], r["kind"] = grade(r)

    # 模块化增强：关联日文并打上风险标记
    enrich_rows(
        rows,
        repo_root=args.repo,
        jp_base_dir=args.jp_base or str(japanese_reference(Path(args.repo))),
        enable_jp=not args.no_jp,
        enable_audit=not args.no_audit,
        cn_root=Path(args.repo) / "EPUB",
    )
    missing_jp = sum(1 for row in rows if not row.get("jp"))
    if not args.no_jp and missing_jp:
        print(f"[未核验] {missing_jp}/{len(rows)} 个片段未提取到日文；报告保留改动分级，"
              "原文可用后用 --jp-base 重跑提取。", file=sys.stderr)

    os.makedirs(args.out, exist_ok=True)
    write_tsv(os.path.join(args.out, "changes.tsv"), rows)
    write_tsv(os.path.join(args.out, "semantic.tsv"),
              [r for r in rows if r["grade"] in ("tiny", "local", "rewrite")])
    write_tsv(os.path.join(args.out, "spec.tsv"),
              [r for r in rows if r["grade"] == "spec"])
    with open(os.path.join(args.out, "groups.txt"), "w", encoding="utf-8") as f:
        f.write(render_groups([r for r in rows if r["grade"] in ("tiny", "local", "rewrite")]))

    summarize(
        rows,
        args.out,
        enable_jp=not args.no_jp,
        enable_audit=not args.no_audit,
        repo_root=args.repo,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
