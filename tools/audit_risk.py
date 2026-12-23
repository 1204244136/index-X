#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""译文改动风险与规范启发式诊断工具（原子模块）。

职责：
  输入 (old_text, new_text, jp_text)，通过启发式规则与规范条款检测潜在语义风险、
  事实层错误（否定颠倒、数字变动、反问反转）、未简化新字体、受控术语回退以及排版门禁违规。

用法：
    # 作为 CLI：
    python tools/audit_risk.py --old "..." --new "..." --jp "..."

    # 作为 Python 模块：
    from audit_risk import audit_risk_flags, audit_risk_details
    flags = audit_risk_flags(old, new, jp)
"""
from __future__ import annotations

import argparse
import json
import re
import sys

if __package__:
    from .check_term_anchors import ANCHOR_CONTEXT_EXCEPTIONS, CJK_FORM, form_list
    from .check_translation_table import fold_ascii, load_rulings
    from .cli_output import configure_output
    from .text_norm import BOLD_RULE_ID, split_bold_punct
    from .xhtml_text import strip_rt_and_tags as strip_html
else:
    from check_term_anchors import ANCHOR_CONTEXT_EXCEPTIONS, CJK_FORM, form_list
    from check_translation_table import fold_ascii, load_rulings
    from cli_output import configure_output
    from text_norm import BOLD_RULE_ID, split_bold_punct
    from xhtml_text import strip_rt_and_tags as strip_html

# 常见日文新字体 / 异体字（简体中文成书应转化为规范简化字）
JP_SHINJITAI = {
    '浜': '滨', '沢': '泽', '黒': '黑', '広': '广', '単': '单', '気': '气',
    '竜': '龙', '滝': '泷', '覚': '觉', '証': '证', '転': '转', '撃': '击',
    '弾': '弹', '権': '权', '辺': '边', '桜': '樱', '渋': '涩', '変': '变',
    '剤': '剂', '済': '济', '歳': '岁', '覇': '霸', '絵': '绘', '続': '续',
    '練': '练', '総': '总', '窓': '窗', '観': '观', '辭': '辞', '読': '读',
    '説': '说', '語': '语', '誰': '谁', '調': '调', '談': '谈', '許': '许',
    '認': '认', '訳': '译', '論': '论', '計': '计', '記': '记', '訪': '访',
    '設': '设', '試': '试', '話': '话', '誠': '诚'
}

# 常见受控术语规则 (正则, 规范词, 风险描述)。
# 条目须在《译名裁定总表》有可核对的落点，并在此注明来源。
CONTROLLED_TERMS = [
    # 裁定表 §5「袴少女」系列：本卷既有写法自洽，不另拟
    (r"和服裤裙", "袴之少女", "应统一为「袴之少女」专称（裁定表 §5）"),
    # 裁定表 §5：オペレーションネーム・ハンドカフス／ハンドカフス（按语境）
    (r"行动代号[·・]手铐|代号[·・]手铐", "手铐行动", "应统一使用已裁定术语「手铐行动」（裁定表 §5）"),
]

_RULING_ALT_FORM_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9\-]+")
_GENERIC_SINGLE_CHARS = frozenset("我你他她它们的了是在有不侧")
_DIALOGUE_QUOTE_RE = re.compile(r"[「『]")
_ANCHOR_CONTENT_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fffA-Za-z0-9]")


def load_ruling_anchor_rules(path: str) -> list[dict]:
    """从《译名裁定总表》生成用于改动回退检测的锚点规则。

    覆盖 §5／§6 全表（不限于 `机检=是` 或标注「成品旧译」的条目），仅在改动前后的
    对比中检出「裁定写法消失」或「新译引入长度≥2的否决写法」；按日文锚点长度降序排序。
    """
    from pathlib import Path

    p = Path(path)
    if not p.is_file():
        return []
    merged: dict[str, dict] = {}
    for slot in load_rulings(p).values():
        rows = slot.get("rows") or []
        if not rows:
            continue
        accepted: list[str] = []
        rejected: list[str] = []
        for row in rows:
            for form in row.get("forms") or []:
                if (1 <= len(form) <= 12 and CJK_FORM.match(form)
                        and form not in _GENERIC_SINGLE_CHARS and form not in accepted):
                    accepted.append(form)
            for form in form_list(row.get("alt_raw") or ""):
                if form not in rejected:
                    rejected.append(form)
        rejected = [f for f in rejected if f not in accepted]
        if not accepted and not rejected:
            continue
        slot_human_only = all(bool(row.get("human_only")) for row in rows)
        for anc in dict.fromkeys(slot.get("ori_raw") or []):
            anc_plain = fold_ascii(strip_html(anc).strip())
            if (not anc_plain or anc_plain.startswith("—")
                    or "××" in anc_plain or "〜" in anc_plain
                    or not _ANCHOR_CONTENT_RE.search(anc_plain)):
                continue
            entry = merged.get(anc_plain)
            if entry is None:
                merged[anc_plain] = {
                    "anchor": anc_plain,
                    "accepted": list(accepted),
                    "rejected": list(rejected),
                    "human_only": slot_human_only,
                    "single_char": len(anc_plain) == 1,
                    "exception": ANCHOR_CONTEXT_EXCEPTIONS.get(anc_plain),
                }
            else:
                for form in accepted:
                    if form not in entry["accepted"]:
                        entry["accepted"].append(form)
                for form in rejected:
                    if form not in entry["rejected"]:
                        entry["rejected"].append(form)
                entry["rejected"] = [f for f in entry["rejected"] if f not in entry["accepted"]]
                entry["human_only"] = entry["human_only"] and slot_human_only
    return sorted(merged.values(), key=lambda r: len(r["anchor"]), reverse=True)


def load_ruling_terms(path: str) -> list[tuple[str, str, str]]:
    """从《译名裁定总表》生成受控术语提示（只取标注「成品旧译」或「成品旧写法」的条目）。

    只对**确证在成品里出现过**的旧译生成规则——把全表候选列都变成提示会让噪声淹没
    真信号。按表头定位「裁定」「被否决或并存的候选」「备注／理由」列，兼容六列表（含角色列）
    与将「成品旧译／成品旧写法」记在备注列的结构；只保留 clean 短词形式，排除散文与词干片段。
    """
    from pathlib import Path

    p = Path(path)
    if not p.is_file():
        return []
    out: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    header: list[str] | None = None
    for raw_line in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if line.startswith("#") or not line.startswith("|"):
            header = None
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if len(cells) != len(header) or set("".join(cells)) <= set("-: "):
            continue
        ruling_idx = next((i for i, h in enumerate(header) if h in ("裁定", "裁定标准形")), None)
        alt_idx = next((i for i, h in enumerate(header) if h == "被否决或并存的候选"), None)
        note_idx = next((i for i, h in enumerate(header) if h in ("备注", "理由")), None)
        if ruling_idx is None or alt_idx is None:
            continue
        alt = cells[alt_idx]
        note = cells[note_idx] if note_idx is not None else ""
        if not any(tag in alt or tag in note for tag in ("成品旧译", "成品旧写法")):
            continue
        ruling = cells[ruling_idx].split("；", 1)[0].replace("**", "").replace("`", "").strip()
        if not ruling:
            continue
        for clause in alt.split("；"):
            clause = clause.strip()
            if not clause or any(hint in clause for hint in ("并存", "照搬", "同形旁词", "不属本", "保留")):
                continue
            for part in re.split(r"[／/]", clause):
                # 裁定表允许以「全称·简称」记并存旧译（如 `赛德魔法·塞德`），故沿 `·` 截断取完整首形。
                form = re.split(r"[（(·]", part, maxsplit=1)[0]
                form = form.replace("**", "").replace("`", "").strip()
                if not (2 <= len(form) <= 12 and _RULING_ALT_FORM_RE.fullmatch(form)):
                    continue
                key = (form, ruling)
                if key in seen:
                    continue
                seen.add(key)
                out.append((re.escape(form), ruling, f"裁定表登记的成品旧译「{form}」应作「{ruling}」"))
    return out

NEG_WORDS_CN = re.compile(r"(不|没|未|别|非|无|莫)")
NEG_MARKERS_JP = re.compile(r"(ない|なかった|ず|ぬ|ません|まい|なく|わけではない|とは限らない|否定)")
JP_QUESTION = re.compile(r"(か|のか|だろうか|のかっ|じゃないか|かしら)[。？！\?]*$")


LARGE_CHANGE_CHARS = 5


def large_change_delta(old: str, new: str) -> int:
    """返回纯文本明显增删的有符号字数差，未达阈值时返回 0。"""
    delta = len(new) - len(old)
    return delta if abs(delta) >= LARGE_CHANGE_CHARS else 0


def audit_risk_flags(old: str, new: str, jp: str = "", *,
                     old_markup: str | None = None,
                     new_markup: str | None = None,
                     extra_terms: list[tuple[str, str, str]] | None = None,
                     ruling_anchors: list[dict] | None = None) -> list[str]:
    """返回改动命中风险标记的保序去重短标签列表（如 ['negation', 'number']）。

    `extra_terms` 与 `ruling_anchors` 同 `audit_risk_details`，供复核入口把裁定表
    登记的旧译与全表锚点回退一并纳入风险标记。
    """
    details = audit_risk_details(
        old, new, jp,
        old_markup=old_markup,
        new_markup=new_markup,
        extra_terms=extra_terms,
        ruling_anchors=ruling_anchors,
    )
    return list(dict.fromkeys(d["flag"] for d in details))


def audit_risk_details(old: str, new: str, jp: str = "",
                       extra_terms: list[tuple[str, str, str]] | None = None, *,
                       old_markup: str | None = None,
                       new_markup: str | None = None,
                       ruling_anchors: list[dict] | None = None) -> list[dict]:
    """返回改动命中的所有风险详情列表。

    传入独立的 `new_markup` 时，old/new 是已提取的报告纯文本，只有排版检查读取原始标签；
    `old_markup`／`new_markup` 用于剥除注音后得到 `ruling_regress` 与受控词比对所需的纯基文。
    `extra_terms` 追加受控术语规则（格式同 `CONTROLLED_TERMS`），`ruling_anchors` 追加
    `load_ruling_anchor_rules()` 生成的全表回退检测规则。
    """
    old_p, new_p = (strip_html(old), strip_html(new)) if new_markup is None else (old, new)
    old_base = re.sub(r"\s+", "", strip_html(old_markup) if old_markup is not None else old_p)
    new_base = re.sub(r"\s+", "", strip_html(new_markup) if new_markup is not None else new_p)
    jp_p = strip_html(jp)

    risks = []

    # 1. 否定词翻转
    has_neg_old = bool(NEG_WORDS_CN.search(old_p))
    has_neg_new = bool(NEG_WORDS_CN.search(new_p))
    has_neg_jp = bool(NEG_MARKERS_JP.search(jp_p)) if jp_p else None
    if has_neg_old != has_neg_new:
        risks.append({
            "flag": "negation",
            "desc": f"否定状态改变 (旧:{has_neg_old} -> 新:{has_neg_new}, 日文否定:{has_neg_jp})"
        })

    # 2. 数字变动
    nums_old = set(re.findall(r"\d+", old_p))
    nums_new = set(re.findall(r"\d+", new_p))
    if nums_old != nums_new:
        risks.append({
            "flag": "number",
            "desc": f"阿拉伯数字变化 (旧:{sorted(nums_old)} -> 新:{sorted(nums_new)})"
        })

    # 3. 疑问/反问语气变更
    q_old = "？" in old_p or "?" in old_p
    q_new = "？" in new_p or "?" in new_p
    if q_old != q_new:
        q_jp = bool(JP_QUESTION.search(jp_p)) if jp_p else None
        risks.append({
            "flag": "question",
            "desc": f"疑问标点变化 (旧问号:{q_old} -> 新问号:{q_new}, 日文句尾疑问:{q_jp})"
        })

    # 4. 未简化日文新字体汉字残留
    found_kanji = [jk for jk in JP_SHINJITAI if jk in new_p]
    if found_kanji:
        risks.append({
            "flag": "kanji",
            "desc": f"检测到未简化日文汉字: {found_kanji}"
        })

    # 5. 加粗内含标点（违反健康门禁 [bold-punct]，复用 text_norm.split_bold_punct 统一口径）
    _, bold_hits = split_bold_punct(new if new_markup is None else new_markup)
    if any(rid == BOLD_RULE_ID for rid, *_ in bold_hits):
        risks.append({
            "flag": "bold_punct",
            "desc": "<b> 加粗标签内包含标点符号，违反 [bold-punct] 规范"
        })

    # 6. 对话引号嵌套层级错误（外层「」内部使用「」而不是『』）
    # 启发式：匹配「...「...」...」型同级嵌套
    if re.search(r"「[^」]*「[^」]+」[^」]*」", new_p):
        risks.append({
            "flag": "quote_nest",
            "desc": "对话「」内部同级嵌套了「」，应使用二级引号『』"
        })

    # 7. 受控术语与已知误改模式（在剥注音与标签的紧缩纯基文上匹配，避免属性或注音干扰）
    for pat, standard, note in list(CONTROLLED_TERMS) + list(extra_terms or []):
        if re.search(pat, new_base):
            risks.append({
                "flag": "controlled_term",
                "desc": f"命中受控词规则 [{pat}]，规范应为 [{standard}] ({note})"
            })

    # 7.5 裁定锚点回退（覆盖全表：旧译裁定写法消失，或新译引入长度≥2的否决写法）
    if jp_p and ruling_anchors:
        jp_folded = fold_ascii(jp_p)
        remaining = jp_folded
        for rule in ruling_anchors:
            anchor = rule["anchor"]
            match_anchor = fold_ascii(anchor)
            if match_anchor not in remaining:
                continue
            remaining = remaining.replace(match_anchor, "\u3000" * len(match_anchor))
            if rule["exception"] is not None and rule["exception"].search(jp_folded):
                continue
            if rule["single_char"] and not _DIALOGUE_QUOTE_RE.search(jp_p):
                continue
            accepted = rule["accepted"]
            old_has_acc = any(f in old_base for f in accepted)
            new_has_acc = any(f in new_base for f in accepted)
            if old_has_acc and not new_has_acc:
                risks.append({
                    "flag": "ruling_regress",
                    "desc": f"日文含锚点「{anchor}」，旧译含裁定写法但在新译中消失（应作：{'／'.join(accepted)}）"
                })
            elif not rule["human_only"] and not new_has_acc:
                introduced = [
                    f for f in rule["rejected"]
                    if len(f) >= 2 and f in new_base and f not in old_base
                ]
                if introduced:
                    risks.append({
                        "flag": "ruling_regress",
                        "desc": (
                            f"日文含锚点「{anchor}」，新译引入否决写法「{'／'.join(introduced)}」"
                            f"（应作：{'／'.join(accepted)}）"
                        )
                    })

    # 8. 明显实义删减与增补（排除规范标签）
    d_len = large_change_delta(old_p, new_p)
    if d_len < 0:
        risks.append({
            "flag": "del_large",
            "desc": f"明显删减: 减少 {abs(d_len)} 字（漏译高发区）"
        })
    elif d_len > 0:
        risks.append({
            "flag": "add_large",
            "desc": f"明显增补: 增加 {d_len} 字（脑补高发区）"
        })

    return risks


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="对单处译文改动进行语义与规范风险诊断")
    parser.add_argument("--old", required=True, help="旧译文（支持带 HTML）")
    parser.add_argument("--new", required=True, help="新译文（支持带 HTML）")
    parser.add_argument("--jp", default="", help="对应日文原文行（可选）")
    parser.add_argument("--rulings", default="docs/translation-name-rulings.md",
                        help="《译名裁定总表》路径，用于追加「成品旧译」受控术语（默认仓库内路径）")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    args = parser.parse_args(argv)

    risks = audit_risk_details(
        args.old,
        args.new,
        args.jp,
        extra_terms=load_ruling_terms(args.rulings),
        ruling_anchors=load_ruling_anchor_rules(args.rulings),
    )
    if args.json:
        print(json.dumps(risks, ensure_ascii=False, indent=2))
    else:
        if not risks:
            print("未检出明显语义或排版风险。")
        else:
            print(f"检出 {len(risks)} 项潜在风险:")
            for r in risks:
                print(f"  [{r['flag']}] {r['desc']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
