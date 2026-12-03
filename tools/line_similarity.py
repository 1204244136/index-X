"""中日 XHTML 物理行的特征提取与启发式评分。"""
from __future__ import annotations

import re
from typing import NamedTuple

if __package__:
    from .xhtml_text import visible_text_of
else:
    from xhtml_text import visible_text_of

L1_MATCH_THRESHOLD = 0.15

_COMPARABLE_CHARS = re.compile(r"[\u4e00-\u9fff0-9A-Za-z]")
_TEMPLATE_XML = re.compile(r"^<\?xml\b", re.I)
_TEMPLATE_DOCTYPE = re.compile(r"^<!DOCTYPE\b", re.I)
_TEMPLATE_HTML = re.compile(r"<html\b", re.I)
_IMAGE = re.compile(r"<(?:img|svg)\b|data-image-continuation=", re.I)
_H1 = re.compile(r"<h1\b", re.I)
_H2 = re.compile(r"<h2\b", re.I)
_BREAK = re.compile(r"<br\s*/?>", re.I)


class LineInfo(NamedTuple):
    raw: str
    text: str
    char_set: set[str]
    length: int
    is_img: bool
    is_h1: bool
    is_h2: bool
    is_br: bool
    is_dialogue: bool
    is_template: bool


def parse_line(raw_line: str) -> LineInfo:
    stripped = raw_line.strip()
    lowered = stripped.lower()
    image_marker = "<img" in lowered or "<svg" in lowered or "data-image-continuation=" in lowered
    is_img = (image_marker and "gaiji" not in lowered and "height-2em" not in lowered
              and bool(_IMAGE.search(stripped)))
    text = visible_text_of(stripped)
    return LineInfo(
        raw=stripped,
        text=text,
        char_set=set(_COMPARABLE_CHARS.findall(text)),
        length=len(text),
        is_img=is_img,
        is_h1="<h1" in lowered and bool(_H1.search(stripped)),
        is_h2="<h2" in lowered and bool(_H2.search(stripped)),
        is_br=not stripped or ("<br" in lowered and bool(_BREAK.fullmatch(stripped))),
        is_dialogue=text.startswith(("「", "“", '"', "『", "（", "(")),
        is_template=(stripped.startswith("<?") and bool(_TEMPLATE_XML.match(stripped))
                     or stripped.startswith("<!") and bool(_TEMPLATE_DOCTYPE.match(stripped))
                     or "<html" in lowered and bool(_TEMPLATE_HTML.search(stripped))),
    )


def compute_similarity(jp: LineInfo, cn: LineInfo) -> float:
    """计算已提取特征的两行得分；日文行长度是长度惩罚与比例的基准。"""
    if ((jp.is_img and cn.is_img) or (jp.is_h1 and cn.is_h1)
            or (jp.is_h2 and cn.is_h2) or (jp.is_br and cn.is_br)):
        return 1.0
    if (jp.is_img != cn.is_img or jp.is_h1 != cn.is_h1
            or jp.is_h2 != cn.is_h2 or jp.is_br != cn.is_br):
        return -0.8

    # 篇首插图可能并在模板行内，因此先比较结构，再豁免模板内的书名差异。
    if jp.is_template and cn.is_template:
        return 1.0
    if jp.length == 0 and cn.length == 0:
        return 1.0
    if jp.length == 0 or cn.length == 0:
        return -0.5
    if not jp.char_set and not cn.char_set:
        return 1.0

    dialogue_match = 0.2 if jp.is_dialogue == cn.is_dialogue else -0.15
    token_sim = 0.0
    if jp.char_set and cn.char_set:
        token_sim = len(jp.char_set & cn.char_set) / len(jp.char_set | cn.char_set)

    # 短句容许绝对字数差；较长句按日文长度放宽。
    diff = abs(cn.length - jp.length)
    len_penalty = 0.0 if diff <= max(8.0, 0.6 * jp.length) else -0.2
    ratio = cn.length / jp.length
    score = dialogue_match + 0.5 * token_sim + 0.3 * (1.0 - min(abs(ratio - 0.8), 1.0)) + len_penalty
    return max(min(score, 1.0), -1.0)
