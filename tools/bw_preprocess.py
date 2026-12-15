#!/usr/bin/env python3
"""BookWalker（bw）提取预处理：清理排版噪声并建立分页合并所需的固定模板。

本工具职责：
  - 正文页头部折叠为 L1-L3，L4/L5 固定为 h1/h2 或空行槽位
  - start-3em/font-1em30 章节标题转 h1，start-5em/数字小节转 h2
  - 多段 ruby 合并为单段
  - font-1em50 / em-sesame / tcy / line-break-loose 等排版 span 解包
  - 页首/页尾填充 <br/> 删除
  - h2 前后填充 <br/> 删除（小节标题折叠后两侧不留 <br/> 排版噪声）
  - <p><br/></p> 展平为 <br/>

处理 EPUB 时，指定或自动识别作品号后会为分页和图片建立表头、在包内合并
章节并更新引用。S1_25 按原版目录生成五个具名篇目。中日配对由后续门禁核对。

规则集来源（逐条按 JSON 中顺序应用，与原始「查找/替换」列表行为一致）：
    tools/bw_extract_preprocess.json   ← 默认规则文件（可编辑，以此为准）
    --rules <path>                     ← 自定义规则文件（与 bw提取预处理.json 同格式）

输入：
    *.epub 文件   → 解包 → 改写全部 .xhtml/.html/.htm → 重新打包为
                    <原名>.preprocessed.epub（默认保留原文件；--out 指定输出目录）
    目录          → 就地改写目录下全部 .xhtml/.html/.htm（先 --dry-run 预览）

规则文件格式（与 bw提取预处理.json 一致）：
    { "searches": [ { "name": ..., "find": ..., "replace": ...,
                      "case_sensitive": bool, "dot_all": bool, "mode": "regex" } ] }

用法：
    python tools/bw_preprocess.py 某本bw提取.epub
    python tools/bw_preprocess.py --dry-run 某本bw提取.epub
    python tools/bw_preprocess.py --out 输出目录/ 某本bw提取.epub
    python tools/bw_preprocess.py 已解包的目录/
    python tools/bw_preprocess.py --rules 自定义.rules.json 某本bw提取.epub
    python tools/bw_preprocess.py --book-id S4_05 某本bw提取.epub
    python tools/bw_preprocess.py --check 某本bw提取.epub   # 校验模式，不写盘
    python tools/bw_preprocess.py --merged --check 缓存目录/  # 校验合并后的章节文件

``--merged`` 用于目录输入已是 ``merge_bw_pages`` 产物（缓存工作源）的场景：合并器
不会把 ``<div class="main">`` 写进输出，默认的分页契约会把这类文件全部误报为
「L3 未折叠」。
"""
from __future__ import annotations

import argparse
import json
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from edit_safety import add_edit_mode, require_edit_target
from urllib.parse import unquote, urlsplit

import merge_bw_pages
from bw_sp import SP_CHAPTER_FILES, check_sp_title, drop_unused_sp_resources
from alignment_rules import JP_WRAPPER_RE
from epub_structure import replace_reference_names
from file_transaction import atomic_write_bytes, staged_outputs, validate_output_targets
from path_safety import (
    UnsafeArchivePath,
    archive_member_destination,
    validate_archive_member_name,
)
from xhtml_slots import LINE_BODY_FIRST, LINE_H1, LINE_H2, SLOT_COUNT

XHTML_SUFFIXES = (".xhtml", ".html", ".htm")
IMAGE_SUFFIXES = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp", ".svg",
    ".tif", ".tiff",
)
DEFAULT_RULES_JSON = "bw_extract_preprocess.json"
DEFAULT_HEADER_MAP_JSON = "bw_page_header_overrides.json"
REFERENCE_SUFFIXES = XHTML_SUFFIXES + (".opf", ".ncx", ".xml", ".css", ".svg")
XML_SUFFIXES = XHTML_SUFFIXES + (".opf", ".ncx", ".xml", ".svg")
NUMERIC_PAGE_RE = re.compile(r"^(?:.*/)?p-(\d{3})\.xhtml$", re.IGNORECASE)
AFTERWORD_TITLE_RE = re.compile(
    r"<h1\b[^>]*>(?:<[^>]*>\s*)*(?:あとがき|後書き|後記|后记|跋|Afterword)",
    re.IGNORECASE,
)
AUTHOR_PROFILE_RE = re.compile(
    r"著者近影|プロフィール|著者紹介|イラストレーター紹介|年\d+月\d+日生まれ|新人作家|奥付",
    re.IGNORECASE,
)
# 著者介绍/版权类包装页都是短页；长正文页里出现的「プロフィール」等词是叙述内容，
# 不得据此把正文页判成包装页（S4_01 尾声首页即因叙述中的该词被整页丢弃）。
PACKAGING_MAX_PARAS = 12


def is_epilogue_story_page(text: str) -> bool:
    """判断是否为后记之后的正文尾声页面（排除纯插图页和著者介绍/版权包装页）。"""
    if 'class="p-image"' in text or "<svg" in text:
        return False
    body_match = re.search(r"<body\b[^>]*>(.*?)</body>", text, re.S)
    body = body_match.group(1) if body_match else text
    plain = re.sub(r"<[^>]*>", "", body).strip()
    if not plain:
        return False
    paras = re.findall(r"<p\b[^>]*>(.*?)</p>", body, re.S)
    text_paras = [re.sub(r"<[^>]*>", "", p).strip() for p in paras]
    text_paras = [p for p in text_paras if p]
    if not text_paras:
        return False
    # 只有「短页 + 关键词位于页首」才是著者介绍/版权包装页。
    if (len(text_paras) <= PACKAGING_MAX_PARAS
            and AUTHOR_PROFILE_RE.search("\n".join(text_paras[:2]))):
        return False
    return True
# BookWalker sometimes puts a short reading notice on p-001 before the first
# numbered content page. It is a work-level wrapper, not a pairing unit.
READING_NOTICE_RE = re.compile(
    r"<p\b[^>]*>\s*※(?:本書|本巻|この本)",
    re.IGNORECASE | re.DOTALL,
)
HEADERED_PAGE_RE = re.compile(
    r"^(?:.*/)?S\d+_(?:\d+(?:_\d+)?|\d{2}(?:\.\d{2}){2})-"
    r"(?:\d+_)?p-(\d{3})\.xhtml$",
    re.IGNORECASE,
)
BOOK_ID_RE = re.compile(
    # 日期作品号（S6_24.12.10）必须整体匹配：日期形态排在数字形态之前，
    # 否则 search/fullmatch 都会在第一个点号前截断成 S6_24。
    r"S\d+_(?:\d{2}(?:\.\d{2}){2}|\d+(?:_\d+)?)", re.IGNORECASE)
BODY_TAG_RE = re.compile(r"<body\b[^>]*>", re.IGNORECASE | re.DOTALL)
CSS_URL_RE = re.compile(rb"url\(\s*(['\"]?)([^)'\"]+)\1\s*\)", re.IGNORECASE)
CLASS_ATTR_RE = re.compile(
    r'''\bclass\s*=\s*(?:"([^"]*)"|'([^']*)')''',
    re.IGNORECASE | re.DOTALL,
)


def load_rules(rules_path: Path | None) -> list[dict]:
    """读取并编译规则。默认取脚本同目录下的 DEFAULT_RULES_JSON。"""
    if rules_path is None:
        rules_path = Path(__file__).resolve().parent / DEFAULT_RULES_JSON
    if not rules_path.exists():
        sys.exit(
            f"找不到规则文件：{rules_path}\n"
            f"请用 --rules 指定，或把 {DEFAULT_RULES_JSON} 放在脚本同目录。")
    data = json.loads(rules_path.read_text(encoding="utf-8-sig"))
    searches = data.get("searches")
    if not isinstance(searches, list) or not searches:
        sys.exit("规则文件缺少非空 searches 列表")
    compiled: list[dict] = []
    for r in searches:
        if not isinstance(r, dict) or "find" not in r or "replace" not in r:
            sys.exit(f"规则条目缺少 find/replace：{r!r}")
        flags = re.MULTILINE  # 让 ^ $ 按行匹配（对应裸数字小节等行级规则）
        if not r.get("case_sensitive", False):
            flags |= re.IGNORECASE
        if r.get("dot_all"):
            flags |= re.DOTALL
        find = r["find"]
        is_regex = r.get("mode", "regex") == "regex"
        if not is_regex:
            find = re.escape(find)
        repl_raw = r["replace"]
        repl = repl_raw if is_regex else (lambda _m, s=repl_raw: s)
        compiled.append({
            "name": r.get("name", f"规则{len(compiled) + 1}"),
            "pat": re.compile(find, flags),
            "repl": repl,
            "iterative": bool(r.get("iterative", False)),
        })
    return compiled


