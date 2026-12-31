"""Derive review workload, editable proposals, and human-readable views from the same IDs."""
from __future__ import annotations

from collections import Counter, defaultdict
from itertools import groupby
import json
from pathlib import Path

from audit_risk import large_change_delta
from proofread_packets import (
    REVIEW_HINT_FLAGS, build_review_items, diff_budget, packet_chars, reading_chars,
    require_report_target, write_new_artifacts,
)
from proofread_review import minimal_diff


def _files(items):
    return {item["seq"] for item in items} | {e["seq"] for item in items for e in item["evidence"]}


def _intervals(numbers):
    spans = []
    for n in sorted(set(numbers)):
        if spans and spans[-1][1] + 1 == n:
            spans[-1][1] = n
        else:
            spans.append([n, n])
    return spans


def _workload(run_id, items, diffs):
    files = defaultdict(list)
    endpoints = defaultdict(list)
    patterns = Counter()
    for item in items:
        files[item["file"]].append(item)
        if item["grade"] == "echo":
            for end in item["evidence"]:
                endpoints[end["cn_file"]].append(end["line"])
        else:
            patterns[minimal_diff(item["old"], item["new"])] += 1
    by_file = []
    for name, group in files.items():
        by_file.append(dict(file=name, count=len(group),
                            intervals=_intervals(i["line"] for i in group),
                            diff_lines=diff_budget(group, diffs)[0],
                            reading_chars=reading_chars(run_id, "workload", group),
                            flags=dict(Counter(f for i in group for f in sorted(set(i["flags"]))))))
    return {"files": by_file, "echo_endpoints": [
        {"file": f, "count": len(lines), "intervals": _intervals(lines)} for f, lines in endpoints.items()],
            "patterns": [
        {"old": old, "new": new, "count": n}
        for (old, new), n in patterns.most_common() if n > 1]}


def _slice_risk_stats(items):
    risk_count = sum(1 for i in items if i.get("flags"))
    flags = dict(Counter(f for i in items for f in sorted(set(i.get("flags") or ()))))
    return risk_count, flags


def _pack_slices(rows, prefix, plan_slices, root_name, diffs, *,
                 max_input_chars, max_files, max_packet_chars):
    start = 0
    while start < len(rows):
        sid = f"{prefix}-s{len(plan_slices) + 1:04d}"

        def fits(count):
            section = rows[start:start + count]
            _, _, estimate = diff_budget(section, diffs)
            return (len(_files(section)) <= max_files
                    and estimate <= 400
                    and reading_chars(root_name, sid, section) <= max_input_chars
                    and (max_packet_chars is None
                         or packet_chars(root_name, sid, section) <= max_packet_chars))

        # Bound the search by the item limit. Never label an estimated diff as measured.
        lo, hi = 0, min(150, len(rows) - start)
        while lo < hi:
            middle = (lo + hi + 1) // 2
            if fits(middle):
                lo = middle
            else:
                hi = middle - 1
        if not lo:
            raise ValueError(f"{rows[start]['item_id']} 单条超过预算，须人工核实文件与取证范围")
        remaining = len(rows) - start
        if lo < remaining < lo * 2 and _files(rows[start:start + lo + 1]) == _files(rows[start:start + lo]):
            lo = (remaining + 1) // 2
            while lo > 1 and not fits(lo):
                lo -= 1
        part = rows[start:start + lo]
        risk_count, flags = _slice_risk_stats(part)
        plan_slices.append(dict(
            slice_id=sid,
            item_ids=[i["item_id"] for i in part],
            diff_lines=diff_budget(part, diffs)[0],
            input_chars=reading_chars(root_name, sid, part),
            risk_count=risk_count,
            flags=flags,
        ))
        start += lo


