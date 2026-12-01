"""Verify vertical punctuation in the Photoshop fixture using EngineData and ink gaps."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import AUDIT_DIR  # noqa: E402
from lib.psd_binary import parse_psd_detailed  # noqa: E402
from lib.rules import vert_mark_nudge_for  # noqa: E402
from ocr_audit import _extract_vertical_col_blobs  # noqa: E402


def _char_tracking(runs: list[dict], idx: int) -> tuple[float, float]:
    for r in runs:
        if r["from"] <= idx < r["to"]:
            return float(r["tracking"] or 0.0), float(r["tsume"] or 0.0)
    return 0.0, 0.0


def _check_s3_comma(diff: np.ndarray, by_name: dict[str, dict]) -> bool:
    print("=== S3 竖排逗号前后墨迹间隙实测 ===")
    cases = {
        "han": ("了，剩", (125, -125), (9, 10), (16, 16)),
        "latin": ("Ｃ，抱", (125, -125), (11, 10), (19, 17)),
        "tail": ("啦，", (200, 0), (12,), (20,)),
        "after_quote": ("」，愿", (0, -200), (14, 6), (22, 11)),
        "before_quote": ("字，「", (200, -200), (12, 15), (20, 27)),
    }
    results = []
    for case, (text, tracking, gaps35, gaps60) in cases.items():
        for size, expected in ((35, gaps35), (60, gaps60)):
            layer = by_name.get(f"matrix_s3_comma_{size}_{case}")
            gaps = ()
            actual_tracking = ()
            if layer:
                left, top, right, bottom = layer["bounds"]
                rows = (diff[top:bottom, left:right] > 127).any(axis=1)
                edges = np.flatnonzero(np.diff(rows, prepend=False, append=False))
                gaps = tuple(int(start - end) for end, start in zip(edges[1::2], edges[2::2]))
                actual_tracking = tuple(_char_tracking(layer["runs"], i)[0] for i in range(2))
            ok = (
                actual_tracking == tracking
                and len(gaps) == len(expected)
                and all(abs(gap - target) <= 2 for gap, target in zip(gaps, expected))
            )
            results.append(ok)
            ink = "/".join(map(str, gaps)) if gaps else "未测得"
            print(f"  [{'PASS' if ok else 'FAIL'}] {size}px {text} | 间隙={ink} px | 字距={actual_tracking}")
    return all(results)


def _ink_runs(occupied: np.ndarray) -> list[tuple[int, int]]:
    starts = np.flatnonzero(np.diff(occupied, prepend=False, append=False))
    return list(zip(starts[::2], starts[1::2]))


def _merge_runs(runs: list[tuple[int, int]], max_gap: int = 1) -> list[tuple[int, int]]:
    if not runs:
        return []
    merged = [runs[0]]
    for left, right in runs[1:]:
        prev_left, prev_right = merged[-1]
        if left - prev_right <= max_gap:
            merged[-1] = (prev_left, right)
        else:
            merged.append((left, right))
    return merged


def _s3_tcy_main_stroke_gaps(
    diff: np.ndarray, layer: dict, size: int, expected: int
) -> list[int] | None:
    left, top, right, bottom = layer["bounds"]
    ink = diff[top:bottom, left:right] > 127
    # At this font's scale the main strokes are about 0.54 em tall. Exclude
    # the short dots and the taller CJK glyphs that bound each fixture.
    body_bands = [
        (y0, y1) for y0, y1 in _ink_runs(ink.any(axis=1))
        if 0.35 * size <= y1 - y0 <= 0.70 * size
    ]
    if len(body_bands) != expected:
        return None
    gaps = []
    for y0, y1 in body_bands:
        bodies = _merge_runs(_ink_runs(ink[y0:y1].any(axis=0)), max_gap=1)
        if len(bodies) != 2:
            return None
        gaps.append(int(bodies[1][0] - bodies[0][1]))
    return gaps


def _check_s3_tcy(diff: np.ndarray, by_name: dict[str, dict]) -> bool:
    print("=== S3 竖中横主笔画间隙实测 ===")
    cases = {
        "qe": ["？！"], "eq": ["！？"], "ee": ["！！"], "qq": ["？？"],
        "stack": ["？？", "？！", "！！"],
    }
    results = []
    for size in (35, 60):
        for name, pairs in cases.items():
            layer = by_name.get(f"matrix_s3_tcy_{size}px_{name}")
            gaps = _s3_tcy_main_stroke_gaps(diff, layer, size, len(pairs)) if layer else None
            ok = gaps is not None and all(0.075 <= gap / size <= 0.22 for gap in gaps)
            results.append(ok)
            values = " / ".join(f"{gap}px（{gap / size:.3f} em）" for gap in gaps) if gaps else "未能分辨主笔画"
            print(f"  [{'PASS' if ok else 'FAIL'}] {size}px {' / '.join(pairs)} | 横向间隙={values}")
    return all(results)


def main() -> int:
    psd_p = AUDIT_DIR / "vert_punct_matrix.psd"
    jpg_p = AUDIT_DIR / "vert_punct_matrix.jpg"
    if not psd_p.is_file() or not jpg_p.is_file():
        print(f"ERROR: Missing fixture outputs under {AUDIT_DIR}. Run render_vert_punct_matrix.jsx in Photoshop first.")
        return 1

    psd = parse_psd_detailed(psd_p)
    by_name = {L["name"]: L for L in psd["layers"] if L["is_text"] and L["visible"]}
    im = np.asarray(Image.open(jpg_p).convert("RGB"))
    bg = np.full_like(im, 255)
    diff = np.max(np.abs(im.astype(np.int16) - bg.astype(np.int16)), axis=2)

    ly1 = by_name["matrix_trk0"]
    ly2 = by_name["matrix_trk_neg40"]
    ly_sh = by_name["matrix_sh_vert"]
    ly_h = by_name["matrix_tt_horiz"]
    ly_fz = by_name["matrix_fzfw_vert"]
    ly_fzh = by_name["matrix_fzfw_horiz"]
    ly_sh_ak = by_name["matrix_sh_autokern"]
    ly_sh_b = by_name["matrix_sh_bold_vert"]

    l, t, r, b = ly1["bounds"]
    cols1 = _extract_vertical_col_blobs(diff, max(0, l - 2), max(0, t - 2), min(im.shape[1], r + 2), min(im.shape[0], b + 2), 65)
    l2, t2, r2, b2 = ly2["bounds"]
    cols2 = _extract_vertical_col_blobs(diff, max(0, l2 - 2), max(0, t2 - 2), min(im.shape[1], r2 + 2), min(im.shape[0], b2 + 2), 65)
    ls, ts, rs, bs = ly_sh["bounds"]
    cols_sh = _extract_vertical_col_blobs(diff, max(0, ls - 2), max(0, ts - 2), min(im.shape[1], rs + 2), min(im.shape[0], bs + 2), 65)
    lf, tf, rf, bf = ly_fz["bounds"]
    cols_fz = _extract_vertical_col_blobs(diff, max(0, lf - 2), max(0, tf - 2), min(im.shape[1], rf + 2), min(im.shape[0], bf + 2), 65)

    lines1 = ly1["text"].split("\r")
    assert len(cols1) == len(lines1), f"matrix_trk0 cols={len(cols1)} != lines={len(lines1)}"
    assert len(cols2) == 1, f"matrix_trk_neg40 cols={len(cols2)} != 1"

    def gap_between(blobs: list[tuple[int, int, int]], idx_a: int, idx_b: int) -> int:
        return blobs[idx_b][0] - blobs[idx_a][1] - 1

    # Column-by-column empirical ink gaps + binary EngineData checks
    rows: list[tuple[str, int, int | None, float, float, bool]] = []

    # Col 1: 泣， (line-end comma)
    off1 = lines1[0].index("，")
    p_t, s_t = _char_tracking(ly1["runs"], off1 - 1)[0], _char_tracking(ly1["runs"], off1)[0]
    g1 = gap_between(cols1[0], -2, -1)
    ok1 = (5 <= g1 <= 11) and abs(p_t - 200) < 5 and abs(s_t) < 5
    rows.append(("C1 行尾逗号 泣，", g1, None, p_t, s_t, ok1))

    # Col 2: 为。 (line-end period)
    base2 = len(lines1[0]) + 1
    off2 = base2 + lines1[1].index("。")
    p_t, s_t = _char_tracking(ly1["runs"], off2 - 1)[0], _char_tracking(ly1["runs"], off2)[0]
    g2 = gap_between(cols1[1], -2, -1)
    ok2 = (5 <= g2 <= 11) and abs(p_t - 150) < 5 and abs(s_t) < 5
    rows.append(("C2 行尾句号 为。", g2, None, p_t, s_t, ok2))

    # Col 3: 此， (mid-line), 东、西 (mid-line dunhao) & 好。 (line-end)
    base3 = base2 + len(lines1[1]) + 1
    off3_c = base3 + lines1[2].index("，")
    off3_d = base3 + lines1[2].index("、")
    off3_e = base3 + lines1[2].rindex("。")
    # In C3 `　既然如此，东、西，都好。`:
    # blobs: 0='既',1='然',2='如',3='此',4='，',5='东',6='、',7='西',8='，',9='都',10='好',11='。'
    pc_t, sc_t = _char_tracking(ly1["runs"], off3_c - 1)[0], _char_tracking(ly1["runs"], off3_c)[0]
    pd_t, sd_t = _char_tracking(ly1["runs"], off3_d - 1)[0], _char_tracking(ly1["runs"], off3_d)[0]
    pe_t, se_t = _char_tracking(ly1["runs"], off3_e - 1)[0], _char_tracking(ly1["runs"], off3_e)[0]
    g3_mid = gap_between(cols1[2], 3, 4)       # 此 -> ，
    g3_dun_pre = gap_between(cols1[2], 5, 6)   # 东 -> 、
    g3_dun_post = gap_between(cols1[2], 6, 7)  # 、 -> 西
    g3_end = gap_between(cols1[2], -2, -1)     # 好 -> 。
    ok3m = (5 <= g3_mid <= 11) and abs(pc_t - 200) < 5 and abs(sc_t + 200) < 5
    ok3d = (5 <= g3_dun_pre <= 9) and (7 <= g3_dun_post <= 11) and (g3_dun_pre <= g3_dun_post) and abs(pd_t - 120) < 5 and abs(sd_t + 120) < 5
    ok3e = (5 <= g3_end <= 11) and abs(pe_t - 150) < 5 and abs(se_t) < 5
    rows.append(("C3 行中逗号 此，", g3_mid, None, pc_t, sc_t, ok3m))
    rows.append(("C3 行中顿号 东、西", g3_dun_pre, g3_dun_post, pd_t, sd_t, ok3d))
    rows.append(("C3 行尾句号 好。", g3_end, None, pe_t, se_t, ok3e))

    # Col 4: 了。」 (before closing quote)
    base4 = base3 + len(lines1[2]) + 1
    off4 = base4 + lines1[3].index("。")
    p_t, s_t = _char_tracking(ly1["runs"], off4 - 1)[0], _char_tracking(ly1["runs"], off4)[0]
    g4_pre = gap_between(cols1[3], -3, -2)
    g4_post = gap_between(cols1[3], -2, -1)
    ok4 = (5 <= g4_pre <= 11) and (6 <= g4_post <= 13) and abs(p_t - 150) < 5 and abs(s_t + 150) < 5
    rows.append(("C4 引号前 了。」", g4_pre, g4_post, p_t, s_t, ok4))

    # Col 5: 』。」 (after closing quote)
    base5 = base4 + len(lines1[3]) + 1
    off5 = base5 + lines1[4].index("。")
    p_t, s_t = _char_tracking(ly1["runs"], off5 - 1)[0], _char_tracking(ly1["runs"], off5)[0]
    g5_pre = gap_between(cols1[4], -3, -2)
    g5_post = gap_between(cols1[4], -2, -1)
    ok5 = (10 <= g5_pre <= 14) and (8 <= g5_post <= 13) and abs(p_t) < 5 and abs(s_t + 150) < 5
    rows.append(("C5 闭引号后 』。」", g5_pre, g5_post, p_t, s_t, ok5))

    # Col 6: 』， (after closing quote at line-end)
    base6 = base5 + len(lines1[4]) + 1
    off6 = base6 + lines1[5].index("，")
    p_t, s_t = _char_tracking(ly1["runs"], off6 - 1)[0], _char_tracking(ly1["runs"], off6)[0]
    g6_pre = gap_between(cols1[5], -2, -1)
    ok6 = (9 <= g6_pre <= 15) and abs(p_t) < 5 and abs(s_t) < 5
    rows.append(("C6 闭引号行尾 』，", g6_pre, None, p_t, s_t, ok6))

    # Col 7: g。」 (backtracked after rotated ASCII word)
    base7 = base6 + len(lines1[5]) + 1
    off7 = base7 + lines1[6].index("。")
    p_t, s_t = _char_tracking(ly1["runs"], off7 - 1)[0], _char_tracking(ly1["runs"], off7)[0]
    g7_pre = gap_between(cols1[6], -3, -2)
    g7_post = gap_between(cols1[6], -2, -1)
    ok7 = (5 <= g7_pre <= 11) and (6 <= g7_post <= 13) and abs(p_t - 150) < 5 and abs(s_t + 150) < 5
    rows.append(("C7 英文词后 g。」", g7_pre, g7_post, p_t, s_t, ok7))

    # Layer 2: base tracking -40 + line-end comma
    off_l2 = ly2["text"].index("，")
    p_t2, s_t2 = _char_tracking(ly2["runs"], off_l2 - 1)[0], _char_tracking(ly2["runs"], off_l2)[0]
    g_l2 = gap_between(cols2[0], -2, -1)
    ok8 = (5 <= g_l2 <= 11) and abs(p_t2 - 160) < 5 and abs(s_t2 + 40) < 5
    rows.append(("L2 负字距-40 了，", g_l2, None, p_t2, s_t2, ok8))

    spread_core = max(g1, g2, g3_mid, g3_dun_pre, g3_end, g4_pre) - min(g1, g2, g3_mid, g3_dun_pre, g3_end, g4_pre)

    # Hanging-indent alignment checks (|top_hang - top_first_cjk| <= 1px, or |left_hang - left_first_cjk| <= 1px)
    # Note: cols1 is right-to-left: cols1[0] = C1 (`「明...`), cols1[1] = C2 (`　依...`), cols1[2] = C3 (`　既...`), cols1[5] = C6 (`　相...`)
    # First blob in cols1[0] is '「', second blob is '明'! First blob in cols1[1], cols1[2], cols1[5] is '依', '既', '相'!
    y_ming = cols1[0][1][0]
    y_yi = cols1[1][0][0]
    y_ji = cols1[2][0][0]
    y_xiang = cols1[5][0][0]
    off_sp_c2 = base2 + lines1[1].index("\u3000")
    sp_c2_font = next((rn["font"] for rn in ly1["runs"] if rn["from"] <= off_sp_c2 < rn["to"]), "")
    hang_tt_v_delta = max(abs(y_yi - y_ming), abs(y_ji - y_ming), abs(y_xiang - y_ming))
    ok_hang_tt_v = (hang_tt_v_delta <= 1) and (sp_c2_font not in ("SimHei", "AdobeHeitiStd-Regular", ""))

    # matrix_sh_vert: SourceHanSansCN-Medium vertical hanging indent & line-end low puncts
    assert len(cols_sh) == 2, f"matrix_sh_vert cols={len(cols_sh)} != 2"
    y_sh_ming = cols_sh[0][1][0]
    y_sh_yi = cols_sh[1][0][0]
    hang_sh_v_delta = abs(y_sh_yi - y_sh_ming)
    ok_hang_sh_v = hang_sh_v_delta <= 1

    sh_lines = ly_sh["text"].split("\r")
    off_sh_c = sh_lines[0].index("，")
    sh_c_pt, sh_c_st = _char_tracking(ly_sh["runs"], off_sh_c - 1)[0], _char_tracking(ly_sh["runs"], off_sh_c)[0]
    g_sh_c = gap_between(cols_sh[0], -2, -1)
    exp_sh_m_com = vert_mark_nudge_for("SourceHanSansCN-Medium", "，")
    ok_sh_m_com = (5 <= g_sh_c <= 11) and abs(sh_c_pt - exp_sh_m_com["prev"]) <= 5 and abs(sh_c_st) <= 5

    off_sh_d = len(sh_lines[0]) + 1 + sh_lines[1].index("。")
    sh_d_pt, sh_d_st = _char_tracking(ly_sh["runs"], off_sh_d - 1)[0], _char_tracking(ly_sh["runs"], off_sh_d)[0]
    g_sh_d = gap_between(cols_sh[1], -2, -1)
    exp_sh_m_dot = vert_mark_nudge_for("SourceHanSansCN-Medium", "。")
    ok_sh_m_dot = (5 <= g_sh_d <= 11) and abs(sh_d_pt - exp_sh_m_dot["prev"]) <= 5 and abs(sh_d_st) <= 5

    # matrix_tt_horiz: TTMingSongJ horizontal natural spacing (no mojiZume / negative tracking) + safe \u3000 fallback
    htxt = ly_h["text"]
    h_punct_bad = []
    for idx_h, ch_h in enumerate(htxt):
        if ch_h in ("「", "」", "『", "』", "。", "，", "、", "：", "；", "？", "！"):
            tk_h, tz_h = _char_tracking(ly_h["runs"], idx_h)
            if abs(tk_h) > 5 or tz_h > 0.05:
                h_punct_bad.append(f"{ch_h}(trk={tk_h},z={tz_h})")
    h_sp_idx = htxt.index("\u3000")
    h_sp_run = next((rn for rn in ly_h["runs"] if rn["from"] <= h_sp_idx < rn["to"]), {})
    h_sp_font = h_sp_run.get("font", "")
    h_sp_trk = float(h_sp_run.get("tracking") or 0.0)
    h_sp_tz = float(h_sp_run.get("tsume") or 0.0)
    ok_horiz_tt_nat = (
        not h_punct_bad
        and h_sp_font not in ("SimHei", "AdobeHeitiStd-Regular", "")
        and abs(h_sp_trk) <= 5
        and h_sp_tz <= 0.05
    )

    # matrix_fzfw_vert: FZFW-ZhuZiMinchoS-H--GB1-0 vertical punct + hanging indent (-310)
    assert len(cols_fz) == 2, f"matrix_fzfw_vert cols={len(cols_fz)} != 2"
    fz_lines = ly_fz["text"].split("\r")
    fz_hang_idx = len(fz_lines[0]) + 1 + fz_lines[1].index("\u3000")
    fz_hang_trk = _char_tracking(ly_fz["runs"], fz_hang_idx)[0]
    y_fz_ni = cols_fz[0][1][0]
    y_fz_fan = cols_fz[1][0][0]
    hang_fz_v_delta = abs(y_fz_fan - y_fz_ni)

    fz_com_idx = fz_lines[0].index("，")
    fz_com_pt, _ = _char_tracking(ly_fz["runs"], fz_com_idx - 1)
    g_fz_com = gap_between(cols_fz[0], -2, -1)

    fz_dot_idx = len(fz_lines[0]) + 1 + fz_lines[1].index("。")
    fz_dot_pt, _ = _char_tracking(ly_fz["runs"], fz_dot_idx - 1)
    fz_dot_st, _ = _char_tracking(ly_fz["runs"], fz_dot_idx)
    g_fz_dot_pre = gap_between(cols_fz[1], -3, -2)
    g_fz_dot_post = gap_between(cols_fz[1], -2, -1)

    fz_q_idx = fz_lines[0].index("？")
    fz_q_run = next((rn for rn in ly_fz["runs"] if rn["from"] <= fz_q_idx < rn["to"]), {})
    fz_q_bs_ratio = (float(fz_q_run.get("baseline_shift") or 0.0) / float(fz_q_run.get("font_size") or 35.0))
    # Measure col-0 ("「你干脆坐下吧？这是店里推荐的，") CJK horizontal centerline vs ？ dot center
    fz_sub = diff[max(0, tf - 2):min(im.shape[0], bf + 2), max(0, lf - 2):min(im.shape[1], rf + 2)] > 65
    fz_xs_all = np.where(fz_sub.sum(axis=0) > 0)[0]
    fz_col_groups = [g for g in np.split(fz_xs_all, np.where(np.diff(fz_xs_all) >= 4)[0] + 1) if len(g) >= 5][::-1]
    c0_x0 = int(fz_col_groups[0][0]) + max(0, lf - 2)
    c0_x1 = int(fz_col_groups[0][-1]) + 1 + max(0, lf - 2)
    c0_cjk_cxs = []
    q_dot_cx = None
    for bi, (by0, by1, bh) in enumerate(cols_fz[0]):
        bxs = np.where((diff[by0:by1 + 1, c0_x0:c0_x1] > 65).any(axis=0))[0] + c0_x0
        if len(bxs) == 0:
            continue
        bcx = 0.5 * (float(bxs.min()) + float(bxs.max()))
        if 25 <= bh <= 38:
            c0_cjk_cxs.append(bcx)
        elif 4 <= bh <= 10 and 0 < bi < len(cols_fz[0]) - 2 and 15 <= cols_fz[0][bi - 1][2] <= 24:
            q_dot_cx = bcx
    c0_cjk_med = float(np.median(c0_cjk_cxs)) if c0_cjk_cxs else 0.0
    fz_q_dx = (q_dot_cx - c0_cjk_med) if (q_dot_cx is not None and c0_cjk_cxs) else 999.0

    # Check single ？ vertical nudge on col 0 ("吧？这")
    fz_q_pt, fz_q_st = _char_tracking(ly_fz["runs"], fz_q_idx - 1)[0], _char_tracking(ly_fz["runs"], fz_q_idx)[0]
    g_fz_q_pre, g_fz_q_post = -1, -1
    for bi in range(1, len(cols_fz[0]) - 2):
        b_hi = cols_fz[0][bi]
        b_lo = cols_fz[0][bi + 1]
        if 13 <= b_hi[2] <= 24 and 4 <= b_lo[2] <= 10 and 0 <= (b_lo[0] - b_hi[1] - 1) <= 6:
            g_fz_q_pre = b_hi[0] - cols_fz[0][bi - 1][1] - 1
            g_fz_q_post = cols_fz[0][bi + 2][0] - b_lo[1] - 1
            break

    # matrix_fzfw_vert_qe: single ？/！」 and cross ？！/！！」
    ly_fz_qe = by_name["matrix_fzfw_vert_qe"]
    lqe, tqe, rqe, bqe = ly_fz_qe["bounds"]
    cols_qe = _extract_vertical_col_blobs(diff, max(0, lqe - 2), max(0, tqe - 2), min(im.shape[1], rqe + 2), min(im.shape[0], bqe + 2), 65)
    assert len(cols_qe) == 4, f"matrix_fzfw_vert_qe cols={len(cols_qe)} != 4"
    qe_lines = ly_fz_qe["text"].split("\r")
    qe_sub = diff[max(0, tqe - 2):min(im.shape[0], bqe + 2), max(0, lqe - 2):min(im.shape[1], rqe + 2)] > 65
    qe_xs_all = np.where(qe_sub.sum(axis=0) > 0)[0]
    qe_col_groups = [g for g in np.split(qe_xs_all, np.where(np.diff(qe_xs_all) >= 4)[0] + 1) if len(g) >= 5][::-1]

    def _col_tcy_dx(ci: int) -> float:
        gx0 = int(qe_col_groups[ci][0]) + max(0, lqe - 2)
        gx1 = int(qe_col_groups[ci][-1]) + 1 + max(0, lqe - 2)
        cjk_cxs, tcy_cxs = [], []
        n_blobs = len(cols_qe[ci])
        for bi, (by0, by1, bh) in enumerate(cols_qe[ci]):
            bxs = np.where((diff[by0:by1 + 1, gx0:gx1] > 65).any(axis=0))[0] + gx0
            if len(bxs) == 0:
                continue
            bcx = 0.5 * (float(bxs.min()) + float(bxs.max()))
            if bi in (n_blobs - 3, n_blobs - 2):
                tcy_cxs.append(bcx)
            elif 25 <= bh <= 38:
                cjk_cxs.append(bcx)
        if not cjk_cxs or not tcy_cxs:
            return 999.0
        return float(np.mean(tcy_cxs)) - float(np.median(cjk_cxs))

    # Col 0: 「……这话是什么意思？」
    off_s1q = qe_lines[0].index("？")
    s1q_pt, s1q_st = _char_tracking(ly_fz_qe["runs"], off_s1q - 1)[0], _char_tracking(ly_fz_qe["runs"], off_s1q)[0]
    g_s1q_pre = gap_between(cols_qe[0], -4, -3)
    g_s1q_post = gap_between(cols_qe[0], -2, -1)

    # Col 1: 「嘿咻！」
    b_qe1 = len(qe_lines[0]) + 1
    off_s1e = b_qe1 + qe_lines[1].index("！")
    s1e_pt, s1e_st = _char_tracking(ly_fz_qe["runs"], off_s1e - 1)[0], _char_tracking(ly_fz_qe["runs"], off_s1e)[0]
    g_s1e_pre = gap_between(cols_qe[1], -4, -3)
    g_s1e_post = gap_between(cols_qe[1], -2, -1)

    # Col 2: 「真的超过分吧？！」
    b_qe2 = b_qe1 + len(qe_lines[1]) + 1
    off_tcy_qe = b_qe2 + qe_lines[2].index("？")
    tcy_qe_r0 = next((rn for rn in ly_fz_qe["runs"] if rn["from"] <= off_tcy_qe < rn["to"]), {})
    tcy_qe_r1 = next((rn for rn in ly_fz_qe["runs"] if rn["from"] <= off_tcy_qe + 1 < rn["to"]), {})
    g_tcy_qe_pre = gap_between(cols_qe[2], -4, -3)
    g_tcy_qe_post = gap_between(cols_qe[2], -2, -1)
    dx_tcy_qe = _col_tcy_dx(2)

    # Col 3: 「我要结束这一切！！」
    b_qe3 = b_qe2 + len(qe_lines[2]) + 1
    off_tcy_ee = b_qe3 + qe_lines[3].index("！")
    tcy_ee_r0 = next((rn for rn in ly_fz_qe["runs"] if rn["from"] <= off_tcy_ee < rn["to"]), {})
    tcy_ee_r1 = next((rn for rn in ly_fz_qe["runs"] if rn["from"] <= off_tcy_ee + 1 < rn["to"]), {})
    g_tcy_ee_pre = gap_between(cols_qe[3], -4, -3)
    g_tcy_ee_post = gap_between(cols_qe[3], -2, -1)
    dx_tcy_ee = _col_tcy_dx(3)

    ok_fz_hang = (hang_fz_v_delta <= 1) and abs(fz_hang_trk + 310) <= 5
    ok_fz_com = (5 <= g_fz_com <= 11) and abs(fz_com_pt - 200) <= 5
    ok_fz_dot = (5 <= g_fz_dot_pre <= 12) and (6 <= g_fz_dot_post <= 16) and abs(fz_dot_pt - 150) <= 5 and abs(fz_dot_st + 150) <= 5
    ok_fz_q_halign = (-0.12 <= fz_q_bs_ratio <= -0.08) and (abs(fz_q_dx) <= 1.5)
    ok_fz_q_mid = (4 <= g_fz_q_pre <= 8) and (3 <= g_fz_q_post <= 7) and abs(fz_q_pt - 80) <= 5 and abs(fz_q_st + 80) <= 5
    ok_fz_s1q = (4 <= g_s1q_pre <= 8) and (5 <= g_s1q_post <= 10) and abs(s1q_pt - 80) <= 5 and abs(s1q_st + 80) <= 5
    ok_fz_s1e = (4 <= g_s1e_pre <= 8) and (5 <= g_s1e_post <= 10) and abs(s1e_pt - 80) <= 5 and abs(s1e_st + 80) <= 5
    ok_fz_tcy_qe = (
        (5 <= g_tcy_qe_pre <= 9) and (7 <= g_tcy_qe_post <= 12) and abs(dx_tcy_qe) <= 2.0
        and abs(float(tcy_qe_r0.get("tracking") or 0) - 100) <= 5 and abs(float(tcy_qe_r1.get("tracking") or 0)) <= 5
        and abs(float(tcy_qe_r0.get("tsume") or 0) - 1.0) <= 0.05
    )
    ok_fz_tcy_ee = (
        (5 <= g_tcy_ee_pre <= 9) and (7 <= g_tcy_ee_post <= 12) and abs(dx_tcy_ee) <= 2.0
        and abs(float(tcy_ee_r0.get("tracking") or 0) - 100) <= 5 and abs(float(tcy_ee_r1.get("tracking") or 0)) <= 5
        and abs(float(tcy_ee_r0.get("tsume") or 0) - 1.0) <= 0.05
    )

    # matrix_fzfw_horiz: FZFW-ZhuZiMinchoS-H--GB1-0 horizontal punct (0.50/0.70/-100) + hanging indent (-300)
    fzh_txt = ly_fzh["text"]
    _, fzh_q_tz = _char_tracking(ly_fzh["runs"], fzh_txt.index("「"))
    _, fzh_dun_tz = _char_tracking(ly_fzh["runs"], fzh_txt.index("、"))
    _, fzh_e1_tz = _char_tracking(ly_fzh["runs"], fzh_txt.index("！"))
    _, fzh_qm_tz = _char_tracking(ly_fzh["runs"], fzh_txt.index("？"))
    fzh_end_e_trk, fzh_end_e_tz = _char_tracking(ly_fzh["runs"], fzh_txt.rindex("！"))
    fzh_hang_trk, fzh_hang_tz = _char_tracking(ly_fzh["runs"], fzh_txt.index("\u3000"))

    lh, th, rh, bh = ly_fzh["bounds"]
    fzh_sub = diff[max(0, th - 2):min(im.shape[0], bh + 2), max(0, lh - 2):min(im.shape[1], rh + 2)] > 65
    fzh_ys = np.where(fzh_sub.sum(axis=1) > 0)[0]
    fzh_rows = np.split(fzh_ys, np.where(np.diff(fzh_ys) >= 4)[0] + 1)
    assert len(fzh_rows) == 3, f"matrix_fzfw_horiz rows={len(fzh_rows)} != 3"

    def _row_x_blobs(ry: np.ndarray) -> list[tuple[int, int]]:
        xs_r = np.where(fzh_sub[int(ry[0]):int(ry[-1]) + 1, :].sum(axis=0) > 0)[0]
        sp_r = np.where(np.diff(xs_r) >= 2)[0] + 1
        return [(int(b[0]) + max(0, lh - 2), int(b[-1]) + max(0, lh - 2)) for b in np.split(xs_r, sp_r)]

    rb0 = _row_x_blobs(fzh_rows[0])
    rb1 = _row_x_blobs(fzh_rows[1])
    rb2 = _row_x_blobs(fzh_rows[2])
    fzh_x_dang = rb0[1][0]
    fzh_x_ni = rb1[0][0]
    fzh_x_ke = rb2[0][0]
    fzh_hang_dx = max(abs(fzh_x_ni - fzh_x_dang), abs(fzh_x_ke - fzh_x_dang))
    fzh_gap_ee = rb0[-1][0] - rb0[-2][1] - 1
    fzh_gap_qe = rb2[-2][0] - rb2[-3][1] - 1
    fzh_gap_ecq = rb2[-1][0] - rb2[-2][1] - 1

    ok_fz_h_bin = (
        abs(fzh_q_tz - 0.50) <= 0.05
        and abs(fzh_dun_tz - 0.50) <= 0.05
        and abs(fzh_e1_tz - 0.70) <= 0.05
        and abs(fzh_qm_tz - 0.70) <= 0.05
        and abs(fzh_end_e_tz - 0.70) <= 0.05
        and abs(fzh_end_e_trk + 100) <= 5
        and abs(fzh_hang_trk + 300) <= 5
        and fzh_hang_tz <= 0.05
    )
    ok_fz_h_px = (
        fzh_hang_dx <= 1
        and 5 <= fzh_gap_ee <= 12
        and 5 <= fzh_gap_qe <= 12
        and 5 <= fzh_gap_ecq <= 12
    )

    # matrix_sh_autokern: SourceHanSansCN-Medium vertical with OpenType vpal active (metricsKern, <= 630px tall)
    ak_runs = ly_sh_ak.get("runs") or []
    ak_vals = sorted({str(rn.get("auto_kern")) for rn in ak_runs})
    ak_l, ak_t, ak_r, ak_b = ly_sh_ak["bounds"]
    ak_h = ak_b - ak_t
    ok_sh_ak = (ak_vals == ["metricsKern"]) and (ak_h <= 630)

    # matrix_sh_bold_vert: SourceHanSansCN-Bold 25px vertical low-punct gaps + binary runs
    lsb, tsb, rsb, bsb = ly_sh_b["bounds"]
    shb_x0, shb_y0 = max(0, lsb - 2), max(0, tsb - 2)
    shb_x1, shb_y1 = min(im.shape[1], rsb + 2), min(im.shape[0], bsb + 2)
    cols_shb = _extract_vertical_col_blobs(diff, shb_x0, shb_y0, shb_x1, shb_y1, 65)
    assert len(cols_shb) == 3, f"matrix_sh_bold_vert cols={len(cols_shb)} != 3"
    shb_sub = diff[shb_y0:shb_y1, shb_x0:shb_x1] > 65
    shb_xs = np.where(shb_sub.sum(axis=0) > 0)[0]
    shb_col_xs = [g for g in np.split(shb_xs, np.where(np.diff(shb_xs) >= 4)[0] + 1) if len(g) >= 5][::-1]

    def _blob_widths(ci: int) -> list[int]:
        gx0 = int(shb_col_xs[ci][0]) + shb_x0
        gx1 = int(shb_col_xs[ci][-1]) + 1 + shb_x0
        ws = []
        for by0, by1, _ in cols_shb[ci]:
            bxs = np.where((diff[by0:by1 + 1, gx0:gx1] > 65).any(axis=0))[0]
            ws.append(int(bxs[-1] - bxs[0] + 1) if len(bxs) else 0)
        return ws

    ws0 = _blob_widths(0)
    ws1 = _blob_widths(1)
    ws2 = _blob_widths(2)
    c0_marks = [i for i, ((_, _, bh), bw) in enumerate(zip(cols_shb[0], ws0)) if bh <= 12 and bw <= 11]
    c1_marks = [i for i, ((_, _, bh), bw) in enumerate(zip(cols_shb[1], ws1)) if bh <= 12 and bw <= 11]
    assert len(c0_marks) == 3, f"matrix_sh_bold_vert col0 small marks={len(c0_marks)} != 3"
    assert len(c1_marks) == 4, f"matrix_sh_bold_vert col1 small marks={len(c1_marks)} != 4"
    c2_close_com = next(
        (i for i in range(1, len(cols_shb[2]) - 1) if cols_shb[2][i][2] <= 12 and ws2[i] <= 10 and ws2[i - 1] >= 14),
        -1,
    )
    assert c2_close_com > 0, "matrix_sh_bold_vert col2 paren-comma not found"

    shb_lines = ly_sh_b["text"].split("\r")
    shb_b1 = len(shb_lines[0]) + 1
    shb_b2 = shb_b1 + len(shb_lines[1]) + 1
    exp_b_com = vert_mark_nudge_for("SourceHanSansCN-Bold", "，")
    exp_b_dun = vert_mark_nudge_for("SourceHanSansCN-Bold", "、")
    exp_b_dot = vert_mark_nudge_for("SourceHanSansCN-Bold", "。")

    def _shb_chk_run(off: int, exp_p: int, exp_s: int) -> tuple[float, float, bool]:
        pt, _ = _char_tracking(ly_sh_b["runs"], off - 1)
        st, _ = _char_tracking(ly_sh_b["runs"], off)
        return pt, st, (abs(pt - exp_p) <= 5 and abs(st - exp_s) <= 5)

    off_b_c0m = shb_lines[0].index("，")
    off_b_c0q = shb_lines[0].index("」，") + 1
    off_b_c0e = shb_lines[0].rindex("，")
    off_b_c1d = shb_b1 + shb_lines[1].index("、")
    off_b_c1p = shb_b1 + shb_lines[1].index("。")
    off_b_c1e = shb_b1 + shb_lines[1].rindex("。")
    off_b_c2p = shb_b2 + shb_lines[2].index("），") + 1

    i0m, i0q, i0e = c0_marks
    i1d, _, i1p, i1e = c1_marks

    shb_rows: list[tuple[str, int, int | None, float, float, bool]] = []
    # 1. 时，出
    g0m_p, g0m_s = gap_between(cols_shb[0], i0m - 1, i0m), gap_between(cols_shb[0], i0m, i0m + 1)
    pt, st, r_ok = _shb_chk_run(off_b_c0m, exp_b_com["prev"], exp_b_com["self"])
    shb_rows.append(("SB1 行中逗号 时，出", g0m_p, g0m_s, pt, st, r_ok and 4 <= g0m_p <= 8 and 4 <= g0m_s <= 9 and abs(g0m_p - g0m_s) <= 3))
    # 2. 」，「
    g0q_p, g0q_s = gap_between(cols_shb[0], i0q - 1, i0q), gap_between(cols_shb[0], i0q, i0q + 1)
    pt, st, r_ok = _shb_chk_run(off_b_c0q, exp_b_com.get("prev_after_close", 0), exp_b_com["self"])
    shb_rows.append(("SB2 闭引号后 」，「", g0q_p, g0q_s, pt, st, r_ok and 4 <= g0q_p <= 9 and 5 <= g0q_s <= 11))
    # 3. 时， (line end)
    g0e_p = gap_between(cols_shb[0], i0e - 1, i0e)
    pt, st, r_ok = _shb_chk_run(off_b_c0e, exp_b_com["prev"], 0)
    shb_rows.append(("SB3 行尾逗号 时，", g0e_p, None, pt, st, r_ok and 4 <= g0e_p <= 8))
    # 4. 东、西
    g1d_p, g1d_s = gap_between(cols_shb[1], i1d - 1, i1d), gap_between(cols_shb[1], i1d, i1d + 1)
    pt, st, r_ok = _shb_chk_run(off_b_c1d, exp_b_dun["prev"], exp_b_dun["self"])
    shb_rows.append(("SB4 行中顿号 东、西", g1d_p, g1d_s, pt, st, r_ok and 4 <= g1d_p <= 8 and 4 <= g1d_s <= 9))
    # 5. 样。她
    g1p_p, g1p_s = gap_between(cols_shb[1], i1p - 1, i1p), gap_between(cols_shb[1], i1p, i1p + 1)
    pt, st, r_ok = _shb_chk_run(off_b_c1p, exp_b_dot["prev"], exp_b_dot["self"])
    shb_rows.append(("SB5 行中句号 样。她", g1p_p, g1p_s, pt, st, r_ok and 4 <= g1p_p <= 8 and 4 <= g1p_s <= 8))
    # 6. 生。 (line end)
    g1e_p = gap_between(cols_shb[1], i1e - 1, i1e)
    pt, st, r_ok = _shb_chk_run(off_b_c1e, exp_b_dot["prev"], 0)
    shb_rows.append(("SB6 行尾句号 生。", g1e_p, None, pt, st, r_ok and 4 <= g1e_p <= 8))
    # 7. ），实
    g2p_p, g2p_s = gap_between(cols_shb[2], c2_close_com - 1, c2_close_com), gap_between(cols_shb[2], c2_close_com, c2_close_com + 1)
    pt, st, r_ok = _shb_chk_run(off_b_c2p, exp_b_com.get("prev_after_close", 0), exp_b_com["self"])
    shb_rows.append(("SB7 闭括号后 ），实", g2p_p, g2p_s, pt, st, r_ok and 4 <= g2p_p <= 9 and 4 <= g2p_s <= 9))

    shb_runs = ly_sh_b.get("runs") or []
    ok_shb_meta = (
        sorted({str(rn.get("auto_kern")) for rn in shb_runs}) == ["metricsKern"]
        and max(float(rn.get("tsume") or 0.0) for rn in shb_runs) <= 0.05
    )

    all_ok = (
        all(r[5] for r in rows)
        and (spread_core <= 3)
        and ok_hang_tt_v
        and ok_hang_sh_v
        and ok_sh_m_com
        and ok_sh_m_dot
        and ok_horiz_tt_nat
        and ok_fz_hang
        and ok_fz_com
        and ok_fz_dot
        and ok_fz_q_halign
        and ok_fz_q_mid
        and ok_fz_s1q
        and ok_fz_s1e
        and ok_fz_tcy_qe
        and ok_fz_tcy_ee
        and ok_fz_h_bin
        and ok_fz_h_px
        and ok_sh_ak
        and ok_shb_meta
        and all(r[5] for r in shb_rows)
    )

    print("=== 竖排低标点边界组合矩阵实测 ===")
    for label, gp, gs, pt, st, ok in rows:
        post_s = f"{gs}px" if gs is not None else "-"
        print(f"  [{'PASS' if ok else 'FAIL'}] {label:<18s} | 前隙={gp:2d}px | 后隙={post_s:<4s} | prevTrk={pt:+5.0f} | selfTrk={st:+5.0f}")
    print(f"  核心对比列 (C1/C2/C3/C4) 前隙极差 = {spread_core} px (要求 <= 3 px)")
    print("=== 挂行空格与横排自然间距实测 ===")
    print(f"  [{'PASS' if ok_hang_tt_v else 'FAIL'}] 铭宋竖排挂行 | 明top={y_ming} 依={y_yi} 既={y_ji} 相={y_xiang} | max_delta={hang_tt_v_delta}px (sp_font={sp_c2_font})")
    print(f"  [{'PASS' if ok_hang_sh_v else 'FAIL'}] 思源竖排挂行 | 明top={y_sh_ming} 依={y_sh_yi} | delta={hang_sh_v_delta}px")
    print(f"  [{'PASS' if ok_horiz_tt_nat else 'FAIL'}] 铭宋横排自然 | 标点异常={h_punct_bad or '无'} | sp_font={h_sp_font} sp_trk={h_sp_trk:.0f} sp_z={h_sp_tz:.2f}")
    print("=== 筑紫明朝 H (S2) 竖排实测 ===")
    print(f"  [{'PASS' if ok_fz_hang else 'FAIL'}] 筑紫竖排挂行 | 你top={y_fz_ni} 反={y_fz_fan} | delta={hang_fz_v_delta}px | hangTrk={fz_hang_trk:+.0f}")
    print(f"  [{'PASS' if ok_fz_com else 'FAIL'}] 筑紫行尾逗号 的， | 前隙={g_fz_com:2d}px | prevTrk={fz_com_pt:+5.0f}")
    print(f"  [{'PASS' if ok_fz_dot else 'FAIL'}] 筑紫引号前句号 吧。」 | 前隙={g_fz_dot_pre:2d}px 后隙={g_fz_dot_post:2d}px | prevTrk={fz_dot_pt:+5.0f} selfTrk={fz_dot_st:+5.0f}")
    print(f"  [{'PASS' if ok_fz_q_halign else 'FAIL'}] 筑紫问号水平居中 ？ | cjk_cx={c0_cjk_med:.1f} dot_cx={q_dot_cx if q_dot_cx is not None else -1:.1f} dx={fz_q_dx:+.1f}px | shift={fz_q_bs_ratio:+.3f}em")
    print(f"  [{'PASS' if ok_fz_q_mid else 'FAIL'}] 筑紫行中单问号 吧？这 | 前隙={g_fz_q_pre:2d}px 后隙={g_fz_q_post:2d}px | prevTrk={fz_q_pt:+5.0f} selfTrk={fz_q_st:+5.0f}")
    print(f"  [{'PASS' if ok_fz_s1q else 'FAIL'}] 筑紫引号前问号 思？」 | 前隙={g_s1q_pre:2d}px 后隙={g_s1q_post:2d}px | prevTrk={s1q_pt:+5.0f} selfTrk={s1q_st:+5.0f}")
    print(f"  [{'PASS' if ok_fz_s1e else 'FAIL'}] 筑紫引号前叹号 咻！」 | 前隙={g_s1e_pre:2d}px 后隙={g_s1e_post:2d}px | prevTrk={s1e_pt:+5.0f} selfTrk={s1e_st:+5.0f}")
    print(f"  [{'PASS' if ok_fz_tcy_qe else 'FAIL'}] 筑紫纵中横 吧？！」 | 前隙={g_tcy_qe_pre:2d}px 后隙={g_tcy_qe_post:2d}px | dx={dx_tcy_qe:+.1f}px | trk={float(tcy_qe_r0.get('tracking') or 0):+.0f}/{float(tcy_qe_r1.get('tracking') or 0):+.0f}")
    print(f"  [{'PASS' if ok_fz_tcy_ee else 'FAIL'}] 筑紫纵中横 切！！」 | 前隙={g_tcy_ee_pre:2d}px 后隙={g_tcy_ee_post:2d}px | dx={dx_tcy_ee:+.1f}px | trk={float(tcy_ee_r0.get('tracking') or 0):+.0f}/{float(tcy_ee_r1.get('tracking') or 0):+.0f}")
    print("=== 筑紫明朝 H (S2) 横排实测 ===")
    print(f"  [{'PASS' if ok_fz_h_bin else 'FAIL'}] 筑紫横排参数 | 「={fzh_q_tz:.2f} 、={fzh_dun_tz:.2f} ！={fzh_e1_tz:.2f} ？={fzh_qm_tz:.2f} 末！={fzh_end_e_tz:.2f}/trk{fzh_end_e_trk:+.0f} 挂行trk={fzh_hang_trk:+.0f}")
    print(f"  [{'PASS' if ok_fz_h_px else 'FAIL'}] 筑紫横排像素 | 当x={fzh_x_dang} 你x={fzh_x_ni} 可x={fzh_x_ke} max_delta={fzh_hang_dx}px | ！！={fzh_gap_ee}px ？!={fzh_gap_qe}px ！」={fzh_gap_ecq}px")
    print(f"  [{'PASS' if ok_sh_ak else 'FAIL'}] 思源竖排字距归一 | auto_kern={ak_vals} | 高={ak_h}px (<=630px 启用 vpal 半角)")
    print(f"  [{'PASS' if ok_sh_m_com else 'FAIL'}] 思源Medium行尾逗号 泣， | 前隙={g_sh_c:2d}px | prevTrk={sh_c_pt:+5.0f}")
    print(f"  [{'PASS' if ok_sh_m_dot else 'FAIL'}] 思源Medium行尾句号 为。 | 前隙={g_sh_d:2d}px | prevTrk={sh_d_pt:+5.0f}")
    print("=== 思源黑体 Bold (25px) 竖排低标点实测 ===")
    print(f"  [{'PASS' if ok_shb_meta else 'FAIL'}] 思源Bold参数 | auto_kern={sorted({str(rn.get('auto_kern')) for rn in shb_runs})} max_tsume={max(float(rn.get('tsume') or 0.0) for rn in shb_runs):.2f}")
    for label, gp, gs, pt, st, ok in shb_rows:
        post_s = f"{gs}px" if gs is not None else "-"
        print(f"  [{'PASS' if ok else 'FAIL'}] {label:<18s} | 前隙={gp:2d}px | 后隙={post_s:<4s} | prevTrk={pt:+5.0f} | selfTrk={st:+5.0f}")
    ok_s3_tcy = _check_s3_tcy(diff, by_name)
    ok_s3_comma = _check_s3_comma(diff, by_name)
    return 0 if all_ok and ok_s3_tcy and ok_s3_comma else 2


if __name__ == "__main__":
    raise SystemExit(main())
