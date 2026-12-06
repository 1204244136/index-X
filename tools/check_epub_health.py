#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`EPUB/` 单侧只读体检：把「不需要中日对照就能判定」的结构问题一次报全。

定位
----
这是一个**汇总入口**，不是新判定口径的来源。每个检查项的判定标准都取自本项目
既有规约（`AGENTS.md` 与 `docs/epub-*-spec.md`）或既有工具，本文件只负责：
  1. 在 `EPUB/` 上（而不是 `.cache/`）跑一遍单侧可判的机械检查；
  2. 把结果聚合成一张可提交的体检报告；
  3. 用显式豁免名单压掉已确认的合法例外，让「有新问题」这件事本身成为信号。

**它只读**：不写 `EPUB/`、不写 `.cache/`，报告只输出到终端与 `--tsv/--json` 指定路径。

覆盖不了什么
------------
中日行错位、加粗范围是否对应日文傍点、注音义务——这些必须读日文侧，
`EPUB/` 里只有中文，CI 也看不到 `.cache/`，所以结构上做不到。
单侧检查的上限就是「不需要对照就能判定的问题」，中日对照只能本地定期核查。

检查项
------
  XML        每个 XHTML 能被 `xml.etree` 解析，且 `<img>` 都带 src
  template   固定行模板与正文行原子性（复用 `check_alignment.check_file`）
  bold-punct `<b>` 段内含标点（复用 `text_norm.split_bold_punct`，与每日 CI 同源）
  bold-empty 空 `<b>` 段
  bold-pair  `<b>` 开闭标签数量不一致
  ruby       `<ruby>` 缺 `<rt>` 注音、开闭不配对、`</rt>` 后残余文本、基文括号不配对或 `</ruby>` 后紧接标点空格
  html-comment XHTML 正文含残留 HTML 注释（`<!--...-->`）
  seq-00     非法内容序 `-00`
  dup-header 同一本书内同侧重复表头
  seq-gap    同一作品内内容序缺号
  img-prefix 图片文件名缺完整作品号前缀
  dangling   XHTML/OPF/CSS 引用的资源或锚点不存在
  css-layout 样式表缺盒模型/分页类或含破坏性边距
  note-structure 译注页外壳/槽位/容器/属性/行内标签不合规（只对 `*-Note.xhtml`；
             规范见 `docs/epub-structure-spec.md`「译注页（Note）结构规约」，首引顺序与 ID 完整性另查）
  title-style 标题默认样式/分层角色与字号/彩页及特典标题/序终章间距（含非标题误用）
  title-catalog 目录纯文本与实际标题投影/nav 与 NCX 一致性
  dir-name   书目录名的 `【作品号】` 前缀（error；规范见 `docs/epub-artifact-spec.md` 第三节）
  metadata-title `dc:title` 逐字节等于书目录名（error）
  packaging-required `content.opf`／`nav.xhtml`／`toc.ncx` 与封面、制作信息页齐备，
              且两张包装页已被 manifest 声明、已进 spine（error）
  nav-structure `nav.xhtml` 的 html 只含 head/body、head 只含元数据、title 非空（error）
  toc-entry  目录条目口径：首条目为「制作信息」、封面不入目录（error）
  ncx-doctitle `docTitle` 等于 `dc:title`（error）
  ncx-uid    `toc.ncx` 的 `dtb:uid` 等于包文档 `unique-identifier`（error）
  identifier-unique 库内 `unique-identifier` 唯一（error；跨书汇总）

以上成品构成八项均为 error 级：逐本项由 `audit_book` 判定，跨书项在 `main()` 层计算；
发布阻断由 `publish_preflight.py` 承担——逐本取 error 级，库级再复核 `unique-identifier`。

刻意不纳入的检查项
------------------
  quotes      直角引号配对。「开/闭不在同一段」的写法（引语跨段、
              强调性收尾、把原文截断以模拟通讯中断），逐条都需要人工判断该补还是
              该删，不满足「替换值唯一」，因此只报告不进门禁——本文件不实现它，
              需要时单独逐本人工核查。
  li-number   Note 列表项编号。它与正文条目号是两套编号，且条目号与普通正文行
              （如「4.5 个榻榻米」）形式上无法区分，任何判据都会误报。Note 编号
              一致性由 `check_note_order.py` 在缓存上按「定义顺序 vs 正文首次引用
              顺序」判定，口径更强。
  换行符      项目对换行符不敏感（Git 出口已统一设为 LF），不检查也不报告。

豁免名单（`alignment_rules.py`，唯一事实来源）
--------------------------------------------------
- `TEMPLATE_EXEMPT_WORK_IDS`：`S0_00`（读前必看，非正文）、`S6_10.06.26`（无 BW 分页源，保持原始结构）。
  豁免粒度按「书 + 检查项」，这两本只豁免 template，其余照查
  （如 `S0_00-00` 这类非法内容序仍会被 `check_alignment.py` 报出来）；`check_alignment.py` 与此共用一份。
- `HEALTH_EXEMPT_WORK_IDS`：成品构成项按「检查项 → 作品」登记，当前只有 `S0_00` 的
  `toc-entry` 一项（阅读说明非卷：目录首条目为「阅读器测试」）。
  加条目等于放宽检查口径，必须写明依据。

用法
----
    python tools/check_epub_health.py                       # 终端汇总
    python tools/check_epub_health.py --strict              # 有问题时非零退出（CI 门禁）
    python tools/check_epub_health.py --pattern "*S3_*"     # 按书目录名筛选
    python tools/check_epub_health.py --only bold-punct,ruby,dangling
    python tools/check_epub_health.py --tsv r.tsv --json r.json