def suggest_plan(report_root, *, jp_base, cn_base, max_input_chars=60000, max_files=3,
                 max_packet_chars=None, risk_pool=False, apply=False):
    """Propose contiguous, same-work slices. The Lead still checks every scene boundary."""
    root = require_report_target(report_root)
    if (root / "session.json").exists():
        raise ValueError("本轮已有冻结会话，不能重排切片")
    if min(max_input_chars, max_files) < 1 or (max_packet_chars is not None and max_packet_chars < 1):
        raise ValueError("文件数和字符预算必须为正整数")
    source = build_review_items(root, jp_base=jp_base, cn_base=cn_base)
    items = list(source.items.values())
    plan = {"slices": [], "workload": _workload(root.name, items, source.diff_lines)}
    pack_opts = dict(max_input_chars=max_input_chars, max_files=max_files, max_packet_chars=max_packet_chars)
    for work, group in groupby(items, key=lambda i: i["work"]):
        rows = list(group)
        if risk_pool:
            risk_rows = [r for r in rows if r.get("flags")]
            normal_rows = [r for r in rows if not r.get("flags")]
            if risk_rows:
                _pack_slices(risk_rows, f"risk-{work}", plan["slices"], root.name, source.diff_lines, **pack_opts)
            if normal_rows:
                _pack_slices(normal_rows, work, plan["slices"], root.name, source.diff_lines, **pack_opts)
        else:
            _pack_slices(rows, work, plan["slices"], root.name, source.diff_lines, **pack_opts)
    target = root / "plan.json"
    write_new_artifacts({target: (json.dumps(plan, ensure_ascii=False, indent=2) + "\n").encode()}, apply)
    return dict(plan, output=str(target), applied=apply)


def _cell(value):
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(
        "|", "&#124;").replace("\r", "").replace("\n", "<br>")


def _table_row(*cells):
    return "| " + " | ".join(map(_cell, cells)) + " |"


def plan_artifacts(root: Path, session: dict, slices: list[dict],
                   items_by_id: dict[str, dict] | None = None) -> dict[Path, bytes]:
    """Project the approved plan, never a preliminary proposal, into dispatch files."""
    files = {}
    lines = [f"# {session['run_id']} 切片计划", "",
             "归属与预算以冻结会话为准。调度和验收结果由主报告记录。", "",
             _table_row("切片", "ID 清单", "条数", "文件", "diff 行", "阅读字符", "存储字符", "风险", "负责人", "边界与理由"),
             "|---|---|---:|---:|---:|---:|---:|---|---|---|"]
    by_id = {part["slice_id"]: part for part in slices}
    for frozen in session["slices"]:
        sid, ids = frozen["slice_id"], frozen["item_ids"]
        part = by_id[sid]
        files[root / "slices/ids" / f"{sid}.txt"] = ("\n".join(ids) + "\n").encode()
        diff = frozen["diff_lines"]
        if items_by_id is not None:
            slice_items = [items_by_id[iid] for iid in ids if iid in items_by_id]
            risk_count, flag_map = _slice_risk_stats(slice_items)
        else:
            risk_count = part.get("risk_count", 0)
            flag_map = part.get("flags") or {}
        if risk_count and flag_map:
            detail = ", ".join(f"{k}={v}" for k, v in Counter(flag_map).most_common())
            risk_cell = f"{risk_count}（{detail}）"
        else:
            risk_cell = str(risk_count)
        lines.append(_table_row(sid, f"[清单](ids/{sid}.txt)", len(ids), frozen["file_count"],
                                diff if diff is not None else "待实测", frozen["input_chars"],
                                frozen["packet_chars"], risk_cell, part.get("agent", "待调度"),
                                part.get("reason", "待主审说明")))
    files[root / "slices/plan.md"] = ("\n".join(lines) + "\n").encode()
    return files


