"""Generate clean, closed-path woven pentagram SVG assets for Photoshop Smart Objects.

Produces precision 5-fold rotationally symmetric vector SVGs in 1000x1000 viewBox:
  - data/assets/pentagram_rings.svg      (concentric double hollow rings)
  - data/assets/pentagram_star_woven.svg (5 closed polygon arms with exact Over/Under gaps)
  - data/assets/pentagram_full_woven.svg (combined rings + woven star preview)
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import config  # noqa: E402

ASSETS_DIR = config.DATA_DIR / "assets"


def _unit(vx: float, vy: float) -> tuple[float, float]:
    d = math.hypot(vx, vy)
    return vx / d, vy / d


def _line_intersect(
    p1: tuple[float, float],
    d1: tuple[float, float],
    p2: tuple[float, float],
    d2: tuple[float, float],
) -> tuple[float, float]:
    """Intersect lines p1 + t*d1 and p2 + s*d2."""
    det = d1[0] * (-d2[1]) - d1[1] * (-d2[0])
    if abs(det) < 1e-9:
        raise ValueError("Parallel lines in pentagram construction")
    rx, ry = p2[0] - p1[0], p2[1] - p1[1]
    t = (rx * (-d2[1]) - ry * (-d2[0])) / det
    return (p1[0] + t * d1[0], p1[1] + t * d1[1])


def _circle_path(cx: float, cy: float, r: float) -> str:
    return (
        f"M {cx - r:.3f} {cy:.3f} "
        f"A {r:.3f} {r:.3f} 0 1 0 {cx + r:.3f} {cy:.3f} "
        f"A {r:.3f} {r:.3f} 0 1 0 {cx - r:.3f} {cy:.3f} Z"
    )


def build_rings_svg(
    cx: float = 500.0,
    cy: float = 500.0,
    outer_r2: float = 480.0,
    outer_r1: float = 456.0,
    inner_r2: float = 432.0,
    inner_r1: float = 408.0,
    fill: str = "#ffffff",
) -> str:
    d_outer = f"{_circle_path(cx, cy, outer_r2)} {_circle_path(cx, cy, outer_r1)}"
    d_inner = f"{_circle_path(cx, cy, inner_r2)} {_circle_path(cx, cy, inner_r1)}"
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" width="1000" height="1000">\n'
        f'  <path id="outer_ring" fill="{fill}" fill-rule="evenodd" d="{d_outer}"/>\n'
        f'  <path id="inner_ring" fill="{fill}" fill-rule="evenodd" d="{d_inner}"/>\n'
        '</svg>\n'
    )


def _edge_normals(p_start: tuple[float, float], p_end: tuple[float, float], cx: float, cy: float) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    ux, uy = _unit(p_end[0] - p_start[0], p_end[1] - p_start[1])
    mid_x, mid_y = 0.5 * (p_start[0] + p_end[0]), 0.5 * (p_start[1] + p_end[1])
    cand = (-uy, ux)
    # Normal pointing toward pentagram center is inward normal
    if (cx - mid_x) * cand[0] + (cy - mid_y) * cand[1] > 0:
        n_in = cand
    else:
        n_in = (uy, -ux)
    n_out = (-n_in[0], -n_in[1])
    return (ux, uy), n_in, n_out


def build_hollow_rings_svg(
    cx: float = 500.0,
    cy: float = 500.0,
    outer_r2: float = 474.0,
    outer_r1: float = 450.0,
    inner_r2: float = 428.0,
    inner_r1: float = 404.0,
    fill: str = "#ffffff",
) -> str:
    """Build concentric double hollow rings matching JP S2_02–S2_13 thick glow-bands."""
    return build_rings_svg(
        cx=cx,
        cy=cy,
        outer_r2=outer_r2,
        outer_r1=outer_r1,
        inner_r2=inner_r2,
        inner_r1=inner_r1,
        fill=fill,
    )


def _line_circle_intersect_near(
    pt: tuple[float, float],
    d: tuple[float, float],
    cx: float,
    cy: float,
    radius: float,
    ref_pt: tuple[float, float],
) -> tuple[float, float]:
    """Intersect line pt + t*d (|d|=1) with circle (cx,cy,radius), picking root nearest ref_pt."""
    vx, vy = pt[0] - cx, pt[1] - cy
    b = vx * d[0] + vy * d[1]
    c = vx * vx + vy * vy - radius * radius
    disc = b * b - c
    if disc < 0:
        raise ValueError(f"Line does not intersect circle radius={radius}")
    sd = math.sqrt(disc)
    p1 = (pt[0] + (-b + sd) * d[0], pt[1] + (-b + sd) * d[1])
    p2 = (pt[0] + (-b - sd) * d[0], pt[1] + (-b - sd) * d[1])
    d1 = math.hypot(p1[0] - ref_pt[0], p1[1] - ref_pt[1])
    d2 = math.hypot(p2[0] - ref_pt[0], p2[1] - ref_pt[1])
    return p1 if d1 <= d2 else p2


def _prepare_star_edges_r_center(
    cx: float,
    cy: float,
    r_center: float,
) -> list[dict]:
    """Compute 5 directed pentagram centerline edges directly from centerline vertex radius."""
    verts: list[tuple[float, float]] = []
    for k in range(5):
        ang = -math.pi / 2.0 + k * (2.0 * math.pi / 5.0)
        verts.append((cx + r_center * math.cos(ang), cy + r_center * math.sin(ang)))
    edges = []
    for k in range(5):
        p0 = verts[k]
        p1 = verts[(k + 2) % 5]
        u, n_in, n_out = _edge_normals(p0, p1, cx, cy)
        edges.append({"p0": p0, "p1": p1, "u": u, "n_in": n_in, "n_out": n_out})
    return edges


def _prepare_star_edges(
    cx: float,
    cy: float,
    tip_outer_r: float,
    half_w: float,
) -> list[dict]:
    """Compute 5 directed pentagram centerline edges with inward/outward normals."""
    half_tip_angle = math.pi / 10.0  # 18 deg
    r_center = tip_outer_r - half_w / math.sin(half_tip_angle)
    verts: list[tuple[float, float]] = []
    for k in range(5):
        ang = -math.pi / 2.0 + k * (2.0 * math.pi / 5.0)
        verts.append((cx + r_center * math.cos(ang), cy + r_center * math.sin(ang)))
    edges = []
    for k in range(5):
        p0 = verts[k]
        p1 = verts[(k + 2) % 5]
        u, n_in, n_out = _edge_normals(p0, p1, cx, cy)
        edges.append({"p0": p0, "p1": p1, "u": u, "n_in": n_in, "n_out": n_out})
    return edges


def _offset_pt(pt: tuple[float, float], n: tuple[float, float], dist: float) -> tuple[float, float]:
    return (pt[0] + n[0] * dist, pt[1] + n[1] * dist)


def _side_toward(bar: dict, target_pt: tuple[float, float]) -> tuple[float, float]:
    mx = 0.5 * (bar["p0"][0] + bar["p1"][0])
    my = 0.5 * (bar["p0"][1] + bar["p1"][1])
    vx, vy = target_pt[0] - mx, target_pt[1] - my
    n = bar["n_out"]
    return n if (vx * n[0] + vy * n[1]) >= 0 else bar["n_in"]


def _verify_5fold_symmetry(
    polygons: list[list[tuple[float, float]]],
    cx: float,
    cy: float,
    group_size: int = 1,
) -> float:
    max_sym_err = 0.0
    ang72 = 2.0 * math.pi / 5.0
    ca, sa = math.cos(ang72), math.sin(ang72)
    for k in range(5):
        for gi in range(group_size):
            p_cur = polygons[k * group_size + gi]
            p_nxt = polygons[((k + 1) % 5) * group_size + gi]
            for vi in range(len(p_cur)):
                dx, dy = p_cur[vi][0] - cx, p_cur[vi][1] - cy
                rx = cx + dx * ca - dy * sa
                ry = cy + dx * sa + dy * ca
                max_sym_err = max(max_sym_err, math.hypot(rx - p_nxt[vi][0], ry - p_nxt[vi][1]))
    if max_sym_err > 1e-4:
        raise AssertionError(f"5-fold symmetry check failed: err={max_sym_err}")
    return max_sym_err


def build_hollow_woven_star_paths(
    cx: float = 500.0,
    cy: float = 500.0,
    r_center: float = 411.0,
    arm_total_w: float = 35.0,
    line_w: float = 9.5,
    r_clip: float = 420.0,
    gap: float = 0.0,
) -> list[list[tuple[float, float]]]:
    """Compute 15 closed hollow-double-line polygons (3 per vertex: 1 inner V-ribbon + 2 ring-clipped outer ribbons)."""
    arm_half = arm_total_w * 0.5
    inner_edge = arm_half - line_w
    if inner_edge <= 0:
        raise ValueError(f"arm_total_w/2 ({arm_half}) must exceed line_w ({line_w})")
    edges = _prepare_star_edges_r_center(cx, cy, r_center)

    polygons: list[list[tuple[float, float]]] = []
    for k in range(5):
        e_out = edges[k]
        e_in = edges[(k + 3) % 5]
        bar_out_under = edges[(k + 1) % 5]
        bar_in_under = edges[(k + 4) % 5]
        v_k = e_out["p0"]

        cut_out_base = _offset_pt(bar_out_under["p0"], _side_toward(bar_out_under, e_out["p0"]), arm_half + gap)
        cut_in_base = _offset_pt(bar_in_under["p0"], _side_toward(bar_in_under, e_in["p1"]), arm_half + gap)

        # Outer thin strips clipped seamlessly into inner ring wall (r_clip=420 inside [404, 428])
        c_out_a = _line_circle_intersect_near(
            _offset_pt(v_k, e_out["n_out"], arm_half), e_out["u"], cx, cy, r_clip, v_k
        )
        c_out_b = _line_circle_intersect_near(
            _offset_pt(v_k, e_out["n_out"], inner_edge), e_out["u"], cx, cy, r_clip, v_k
        )
        out_a = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_out"], arm_half), e_out["u"],
            cut_out_base, bar_out_under["u"],
        )
        out_b = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_out"], inner_edge), e_out["u"],
            cut_out_base, bar_out_under["u"],
        )
        poly_out_strip = [c_out_a, out_a, out_b, c_out_b]

        c_in_a = _line_circle_intersect_near(
            _offset_pt(v_k, e_in["n_out"], arm_half), e_in["u"], cx, cy, r_clip, v_k
        )
        c_in_b = _line_circle_intersect_near(
            _offset_pt(v_k, e_in["n_out"], inner_edge), e_in["u"], cx, cy, r_clip, v_k
        )
        in_b = _line_intersect(
            _offset_pt(e_in["p1"], e_in["n_out"], inner_edge), e_in["u"],
            cut_in_base, bar_in_under["u"],
        )
        in_a = _line_intersect(
            _offset_pt(e_in["p1"], e_in["n_out"], arm_half), e_in["u"],
            cut_in_base, bar_in_under["u"],
        )
        poly_in_strip = [c_in_a, c_in_b, in_b, in_a]

        # Inner V-ribbon ([inner_edge, arm_half] on n_in side) with sharp inner tip
        q_tip_a = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_in"], inner_edge), e_out["u"],
            _offset_pt(e_in["p1"], e_in["n_in"], inner_edge), e_in["u"],
        )
        q_tip_b = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_in"], arm_half), e_out["u"],
            _offset_pt(e_in["p1"], e_in["n_in"], arm_half), e_in["u"],
        )
        out_qa = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_in"], inner_edge), e_out["u"],
            cut_out_base, bar_out_under["u"],
        )
        out_qb = _line_intersect(
            _offset_pt(e_out["p0"], e_out["n_in"], arm_half), e_out["u"],
            cut_out_base, bar_out_under["u"],
        )
        in_qb = _line_intersect(
            _offset_pt(e_in["p1"], e_in["n_in"], arm_half), e_in["u"],
            cut_in_base, bar_in_under["u"],
        )
        in_qa = _line_intersect(
            _offset_pt(e_in["p1"], e_in["n_in"], inner_edge), e_in["u"],
            cut_in_base, bar_in_under["u"],
        )
        poly_inner = [q_tip_a, out_qa, out_qb, q_tip_b, in_qb, in_qa]

        polygons.append(poly_out_strip)
        polygons.append(poly_in_strip)
        polygons.append(poly_inner)

    for pi, poly in enumerate(polygons):
        for px, py in poly:
            rr = math.hypot(px - cx, py - cy)
            if rr > r_clip + 1e-4:
                raise AssertionError(f"Polygon {pi} vertex r={rr:.4f} exceeds r_clip={r_clip}")
    _verify_5fold_symmetry(polygons, cx, cy, group_size=3)
    return polygons


def build_woven_star_paths(
    cx: float = 500.0,
    cy: float = 500.0,
    tip_outer_r: float = 424.0,
    stroke_w: float = 24.0,
    gap: float = 14.0,
) -> list[list[tuple[float, float]]]:
    """Compute 5 closed 6-vertex polygons matching JP S2_15 Over/Under chirality."""
    half_w = stroke_w * 0.5
    # Exact centerline vertex radius so sharp tip_outer sits at tip_outer_r inside inner ring wall
    half_tip_angle = math.pi / 10.0  # 18 deg
    r_center = tip_outer_r - half_w / math.sin(half_tip_angle)

    verts: list[tuple[float, float]] = []
    for k in range(5):
        ang = -math.pi / 2.0 + k * (2.0 * math.pi / 5.0)
        verts.append((cx + r_center * math.cos(ang), cy + r_center * math.sin(ang)))

    # Directed edge E_k: V_k -> V_{(k+2)%5}
    edges = []
    for k in range(5):
        p0 = verts[k]
        p1 = verts[(k + 2) % 5]
        u, n_in, n_out = _edge_normals(p0, p1, cx, cy)
        edges.append({"p0": p0, "p1": p1, "u": u, "n_in": n_in, "n_out": n_out})

    def offset_pt(pt: tuple[float, float], n: tuple[float, float], dist: float) -> tuple[float, float]:
        return (pt[0] + n[0] * dist, pt[1] + n[1] * dist)

    def side_toward(bar: dict, target_pt: tuple[float, float]) -> tuple[float, float]:
        mx = 0.5 * (bar["p0"][0] + bar["p1"][0])
        my = 0.5 * (bar["p0"][1] + bar["p1"][1])
        vx, vy = target_pt[0] - mx, target_pt[1] - my
        n = bar["n_out"]
        return n if (vx * n[0] + vy * n[1]) >= 0 else bar["n_in"]

    polygons: list[list[tuple[float, float]]] = []
    for k in range(5):
        e_out = edges[k]                # V_k -> V_{k+2} (Over at 1st crossing, Under at 2nd crossing E_{k+1})
        e_in = edges[(k + 3) % 5]       # V_{k+3} -> V_k (Under at 2nd crossing E_{k+4} -> arrives at V_k)
        bar_out_under = edges[(k + 1) % 5]
        bar_in_under = edges[(k + 4) % 5]

        # Sharp outer & inner corners of tip V_k
        tip_outer = _line_intersect(
            offset_pt(e_out["p0"], e_out["n_out"], half_w),
            e_out["u"],
            offset_pt(e_in["p1"], e_in["n_out"], half_w),
            e_in["u"],
        )
        tip_inner = _line_intersect(
            offset_pt(e_out["p0"], e_out["n_in"], half_w),
            e_out["u"],
            offset_pt(e_in["p1"], e_in["n_in"], half_w),
            e_in["u"],
        )

        # Cut line on the outgoing arm strictly toward V_k side of bar_out_under
        n_cut_out = side_toward(bar_out_under, e_out["p0"])
        cut_out_base = offset_pt(bar_out_under["p0"], n_cut_out, half_w + gap)
        out_outer_cut = _line_intersect(
            offset_pt(e_out["p0"], e_out["n_out"], half_w),
            e_out["u"],
            cut_out_base,
            bar_out_under["u"],
        )
        out_inner_cut = _line_intersect(
            offset_pt(e_out["p0"], e_out["n_in"], half_w),
            e_out["u"],
            cut_out_base,
            bar_out_under["u"],
        )

        # Cut line on the incoming arm strictly toward V_k side of bar_in_under
        n_cut_in = side_toward(bar_in_under, e_in["p1"])
        cut_in_base = offset_pt(bar_in_under["p0"], n_cut_in, half_w + gap)
        in_inner_cut = _line_intersect(
            offset_pt(e_in["p1"], e_in["n_in"], half_w),
            e_in["u"],
            cut_in_base,
            bar_in_under["u"],
        )
        in_outer_cut = _line_intersect(
            offset_pt(e_in["p1"], e_in["n_out"], half_w),
            e_in["u"],
            cut_in_base,
            bar_in_under["u"],
        )

        poly = [
            tip_outer,
            out_outer_cut,
            out_inner_cut,
            tip_inner,
            in_inner_cut,
            in_outer_cut,
        ]
        polygons.append(poly)

    # Geometric verification: tip_outer radius & 5-fold rotational symmetry
    max_sym_err = 0.0
    ang72 = 2.0 * math.pi / 5.0
    ca, sa = math.cos(ang72), math.sin(ang72)
    for k in range(5):
        r_tip = math.hypot(polygons[k][0][0] - cx, polygons[k][0][1] - cy)
        if abs(r_tip - tip_outer_r) > 1e-4:
            raise AssertionError(f"Tip {k} radius {r_tip} != {tip_outer_r}")
        p_cur = polygons[k]
        p_nxt = polygons[(k + 1) % 5]
        for vi in range(len(p_cur)):
            dx, dy = p_cur[vi][0] - cx, p_cur[vi][1] - cy
            rx = cx + dx * ca - dy * sa
            ry = cy + dx * sa + dy * ca
            max_sym_err = max(max_sym_err, math.hypot(rx - p_nxt[vi][0], ry - p_nxt[vi][1]))
    if max_sym_err > 1e-4:
        raise AssertionError(f"5-fold symmetry check failed: err={max_sym_err}")
    return polygons


def build_star_svg(polygons: list[list[tuple[float, float]]], fill: str = "#ffffff") -> str:
    paths = []
    for k, poly in enumerate(polygons):
        cmds = [f"M {poly[0][0]:.3f} {poly[0][1]:.3f}"]
        for px, py in poly[1:]:
            cmds.append(f"L {px:.3f} {py:.3f}")
        cmds.append("Z")
        paths.append(f'  <path id="arm_{k}" fill="{fill}" d="{" ".join(cmds)}"/>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" width="1000" height="1000">\n'
        + "\n".join(paths)
        + "\n</svg>\n"
    )


def build_full_svg(rings_svg: str, polygons: list[list[tuple[float, float]]]) -> str:
    # Combine inner paths for standalone preview
    ring_lines = [ln for ln in rings_svg.splitlines() if ln.strip().startswith("<path")]
    star_svg = build_star_svg(polygons)
    star_lines = [ln for ln in star_svg.splitlines() if ln.strip().startswith("<path")]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 1000" width="1000" height="1000">\n'
        '  <g id="pentagram_rings">\n    '
        + "\n    ".join(ln.strip() for ln in ring_lines)
        + '\n  </g>\n  <g id="pentagram_star_woven">\n    '
        + "\n    ".join(ln.strip() for ln in star_lines)
        + "\n  </g>\n</svg>\n"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="Build precision woven pentagram SVGs")
    ap.parse_args()

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    rings_svg = build_rings_svg()
    polygons = build_woven_star_paths()
    star_svg = build_star_svg(polygons)
    full_svg = build_full_svg(rings_svg, polygons)

    rings_p = ASSETS_DIR / "pentagram_rings.svg"
    star_p = ASSETS_DIR / "pentagram_star_woven.svg"
    full_p = ASSETS_DIR / "pentagram_full_woven.svg"
    rings_p.write_text(rings_svg, encoding="utf-8")
    star_p.write_text(star_svg, encoding="utf-8")
    full_p.write_text(full_svg, encoding="utf-8")

    # Hollow double-line woven pentagram SVGs matching JP S2 volumes
    h_rings_svg = build_hollow_rings_svg()
    h_polygons = build_hollow_woven_star_paths()
    h_star_svg = build_star_svg(h_polygons)
    h_full_svg = build_full_svg(h_rings_svg, h_polygons)

    h_rings_p = ASSETS_DIR / "pentagram_rings_hollow.svg"
    h_star_p = ASSETS_DIR / "pentagram_star_hollow.svg"
    h_full_p = ASSETS_DIR / "pentagram_full_hollow.svg"
    h_rings_p.write_text(h_rings_svg, encoding="utf-8")
    h_star_p.write_text(h_star_svg, encoding="utf-8")
    h_full_p.write_text(h_full_svg, encoding="utf-8")

    xs = [pt[0] for poly in h_polygons for pt in poly]
    ys = [pt[1] for poly in h_polygons for pt in poly]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    star_w, star_h = max_x - min_x, max_y - min_y
    ring_diam = 474.0 * 2.0
    print(f"Generated: {rings_p}")
    print(f"Generated: {star_p} (5 closed arms, 6 vertices each)")
    print(f"Generated: {full_p}")
    print(f"Generated: {h_rings_p}")
    print(f"Generated: {h_star_p} (15 hollow ribbons, bbox=[{min_x:.2f},{min_y:.2f},{max_x:.2f},{max_y:.2f}])")
    print(f"  hollow metrics: star_w/ring_diam={star_w / ring_diam:.6f}, (cy-min_y)/star_h={(500.0 - min_y) / star_h:.7f}")
    print(f"Generated: {h_full_p}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