"""
from __future__ import annotations

import argparse
import json
import os
import posixpath
import sys
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from alignment_rules import (  # noqa: F401
    HEALTH_EXEMPT_WORK_IDS, TEMPLATE_EXEMPT_WORK_IDS, health_exempt, template_exempt,
)
from check_alignment import check_file as check_template
from epub_ids import (
    book_id, compile_book_pattern, content_sequence, header_of,
    is_list_packaging_header, work_id,
)
from text_norm import split_bold_punct
from xhtml_slots import NOTE_H1
from title_rules import audit_title_contract
from epub_structure import XML_SUFFIXES, css_references, opf_relations, resolve_reference, xml_references
from urllib.parse import unquote, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO_ROOT / "EPUB"

# 豁免名单本体在 `alignment_rules.TEMPLATE_EXEMPT_WORK_IDS`——`check_alignment.py`
# 和本工具都从那里取。两处各放一份必然漂移：一边放宽了、另一边还在报。
# 粒度是「作品 + 检查项」：`S0_00` 这类只豁免 template，其余检查照跑。

IMG_REF_RE = re.compile(r'(?:src|href)\s*=\s*["\']([^"\']+)["\']', re.I)
IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.I)
IMG_SRC_ATTR_RE = re.compile(r"\bsrc\s*=", re.I)
IMAGE_EXT_RE = re.compile(r"\.(?:jpe?g|png|gif|svg|webp)$", re.I)
RUBY_BLOCK_RE = re.compile(r"<ruby\b[^>]*>(.*?)</ruby\s*>", re.S | re.I)
RUBY_OPEN_RE = re.compile(r"<ruby\b", re.I)
RUBY_CLOSE_RE = re.compile(r"</ruby\s*>", re.I)
RT_OPEN_RE = re.compile(r"<rt\b", re.I)
RT_CLOSE_SPLIT_RE = re.compile(r"</rt\s*>", re.I)
RP_BLOCK_RE = re.compile(r"<rp\b[^>]*>.*?</rp\s*>", re.S | re.I)
RUBY_NON_BASE_RE = re.compile(
    r"<rt\b[^>]*>.*?</rt\s*>|<rp\b[^>]*>.*?</rp\s*>|<!--.*?-->",
    re.S | re.I,
)
RUBY_END_SPACE_PUNCT_RE = re.compile(r"</ruby\s*>[ \t]+[」』，。？！、；：）》]")
RUBY_BRACKET_PAIRS = (("「", "」"), ("『", "』"), ("（", "）"), ("(", ")"))
HTML_COMMENT_RE = re.compile(r"<!--.*?-->")
WHITESPACE_RE = re.compile(r"\s+")
B_OPEN_RE = re.compile(r"<b\b", re.I)
B_CLOSE_RE = re.compile(r"</b\s*>", re.I)
B_BLOCK_RE = re.compile(r"<b\b[^>]*>(.*?)</b\s*>", re.S | re.I)
HTML_TAG_RE = re.compile(r"<[^>]*>")
EXTERNAL_URL_RE = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|//)", re.I)
SVG_BYTES_RE = re.compile(rb"<svg", re.I)
CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
CSS_BLOCK_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
CSS_IMPORTANT_RE = re.compile(r"\s*!important\s*$")
CSS_ZERO_RE = re.compile(r"[-+]?0+(?:\.0+)?(?:%|px|em|rem|pt)?")
HTML_BODY_SELECTOR_RE = re.compile(r"(?:^|\s)(?:html|body)(?:$|[.:#\s])")
NOTE_HEAD_SPACE_RE = re.compile(r"<head>\s+<link")
NOTE_LINK_SPACE_RE = re.compile(r"/>\s+<title")
NOTE_TITLE_RE = re.compile(r"<title>(.*?)</title>")
NOTE_OL_RE = re.compile(r"^\s*<ol\b")
NOTE_UL_RE = re.compile(r"^\s*<ul\b")
NOTE_LI_RE = re.compile(r"^(\s*)<li\b([^>]*)>")
NOTE_LI_FULL_RE = re.compile(r"^\s*<li\b[^>]*>(.*)</li>\s*$")
NOTE_ID_RE = re.compile(r'\bid\s*=\s*"note\d+"')
NOTE_ID_VALUE_RE = re.compile(r'\bid\s*=\s*"(note\d+)"')
NOTE_ANY_TAG_RE = re.compile(r"<(/?)([a-zA-Z][\w:.-]*)")
DANGLING_SOURCE_SUFFIXES = frozenset({".xhtml", ".html", ".opf", ".ncx", ".xml", ".svg", ".css"})
DANGLING_FRAGMENT_SUFFIXES = frozenset({".xhtml", ".html", ".svg"})
XML_PARSE_SUFFIXES = frozenset({".xhtml", ".html", ".opf", ".ncx", ".xml", ".svg"})

CHECK_ORDER = (
    "XML", "template", "bold-punct", "bold-empty", "bold-pair",
    "ruby", "html-comment", "seq-00", "dup-header", "seq-gap", "img-prefix", "dangling",
    "css-layout", "note-structure", "title-style", "title-catalog",
    "dir-name", "metadata-title", "packaging-required", "nav-structure",
    "toc-entry", "ncx-doctitle", "ncx-uid", "identifier-unique",
)
CHECK_DESC = {
    "XML": "XHTML 不是合法 XML 或 `<img>` 缺 src",
    "template": "固定行模板/正文行原子性",
    "bold-punct": "`<b>` 段内含标点",
    "bold-empty": "空 `<b>` 段",
    "bold-pair": "`<b>` 开闭标签数量不一致",
    "ruby": "`<ruby>` 缺 `<rt>`、开闭或标签边界错误",
    "html-comment": "XHTML 正文含残留 HTML 注释",
    "seq-00": "非法内容序 -00",
    "dup-header": "同书内重复表头",
    "seq-gap": "同作品内容序缺号",
    "img-prefix": "图片文件名缺作品号前缀",
    "dangling": "悬空资源/锚点引用",
    "css-layout": "样式表缺盒模型/分页类或含破坏性边距",
    "note-structure": "译注页外壳/槽位/容器/属性/行内标签不合规",
    "title-style": "标题默认样式/分层角色与字号/彩页及特典标题/序终章间距（含非标题误用）",
    "title-catalog": "目录纯文本与实际标题投影/nav 与 NCX 一致性",
    "dir-name": "书目录名的 `【作品号】` 前缀",
    "metadata-title": "`dc:title` 逐字节等于书目录名",
    "packaging-required": "必备部件存在且被 manifest/spine 引用",
    "nav-structure": "`nav.xhtml` 头部结构（html 只含 head/body、head 只含元数据）",
    "toc-entry": "目录条目口径（首条目为制作信息、封面不入目录）",
    "ncx-doctitle": "`docTitle` 等于 `dc:title`",
    "ncx-uid": "`dtb:uid` 等于包文档 `unique-identifier`",
    "identifier-unique": "库内 `unique-identifier` 唯一",
}
SEVERITY = {
    "XML": "error", "template": "error", "bold-punct": "error",
    "bold-empty": "warning", "bold-pair": "error", "ruby": "error",
    "html-comment": "error", "seq-00": "error",
    "dup-header": "error", "seq-gap": "warning", "img-prefix": "error",
    "dangling": "error", "css-layout": "error",
    # 译注页结构与 template/XML/ruby 同为阻断项。
    "note-structure": "error",
    "title-style": "error", "title-catalog": "error",
    # 成品构成项均为阻断项；规范见 `docs/epub-artifact-spec.md`。
    "dir-name": "error", "metadata-title": "error", "packaging-required": "error",
    "nav-structure": "error",
    "ncx-doctitle": "error", "toc-entry": "error", "identifier-unique": "error",
    "ncx-uid": "error",
}


# ---------------------------------------------------------------------------
# 单文件检查
# ---------------------------------------------------------------------------

def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig", errors="replace")


def read_lines(path: Path) -> list[str]:
    return read_text(path).splitlines()


@dataclass
class BookSnapshot:
    """Single-pass book file index with lazy text/XML decoding shared across checks."""

    book_dir: Path
    files_rel: set[str]
    entries: dict[str, bytes]
    escaped_paths: tuple[str, ...]
    xhtml_rels: list[str]
    all_xhtml_rels: list[str]
    css_rels: list[str]
    image_rels: list[str]
    parsed_xml: dict[str, ET.Element] = field(default_factory=dict)
    parse_errors: dict[str, str] = field(default_factory=dict)
    decoded_text: dict[str, str] = field(default_factory=dict)

    def get_text(self, rel: str) -> str:
        text = self.decoded_text.get(rel)
        if text is None:
            text = self.entries[rel].decode("utf-8-sig", errors="replace")
            self.decoded_text[rel] = text
        return text

    def get_xml(self, rel: str) -> ET.Element | None:
        if rel in self.parsed_xml:
            return self.parsed_xml[rel]
        if rel in self.parse_errors or rel not in self.entries:
            return None
        try:
            root = ET.fromstring(self.entries[rel])
        except ET.ParseError as exc:
            self.parse_errors[rel] = str(exc)
            return None
        self.parsed_xml[rel] = root
        return root


def load_book_snapshot(book_dir: Path) -> BookSnapshot:
    """Walk a book directory once, reading XML/CSS/mimetype bytes and indexing assets."""
    book_root = book_dir.resolve()
    files_rel: set[str] = set()
    entries: dict[str, bytes] = {}
    escaped_paths: list[str] = []
    stack: list[tuple[Path, str]] = [(book_dir, "")]
    while stack:
        current_dir, rel_prefix = stack.pop()
        with os.scandir(current_dir) as it:
            for entry in it:
                name = entry.name
                if name.casefold().startswith(".extract-"):
                    continue
                rel = f"{rel_prefix}{name}"
                is_link = entry.is_symlink()
                is_junction = entry.is_junction() if hasattr(entry, "is_junction") else False
                if entry.is_dir(follow_symlinks=False):
                    if is_link or is_junction:
                        resolved = Path(entry.path).resolve()
                        if not resolved.is_relative_to(book_root):
                            escaped_paths.append(entry.path)
                            continue
                    stack.append((Path(entry.path), f"{rel}/"))
                    continue
                if is_link or is_junction:
                    resolved = Path(entry.path).resolve()
                    if not resolved.is_relative_to(book_root):
                        escaped_paths.append(entry.path)
                        continue
                if not entry.is_file():
                    continue
                files_rel.add(rel)
                lower = name.lower()
                if rel == "mimetype" or lower.endswith(XML_SUFFIXES) or lower.endswith(".css"):
                    entries[rel] = Path(entry.path).read_bytes()
                else:
                    entries[rel] = b""

    sorted_rels = sorted(files_rel)
    all_xhtml_rels = [rel for rel in sorted_rels if rel.endswith(".xhtml")]
    xhtml_rels = [rel for rel in all_xhtml_rels if posixpath.basename(rel).lower() != "nav.xhtml"]
    css_rels = [rel for rel in sorted_rels if rel.endswith(".css")]
    image_rels = [rel for rel in sorted_rels if IMAGE_EXT_RE.search(posixpath.basename(rel))]
    return BookSnapshot(
        book_dir=book_dir,
        files_rel=files_rel,
        entries=entries,
        escaped_paths=tuple(escaped_paths),
        xhtml_rels=xhtml_rels,
        all_xhtml_rels=all_xhtml_rels,
        css_rels=css_rels,
        image_rels=image_rels,
    )


def check_xml_refs(path: Path, lines: list[str]) -> str | None:
    """`<img>` 必须带 src 属性；缺 src 的图片标签在阅读器里是空洞。"""
    for line in lines:
        if "<img" not in line and "<IMG" not in line and "<img" not in line.lower():
            continue
        for tag in IMG_TAG_RE.findall(line):
            if not IMG_SRC_ATTR_RE.search(tag):
                return "`<img>` 缺 src 属性：%s" % tag[:80]
    return None


def find_ruby_problems(lines: list[str]) -> list[tuple[int, str]]:
    """`<ruby>` 结构与标签边界检查；内容层（如 `<rt>` 残留假名）由 `check_translation_spec.py` 的 P10 报告。

    检查：缺 `<rt>`、`<ruby>`/`</ruby>` 数量不配对、`</rt>` 后残留非 `<rp>` 文本、
    基文括号未闭合、以及 `</ruby>` 后紧跟空格再接闭合引号或中文标点。
    """
    out: list[tuple[int, str]] = []
    opens = closes = 0
    for lineno, line in enumerate(lines, 1):
        if "<r" not in line and "<R" not in line and "</r" not in line and "</R" not in line:
            continue
        opens += len(RUBY_OPEN_RE.findall(line))
        closes += len(RUBY_CLOSE_RE.findall(line))
        for m in RUBY_BLOCK_RE.finditer(line):
            inner = m.group(1)
            if not RT_OPEN_RE.search(inner):
                out.append((lineno, "`<ruby>` 缺 `<rt>` 注音：%s"
                            % WHITESPACE_RE.sub(" ", m.group(0))[:80]))
                continue
            rt_parts = RT_CLOSE_SPLIT_RE.split(inner)
            if len(rt_parts) > 1:
                tail = HTML_TAG_RE.sub("", RP_BLOCK_RE.sub("", rt_parts[-1])).strip()
                if tail:
                    out.append((lineno, "`</rt>` 后仍有未闭合文本 %r：%s"
                                % (tail[:20], WHITESPACE_RE.sub(" ", m.group(0))[:80])))
            base_text = HTML_TAG_RE.sub("", RUBY_NON_BASE_RE.sub("", inner))
            for op, cl in RUBY_BRACKET_PAIRS:
                if base_text.count(op) != base_text.count(cl):
                    out.append((lineno, "`<ruby>` 基文括号 `%s%s` 不配对：%s"
                                % (op, cl, WHITESPACE_RE.sub(" ", m.group(0))[:80])))
                    break
        for m in RUBY_END_SPACE_PUNCT_RE.finditer(line):
            out.append((lineno, "`</ruby>` 后紧邻多余空格与中文标点：%s" % m.group(0)))
    if opens != closes:
        out.append((0, "`<ruby>` %d 个 / `</ruby>` %d 个" % (opens, closes)))
    return out


def find_html_comments(lines: list[str]) -> list[tuple[int, str]]:
    """检查 XHTML 正文中残留的 HTML 注释（`<!--...-->`）。"""
    out: list[tuple[int, str]] = []
    for lineno, line in enumerate(lines, 1):
        if "<!--" not in line and "-->" not in line:
            continue
        matches = HTML_COMMENT_RE.findall(line)
        if matches:
            for item in matches:
                out.append((lineno, item))
        else:
            pos = line.find("<!--")
            if pos == -1:
                pos = line.find("-->")
            out.append((lineno, line[pos:pos + 60]))
    return out


def find_bold_punct(lines: list[str]) -> list[tuple[int, str]]:
    """`<b>` 段内标点：与每日 CI（`text_norm.py`）同判定，命中即为 CI 会改的内容。"""
    hits: list[tuple[int, str]] = []
    for lineno, line in enumerate(lines, 1):
        if "<b" not in line and "<B" not in line:
            continue
        _new, block_hits = split_bold_punct(line)
        for _rid, matched, _ctx in block_hits:
            hits.append((lineno, matched))
    return hits


def find_bold_pairing(lines: list[str]) -> str | None:
    if not any("<b" in line or "<B" in line or "</b" in line or "</B" in line for line in lines):
        return None
    text = "\n".join(lines)
    opens = len(B_OPEN_RE.findall(text))
    closes = len(B_CLOSE_RE.findall(text))
    if opens != closes:
        return "`<b>` %d 个 / `</b>` %d 个" % (opens, closes)
    return None


def find_bold_empty(lines: list[str]) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    for lineno, line in enumerate(lines, 1):
        if "<b" not in line and "<B" not in line:
            continue
        for m in B_BLOCK_RE.finditer(line):
            if not HTML_TAG_RE.sub("", m.group(1)).strip():
                hits.append((lineno, m.group(0)))
    return hits


# ---------------------------------------------------------------------------
# 单本检查
# ---------------------------------------------------------------------------

def collect_xhtml(book_dir: Path) -> list[Path]:
    return sorted(p for p in book_dir.rglob("*.xhtml") if p.name.lower() != "nav.xhtml")


def find_sequence_problems(xhtmls: list[Path] | list[str]) -> list[tuple[str, str]]:
    """`-00` / 重复表头 / 内容序缺号。返回 (检查项, 说明) 列表。"""
    out: list[tuple[str, str]] = []
    by_header: dict[str, list[str]] = defaultdict(list)
    by_work: dict[str, set[int]] = defaultdict(set)
    for item in xhtmls:
        name = posixpath.basename(item) if isinstance(item, str) else item.name
        seq = content_sequence(name)
        if seq == 0:
            out.append(("seq-00", "`%s` 使用非法内容序 -00" % name))
        header = header_of(name)
        if header:
            by_header[header].append(name)
    for header, names in sorted(by_header.items()):
        if len(names) > 1:
            out.append(("dup-header", "表头 `%s` 出现 %d 次：%s"
                        % (header, len(names), "、".join(names))))
        seq = content_sequence(names[0])
        wid = work_id(names[0])
        if seq and wid:
            by_work[wid].add(seq)
    for wid, seqs in sorted(by_work.items()):
        # 内容序从 -01 开始连续；补号只对「有多个内容序」的作品判定，
        # 单文件作品（如 S6 短篇）本来就只有 -01。
        if len(seqs) < 2:
            continue
        missing = [n for n in range(1, max(seqs) + 1) if n not in seqs]
        if missing:
            out.append(("seq-gap", "作品 `%s` 内容序缺号：%s（现有 %s）"
                        % (wid, ",".join("%02d" % n for n in missing),
                           ",".join("%02d" % n for n in sorted(seqs)))))
    return out


def find_image_prefix_problems(
    book_dir: Path, wid: str | None, *, image_rels: list[str] | None = None
) -> list[tuple[str, str]]:
    if not wid:
        return []
    out: list[tuple[str, str]] = []
    prefix_upper = wid.upper() + "-"
    if image_rels is None:
        rels = [
            path.relative_to(book_dir).as_posix()
            for path in sorted(book_dir.rglob("*"))
            if path.is_file() and IMAGE_EXT_RE.search(path.name)
        ]
    else:
        rels = image_rels
    for rel in rels:
        name = posixpath.basename(rel)
        if not name.upper().startswith(prefix_upper):
            out.append(("img-prefix", "`%s` 缺作品号前缀 `%s-`" % (rel, wid)))
    return out


def find_dangling(
    book_dir: Path, xhtmls: list[Path], *, snapshot: BookSnapshot | None = None
) -> list[tuple[str, str]]:
    """Check XML attributes, CSS url()/@import and destination anchors."""
    if snapshot is None:
        snapshot = load_book_snapshot(book_dir)
    out: list[tuple[str, str]] = []
    sources = sorted(
        rel for rel in snapshot.files_rel
        if posixpath.splitext(rel)[1].lower() in DANGLING_SOURCE_SUFFIXES
    )
    anchors: dict[str, set[str]] = {}
    refs: list[tuple[str, str, str, bool]] = []
    for rel in sources:
        name = posixpath.basename(rel)
        if rel.lower().endswith(".css"):
            refs.extend((rel, name, reference.value, reference.root_relative)
                        for reference in css_references(snapshot.entries[rel]))
            continue
        root = snapshot.get_xml(rel)
        if root is None:
            continue  # XML/OCF validation reports syntax failures separately.
        anchors[rel] = {e.get("id") for e in root.iter() if e.get("id")}
        refs.extend((rel, name, reference.value, reference.root_relative)
                    for reference in xml_references(root, attribute_case="lower"))
    for rel, path_name, value, root_relative in refs:
        if EXTERNAL_URL_RE.match(value):
            continue
        parsed = urlsplit(value)
        target = resolve_reference(rel, value, root_relative=root_relative)
        dest_rel = target if target else rel
        if dest_rel == ".." or dest_rel.startswith("../") or dest_rel not in snapshot.files_rel:
            out.append(("dangling", f"`{path_name}` 引用不存在或越界的 `{value}`"))
        elif parsed.fragment and posixpath.splitext(dest_rel)[1].lower() in DANGLING_FRAGMENT_SUFFIXES:
            if unquote(parsed.fragment) not in anchors.get(dest_rel, set()):
                out.append(("dangling", f"`{path_name}` 锚点 `#{parsed.fragment}` 不存在"))
    return out


def css_rules(text: str) -> dict[str, dict[str, str]]:
    """Read ordinary declaration blocks; syntax validation remains calibre's job."""
    text = CSS_COMMENT_RE.sub("", text)
    rules: dict[str, dict[str, str]] = {}
    for match in CSS_BLOCK_RE.finditer(text):
        declarations = {}
        for declaration in match.group(2).split(";"):
            key, separator, value = declaration.partition(":")
            if separator:
                declarations[key.strip().lower()] = CSS_IMPORTANT_RE.sub("", value.strip().lower())
        for selector in match.group(1).split(","):
            selector = WHITESPACE_RE.sub(" ", selector.strip())
            rules.setdefault(selector, {}).update(declarations)
    return rules