def load_header_map(book_id: str | None, map_path: Path | None) -> dict[str, int | None] | None:
    """读取已审计的分页表头映射；无对应作品时返回 None。"""
    if book_id is None:
        return None
    explicit = map_path is not None
    if map_path is None:
        map_path = Path(__file__).resolve().parent / DEFAULT_HEADER_MAP_JSON
    if not map_path.exists():
        if explicit:
            sys.exit(f"找不到分页表头映射：{map_path}")
        return None
    data = json.loads(map_path.read_text(encoding="utf-8-sig"))
    raw_pages = data.get("books", {}).get(book_id.upper(), {}).get("pages")
    if raw_pages is None:
        return None
    if not isinstance(raw_pages, dict) or not raw_pages:
        sys.exit(f"分页表头映射 {book_id.upper()} 的 pages 必须是非空对象")
    result: dict[str, int | None] = {}
    for raw_name, raw_sequence in raw_pages.items():
        if not NUMERIC_PAGE_RE.fullmatch(raw_name):
            sys.exit(f"分页表头映射含无效源文件名：{raw_name}")
        if raw_sequence is not None and (
                not isinstance(raw_sequence, int) or isinstance(raw_sequence, bool)
                or raw_sequence < 1):
            sys.exit(f"分页表头映射序号必须为正整数或 null：{raw_name}={raw_sequence!r}")
        result[raw_name] = raw_sequence
    return result


def apply_rules(text: str, rules: list[dict]) -> str:
    """按顺序应用全部规则。标记 iterative 的规则循环应用至稳定。

    ruby 修正每次只合并相邻一对 <rt>（4 段→3 段→…），需迭代到不动点
    才能把多段 ruby 完全合并成单段，且保证重复运行幂等。
    """
    for r in rules:
        if r["iterative"]:
            while True:
                nxt = r["pat"].sub(r["repl"], text)
                if nxt == text:
                    break
                text = nxt
        else:
            text = r["pat"].sub(r["repl"], text)
    return text


def tag_has_class(tag: str, class_name: str) -> bool:
    """标签的 class 属性是否包含指定的完整 class token。"""
    match = CLASS_ATTR_RE.search(tag)
    if match is None:
        return False
    value = match.group(1) if match.group(1) is not None else match.group(2)
    return class_name.casefold() in {token.casefold() for token in value.split()}


def _has_text_body(text: str) -> bool:
    """是否为文本型分页（仅检查 body class，不排除作品级包装页）。"""
    body = BODY_TAG_RE.search(text)
    return body is not None and tag_has_class(body.group(0), "p-text")


def is_reading_notice(text: str) -> bool:
    """是否为首部 BookWalker 阅读提示包装页。

    仅识别正文模板中的 ``※本書…`` / ``※本巻…`` / ``※この本…`` 首段；
    该页不应占用中日正文配对序号。调用方还需限制它只能出现在 p-001。
    """
    if not _has_text_body(text):
        return False
    body = BODY_TAG_RE.search(text)
    assert body is not None
    body_text = text[body.end():]
    first_paragraph = re.search(r"<p\b[^>]*>", body_text, re.IGNORECASE)
    return first_paragraph is not None and READING_NOTICE_RE.match(
        body_text[first_paragraph.start():]
    ) is not None


def is_content(text: str) -> bool:
    """是否为正文内容文件（p-text，排除首部阅读提示包装页）。"""
    return _has_text_body(text) and not is_reading_notice(text)


MAIN_DIV_TAG_RE = re.compile(
    r'<div\b[^>]*\bclass=["\'][^"\']*main[^"\']*["\'][^>]*>', re.I)


def is_image_title_page(text: str) -> bool:
    """章名整页图片扉页：非正文页，main 容器带原版导航锚点 id（如 toc-NNN）。

    BW 用 main 的 id 作为导航锚点目标；正文页头部折叠后 main 一律无 id，
    普通整页插图页（如 i-317）的 main 同样无 id。这是「章名以整页图片承载」
    书籍的确定性章节边界信号，作为内容序递增依据之一。
    """
    if is_content(text):
        return False
    if "<svg" not in text and "<image" not in text and "<img" not in text:
        return False
    m = MAIN_DIV_TAG_RE.search(text)
    if not m:
        return False
    return bool(re.search(r'\bid=["\'][^"\']+["\']', m.group(0)))


IMAGE_TAG_RE = re.compile(r"<(?:img|svg|image)\b", re.IGNORECASE)
# 整页插图页允许的可见文本字符数：BW 图册页只留一个全角空格之类的占位。
IMAGE_PAGE_MAX_TEXT = 2


def is_full_page_image(text: str) -> bool:
    """整页插图页：非正文页，正文区只承载图片、没有可读文本。

    BW 的画集／图册源（「はいむらきよたか画集」系列等）每一页都是这个形态。
    这类书里往往还附有**以图片形式收录的小说**——内容在，但不是文本，
    所以「没有正文页」不等于「没有内容」（见 ``image_only_source``）。
    """
    if is_content(text):
        return False
    body = BODY_TAG_RE.search(text)
    body_text = text[body.end():] if body else text
    if not IMAGE_TAG_RE.search(body_text):
        return False
    plain = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", body_text))
    return len(plain) <= IMAGE_PAGE_MAX_TEXT


def image_only_source(content_pages: int, image_pages: int) -> bool:
    """整本没有一个正文文本页、却有整页图片页 → 画集／纯图册源。

    这类源不进入文本管线：bw 预处理做的是排版噪声清理、文本模板重建与分页合并，
    对整页图片没有可处理的对象；跑一遍只会给图片页套上 L1-L6 槽位、按书内位置
    分配内容序，把源的真实形态盖掉。
    """
    return content_pages == 0 and image_pages > 0


def image_only_note(info: dict) -> list[str]:
    """纯图册源的跳过说明；CLI 与报告共用一份口径，避免两处漂移。"""
    return [
        f"{info['xhtml']} 个 XHTML 里没有正文文本页，其中 "
        f"{info['image_pages']} 页是整页图片。",
        "内容并没有丢：画集正文本来就以图片承载（还可能含图片形式收录的小说），"
        "但 bw 预处理只做文本模板与分页合并，没有可处理的文本。",
        "已跳过整本：不改写、不分配表头、不重命名图片、不合并分页、不写产物；"
        "画集不进入归档（源档留在 BW 提取目录），也不参与中日文本配对。",
        "确需按文本源强制处理时加 --force-image-only。",
    ]


def probe_image_only(epub_path: Path) -> dict | None:
    """只读探测纯图册源（画集）；命中返回说明 dict，未命中返回 None。

    用**源文件形态**判定（整本没有 ``body.p-text`` 正文页、却有整页图片页），
    因此画集在推断作品号、分配表头与分页合并之前就被识别，
    不会被先当成文本源改写一遍再产出无意义的产物。
    """
    with zipfile.ZipFile(epub_path) as zin:
        names = [n for n in zin.namelist()
                 if n.lower().endswith(XHTML_SUFFIXES)]
        image_pages = 0
        for name in names:
            text = zin.read(name).decode("utf-8-sig", errors="replace")
            if is_content(text):
                return None
            if is_full_page_image(text):
                image_pages += 1
    if image_pages == 0:
        # 既无正文也无整页图片：不是画集，交给常规流程去报它自己的问题。
        return None
    return {"xhtml": len(names), "image_pages": image_pages}


