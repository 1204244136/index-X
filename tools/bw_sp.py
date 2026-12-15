"""把已按原版目录编号的 SP 分页恢复为四篇正文与后记。"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath

from alignment_rules import JP_H1_BY_HEADER
from epub_structure import css_references, resolve_reference, xml_references


SP_STEMS = ("Stiyl_Magnus", "Mark_Space", "Kamijou_Touma", "Uiharu_Kazari", "Afterwords")
SP_CHAPTER_FILES = frozenset(f"S1_25-{stem}.xhtml" for stem in SP_STEMS)
_STIYL_SECTIONS = (5, 9, 13, 17, 22, 26)


def check_sp_title(filename: str, text: str) -> list[str]:
    """具名篇的文件名和实际标题必须相符，避免同卷互换正文后仍按行查证。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []  # 模板检查报告 XML 错误。
    title = JP_H1_BY_HEADER[PurePosixPath(filename).stem.upper()]
    headings = ["".join(h.itertext()) for h in root.findall(".//{*}h1")]
    if headings != [title]:
        return [f"S1_25 篇名应为「{title}」，实际为 {headings}"]
    sections = ["".join(h.itertext()) for h in root.findall(".//{*}h2")]
    expected = list("123456") if filename == "S1_25-Stiyl_Magnus.xhtml" else []
    if sections != expected:
        return [f"S1_25 小节顺序应为 {expected}，实际为 {sections}"]
    return []


def drop_unused_sp_resources(entries: dict[str, bytes], opf_name: str) -> None:
    """只移除 SP 未使用的出版社标志和校样样式。原版 CSS 的注释不是导入。"""
    targets = {"image/S1_25-logo-dengeki.png", "style/style-check.css"}
    used = set()
    for name, data in entries.items():
        if name.endswith(".css"):
            refs = css_references(data)
        elif name.endswith((".xhtml", ".html", ".svg", ".ncx")):
            try:
                refs = xml_references(ET.fromstring(data), attribute_case="casefold")
            except ET.ParseError as exc:
                raise ValueError(f"S1_25 无法核对资源引用：{name}：{exc}") from exc
        else:
            continue
        used.update(resolve_reference(name, ref.value) for ref in refs)
    opf = entries[opf_name].decode("utf-8")
    for href in sorted(targets):
        target = resolve_reference(opf_name, href)
        if target not in entries or target in used:
            continue
        item = rf'''(?m)^[ \t]*<item\b[^>]*\bhref=["']{re.escape(href)}["'][^>]*/>[ \t]*\r?\n'''
        opf, count = re.subn(item, "", opf)
        if count != 1:
            raise ValueError(f"S1_25 无法唯一定位未引用资源：{href}")
        del entries[target]
    entries[opf_name] = opf.encode("utf-8")


def _join_kamijou(body: list[str]) -> list[str]:
    """本篇两组断段都在 p-030 内部。仅合并完整命中两侧文字的相邻段落。"""
    lines = body.copy()
    for left, right in (("一〇万三", "〇〇〇冊の"), ("に近い状態に、あります。", "……我々を、維持するための")):
        hits = [i for i, (a, b) in enumerate(zip(lines, lines[1:]))
                if a.endswith(left + "</p>") and b.startswith("<p>" + right)]
        if len(hits) != 1:
            raise ValueError(f"S1_25 上条篇断段应唯一：{left} / {right}，实际 {len(hits)} 处")
        i = hits[0]
        lines[i:i + 2] = [lines[i][:-4] + lines[i + 1][3:]]
    return lines


def _afterword(page: dict) -> dict:
    """后记为 p 型标题。收束分节留白，去掉标题、署名旁的版面留白。"""
    body = page["body"]
    if not body or not re.fullmatch(r'<p\b[^>]*\bid="toc-005"[^>]*>あとがき</p>', body[0]):
        raise ValueError("S1_25 后记缺少原版标题或 toc-005 锚点")
    if not body[-1].startswith('<p class="align-end">') or "鎌池和馬" not in body[-1]:
        raise ValueError("S1_25 后记末尾未找到作者署名")
    lines = []
    for line in body[1:-1]:
        if line == "<br/>" and (not lines or lines[-1] == "<br/>"):
            continue
        lines.append(line)
    if lines and lines[-1] == "<br/>":
        lines.pop()
    lines.append(body[-1])
    if len(lines) != 32 or lines.count("<br/>") != 7:
        raise ValueError("S1_25 后记的正文或分节数量与已核对的版本不符")
    return dict(page, body=lines, has_h1=True, h1="あとがき",
                header=['<h1 id="toc-005">あとがき</h1>', ""])


def sp_units(pages: list[dict], nav_text: str | None) -> list[dict]:
    """核实五个导航锚点、页型和篇内结构。输入变化时拒绝猜测对应位置。"""
    try:
        nav = ET.fromstring(nav_text or "")
    except ET.ParseError as exc:
        raise ValueError("S1_25 缺少可解析的原版导航") from exc
    targets = [(PurePosixPath(a.get("href", "")).name, "".join(a.itertext()).strip())
               for a in nav.findall(".//{*}a") if "#toc-" in a.get("href", "")]
    if len(pages) != 32:
        raise ValueError("S1_25 正文分页数量异常")
    prepared = []
    for n, pg in enumerate(pages, 2):
        seq = pg["sequence"]
        text = n in (*_STIYL_SECTIONS, 28, 30, 32, 33)
        if (seq is None or pg["name"] != f"S1_25-{seq:02d}_p-{n:03d}.xhtml"
                or pg["is_p_text"] != text or pg["is_image_page"] == text
                or pg["is_empty"] or any(pg["header"])):
            raise ValueError(f"S1_25 分页、标题或页型与原版不符：{pg['name']}")
        if n in _STIYL_SECTIONS:
            section = _STIYL_SECTIONS.index(n) + 1
            pg = dict(pg, header=["", f"<h2>{section}</h2>"])
        elif n == 30:
            pg = dict(pg, body=_join_kamijou(pg["body"]))
        prepared.append(pg)

    expected = []
    units = []
    for seq, stem in enumerate(SP_STEMS, 1):
        group = [pg for pg in prepared if pg["sequence"] == seq]
        if not group:
            raise ValueError(f"S1_25 缺少篇目 {stem}")
        anchor = f"toc-{seq:03d}"
        title = JP_H1_BY_HEADER[f"S1_25-{stem.upper()}"]
        expected.append((group[0]["name"] + "#" + anchor, title))
        try:
            blocks = ET.fromstring("<body>" + "".join(group[0]["body"]) + "</body>")
        except ET.ParseError as exc:
            raise ValueError(f"S1_25 {stem} 篇首页 XML 无效：{exc}") from exc
        if (not len(blocks) or blocks[0].get("id") != anchor
                or len(blocks.findall(f'.//*[@id="{anchor}"]')) != 1):
            raise ValueError(f"S1_25 {stem} 篇首页缺少唯一锚点 {anchor}")
        if stem == "Afterwords":
            group[0] = _afterword(group[0])
        units.append({"sequence": seq, "pages": group, "title": title,
                      "nav_title": title, "h1": group[0]["h1"], "h2": "",
                      "image_pages": sum(pg["is_image_page"] for pg in group)})
    ordered = [pg["name"] for unit in units for pg in unit["pages"]]
    if targets != expected or ordered != [pg["name"] for pg in pages]:
        raise ValueError("S1_25 目录篇名、顺序或目标与已核定分页不一致")
    return units