def find_css_layout_problems(
    book_dir: Path, *, snapshot: BookSnapshot | None = None
) -> list[tuple[str, str]]:
    """Validate the main layout contract and overrides in every stylesheet."""
    out: list[tuple[str, str]] = []
    if snapshot is not None:
        css_rels = snapshot.css_rels
        main_rels = {rel for rel in css_rels if posixpath.basename(rel).lower() == "style.css"}
        has_svg = any(SVG_BYTES_RE.search(snapshot.entries[rel]) for rel in snapshot.all_xhtml_rels)
        css_entries = [(rel, snapshot.get_text(rel)) for rel in css_rels]
    else:
        paths = sorted(book_dir.rglob("*.css"))
        css_rels = [p.relative_to(book_dir).as_posix() for p in paths]
        main_rels = {rel for rel in css_rels if posixpath.basename(rel).lower() == "style.css"}
        has_svg = any(SVG_BYTES_RE.search(p.read_bytes()) for p in book_dir.rglob("*.xhtml"))
        css_entries = [(rel, read_text(p)) for rel, p in zip(css_rels, paths)]

    if not css_entries:
        return [("css-layout", "缺少主样式表 style.css，无法验证移动分页布局保护")]
    # Only the main stylesheet owns required layout declarations. Auxiliary font
    # and colour sheets may omit them, but may never override html/body margins.
    if not main_rels:
        out.append(("css-layout", "缺少主样式表 style.css；未将任意辅助 CSS 当作主样式表"))
    def zero(value):
        return bool(CSS_ZERO_RE.fullmatch(value))

    required = {
        "*": {"box-sizing": "border-box"},
        "*::before": {"box-sizing": "border-box"},
        "*::after": {"box-sizing": "border-box"},
        "html": {"margin-left": "0", "margin-right": "0", "padding": "0"},
        "body": {"margin-left": "0", "margin-right": "0", "padding": "0"},
        ".fit": {"display": "block", "margin-left": "auto", "margin-right": "auto", "text-indent": "0",
                 "break-inside": "avoid", "-webkit-column-break-inside": "avoid", "page-break-inside": "avoid",
                 "max-height": "100%", "max-width": "100%", "box-sizing": "border-box"},
        ".pb": {"page-break-before": "always", "-webkit-column-break-before": "always", "break-before": "column"},
        "p:has(> img) + p:has(> img)": {"page-break-before": "always", "-webkit-column-break-before": "always", "break-before": "column"},
        "p:has(> img)": {"text-indent": "0", "text-align": "center"},
        "p.fit": {"text-indent": "0", "text-align": "center"},
        "p.center": {"text-indent": "0", "text-align": "center"},
    }
    # SVG pagination is required only for books using an SVG frontispiece.
    if has_svg:
        required["svg"] = {"display": "block", "margin": "0 auto", "break-after": "column",
                           "-webkit-column-break-after": "always", "page-break-after": "always"}
    for rel, css_text in css_entries:
        rules = css_rules(css_text)
        for selector, declarations in rules.items():
            if "box-sizing" in declarations and declarations["box-sizing"] != "border-box":
                out.append(("css-layout", f"`{rel}` 的 `{selector}` 改回非标准盒模型 box-sizing"))
            if not HTML_BODY_SELECTOR_RE.search(selector):
                continue
            for prop in ("margin-left", "margin-right", "padding-left", "padding-right", "margin-inline", "padding-inline", "margin-inline-start", "margin-inline-end", "padding-inline-start", "padding-inline-end"):
                if prop in declarations and any(not zero(value) for value in declarations[prop].split()):
                    out.append(("css-layout", f"`{rel}` 的 `{selector}` 含非零左右边距（包括百分比左右边距）：{prop}"))
            for prop in ("margin", "padding"):
                if prop in declarations:
                    parts = declarations[prop].split()
                    horizontal = parts if len(parts) == 1 else [parts[1], parts[3] if len(parts) == 4 else parts[1]]
                    if any(not zero(v) for v in horizontal):
                        out.append(("css-layout", f"`{rel}` 的 `{selector}` 含非零左右边距：{prop}"))
        for selector, declarations in required.items():
            actual = rules.get(selector, {})
            if rel not in main_rels:
                # Auxiliary sheets may omit the main contract, but explicit
                # overrides of its protected declarations must retain values.
                declarations = {p: v for p, v in declarations.items() if p in actual}
            missing = [prop for prop, value in declarations.items()
                       if actual.get(prop) != value and not (value == "0" and zero(actual.get(prop, "")))]
            if missing:
                out.append(("css-layout", f"`{rel}` 的 `{selector}` 缺少或写错声明：{', '.join(missing)}"))
    return out


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def iter_books(root: Path, pattern: str | None):
    if not root.is_dir():
        raise SystemExit("根目录不存在：%s" % root)
    rx = compile_book_pattern(pattern) if pattern else None
    for book in sorted(p for p in root.iterdir() if p.is_dir()):
        if rx and not rx.search(book.name):
            continue
        yield book