MERGED_HEAD_RE = re.compile(r"<body\b[^>]*>", re.IGNORECASE)


def template_issues(lines: list[str], *, merged: bool = False) -> list[str]:
    """固定行模板 L1-L6 校验；空列表表示可安全交给下游。

    L1 XML，L2 DOCTYPE，L3 折叠后的单行头部，L4 h1 或空槽，L5 h2 或空槽，
    L6 正文 p。另做完整 XML 语法检查，防止结构合法性被行模板检查掩盖。

    ``merged=False``（默认）是**分页契约**：L3 必须含 ``<div class="main">``，
    这是 ``merge_bw_pages.parse_page_content`` 定位正文的锚点，缺了就静默不合并。
    ``merged=True`` 是**合并后契约**：``merge_unit`` 本就不把 main 容器写进输出，
    此时只要求 L3 为折叠的 ``<html …><head>…</head><body…>`` 单行。
    """
    issues: list[str] = []
    if len(lines) < SLOT_COUNT:
        return [f"行数 {len(lines)} < {SLOT_COUNT}，无法满足 L1-L6 模板"]
    if not lines[0].startswith("<?xml"):
        issues.append(f"L1 非 XML 声明：{lines[0][:40]}")
    if not lines[1].startswith("<!DOCTYPE"):
        issues.append(f"L2 非 DOCTYPE：{lines[1][:40]}")
    if merged:
        if not (lines[2].startswith("<html") and MERGED_HEAD_RE.search(lines[2])):
            issues.append("L3 未折叠为单行头部（需含 <body>）")
    elif not (lines[2].startswith("<html") and '<div class="main">' in lines[2]):
        issues.append('L3 未折叠为单行头部（需含 <div class="main">）')
        if lines[2].startswith("<html") and MERGED_HEAD_RE.search(lines[2]):
            issues.append(
                "L3 已含 <body> 但无 <div class=\"main\">：这是 merge_bw_pages "
                "合并后的章节文件形态，校验缓存请加 --merged")
    l4, l5, l6 = lines[LINE_H1 - 1], lines[LINE_H2 - 1], lines[LINE_BODY_FIRST - 1]
    if l4 and not re.match(r"^<h1\b[^>]*>.*</h1>$", l4):
        issues.append(f"L4 应为单行 <h1> 或空行：{l4[:40]}")
    if l5 and not re.match(r"^<h2\b[^>]*>.*</h2>$", l5):
        issues.append(f"L5 应为单行 <h2> 或空行：{l5[:40]}")
    if not re.match(r"^\s*<p\b", l6):
        issues.append(f"L6 应为正文 <p>：{l6[:40]}")
    try:
        ET.fromstring("\n".join(lines))
    except ET.ParseError as exc:
        issues.append(f"XML 解析失败：{exc}")
    return issues


def verify_text(text: str, *, merged: bool = False) -> list[str]:
    """内容文件的模板校验；非内容（图片页/包装页）返回空列表。"""
    if not is_content(text):
        return []
    return template_issues(text.splitlines(), merged=merged)


def transform_bytes(data: bytes, rules: list[dict]) -> tuple[bytes, bool]:
    """解码（保留 BOM/CRLF 风格）→ 应用规则 → 编码，返回 (新字节, 是否变化)。"""
    bom = data.startswith(b"\xef\xbb\xbf")
    text = data.decode("utf-8-sig", errors="replace")
    crlf = "\r\n" in text
    if crlf:
        # 归一化换行：先折叠 CRLF，再清除孤立 \r（如 \r\r\n 双重 CR 的脏文件）
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    new_text = apply_rules(text, rules)
    changed = new_text != text
    if crlf:
        new_text = new_text.replace("\n", "\r\n")
    out = new_text.encode("utf-8")
    if bom:
        out = b"\xef\xbb\xbf" + out
    return out, changed


def _with_basename(path: str, basename: str) -> str:
    """替换 ZIP POSIX 路径的 basename，不改变所在目录。"""
    prefix, separator, _ = path.rpartition("/")
    return f"{prefix}{separator}{basename}" if separator else basename


def pairing_header_renames(
        entries: dict[str, bytes], book_id: str,
        page_map: dict[str, int | None] | None = None) -> dict[str, str]:
    """为 BookWalker XHTML 和图片分配稳定表头，返回 ZIP 条目重命名映射。

    第一个正文分页单元使用 ``-01``；此后每遇到一个新的 L4 ``h1``，内容序加一。
    章名整页图片扉页（非正文页且 main 带导航锚点 id）同样是新单元起点，递增
    内容序；其后无 h1 的续页和普通全页插图沿用当前内容序。普通整页插图
    （main 无 id）不得开启新单元。
    p-001 若是 ``※本書…`` 等阅读提示，则作为作品级包装页命名为
    ``<作品号>-p-001.xhtml``，从 p-002 开始分配正文表头。其他 XHTML 和图片只加
    完整作品号，保留原稳定 basename；图片不得根据所在分页猜测内容序。标准
    ``nav.xhtml`` 是唯一不加作品号的 XHTML。

    后记之后的处理按「连续正文文本」界定：紧跟后记的连续正文文本页聚为单一
    ``尾声`` 单元；一旦遇到非正文页（纯插图页、封底 ``hyou4``、著者介绍/版权页），
    即从该页起进入**书末附录**，其后所有页（含著者/插画师介绍页）一律保留原始
    文件名、不重命名不合并，也不得再回头新开 ``尾声`` 单元。
    """
    if not BOOK_ID_RE.fullmatch(book_id):
        raise ValueError(f"无效作品号：{book_id}")
    book_id = book_id.upper()
    # SP 的篇名在原版目录和图片扉页上，按正文 h1 推断会把五篇误合为一篇。
    if book_id == "S1_25" and page_map is None:
        page_map = load_header_map(book_id, None)
        if page_map is None:
            raise ValueError("S1_25 需要已审计的分页表头映射")
    renames: dict[str, str] = {}
    numeric = sorted(
        ((int(match.group(1)), name) for name in entries
         if (match := NUMERIC_PAGE_RE.match(name))),
        key=lambda item: item[0],
    )
    if page_map is not None and (numeric or book_id == "S1_25"):
        actual_pages = {name.rsplit("/", 1)[-1] for _, name in numeric}
        expected_pages = set(page_map)
        if actual_pages != expected_pages:
            missing = sorted(expected_pages - actual_pages)
            unexpected = sorted(actual_pages - expected_pages)
            raise ValueError(
                f"分页表头映射与 EPUB 不一致：缺少 {missing or '无'}；"
                f"未登记 {unexpected or '无'}")
    sequence = 0
    seen_afterwords = False
    backmatter_started = False
    epilogue_sequence = None
    unrenamed_pages: set[str] = set()
    for page_number, name in numeric:
        basename = name.rsplit("/", 1)[-1]
        if page_map is not None:
            mapped_sequence = page_map[basename]
            if mapped_sequence is None:
                unrenamed_pages.add(name)
            else:
                renames[name] = _with_basename(
                    name, f"{book_id}-{mapped_sequence:02d}_{basename}")
            continue
        text = entries[name].decode("utf-8-sig", errors="replace")
        if page_number == 1 and is_reading_notice(text):
            unrenamed_pages.add(name)
            continue
        lines = text.splitlines()
        if backmatter_started:
            # 书末附录一旦开始，其后的页一律保留原名：必须在 has_new_h1 分支之前拦截，
            # 否则附录里的解说/收录短篇/次卷预告（自带 h1）会绕过后记分支拿到内容序。
            unrenamed_pages.add(name)
            continue
        has_new_h1 = (
            is_content(text) and len(lines) >= LINE_H1
            and lines[LINE_H1 - 1].lstrip().startswith("<h1")
        )
        if sequence == 0 or has_new_h1:
            sequence += 1
            if has_new_h1 and AFTERWORD_TITLE_RE.search(lines[LINE_H1 - 1]):
                seen_afterwords = True
        elif seen_afterwords:
            # 明确规定：后记不会出现图片；后记之后若有**连续**正文文本页面，归入单一的
            # 「尾声」单元（After_the_Epilogue）。
            # 书末附录起点：一旦遇到非正文页（纯插图页、封底 hyou4、著者介绍/版权页），
            # 即视为进入书末附录，其后的页一律不再计入正文，也不得回头新开「尾声」——
            # 紧跟其后的著者/插画师介绍页属于附录，不是故事性尾声。
            if not is_epilogue_story_page(text):
                backmatter_started = True
            if backmatter_started:
                unrenamed_pages.add(name)
                continue
            if epilogue_sequence is None:
                sequence += 1
                epilogue_sequence = sequence
            renames[name] = _with_basename(
                name, f"{book_id}-{epilogue_sequence:02d}_{basename}")
            continue
        elif is_image_title_page(text):
            # 章名整页图片扉页（main 带导航锚点 id）：新章节单元的起点，
            # 递增内容序；后记之后的扉页仍按上方附录闩锁处理，不递增。
            sequence += 1

        renames[name] = _with_basename(
            name, f"{book_id}-{sequence:02d}_{basename}")

    for name in entries:
        if not name.lower().endswith(IMAGE_SUFFIXES):
            continue
        basename = name.rsplit("/", 1)[-1]
        if not basename.upper().startswith(book_id + "-"):
            renames[name] = _with_basename(name, f"{book_id}-{basename}")

    targets = [renames.get(name, name) for name in entries]
    if len(targets) != len(set(targets)):
        raise ValueError("表头重命名产生文件名冲突")
    return renames


