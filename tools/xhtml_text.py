"""XHTML → 纯文本的统一口径；注音剥除规则只在这里实现，调用方不得再各写一套。

四种口径，按「要不要读音、要不要保留标签边界」选：

- `text_of(bytes)`：剥标签、解实体、并空白，**保留** `<rt>` 读音。复核 diff 用它，
  否则注音改动不会出现在差异里。
- `text_of_without_ruby(bytes)`：先移除 `<rt>`/`<rp>` 再按上面同一口径提取。
  原文检索与术语比对用它，否则 `魔術サイド` 会被读成 `魔術 まじゅつ サイド`。
- `text_of_without_ruby_compact(bytes)`：与上一条同口径，但标签**直接删除、不插入空格**。
  按字注音（`<ruby>魔<rt>ま</rt></ruby><ruby>術<rt>じゆつ</rt></ruby>`）在上一条口径下
  会变成「魔 術」，术语锚点（`魔術`／`魔術師`）会因此永远匹配不到；锚点检索用这一条。
- `visible_text_of(str)`：只移除 `<rt>`（保留 `<rp>` 包裹的可见括号）与全部标签，
  用于行级长度/字形比较。

分工：本模块只做提取，不扫描、不报告、不写盘。
"""
from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

# 注音元素：`<rt>` 是读音，`<rp>` 是给不支持 ruby 的阅读器用的括号，二者都要移除
RUBY_ELEMENT = re.compile(
    r"<(?:rt|rp)\b[^>]*>.*?</(?:rt|rp)\s*>|<(?:rt|rp)\b[^>]*/>",
    re.I | re.S,
)
# 只移除 `<rt>`：可见文本比较保留 `<rp>` 的括号
RT_ELEMENT = re.compile(r"<rt\b[^>]*>.*?</rt\s*>|<rt\b[^>]*/>", re.I | re.S)
SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b[^>]*>.*?</\1>", re.I | re.S)
WS_RE = re.compile(r"\s+")
TAG = re.compile(r"<[^>]+>")


def physical_lines(data: bytes) -> list[str]:
    """按文件物理行切分，保留正文内的 Unicode 行分隔符和段落分隔符。"""
    text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    return lines[:-1] if lines[-1] == "" else lines


def strip_ruby_annotations(html_text: str, *, preserve_lines: bool = False) -> str:
    """移除 rt/rp 及其内容。整文件按行查证时可保留注音中跨越的换行。"""
    if preserve_lines:
        return RUBY_ELEMENT.sub(lambda m: "\n" * m[0].count("\n"), html_text)
    return RUBY_ELEMENT.sub("", html_text)


def strip_rt_and_tags(html_text: str) -> str:
    """取证用连续底字，解实体并保留行内原有空白。"""
    return html.unescape(TAG.sub("", strip_ruby_annotations(html_text))).strip()


def element_text_without_ruby(element: ET.Element) -> str:
    """XML 元素底字文本：支持命名空间，保留层内空白，不包含元素自己的 tail。"""
    parts = [element.text or ""]
    for child in element:
        if child.tag.rsplit("}", 1)[-1] not in {"rt", "rp"}:
            parts.append(element_text_without_ruby(child))
        parts.append(child.tail or "")
    return "".join(parts)


def terminal_foreign_code(heading: ET.Element) -> bool:
    """仅识别以省略号和英文句点收尾的外文代码层，见翻译规范 §5.6。"""
    if (heading.tag.rsplit("}", 1)[-1] not in {"h1", "h2", "h3"}
            or "heading-lines" not in heading.get("class", "").split() or len(heading) < 2):
        return False
    code = heading[-1]
    return (code.tag.rsplit("}", 1)[-1] == "span"
            and "heading-code" in code.get("class", "").split()
            and not (code.tail or "").strip()
            and re.fullmatch(r"(?=.*[A-Za-z])[\x20-\x7e…]*…\.", element_text_without_ruby(code)) is not None)


def has_foreign_code_period(line: str) -> bool:
    """标题按物理行独占；解析失败或普通段落不豁免。"""
    if "…." not in line or "heading-code" not in line:
        return False
    try:
        return terminal_foreign_code(ET.fromstring(line))
    except ET.ParseError:
        return False


def visible_text_of(html_text: str) -> str:
    """移除 `<rt>` 与全部标签后的可见文本（保留基文，`<rp>` 括号保留）。"""
    if "<" not in html_text:
        return html_text.strip()
    if "<r" in html_text or "<R" in html_text:
        html_text = RT_ELEMENT.sub("", html_text)
    return TAG.sub("", html_text).strip()


def text_of(data: bytes) -> str:
    """Strip markup and collapse whitespace, preserving ruby readings.

    Source-term lookup must remove rt/rp first.（见 `text_of_without_ruby`）
    Review snippets retain them so that changes to readings remain visible to
    the diff classifier.
    """
    return _flatten(data.decode("utf-8-sig", errors="ignore"))


def text_of_without_ruby(data: bytes) -> str:
    """与 `text_of` 同口径，但先移除注音；原文检索与术语比对用。"""
    return _flatten(strip_ruby_annotations(data.decode("utf-8-sig", errors="ignore")))


def text_of_without_ruby_compact_str(text: str, *, strip_script_style: bool = True) -> str:
    """`text_of_without_ruby_compact` 的字符串入口；按需跳过已知无 script/style 的正文行。"""
    if "<" in text:
        if "<r" in text or "<R" in text:
            text = RUBY_ELEMENT.sub("", text)
        if strip_script_style and ("<s" in text or "<S" in text):
            text = SCRIPT_STYLE_RE.sub(" ", text)
        text = TAG.sub("", text)
    text = WS_RE.sub(" ", text)
    if "&" in text:
        text = html.unescape(text)
    return text.strip()


def text_of_without_ruby_compact(data: bytes) -> str:
    """与 `text_of_without_ruby` 同口径，但标签直接删除、不插入空格。

    术语锚点检索专用：`text_of` 把每个标签换成空格，按字注音的
    `<ruby>魔</ruby><ruby>術</ruby>` 会被读成「魔 術」，`魔術`／`魔術師` 这类锚点
    因此永远匹配不到。
    """
    return text_of_without_ruby_compact_str(data.decode("utf-8-sig", errors="ignore"))


def _flatten(text: str) -> str:
    if "<" in text:
        if "<s" in text or "<S" in text:
            text = SCRIPT_STYLE_RE.sub(" ", text)
        text = TAG.sub(" ", text)
    text = WS_RE.sub(" ", text)
    if "&" in text:
        text = html.unescape(text)
    return text.strip()