# ---------------------------------------------------------------------------
# 成品构成（docs/epub-artifact-spec.md）
# ---------------------------------------------------------------------------

BOOK_ID_PREFIX_RE = re.compile(r"^【[^】]+】")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _extract_opf_title(root: ET.Element | None) -> str | None:
    if root is None:
        return None
    for el in root.iter():
        if _local_name(el.tag) == "title" and (
            el.tag == "title" or "purl.org/dc/elements" in el.tag
        ):
            return "".join(el.itertext())
    return None


def _extract_unique_identifier(root: ET.Element | None) -> str | None:
    if root is None:
        return None
    uid_attr = (root.get("unique-identifier") or "BookId").strip()
    candidates: list[tuple[str | None, str]] = []
    for el in root.iter():
        if _local_name(el.tag) == "identifier" and (
            el.tag == "identifier" or "purl.org/dc/elements" in el.tag
        ):
            text = "".join(el.itertext()).strip()
            candidates.append((el.get("id"), text))
    for item_id, text in candidates:
        if item_id == uid_attr:
            return text
    return candidates[0][1] if len(candidates) == 1 else None


def _parse_xml_safe(text: str) -> ET.Element | None:
    if not text.strip():
        return None
    try:
        return ET.fromstring(text)
    except ET.ParseError:
        return None