def page_map_contract_issues(
        entries: dict[str, bytes], book_id: str,
        page_map: dict[str, int | None] | None) -> list[tuple[str, str]]:
    """确认已审计分页映射在最终 ZIP 条目中被逐项、且仅逐项落实。"""
    if page_map is None:
        return []
    book_id = book_id.upper()
    expected = {
        (f"{book_id}-{sequence:02d}_{raw_name}"
         if sequence is not None else raw_name)
        for raw_name, sequence in page_map.items()
    }
    actual = {
        name.rsplit("/", 1)[-1] for name in entries
        if (HEADERED_PAGE_RE.fullmatch(name)
            or (name.rsplit("/", 1)[-1] in page_map and page_map[name.rsplit("/", 1)[-1]] is None))
    }
    issues: list[tuple[str, str]] = []
    for missing in sorted(expected - actual):
        issues.append((missing, "已审计分页映射的目标 XHTML 不存在"))
    for unexpected in sorted(actual - expected):
        issues.append((unexpected, "分页 XHTML 未登记或表头序号不符合已审计映射"))
    return issues


def apply_entry_renames(entries: dict[str, bytes], renames: dict[str, str]) -> dict[str, bytes]:
    """重命名 ZIP 条目，并同步改写 XML/XHTML/OPF/NCX/CSS/SVG 引用。"""
    name_map = {
        old.rsplit("/", 1)[-1]: new.rsplit("/", 1)[-1]
        for old, new in renames.items()
    }
    rewritten: dict[str, bytes] = {}
    for old_name, data in entries.items():
        if old_name.lower().endswith(REFERENCE_SUFFIXES):
            data = replace_reference_names(data, name_map)
        rewritten[renames.get(old_name, old_name)] = data
    return rewritten


# Compatibility exports: importers share the same EPUB contract implementation.
from epub_structure import (
    resolve_reference as _resolved_reference,
    artifact_contract_issues,
    container_contract_issues,
    epub_zip_issues,
)


PB_CSS_SNIPPET = b"""
.pb {
  page-break-before: always;           /* \xe7\x9c\x9f\xe5\x88\x86\xe9\xa1\xb5\xe5\xaa\x92\xe4\xbd\x93\xe7\x9a\x84\xe9\x98\x85\xe8\xaf\xbb\xe5\x99\xa8\xef\xbc\x88\xe6\x89\x93\xe5\x8d\xb0/\xe9\x83\xa8\xe5\x88\x86 iOS\xef\xbc\x89 */
  -webkit-column-break-before: always; /* \xe8\x80\x81 WebKit / calibre \xe8\x87\xaa\xe7\x94\xa8\xe5\x85\xbc\xe5\xae\xb9 */
  break-before: column;                /* \xe5\xbf\x85\xe9\xa1\xbb\xe6\x9c\x80\xe5\x90\x8e\xef\xbc\x9a\xe8\xa6\x86\xe7\x9b\x96\xe4\xb8\x8a\xe9\x9d\xa2\xe5\xb1\x95\xe5\xbc\x80\xe7\x9a\x84 page\xef\xbc\x8cChromium \xe5\xa4\x9a\xe6\xa0\x8f\xe7\x94\x9f\xe6\x95\x88 */
}
"""
SVG_PB_CSS_SNIPPET = b"""
svg.pb {
  display: block;
}
"""


def inject_pb_css(entries: dict[str, bytes]) -> None:
    """Ensure page breaks and block layout for SVGs carrying the pb token."""
    for name, data in list(entries.items()):
        if name.lower().endswith(".css"):
            css = re.sub(rb"/\*.*?\*/", b"", data, flags=re.S)
            if not re.search(rb"(?m)^\s*\.pb\s*\{", css):
                data = data.rstrip() + b"\n" + PB_CSS_SNIPPET.lstrip()
            if not re.search(rb"svg\s*\.pb\s*\{[^}]*\bdisplay\s*:\s*block\s*(?:;|})", css, re.I):
                data = data.rstrip() + b"\n" + SVG_PB_CSS_SNIPPET.lstrip()
            entries[name] = data