def render_summary(review, summary, accepted):
    """Populate only mechanically established facts, leaving semantic acceptance to the Lead."""
    session, counts = review.session, summary["counts"]
    echo = session.get("kind") == "E"
    lines = [f"# {session['run_id']} 校对复核报告", "", "状态为未完成。主审须补齐基准、任务边界及人工验收。",
             "输入见 [基线](baseline.md)、[清单](manifest.tsv)、[切片计划](slices/plan.md)。", "",
             "## 1. 基线与覆盖", "",
             ("本轮单独统计 E 呼应候选。" if echo else "本轮统计 C 片段，按有效分级计算。"),
             "　".join(f"{k}={v}" for k, v in counts.items()), ""]
    if not echo:
        works = defaultdict(list)
        for row in review.manifest.values():
            works[row["work"]].append(row)
        lines.extend([_table_row("作品", "文件数", "T", "S", "M", "明显增补", "明显删减"),
                      "|---|---:|---:|---:|---:|---:|---:|"])
        for work, rows in works.items():
            delta = [large_change_delta(r["old"], r["new"]) for r in rows if r["effective_grade"] != "spec"]
            lines.append(_table_row(work, len({r["file"] for r in rows}), len(rows), len(rows) - len(delta),
                                    len(delta), sum(x > 0 for x in delta), sum(x < 0 for x in delta)))
    lines.extend(["", _table_row("切片", "分配", "K", "R", "H", "U", "有效结果／验收状态"),
                  "|---|---:|---:|---:|---:|---:|---|"])
    for part in summary["slices"]:
        label = f"[机械有效，待主审]({part['result']})" if part["valid"] else "无有效结果"
        lines.append(_table_row(part["slice_id"], part["assigned"], *part["counts"].values(), label))
    for part in summary["slices"]:
        if meta := part.get("retry"):
            lines.append(f"\n- {part['slice_id']} 局部重审源 {meta['base']}，涉及 {', '.join(meta['item_ids'])}。"
                         + _cell(meta["reason"]))
    lines.extend(["", "## 2. 判定与依据", "",
                  _table_row("ID", "中文位置", "旧→新或候选", "日文位置及原句", "判定", "依据与建议", "最终处置"),
                  "|---|---|---|---|---|---|---|"])
    decisions_by_hint = defaultdict(list)
    for part in summary["slices"]:
        sid = part["slice_id"]
        records = accepted.get(sid, {}).get("items", [])
        for i, item in enumerate(review.packet(sid)["items"]):
            r = records[i] if records else {"decision": "未覆盖", "reason": "；".join(
                issue["message"] for issue in part["issues"])}
            if not echo:
                for flag in sorted(REVIEW_HINT_FLAGS.intersection(item["flags"])):
                    decisions_by_hint[flag, r["decision"]].append(item["item_id"])
            if r["decision"] == "保留新译":
                continue
            pos = f"{item['file']}:{item['line']}"
            if echo:
                pos = " / ".join(f"{e['cn_file']}:{e.get('cn_line', e['line'])}" for e in item["evidence"])
            lines.append(_table_row(item["item_id"], pos, item["basis"] if echo else item["old"] + " → " + item["new"],
                                    (r.get("jp_location") or "") + "\n" + (r.get("jp_quote") or ""),
                                    r["decision"], r["reason"] + "\n" + (r.get("proposed_cn") or ""), "待主审"))
    lines.extend(["", "主审补充明确否决的建议与必要保留样例。", "",
                  "## 3. 原校对已纠正的重大问题", "",
                  "候选由主审回查原文后选录，尚未确认为成果。" if summary["original_fixes"] else "本轮未确认可展示的原校对重大纠错案例。"])
    for case in summary["original_fixes"]:
        lines.append(f"- {case['item_id']}　{_cell(case['category'])}　见 {case['slice_id']} 的有效结果。")
    lines.extend(["", "## 4. 术语与呼应专项", "", "主审补充专项范围、证据与未定位出处。"])
    if echo:
        lines.append("候选生成覆盖记录　" + _cell(json.dumps(session.get("echo_coverage", {}), ensure_ascii=False)))
    else:
        lines.append("改动复核按语义项交叉统计，主审补充规范级处置、判断依据与未核验范围。")
        for (flag, decision), ids in sorted(decisions_by_hint.items()):
            lines.append(f"- [{flag}] {decision}（{len(ids)}）　{'、'.join(ids)}")
    for sid, data in accepted.items():
        for d in data["discoveries"]:
            lines.append(f"- {sid}　" + _cell(" / ".join(d[k] for k in ("location", "issue", "needed_context"))))
    lines.extend(["", "## 5. 落地与验证", "", "主审据实补充修正位置、验收轮、门禁、同步、提交及保留限制。"])
    return "\n".join(lines) + "\n"