def opf_title(opf: Path) -> str | None:
    return _extract_opf_title(_parse_xml_safe(read_text(opf)))


def opf_spine_hrefs(text: str) -> list[str]:
    """按 XML 读取 spine 的 href；非法 OPF 返回空列表，不从坏文本猜测关系。"""
    root = _parse_xml_safe(text)
    if root is None:
        return []  # 容器／入库合同报告 XML 错误，体检继续判定必备包装页。
    relations = opf_relations(root, scope="descendants", tag_case="exact")
    hrefs = {item.id: item.href for item in relations.items if item.id and item.href}
    return [hrefs.get(ref.idref, "") for ref in relations.itemrefs if ref.idref]


def find_artifact_problems(
    book_dir: Path, *, snapshot: BookSnapshot | None = None
) -> list[tuple[str, str]]:
    """目录名、`dc:title` 对齐与必备部件；返回 (检查项, 说明) 列表。

    规范见 `docs/epub-artifact-spec.md`。
    """
    out: list[tuple[str, str]] = []
    name = book_dir.name
    bid = book_id(name)
    if not BOOK_ID_PREFIX_RE.match(name):
        out.append(("dir-name", "书目录名缺少 `【作品号】` 前缀：%s" % name))

    opf_rel = "OEBPS/content.opf"
    if snapshot is not None:
        if opf_rel not in snapshot.files_rel:
            out.append(("packaging-required", "缺少包文档 `OEBPS/content.opf`"))
            return out
        text = snapshot.get_text(opf_rel)
        opf_root = snapshot.get_xml(opf_rel)
    else:
        opf = book_dir / "OEBPS" / "content.opf"
        if not opf.is_file():
            out.append(("packaging-required", "缺少包文档 `OEBPS/content.opf`"))
            return out
        text = read_text(opf)
        opf_root = _parse_xml_safe(text)
    title = _extract_opf_title(opf_root)
    if title is None:
        if opf_root is not None:
            out.append(("metadata-title", "`OEBPS/content.opf` 缺少 `<dc:title>`"))
    elif title != name:
        out.append(("metadata-title", "`dc:title` 与书目录名不一致：%r ≠ %r" % (title, name)))
    for rel, label in (("nav.xhtml", "导航文档"), ("toc.ncx", "NCX 目录")):
        exists = rel in snapshot.files_rel if snapshot is not None else (book_dir / rel).is_file()
        if not exists:
            out.append(("packaging-required", "缺少%s `%s`" % (label, rel)))

    if opf_root is not None:
        relations = opf_relations(opf_root, scope="descendants", tag_case="exact")
        hrefs = {item.id: posixpath.normpath(item.href) for item in relations.items if item.id and item.href}
        manifest_hrefs = {posixpath.normpath(item.href) for item in relations.items if item.href}
        spine = [hrefs.get(ref.idref, "") for ref in relations.itemrefs if ref.idref]
    else:
        manifest_hrefs = None
        spine = []
    text_dir = book_dir / "OEBPS" / "Text"
    for suffix, label in (("Cover", "封面"), ("Information", "制作信息")):
        fname = "%s-%s.xhtml" % (bid, suffix) if bid else ""
        page_rel = f"OEBPS/Text/{fname}"
        exists = (page_rel in snapshot.files_rel) if snapshot is not None else bool(fname and (text_dir / fname).is_file())
        if not fname or not exists:
            out.append(("packaging-required",
                        "缺少必备包装页 `%s`（%s）" % (fname or "<作品号>-%s.xhtml" % suffix, label)))
            continue
        expected_href = f"Text/{fname}"
        if manifest_hrefs is not None:
            if expected_href not in manifest_hrefs:
                out.append(("packaging-required", "`%s` 未在 manifest 中声明" % fname))
        elif fname not in text:
            out.append(("packaging-required", "`%s` 未在 manifest 中声明" % fname))
        if expected_href not in spine:
            out.append(("packaging-required", "`%s` 未进 spine" % fname))
    return out