def merge_epub_pages(
        entries: dict[str, bytes],
        book_id: str,
        infos: list[zipfile.ZipInfo]) -> tuple[dict[str, bytes], list[zipfile.ZipInfo], list[str]]:
    """在 EPUB 内存条目中执行分页合并：把同一单元的分页合并为单一章节文件，并更新 OPF/NCX/nav。"""
    book_id = book_id.upper()
    notes: list[str] = []
    # 收集全部待合并的分页
    page_candidates = []
    for name, data in entries.items():
        if not name.lower().endswith(XHTML_SUFFIXES):
            continue
        basename = name.rsplit("/", 1)[-1]
        m = merge_bw_pages.PAGE_RE.match(basename)
        if m and m.group("sequence") is not None:
            page_candidates.append((int(m.group("page")), name, data))

    if not page_candidates and book_id != "S1_25":
        return entries, infos, notes

    # 解析全部页面
    parsed_pages = []
    for _, name, data in sorted(page_candidates):
        text = data.decode("utf-8-sig", errors="replace")
        bom = data.startswith(b"\xef\xbb\xbf")
        pg = merge_bw_pages.parse_page_content(
            name.rsplit("/", 1)[-1], text, bom, "\r\n" in text)
        if pg is not None:
            pg["entry_path"] = name
            parsed_pages.append(pg)

    nav_name = next((n for n in entries
                     if merge_bw_pages.NAV_FILE_RE.match(posixpath.basename(n))), None)
    nav_text = entries[nav_name].decode("utf-8-sig", errors="replace") if nav_name else None
    units = merge_bw_pages.book_units(book_id, parsed_pages, nav_text, notes)
    if not units:
        return entries, infos, notes

    # 生成合并后的章节文件
    dir_prefix = posixpath.dirname(parsed_pages[0]["entry_path"])
    merged_entries: dict[str, bytes] = {}
    page_to_merged: dict[str, str] = {}  # old_basename -> new_basename
    page_paths_to_remove: set[str] = set()

    for u in units:
        seq = u["sequence"]
        merged_filename = merge_bw_pages.unit_stem(book_id, seq) + ".xhtml"
        merged_path = posixpath.join(dir_prefix, merged_filename) if dir_prefix else merged_filename
        merged_lines = merge_bw_pages.merge_unit(u, notes)
        if book_id == "S1_25":
            problems = check_sp_title(merged_filename, "\n".join(merged_lines or []))
            if not merged_lines or problems:
                raise ValueError(f"{merged_filename} 合并失败：{problems}")
        if merged_lines:
            content_bytes = ("\n".join(merged_lines) + "\n").encode("utf-8")
            merged_entries[merged_path] = content_bytes
            for pg in u["pages"]:
                page_to_merged[pg["name"]] = merged_filename
                page_paths_to_remove.add(pg["entry_path"])

    # 替换 entries 中的分页文件为合并后的章节文件
    new_entries: dict[str, bytes] = {}
    for name, data in entries.items():
        if name in page_paths_to_remove:
            continue
        new_entries[name] = data
    new_entries.update(merged_entries)

    # 更新 OPF 的 manifest 与 spine
    opf_name = next((name for name in new_entries if name.lower().endswith(".opf")), None)
    if opf_name is not None:
        opf_data = new_entries[opf_name].decode("utf-8-sig", errors="replace")
        try:
            # 匹配 manifest 块
            manifest_match = re.search(r"<manifest\b[^>]*>(.*?)</manifest>", opf_data, re.S)
            spine_match = re.search(r"<spine\b[^>]*>(.*?)</spine>", opf_data, re.S)
            if manifest_match and spine_match:
                manifest_content = manifest_match.group(1)

                old_id_to_unit: dict[str, str] = {}
                manifest_lines = manifest_content.splitlines(keepends=True)
                new_manifest_lines = []
                for line in manifest_lines:
                    m = re.search(r'<item\b([^>]*)/?>', line, re.I)
                    if m:
                        attrs = m.group(1)
                        id_m = re.search(r'\bid="([^"]+)"', attrs, re.I)
                        href_m = re.search(r'\bhref="([^"]+)"', attrs, re.I)
                        if id_m and href_m:
                            item_id = id_m.group(1)
                            href_base = href_m.group(1).rsplit("/", 1)[-1]
                            if href_base in page_to_merged:
                                target_merged = page_to_merged[href_base]
                                unit_stem = target_merged.rsplit(".", 1)[0]
                                old_id_to_unit[item_id] = unit_stem
                                continue
                    new_manifest_lines.append(line)

                # 添加合并后的章节 item
                added_items = []
                xhtml_subdir = posixpath.relpath(dir_prefix, posixpath.dirname(opf_name)) if dir_prefix else ""
                for u in units:
                    seq = u["sequence"]
                    unit_id = merge_bw_pages.unit_stem(book_id, seq)
                    unit_filename = f"{unit_id}.xhtml"
                    unit_href = f"{xhtml_subdir}/{unit_filename}" if xhtml_subdir and xhtml_subdir != "." else unit_filename
                    added_items.append(
                        f'    <item id="{unit_id}" href="{unit_href}" media-type="application/xhtml+xml"/>\n')

                new_manifest_str = "".join(new_manifest_lines) + "".join(added_items)
                opf_data = opf_data[:manifest_match.start(1)] + new_manifest_str + opf_data[manifest_match.end(1):]

                # 更新 spine 块
                spine_match = re.search(r"<spine\b[^>]*>(.*?)</spine>", opf_data, re.S)
                if spine_match:
                    spine_lines = spine_match.group(1).splitlines(keepends=True)
                    new_spine_lines = []
                    seen_units_in_spine: set[str] = set()
                    for line in spine_lines:
                        m = re.search(r'<itemref\b[^>]*idref="([^"]+)"', line, re.I)
                        if m:
                            idref = m.group(1)
                            if idref in old_id_to_unit:
                                unit_id = old_id_to_unit[idref]
                                if unit_id not in seen_units_in_spine:
                                    seen_units_in_spine.add(unit_id)
                                    new_spine_lines.append(f'    <itemref idref="{unit_id}"/>\n')
                                continue
                        new_spine_lines.append(line)

                    new_spine_str = "".join(new_spine_lines)
                    opf_data = opf_data[:spine_match.start(1)] + new_spine_str + opf_data[spine_match.end(1):]

                new_entries[opf_name] = opf_data.encode("utf-8")
        except Exception as exc:
            notes.append(f"[OPF更新警告] {exc}")

    # 同步更新 XML / NCX / nav / CSS 中的文件引用
    for name in list(new_entries):
        if name != opf_name and name.lower().endswith(REFERENCE_SUFFIXES):
            new_entries[name] = replace_reference_names(new_entries[name], page_to_merged)

    if book_id == "S1_25" and opf_name:
        drop_unused_sp_resources(new_entries, opf_name)

    # 更新 infos
    new_infos = []
    for info in infos:
        if info.filename not in new_entries:
            continue
        new_infos.append(info)
    for merged_path in merged_entries:
        merged_info = zipfile.ZipInfo(merged_path)
        merged_info.compress_type = zipfile.ZIP_DEFLATED
        new_infos.append(merged_info)

    return new_entries, new_infos, notes


def process_epub(epub_path: Path, rules: list[dict], out_path: Path,
                 dry_run: bool, book_id: str | None = None,
                 page_map: dict[str, int | None] | None = None,
                 merge_pages: bool = True,
                 unpacked_dir: Path | None = None,
                 force_image_only: bool = False) -> dict:
    """处理 .epub：解包改写、分页合并后重新打包。返回统计 dict。

    ``force_image_only=True`` 时允许处理画集／纯图册源；默认在识别到该形态后
    整本跳过（``stats["image_only"]``），不分配表头、不重命名图片、不写产物。
    """
    book_id = book_id.upper() if book_id else None
    with zipfile.ZipFile(epub_path) as zin:
        infos = zin.infolist()
        entries = {i.filename: zin.read(i.filename) for i in infos}
    stats = {"total": 0, "changed": 0, "renamed": 0,
             "renamed_xhtml": 0, "renamed_images": 0,
             "content": 0, "image_pages": 0, "issues": []}
    for info in infos:
        try:
            validate_archive_member_name(info.filename)
        except UnsafeArchivePath as exc:
            stats["issues"].append((info.filename, f"ZIP 条目路径不安全：{exc}"))
    stats["issues"].extend(epub_zip_issues(infos, entries))
    for name in entries:
        if name.lower().endswith(XHTML_SUFFIXES):
            stats["total"] += 1
            new_data, ch = transform_bytes(entries[name], rules)
            if ch:
                stats["changed"] += 1
            # dry-run 也必须在内存中基于转换结果分配表头和执行完整验证。
            entries[name] = new_data
            text = new_data.decode("utf-8-sig", errors="replace")
            if is_content(text):
                stats["content"] += 1
            elif is_full_page_image(text):
                stats["image_pages"] += 1
            for it in verify_text(text):
                stats["issues"].append((name, it))
    if image_only_source(stats["content"], stats["image_pages"]) and not force_image_only:
        # 画集／图册源：在表头重命名与分页合并之前退出，不写任何产物。
        stats["image_only"] = {"xhtml": stats["total"],
                               "image_pages": stats["image_pages"]}
        return stats
    renames = pairing_header_renames(entries, book_id, page_map) if book_id else {}
    stats["renamed"] = len(renames)
    stats["renamed_xhtml"] = sum(
        name.lower().endswith(XHTML_SUFFIXES) for name in renames)
    stats["renamed_images"] = sum(
        name.lower().endswith(IMAGE_SUFFIXES) for name in renames)
    if renames:
        entries = apply_entry_renames(entries, renames)
        new_infos = []
        for info in infos:
            new_name = renames.get(info.filename, info.filename)
            new_info = zipfile.ZipInfo(new_name, date_time=info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            new_info.comment = info.comment
            new_info.extra = info.extra
            new_infos.append(new_info)
        infos = new_infos

    if book_id and merge_pages:
        entries, infos, merge_notes = merge_epub_pages(entries, book_id, infos)
        stats["merge_notes"] = merge_notes
        inject_pb_css(entries)

    stats["issues"].extend(container_contract_issues(entries))
    stats["issues"].extend(artifact_contract_issues(entries, book_id))
    if dry_run:
        return stats
    if stats["issues"]:
        stats["blocked"] = True
        return stats
    source = epub_path.resolve()
    targets = [out_path] if unpacked_dir is None else [out_path, unpacked_dir]
    if any(source.is_relative_to(target.resolve()) for target in targets):
        raise ValueError(f"输出不能覆盖输入 EPUB：{epub_path}")
    with staged_outputs(targets) as staged:
        with zipfile.ZipFile(staged[out_path], "w") as zout:
            for info in infos:
                data = entries[info.filename]
                new_info = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new_info.compress_type = (
                    zipfile.ZIP_STORED
                    if info.filename == "mimetype" or info.compress_type == zipfile.ZIP_STORED
                    else zipfile.ZIP_DEFLATED)
                new_info.external_attr = info.external_attr
                new_info.comment = info.comment
                new_info.extra = info.extra
                zout.writestr(new_info, data)
        if unpacked_dir is not None:
            _write_unpacked_entries(entries, staged[unpacked_dir])
    return stats


def _write_unpacked_entries(entries: dict[str, bytes], destination: Path) -> None:
    destination.mkdir()
    for name, data in entries.items():
        target = archive_member_destination(destination, name)
        if name.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)