def find_toc_problems(
    book_dir: Path, *, snapshot: BookSnapshot | None = None
) -> list[tuple[str, str]]:
    """采集目录条目、`docTitle` 与 `dtb:uid` 问题；级别由 SEVERITY 定义。"""
    out: list[tuple[str, str]] = []
    if snapshot is not None:
        ncx_root = snapshot.get_xml("toc.ncx") if "toc.ncx" in snapshot.files_rel else None
        nav_root = snapshot.get_xml("nav.xhtml") if "nav.xhtml" in snapshot.files_rel else None
        opf_root = snapshot.get_xml("OEBPS/content.opf") if "OEBPS/content.opf" in snapshot.files_rel else None
    else:
        ncx = book_dir / "toc.ncx"
        nav = book_dir / "nav.xhtml"
        opf = book_dir / "OEBPS" / "content.opf"
        ncx_root = _parse_xml_safe(read_text(ncx)) if ncx.is_file() else None
        nav_root = _parse_xml_safe(read_text(nav)) if nav.is_file() else None
        opf_root = _parse_xml_safe(read_text(opf)) if opf.is_file() else None

    title = _extract_opf_title(opf_root)
    book_uid = _extract_unique_identifier(opf_root)

    if ncx_root is not None:
        doc_title = None
        for el in ncx_root.iter():
            if _local_name(el.tag) == "docTitle":
                txt = next((c for c in el if _local_name(c.tag) == "text"), None)
                if txt is not None:
                    doc_title = "".join(txt.itertext())
                break
        if title and doc_title is not None and doc_title != title:
            out.append(("ncx-doctitle", "`docTitle` 与 `dc:title` 不一致：%r ≠ %r" % (doc_title, title)))

        # `dtb:uid` 应与包文档的 unique-identifier 同值（成品构成规范第三节）。
        ncx_uid = None
        for el in ncx_root.iter():
            if _local_name(el.tag) == "meta" and el.get("name") == "dtb:uid":
                ncx_uid = el.get("content")
                break
        if ncx_uid is not None and book_uid is not None and ncx_uid != book_uid:
            out.append(("ncx-uid", "`dtb:uid` 与包文档 `unique-identifier` 不一致：%r ≠ %r"
                        % (ncx_uid, book_uid)))

        nav_map = next((el for el in ncx_root.iter() if _local_name(el.tag) == "navMap"), None)
        if nav_map is not None:
            first_point = next((el for el in nav_map if _local_name(el.tag) == "navPoint"), None)
            if first_point is not None:
                nav_label = next((c for c in first_point if _local_name(c.tag) == "navLabel"), None)
                text_el = next((c for c in nav_label if _local_name(c.tag) == "text"), None) if nav_label is not None else None
                first_text = "".join(text_el.itertext()) if text_el is not None else None
                if first_text is not None and first_text != "制作信息":
                    out.append(("toc-entry", "toc.ncx 首条目应为「制作信息」，实为 %r" % (first_text,)))
            cover_texts = [
                "".join(el.itertext()).strip()
                for el in nav_map.iter()
                if _local_name(el.tag) == "text" and "".join(el.itertext()).strip() == "封面"
            ]
            if cover_texts:
                out.append(("toc-entry", "`toc.ncx` 列了封面条目；封面不进目录"))

    if nav_root is not None:
        toc_nav = next(
            (el for el in nav_root.iter()
             if _local_name(el.tag) == "nav"
             and any(k.endswith("type") and "toc" in (v or "").split() for k, v in el.attrib.items())),
            None,
        )
        root_ol = next(
            (el for el in (toc_nav if toc_nav is not None else nav_root).iter() if _local_name(el.tag) == "ol"),
            None,
        )
        if root_ol is not None:
            first_li = next((c for c in root_ol if _local_name(c.tag) == "li"), None)
            if first_li is not None:
                first_a = next((c for c in first_li if _local_name(c.tag) == "a"), None)
                if first_a is not None:
                    nav_first = "".join(first_a.itertext())
                    if nav_first != "制作信息":
                        out.append(("toc-entry", "nav.xhtml 首条目应为「制作信息」，实为 %r" % (nav_first,)))
    return out


NAV_ALLOWED_HEAD_TAGS = frozenset({
    "title", "meta", "link", "style", "base", "script", "noscript", "template",
})


def find_nav_structure_problems(
    book_dir: Path, *, snapshot: BookSnapshot | None = None
) -> list[tuple[str, str]]:
    """`nav.xhtml` 的头部结构（error）。

    HTML5 的 XHTML 语法下，`<html>` 的直接子元素只有 `head` 与 `body`，`<head>` 内只放
    元数据类元素，裸 `<br/>` 不能作为 head 或 html 的直接子元素。
    """
    if snapshot is not None:
        if "nav.xhtml" not in snapshot.files_rel:
            return []
        root = snapshot.get_xml("nav.xhtml")
        if root is None:
            return [("nav-structure", "`nav.xhtml` 不是合法 XML：%s" % snapshot.parse_errors.get("nav.xhtml", ""))]
    else:
        nav = book_dir / "nav.xhtml"
        if not nav.is_file():
            return []  # 缺文件由 packaging-required 报，这里不重复
        try:
            root = ET.fromstring(read_text(nav))
        except ET.ParseError as exc:
            return [("nav-structure", "`nav.xhtml` 不是合法 XML：%s" % exc)]
    tag = lambda element: element.tag.split("}")[-1].casefold()  # noqa: E731
    out: list[tuple[str, str]] = []
    kids = [tag(child) for child in root]
    if kids != ["head", "body"]:
        out.append(("nav-structure", "`<html>` 的直接子元素应为 `head`、`body`，实为 %s"
                    % ("、".join(kids) or "空")))
    head = next((child for child in root if tag(child) == "head"), None)
    if head is None:
        return out + [("nav-structure", "缺少 `<head>`")]
    bad = [child.tag.split("}")[-1] for child in head if tag(child) not in NAV_ALLOWED_HEAD_TAGS]
    if bad:
        out.append(("nav-structure", "`<head>` 内出现非元数据元素：%s" % "、".join(bad)))
    title = next((child for child in head if tag(child) == "title"), None)
    if title is None or not (title.text or "").strip():
        out.append(("nav-structure", "`<head>` 缺少非空 `<title>`"))
    return out