def _sp_merged_issues(dir_path: Path, files: list[Path]) -> list[tuple[str, str]]:
    """SP 必须按篇配对，旧合卷即使满足 L1–L6 也不能当成可用工作源。"""
    groups: dict[Path, set[str]] = {}
    for path in files:
        if path.name.upper().startswith("S1_25-") and not JP_WRAPPER_RE.match(path.name):
            groups.setdefault(path.parent, set()).add(path.name)
    if not groups and infer_book_id(dir_path.name) == "S1_25":
        groups[dir_path] = set()
    issues = []
    for folder, names in groups.items():
        for name in sorted(SP_CHAPTER_FILES - names):
            issues.append((str(folder / name), "S1_25 缺少具名篇目"))
        for name in sorted(names - SP_CHAPTER_FILES):
            issues.append((str(folder / name), "S1_25 应按原版目录合并为五个具名篇目"))
    return issues


def process_dir(dir_path: Path, rules: list[dict], dry_run: bool,
                *, merged: bool = False, force_image_only: bool = False) -> dict:
    """就地处理目录下全部 XHTML。返回统计 dict。

    ``merged=True`` 表示目录里是 ``merge_bw_pages`` 之后的章节文件（无 main 容器），
    按合并后契约校验 L1-L6。

    与 ``process_epub`` 一致：先判定整本形态，画集／纯图册目录整目录跳过，
    不落任何改写（避免把图片页就地套上文本模板）。
    """
    files = sorted(p for p in dir_path.rglob("*")
                   if p.is_file() and p.suffix.lower() in XHTML_SUFFIXES)
    stats = {"total": 0, "changed": 0, "renamed": 0,
             "content": 0, "image_pages": 0, "issues": []}
    if merged:
        stats["issues"].extend(_sp_merged_issues(dir_path, files))
    pending: list[tuple[Path, bytes, bool, bytes]] = []
    for p in files:
        stats["total"] += 1
        data = p.read_bytes()
        # SP 篇首的多幅图片已并入 L3，再套分页规则会将它们拆进标题槽位。
        sp_chapter = merged and p.name in SP_CHAPTER_FILES
        new_data, ch = (data, False) if sp_chapter else transform_bytes(data, rules)
        text = new_data.decode("utf-8-sig", errors="replace")
        if sp_chapter or is_content(text):
            stats["content"] += 1
        elif is_full_page_image(text):
            stats["image_pages"] += 1
        pending.append((p, new_data, ch, data))
        issues = template_issues(text.splitlines(), merged=True) if sp_chapter else verify_text(
            text, merged=merged)
        if sp_chapter:
            issues.extend(check_sp_title(p.name, text))
        for it in issues:
            stats["issues"].append((p.name, it))
    if image_only_source(stats["content"], stats["image_pages"]) and not force_image_only:
        stats["image_only"] = {"xhtml": stats["total"],
                               "image_pages": stats["image_pages"]}
        return stats
    stats["changed"] = sum(ch for _, _, ch, _ in pending)
    if stats["issues"]:
        stats["blocked"] = not dry_run
        return stats
    changed = [(p, new_data, original) for p, new_data, ch, original in pending if ch]
    if not dry_run:
        written = []
        try:
            for path, data, original in changed:
                atomic_write_bytes(path, data)
                written.append((path, original))
        except Exception:
            for path, original in reversed(written):
                atomic_write_bytes(path, original)
            raise
    return stats


def check_dir(dir_path: Path, rules: list[dict], *, merged: bool = False,
              force_image_only: bool = False) -> dict:
    """--check：内存中应用规则并校验 L1-L6 固定模板，不写盘。"""
    files = sorted(p for p in dir_path.rglob("*")
                   if p.is_file() and p.suffix.lower() in XHTML_SUFFIXES)
    stats = {"total": 0, "content": 0, "image_pages": 0, "issues": []}
    if merged:
        stats["issues"].extend(_sp_merged_issues(dir_path, files))
    for p in files:
        stats["total"] += 1
        sp_chapter = merged and p.name in SP_CHAPTER_FILES
        text = p.read_bytes().decode("utf-8-sig", errors="replace")
        if not sp_chapter:
            text = apply_rules(text, rules)
        if sp_chapter or is_content(text):
            stats["content"] += 1
            if sp_chapter:
                stats["issues"].extend((p.name, msg) for msg in check_sp_title(p.name, text))
            for it in template_issues(text.splitlines(), merged=merged):
                stats["issues"].append((p.name, it))
        elif is_full_page_image(text):
            stats["image_pages"] += 1
    if image_only_source(stats["content"], stats["image_pages"]) and not force_image_only:
        stats["image_only"] = {"xhtml": stats["total"],
                               "image_pages": stats["image_pages"]}
    return stats


def check_epub(
        epub_path: Path, rules: list[dict], book_id: str | None = None,
        page_map: dict[str, int | None] | None = None,
        merge_pages: bool = True,
        force_image_only: bool = False) -> dict:
    """--check：在内存中模拟全部转换与分页合并，再校验模板与 EPUB 产物契约。

    画集／纯图册源与其他入口一致：命中后只报跳过，不模拟表头重命名、
    分页合并与产物契约校验（那些检查对整页图片没有判定意义）。
    """
    book_id = book_id.upper() if book_id else None
    with zipfile.ZipFile(epub_path) as zin:
        infos = zin.infolist()
        entries = {info.filename: zin.read(info.filename) for info in infos}
        stats = {"total": 0, "content": 0, "image_pages": 0, "renamed": 0,
                 "renamed_xhtml": 0, "renamed_images": 0, "issues": []}
        stats["issues"].extend(epub_zip_issues(infos, entries))
        for info in infos:
            if not info.filename.lower().endswith(XHTML_SUFFIXES):
                continue
            stats["total"] += 1
            new_data, _ = transform_bytes(entries[info.filename], rules)
            entries[info.filename] = new_data
            text = new_data.decode("utf-8-sig", errors="replace")
            if is_content(text):
                stats["content"] += 1
                for it in template_issues(text.splitlines()):
                    stats["issues"].append((info.filename, it))
            elif is_full_page_image(text):
                stats["image_pages"] += 1
        if image_only_source(stats["content"], stats["image_pages"]) and not force_image_only:
            stats["image_only"] = {"xhtml": stats["total"],
                                   "image_pages": stats["image_pages"]}
            return stats
        renames = pairing_header_renames(entries, book_id, page_map) if book_id else {}
        stats["renamed"] = len(renames)
        stats["renamed_xhtml"] = sum(
            name.lower().endswith(XHTML_SUFFIXES) for name in renames)
        stats["renamed_images"] = sum(
            name.lower().endswith(IMAGE_SUFFIXES) for name in renames)
        if renames:
            entries = apply_entry_renames(entries, renames)
            new_infos = []
            for info in infos:
                new_name = renames.get(info.filename, info.filename)
                new_info = zipfile.ZipInfo(new_name, date_time=info.date_time)
                new_info.compress_type = info.compress_type
                new_info.external_attr = info.external_attr
                new_info.comment = info.comment
                new_info.extra = info.extra
                new_infos.append(new_info)
            infos = new_infos

        if book_id and merge_pages:
            entries, infos, merge_notes = merge_epub_pages(entries, book_id, infos)
            stats["merge_notes"] = merge_notes
            inject_pb_css(entries)

        stats["issues"].extend(container_contract_issues(entries))
        stats["issues"].extend(artifact_contract_issues(entries, book_id))
        return stats