_OPF_HEAD_UID_RE = re.compile(
    r"""<package\b[^>]*\bunique-identifier\s*=\s*(?:"([^"]*)"|'([^']*)')""",
    re.I | re.S,
)
_OPF_IDENT_RE = re.compile(
    r"<(?:dc:)?identifier\b([^>]*)>(.*?)</(?:dc:)?identifier\s*>",
    re.I | re.S,
)
_OPF_ATTR_ID_RE = re.compile(r"""\bid\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)


def _fast_opf_unique_identifier(opf: Path) -> str | None:
    """只读 OPF 头部快速提取 `unique-identifier`；不确定时返回 None 交 XML 回退。"""
    try:
        with opf.open("rb") as fh:
            head_bytes = fh.read(8192)
    except OSError:
        return None
    if not head_bytes or b"<!--" in head_bytes or b"<![" in head_bytes or b"<!ENTITY" in head_bytes:
        return None
    head = head_bytes.decode("utf-8-sig", errors="replace")
    meta_end = head.find("</metadata>")
    if meta_end == -1:
        return None
    segment = head[: meta_end + len("</metadata>")]
    pkg_match = _OPF_HEAD_UID_RE.search(segment)
    if pkg_match:
        uid_attr = (pkg_match.group(1) if pkg_match.group(1) is not None else pkg_match.group(2)).strip() or "BookId"
    else:
        uid_attr = "BookId"
    candidates: list[tuple[str | None, str]] = []
    for im in _OPF_IDENT_RE.finditer(segment):
        attrs, inner = im.group(1), im.group(2)
        if "<" in inner or "&" in inner:
            return None
        id_m = _OPF_ATTR_ID_RE.search(attrs)
        item_id = (
            (id_m.group(1) if id_m.group(1) is not None else id_m.group(2))
            if id_m
            else None
        )
        candidates.append((item_id, inner.strip()))
    matched = [text for item_id, text in candidates if item_id == uid_attr]
    if len(matched) == 1:
        return matched[0]
    if len(candidates) == 1 and not matched:
        return candidates[0][1]
    return None


def find_identifier_duplicates(books: list[Path]) -> list[tuple[str, str]]:
    """同一 `unique-identifier` 被多本共用时逐本报出；级别由 SEVERITY 定义。"""
    seen: dict[str, list[str]] = defaultdict(list)
    for book_dir in books:
        opf = book_dir / "OEBPS" / "content.opf"
        if not opf.is_file():
            continue
        uid = _fast_opf_unique_identifier(opf)
        if uid is None:
            uid = _extract_unique_identifier(_parse_xml_safe(read_text(opf)))
        if uid:
            seen[uid].append(book_dir.name)
    out: list[tuple[str, str]] = []
    for value, names in sorted(seen.items()):
        if len(names) > 1:
            out.extend(
                (name, "`unique-identifier` 与另外 %d 本共用：%s" % (len(names) - 1, value))
                for name in names)
    return out


def exempt(bid: str | None, check: str) -> bool:
    """豁免按「作品 + 检查项」：template 走 `TEMPLATE_EXEMPT_WORK_IDS`，其余走 `HEALTH_EXEMPT_WORK_IDS`。"""
    if check == "template":
        return template_exempt(bid)
    return health_exempt(check, bid)


# 译注页（Note）行内标签白名单；
# 白名单用于防回流——`h2`／`p`／`div`／`br`／`table`／`dl`／`a`／`img` 全库为 0。
NOTE_TAG_WHITELIST = frozenset({
    "html", "head", "title", "body", "link", "h1", "ul", "li", "ruby", "rt", "span", "i",
})


def find_note_structure_problems(lines: list[str], name: str) -> list[tuple[int, str]]:
    """译注页（Note）结构检查；只对 `*-Note.xhtml` 调用。

    规范见 `docs/epub-structure-spec.md`「译注页（Note）结构规约」。稳定 `noteN` 可缺号、
    不按数值排序；列表首引顺序与 ID 引用完整性由 `check_note_order.py` 与
    `notes_core.py` 负责；本函数只查外壳、槽位、容器、属性与行内标签。
    """
    problems: list[tuple[int, str]] = []
    if len(lines) < 6:
        return [(0, "行数不足 6，不满足固定行模板")]
    if lines[0] != "<?xml version='1.0' encoding='utf-8'?>":
        problems.append((1, "XML 声明应为单引号形式 `<?xml version='1.0' encoding='utf-8'?>`"))
    head = lines[2]
    if NOTE_HEAD_SPACE_RE.search(head):
        problems.append((3, "`<head>` 与 `<link>` 之间有多余空格"))
    if NOTE_LINK_SPACE_RE.search(head):
        problems.append((3, "`<link>` 与 `<title>` 之间有多余空格"))
    m = NOTE_TITLE_RE.search(head)
    if m and m.group(1):
        problems.append((3, "`<title>` 应为空，实为 %r" % m.group(1)[:30]))
    if lines[3] != NOTE_H1:
        problems.append((4, "L4 应为 `%s`，实为 `%s`" % (NOTE_H1, lines[3][:60])))
    if NOTE_OL_RE.match(lines[4]):
        problems.append((5, "容器是 `<ol>`；规范要求 `<ul>`（`reorder_notes.py` 依赖 `<ul>` 定位条目）"))
    elif not NOTE_UL_RE.match(lines[4]):
        problems.append((5, "L5 不是 `<ul>` 列表容器：`%s`" % lines[4][:60]))

    # 说明型条目：`docs/epub-structure-spec.md` 登记的唯一合法实例——S0_00-Note.xhtml 第 7 行
    # 「阅读器不支持弹注」提示，无 id、无 epub:type、不参与注释引用与重排。
    bare_ok = name == "S0_00-Note.xhtml"
    seen_bodies: dict[str, tuple[int, str]] = {}
    for i, line in enumerate(lines[5:], start=6):
        m = NOTE_LI_RE.match(line)
        if not m:
            continue
        indent, attrs = m.group(1), m.group(2).strip()
        if indent:
            problems.append((i, "`<li>` 有 %d 个空格缩进，规范要求顶格" % len(indent)))
        if not attrs:
            if not bare_ok:
                problems.append((i, "`<li>` 无任何属性；只有 S0_00-Note.xhtml 的说明型条目可如此"))
            continue
        if attrs.startswith("id=") and "epub:type" in attrs:
            problems.append((i, "`<li>` 属性顺序为 `id` 在前，规范要求 `epub:type=\"footnote\"` 在前"))
        if 'epub:type="footnote"' not in attrs:
            problems.append((i, "`<li>` 缺 `epub:type=\"footnote\"`"))
        id_match = NOTE_ID_VALUE_RE.search(attrs)
        if not id_match:
            problems.append((i, "`<li>` 缺 `id=\"noteN\"`"))
        full_match = NOTE_LI_FULL_RE.match(line)
        if id_match and full_match:
            body_key = full_match.group(1).strip()
            cur_id = id_match.group(1)
            if body_key:
                if body_key in seen_bodies:
                    prev_line, prev_id = seen_bodies[body_key]
                    problems.append((i, "条目正文与第 %d 行（`%s`）完全重复：`%s`"
                                     % (prev_line, prev_id, cur_id)))
                else:
                    seen_bodies[body_key] = (i, cur_id)

    for i, line in enumerate(lines, start=1):
        for _slash, tag in NOTE_ANY_TAG_RE.findall(line):
            base = tag.split(":")[-1].casefold()
            if base in NOTE_TAG_WHITELIST:
                continue
            problems.append((i, "出现白名单外的标签 `<%s>`" % tag))
            break
    return problems


def audit_book(
    book_dir: Path,
    only: set[str] | None,
    *,
    snapshot: BookSnapshot | None = None,
) -> tuple[list[tuple], Counter, Counter, Counter]:
    """返回 (findings, 命中计数, 豁免计数, 覆盖文件计数)。

    findings 每项：``(check, book_id, rel_path, line, severity, message)``；
    line 为 0 表示整文件/整书级。
    """
    bid = book_id(book_dir.name)
    findings: list[tuple] = []
    counts: Counter = Counter()
    exempted: Counter = Counter()
    covered: Counter = Counter()
    want = lambda c: only is None or c in only  # noqa: E731
    # 图片前缀用目录上的作品号；目录名无作品号（异常情况）时退回文件名解析
    wid = bid or work_id(book_dir.name)

    def add(check: str, rel: str, line: int, msg: str) -> None:
        if exempt(bid, check):
            exempted[check] += 1
            return
        counts[check] += 1
        findings.append((check, bid or book_dir.name, rel, line, SEVERITY[check], msg))

    if snapshot is None:
        snapshot = load_book_snapshot(book_dir)

    if want("title-style") or want("title-catalog"):
        entries = {
            rel: snapshot.entries[rel]
            for rel in sorted(snapshot.files_rel)
            if posixpath.splitext(rel)[1] in {".xhtml", ".ncx", ".css"}
        }
        for rel in entries:
            if rel.endswith((".xhtml", ".ncx")):
                snapshot.get_xml(rel)
        for check, rel, line, msg in audit_title_contract(
            entries, documents=snapshot.parsed_xml, parse_errors=snapshot.parse_errors
        ):
            if want(check):
                add(check, rel, line, msg)

    if want("seq-00") or want("dup-header") or want("seq-gap"):
        for check, msg in find_sequence_problems(snapshot.xhtml_rels):
            if want(check):
                add(check, "-", 0, msg)
    if want("img-prefix"):
        for check, msg in find_image_prefix_problems(book_dir, wid, image_rels=snapshot.image_rels):
            add(check, "-", 0, msg)
    if want("dangling"):
        for check, msg in find_dangling(book_dir, [], snapshot=snapshot):
            add(check, "-", 0, msg)
    if want("css-layout"):
        for check, msg in find_css_layout_problems(book_dir, snapshot=snapshot):
            add(check, "-", 0, msg)
    if want("dir-name") or want("metadata-title") or want("packaging-required"):
        for check, msg in find_artifact_problems(book_dir, snapshot=snapshot):
            if want(check):
                add(check, "-", 0, msg)
    if want("nav-structure"):
        for check, msg in find_nav_structure_problems(book_dir, snapshot=snapshot):
            add(check, "-", 0, msg)
    if want("toc-entry") or want("ncx-doctitle") or want("ncx-uid"):
        for check, msg in find_toc_problems(book_dir, snapshot=snapshot):
            if want(check):
                add(check, "-", 0, msg)

    need_line_checks = any(
        want(c) for c in (
            "XML", "template", "bold-punct", "bold-pair", "bold-empty",
            "ruby", "html-comment", "note-structure",
        )
    )
    if need_line_checks:
        for rel in snapshot.xhtml_rels:
            covered["files"] += 1
            # 先解析一次：解析结果同时用于 XML 检查和行级检查的输入。
            # 解析失败时行级检查没有可信输入，只报 XML 并跳过该文件。
            root = snapshot.get_xml(rel)
            if root is None:
                if want("XML"):
                    add("XML", rel, 0, "XML 解析失败：%s" % snapshot.parse_errors.get(rel, ""))
                continue
            lines = snapshot.get_text(rel).splitlines()
            name = posixpath.basename(rel)
            path = book_dir / rel
            if want("XML"):
                err = check_xml_refs(path, lines)
                if err:
                    add("XML", rel, 0, err)

            allow_list = is_list_packaging_header(header_of(name))
            if want("template"):
                for err in check_template(lines, allow_list):
                    add("template", rel, 0, err)
            if want("bold-punct"):
                for lineno, matched in find_bold_punct(lines):
                    add("bold-punct", rel, lineno, "`<b>` 段内含标点：%s" % matched[:80])
            if want("bold-pair"):
                msg = find_bold_pairing(lines)
                if msg:
                    add("bold-pair", rel, 0, msg)
            if want("bold-empty"):
                for lineno, matched in find_bold_empty(lines):
                    add("bold-empty", rel, lineno, "空 `<b>` 段：%s" % matched[:80])
            if want("ruby"):
                for lineno, msg in find_ruby_problems(lines):
                    add("ruby", rel, lineno, msg)
            if want("html-comment"):
                for lineno, snippet in find_html_comments(lines):
                    add("html-comment", rel, lineno, "残留 HTML 注释：%s" % snippet[:80])
            if want("note-structure") and name.endswith("-Note.xhtml"):
                for lineno, msg in find_note_structure_problems(lines, name):
                    add("note-structure", rel, lineno, msg)
    else:
        covered["files"] += len(snapshot.xhtml_rels)
    return findings, counts, exempted, covered


def _audit_book_worker(task: tuple[Path, set[str] | None]) -> tuple[list[tuple], Counter, Counter, Counter]:
    book_dir, only = task
    return audit_book(book_dir, only)


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("必须是 ≥1 的整数")
    return parsed


def _run() -> int:

    configure_output()
    ap = argparse.ArgumentParser(
        description="EPUB/ 单侧只读体检（固定行模板、加粗标点、结构引用完整性等）")
    ap.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="EPUB 根目录")
    ap.add_argument("--pattern", default=None, help="按书目录名筛选，如 '*S3_*'")
    ap.add_argument("--only", default=None, help="只跑指定检查项（逗号分隔）")
    ap.add_argument("--strict", action="store_true", help="有 error 级问题时返回非零（CI 门禁）")
    ap.add_argument("--top", type=int, default=5, help="每类最多列出的样例数")
    ap.add_argument("--jobs", type=_positive_int, default=None,
                    help="并行进程数（默认自动：至少 8 本书时启用多进程）")
    ap.add_argument("--tsv", type=Path, default=None, help="TSV 报告输出路径")
    ap.add_argument("--json", type=Path, default=None, help="JSON 报告输出路径")
    args = ap.parse_args()

    only = set(s.strip() for s in args.only.split(",")) if args.only else None
    unknown = (only or set()) - set(CHECK_ORDER)
    if unknown:
        raise SystemExit("未知检查项：%s（可选：%s）" % (", ".join(sorted(unknown)), ", ".join(CHECK_ORDER)))

    root = args.root.resolve()
    if not root.is_dir():
        print(f"[错误] 中文输入根目录不存在或不是目录：{root}", file=sys.stderr)
        return 2
    findings: list[tuple] = []
    counts: Counter = Counter()
    exempted: Counter = Counter()
    book_dirs = list(iter_books(root, args.pattern))
    books = len(book_dirs)
    files = 0

    if not books:
        print("[错误] 没有匹配的书籍，未执行单侧体检", file=sys.stderr)
        return 2

    jobs = args.jobs if args.jobs is not None else (min(os.cpu_count() or 1, 8) if books >= 8 else 1)
    jobs = min(jobs, books)
    if jobs > 1:
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(_audit_book_worker, [(book_dir, only) for book_dir in book_dirs]))
    else:
        results = [audit_book(book_dir, only) for book_dir in book_dirs]

    for book_findings, book_counts, book_exempted, covered in results:
        findings.extend(book_findings)
        counts.update(book_counts)
        exempted.update(book_exempted)
        files += covered["files"]

    # `unique-identifier` 唯一性需要汇总所选书籍。
    if only is None or "identifier-unique" in only:
        for name, msg in find_identifier_duplicates(book_dirs):
            bid = book_id(name)
            if exempt(bid, "identifier-unique"):
                exempted["identifier-unique"] += 1
                continue
            counts["identifier-unique"] += 1
            findings.append(("identifier-unique", bid or name, "OEBPS/content.opf", 0,
                             SEVERITY["identifier-unique"], msg))

    errors = sum(1 for f in findings if f[4] == "error")
    warnings = len(findings) - errors

    print("EPUB 单侧体检：%d 本书、%d 个 XHTML；问题 %d 条（error %d / warning %d）"
          % (books, files, len(findings), errors, warnings))
    for check in CHECK_ORDER:
        n = counts.get(check, 0)
        if only is not None and check not in only:
            continue
        ex = exempted.get(check, 0)
        suffix = "（另有 %d 处命中已豁免）" % ex if ex else ""
        print("  %-11s %4d  %s%s" % (check, n, CHECK_DESC[check], suffix))
    if findings:
        print()
        by_check: dict[str, list[tuple]] = defaultdict(list)
        for f in findings:
            by_check[f[0]].append(f)
        for check in CHECK_ORDER:
            items = by_check.get(check)
            if not items:
                continue
            print("[%s] %s（%d 条）" % (check, CHECK_DESC[check], len(items)))
            for _c, bid, rel, lineno, _sev, msg in items[:args.top]:
                loc = "%s %s%s" % (bid, rel, ":%d" % lineno if lineno else "")
                print("    %s — %s" % (loc, msg))
            if len(items) > args.top:
                hint = ("见报告文件" if args.tsv or args.json else
                        "可用 --tsv 路径或 --json 路径导出完整报告")
                print("    …另有 %d 条，%s" % (len(items) - args.top, hint))
            print()

    if args.tsv:
        args.tsv.parent.mkdir(parents=True, exist_ok=True)
        with args.tsv.open("w", encoding="utf-8", newline="") as f:
            f.write("check\tbook\tfile\tline\tseverity\tmessage\n")
            for check, bid, rel, lineno, sev, msg in sorted(findings):
                clean = msg.replace("\t", " ").replace("\n", " ")
                f.write("\t".join([check, bid or "", rel, str(lineno), sev, clean]) + "\n")
        print("TSV：%s" % args.tsv)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "scope": "EPUB/**/*.xhtml（单侧只读体检）",
            "books": books,
            "files": files,
            "total": len(findings),
            "severity": {"error": errors, "warning": warnings},
            "by_check": {c: counts.get(c, 0) for c in CHECK_ORDER},
            "exempted": dict(exempted),
            "template_exempt_works": sorted(TEMPLATE_EXEMPT_WORK_IDS),
            "findings": [
                {"check": c, "book": b, "file": r, "line": lineno, "severity": s, "message": m}
                for c, b, r, lineno, s, m in findings
            ],
        }
        args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        print("JSON：%s" % args.json)

    return 1 if (args.strict and errors) else 0


def main() -> int:
    try:
        return _run()
    except (OSError, UnicodeError) as exc:
        print(f"[错误] 单侧体检未完成：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