def _strip_noise_parens(raw_title: str) -> str:
    """移除下载站、文库与作者/插画噪声括号。"""
    title = re.sub(r"[\(（][^\)）]*(?:z-library|1lib|libgen|z-lib)[^\)）]*[\)）]", "", raw_title, flags=re.I)
    title = re.sub(r"[\(（][^\)）]*(?:電撃文庫|角川|MF文庫|スニーカー文庫)[^\)）]*[\)）]", "", title, flags=re.I)
    title = re.sub(r"[\(（][^\)）]*(?:鎌池|はいむら|ニリツ|冬川|近木)[^\)）]*[\)）]", "", title, flags=re.I)
    return title


def infer_book_id(name: str) -> str | None:
    """根据书名或文件名规范推导作品号（如 S4_01）。"""
    # 1. 直接匹配已有的【S4_01】或 S4_01
    m = BOOK_ID_RE.search(name)
    if m:
        return m.group(0).upper()

    trans = str.maketrans("０１２３４５６７８９", "0123456789")
    norm = _strip_noise_parens(name.translate(trans))

    # 2. 匹配 暗部の少女共棲 系列 (S4)
    if "暗部の少女共棲" in norm or "暗部の少女共栖" in norm:
        vm = re.search(r"[（\(](\d+)[）\)]", norm)
        vol = int(vm.group(1)) if vm else 1
        return f"S4_{vol:02d}"

    # 3. 匹配 超電磁砲 (S6_22.06.10)
    if "超電磁砲" in norm:
        return "S6_22.06.10"

    # 4. 匹配 エース御坂美琴 対 クイーン食蜂操祈 (S6_24.06.07)
    if "エース御坂美琴" in norm or "クイーン食蜂操祈" in norm:
        return "S6_24.06.07"

    # 5. 匹配 外典書庫 (S5)
    if "外典書庫" in norm:
        vm = re.search(r"[（\(](\d+)[）\)]", norm)
        vol = int(vm.group(1)) if vm else 1
        return f"S5_{vol:02d}"

    # 6. 匹配 創約 (S3)
    if "創約" in norm and "禁書目録" in norm:
        vm = re.search(r"[（\(]?(\d+)[）\)]?", norm)
        vol = int(vm.group(1)) if vm else 1
        return f"S3_{vol:02d}"

    # 7. 匹配 新約 (S2)
    if "新約" in norm and "禁書目録" in norm:
        if "リバース" in norm:
            return "S2_23"
        vm = re.search(r"[（\(]?(\d+)[）\)]?", norm)
        vol = int(vm.group(1)) if vm else 1
        return f"S2_{vol:02d}"

    # 8. 匹配 旧约 禁書目録 (S1)
    if "禁書目録" in norm:
        if "SP" in norm:
            return "S1_25"
        if "SS" in norm:
            vm = re.search(r"[（\(](\d+)[）\)]", norm)
            return "S1_18" if (vm and vm.group(1) == "2") else "S1_14"
        vm = re.search(r"[（\(]?(\d+)[）\)]?", norm)
        if not vm:
            return "S1_01"
        vol = int(vm.group(1))
        if vol >= 17:
            return f"S1_{vol + 2:02d}"
        elif vol >= 14:
            return f"S1_{vol + 1:02d}"
        else:
            return f"S1_{vol:02d}"

    return None


def clean_book_title(raw_title: str, book_id: str | None = None) -> str:
    """清理下载站噪声，并严格对齐 OneDrive\\某系列\\日文原文 既有命名格式。"""
    title = _strip_noise_parens(raw_title)
    title = re.sub(r"\.preprocessed", "", title, flags=re.I)
    # 移除已有的【S...】前缀
    title = re.sub(r"^【S\d+[^】]*】\s*", "", title.strip(), flags=re.I)
    # 压缩多余空格
    title = re.sub(r"\s+", " ", title).strip()

    if book_id:
        book_id_upper = book_id.upper()
        if book_id_upper == "S1_14":
            return "とある魔術の禁書目録SS"
        elif book_id_upper == "S1_18":
            return "とある魔術の禁書目録SS(2)"
        elif book_id_upper == "S1_25":
            return "とある魔術の禁書目録SP"
        elif book_id_upper == "S2_23":
            return "新約 とある魔術の禁書目録(22)リバース"
        elif book_id_upper == "S6_22.06.10":
            return "とある科学の超電磁砲"
        elif book_id_upper == "S6_24.06.07":
            return "とある魔術の禁書目録外伝　エース御坂美琴 対 クイーン食蜂操祈!!"

        m = re.fullmatch(r"S(\d+)_(\d+)", book_id_upper)
        if m:
            series_num, vol_num = int(m.group(1)), int(m.group(2))
            if series_num == 5:
                return f"とある魔術の禁書目録 外典書庫({vol_num})"
            elif series_num == 4:
                return f"とある暗部の少女共棲({vol_num})"
            elif series_num == 3:
                return f"創約 とある魔術の禁書目録({vol_num:02d})"
            elif series_num == 2:
                return f"新約 とある魔術の禁書目録({vol_num:02d})"
            elif series_num == 1:
                if vol_num >= 19:
                    orig_vol = vol_num - 2
                elif vol_num >= 15:
                    orig_vol = vol_num - 1
                else:
                    orig_vol = vol_num
                return f"とある魔術の禁書目録({orig_vol:02d})"
    return title


def _report_issues(stats: dict) -> None:
    for name, it in stats["issues"][:30]:
        print(f"  ! {name}: {it}", file=sys.stderr)
    if len(stats["issues"]) > 30:
        print(f"  …另有 {len(stats['issues']) - 30} 条问题未列出", file=sys.stderr)


def report_stats(label: str, stats: dict, dry_run: bool, check: bool,
                 out=None) -> None:
    if stats.get("image_only"):
        info = stats["image_only"]
        print(f"[跳过] {label}：画集/纯图册源（{info['image_pages']} 页整页图片，"
              f"无正文文本页），bw 预处理不处理这类源")
        for line in image_only_note(info):
            print(f"  · {line}")
        _report_issues(stats)
        return
    non_content = stats["total"] - stats["content"]
    base = (f"XHTML {stats['total']} 个：内容 {stats['content']}，"
            f"非内容 {non_content}")
    if not check:
        base += f"；改写 {stats['changed']}"
        if stats.get("renamed"):
            base += (f"；表头重命名 {stats['renamed']}"
                     f"（XHTML {stats.get('renamed_xhtml', 0)}，"
                     f"图片 {stats.get('renamed_images', 0)}）")
    elif stats.get("renamed"):
        base += (f"；内存模拟表头重命名 {stats['renamed']}"
                 f"（XHTML {stats.get('renamed_xhtml', 0)}，"
                 f"图片 {stats.get('renamed_images', 0)}）")
    if check:
        base += "（校验，未写盘）"
    elif dry_run:
        base += "（预览，未写盘）"
    elif out and not stats.get("blocked"):
        base += f"（输出：{out}）"
    if stats.get("blocked"):
        base += "（验证失败，已阻止写盘）"
    print(f"[{label}] {base}")
    _report_issues(stats)
    merge_notes = stats.get("merge_notes") or []
    if merge_notes:
        print(f"  合并待核对 {len(merge_notes)} 条：")
        for n in merge_notes[:20]:
            print(f"    · {n}", file=sys.stderr if n.startswith("[OPF更新警告]") else sys.stdout)
        if len(merge_notes) > 20:
            print(f"    …另有 {len(merge_notes) - 20} 条未列出")


def _epub_outputs(source: Path, args: argparse.Namespace) -> tuple[str | None, Path, Path | None]:
    book_id = args.book_id.upper() if args.book_id else infer_book_id(source.stem)
    stem = f"【{book_id}】{clean_book_title(source.stem, book_id)}" if book_id else source.stem + ".preprocessed"
    if args.out is not None and args.out.suffix.lower() == ".epub":
        packed = args.out
    else:
        packed = (args.out or source.parent) / (stem + (".epub" if book_id else source.suffix))
    unpacked = (args.unpacked_dir or packed.parent) / stem if args.unpacked else None
    return book_id, packed, unpacked


def _validate_epub_batch(targets: list[Path], inputs: list[Path]) -> None:
    validate_output_targets(targets)
    materials = {path.resolve() for path in inputs}
    materials.update(path.parent.resolve() / path.name for path in inputs)
    for target in targets:
        resolved = require_edit_target(target, staging=True)
        for material in materials:
            if resolved.is_relative_to(material) or material.is_relative_to(resolved):
                raise ValueError(f"输出目标与输入重叠：{target} / {material}")


def main(argv: list[str] | None = None) -> int:
    configure_output()
    ap = argparse.ArgumentParser(
        description="按 BookWalker 提取预处理规则改写 .epub / 目录中的 XHTML")
    ap.add_argument("paths", nargs="+", help="一个或多个 .epub 文件或含 .xhtml 的目录")
    ap.add_argument("--rules", type=Path, default=None,
                    help=f"规则 JSON 路径（默认脚本同目录 {DEFAULT_RULES_JSON}）")
    ap.add_argument("--book-id", default=None,
                    help="显式作品号（如 S4_05）；为 EPUB 内 XHTML/图片分配表头并更新引用")
    ap.add_argument("--header-map", type=Path, default=None,
                    help=f"已审计分页映射 JSON（默认 {DEFAULT_HEADER_MAP_JSON}）")
    ap.add_argument("--out", type=Path, default=None,
                    help="epub 模式显式输出目录或 .epub 路径（写入时必填）")
    ap.add_argument("--unpacked", action="store_true",
                    help="同时展开输出包；已识别作品号时为合并后的章节目录")
    ap.add_argument("--unpacked-dir", type=Path, default=None,
                    help="解包展开书籍文件夹的目标目录（默认与 --out 相同）")
    add_edit_mode(ap)
    ap.add_argument("--check", action="store_true",
                    help="内存校验 L1-L6；配合 --book-id 检查完整 EPUB 产物契约")
    ap.add_argument("--merged", action="store_true",
                    help="目录输入是 merge_bw_pages 之后的章节文件（无 main 容器），"
                         "按合并后契约校验 L1-L6")
    ap.add_argument("--force-image-only", action="store_true",
                    help="允许处理画集/纯图册源（整本无正文文本页、全为整页图片）；"
                         "默认整本跳过并说明原因")
    args = ap.parse_args(argv)
    args.dry_run = not args.apply
    if args.apply and args.check:
        ap.error("--check 只读校验不能与 --apply 组合")
    if args.apply:
        try:
            for raw in args.paths:
                source = Path(raw)
                if source.is_dir():
                    require_edit_target(source, staging=args.staging)
                elif source.suffix.lower() == ".epub":
                    if args.out is None or not args.staging:
                        ap.error(".epub 写入必须显式指定 --out 与 --staging 暂存输出")
                    require_edit_target(args.out, staging=True)
                    if args.unpacked_dir is not None:
                        require_edit_target(args.unpacked_dir, staging=True)
        except ValueError as exc:
            ap.error(str(exc))
    if args.out is not None and args.out.suffix.lower() == ".epub" and len(args.paths) > 1:
        ap.error("多个输入不能共用单个 .epub 输出路径")

    if args.book_id and not BOOK_ID_RE.fullmatch(args.book_id):
        ap.error(f"--book-id 不是有效作品号：{args.book_id}")
    if args.book_id and any(Path(raw).is_dir() for raw in args.paths):
        ap.error("--book-id 当前只支持 .epub 输入；目录模式请先打包或人工重命名")
    if args.header_map and not args.book_id:
        ap.error("--header-map 必须与 --book-id 同时使用")
    if args.merged and not any(Path(raw).is_dir() for raw in args.paths):
        ap.error("--merged 只适用于目录输入；.epub 是分页管线，L3 必须含 main 容器")

    rules = load_rules(args.rules)
    page_map = load_header_map(args.book_id, args.header_map)
    print(f"加载规则：{len(rules)} 条（{args.rules or DEFAULT_RULES_JSON}）")
    for r in rules:
        print(f"  - {r['name']}")
    if page_map is not None:
        wrapper_count = sum(sequence is None for sequence in page_map.values())
        print(f"加载已审计分页映射：{args.book_id.upper()}，正文分页 "
              f"{len(page_map) - wrapper_count}，包装分页 {wrapper_count}")

    paths = [Path(raw) for raw in args.paths]
    image_only = {}
    epub_outputs = {}
    targets = []
    for path in paths:
        if not path.is_file() or path.suffix.lower() != ".epub":
            continue
        if not args.force_image_only:
            probe = probe_image_only(path)
            if probe is not None:
                image_only[path] = probe
                continue
        book_id, packed, unpacked = _epub_outputs(path, args)
        epub_outputs[path] = book_id, packed, unpacked
        targets.append(packed)
        if unpacked is not None:
            targets.append(unpacked)
    if args.apply:
        try:
            _validate_epub_batch(targets, paths + [p for p in (args.rules, args.header_map) if p is not None])
        except (ValueError, OSError) as exc:
            print(f"[阻断] {exc}", file=sys.stderr)
            return 1

    has_issues = False
    for p in paths:
        stats = None
        if not p.exists():
            print(f"[跳过] 不存在：{p}", file=sys.stderr)
            has_issues = True
            continue

        if p in image_only:
            print(f"[跳过] {p}：画集/纯图册源，bw 预处理不处理这类源")
            for line in image_only_note(image_only[p]):
                print(f"  · {line}")
            continue

        if p.is_dir():
            label = f"目录 {p}{'' if not args.merged else '（合并后契约）'}"
            if args.check:
                stats = check_dir(p, rules, merged=args.merged,
                                  force_image_only=args.force_image_only)
                report_stats(label, stats, False, True)
            else:
                stats = process_dir(p, rules, args.dry_run, merged=args.merged,
                                    force_image_only=args.force_image_only)
                report_stats(label, stats, args.dry_run, False)
        elif p in epub_outputs:
            cur_book_id, out, unpacked_dir = epub_outputs[p]
            cur_page_map = page_map
            if cur_book_id and not args.book_id:
                print(f"[{p.name}] 自动识别作品号：{cur_book_id}")
                cur_page_map = load_header_map(cur_book_id, args.header_map)
            if args.check:
                try:
                    stats = check_epub(p, rules, cur_book_id, cur_page_map,
                                       force_image_only=args.force_image_only)
                except (ValueError, OSError) as exc:
                    print(f"[阻断] {p}：{exc}", file=sys.stderr)
                    has_issues = True
                    continue
                report_stats(f"epub {p}", stats, False, True)
            else:
                try:
                    stats = process_epub(
                        p, rules, out, args.dry_run, cur_book_id, cur_page_map,
                        unpacked_dir=unpacked_dir,
                        force_image_only=args.force_image_only)
                except (ValueError, OSError) as exc:
                    print(f"[阻断] {p}：{exc}", file=sys.stderr)
                    has_issues = True
                    continue
                out_label = str(out)
                if unpacked_dir:
                    out_label += f" + 解包目录：{unpacked_dir}"
                report_stats(f"epub {p}", stats, args.dry_run, False,
                             None if args.dry_run else out_label)
        else:
            print(f"[跳过] 不是 .epub 或目录：{p}", file=sys.stderr)
            has_issues = True
        if stats is not None and stats.get("issues"):
            has_issues = True
    return 1 if has_issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
