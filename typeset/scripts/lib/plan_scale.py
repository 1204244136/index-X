"""Canvas-adaptive scaling pure helpers for typesetting plans and layout recipes."""
from __future__ import annotations

import copy
import math
from typing import Any

_EFFECT_NESTED_KEYS = (
    "stroke",
    "outerGlow",
    "innerGlow",
    "dropShadow",
    "outer_glow",
    "inner_glow",
    "drop_shadow",
)


def _scale_num(val: Any, factor: float, min_val: float | None = None) -> Any:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return val
    out = float(val) * factor
    if min_val is not None and out < min_val:
        out = min_val
    return round(out, 3)


def _scale_positive_num(val: Any, factor: float, min_val: float = 1.0) -> Any:
    """Scale strictly positive numeric values, leaving 0 (e.g. auto-leading) intact."""
    if isinstance(val, bool) or not isinstance(val, (int, float)) or val <= 0:
        return val
    return _scale_num(val, factor, min_val)


def _scale_bounds(bounds: Any, sx: float, sy: float, tx: float = 0.0, ty: float = 0.0) -> Any:
    if not isinstance(bounds, list) or len(bounds) != 4:
        return bounds
    return [
        round(float(bounds[0]) * sx + tx, 2),
        round(float(bounds[1]) * sy + ty, 2),
        round(float(bounds[2]) * sx + tx, 2),
        round(float(bounds[3]) * sy + ty, 2),
    ]


def _scale_effects(obj: Any, s: float) -> Any:
    if not isinstance(obj, dict):
        return obj
    out = copy.deepcopy(obj)
    for key in ("size", "spread", "distance", "choke", "blur"):
        if key in out and isinstance(out[key], (int, float)) and not isinstance(out[key], bool):
            out[key] = round(float(out[key]) * s, 2)
    for nested in _EFFECT_NESTED_KEYS:
        if isinstance(out.get(nested), dict):
            out[nested] = _scale_effects(out[nested], s)
    return out


def scale_plan_to_canvas(
    plan: dict[str, Any],
    actual_w: int,
    actual_h: int,
    align_transform: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Scale a typesetting plan from its ref_canvas (or align_transform) to target canvas size.

    Returns a new deep-copied plan dict without mutating the input.
    """
    out = copy.deepcopy(plan)
    if actual_w <= 0 or actual_h <= 0:
        raise ValueError(f"Invalid target canvas size: {actual_w}x{actual_h}")

    ref = out.get("ref_canvas")
    if align_transform is not None:
        s = float(align_transform["scale"])
        sx = sy = s
        tx = float(align_transform.get("tx", 0.0))
        ty = float(align_transform.get("ty", 0.0))
        if abs(s - 1.0) <= 1e-4 and abs(tx) <= 0.5 and abs(ty) <= 0.5:
            return out
        ref_info = list(ref) if isinstance(ref, list) and len(ref) == 2 else None
    else:
        if not isinstance(ref, list) or len(ref) != 2:
            return out
        ref_w, ref_h = float(ref[0]), float(ref[1])
        if ref_w <= 0 or ref_h <= 0:
            raise ValueError(f"Invalid ref_canvas in plan: {ref!r}")
        if abs(actual_w - ref_w) <= 1.0 and abs(actual_h - ref_h) <= 1.0:
            return out
        sx = actual_w / ref_w
        sy = actual_h / ref_h
        s = (sx + sy) * 0.5
        tx = 0.0
        ty = 0.0
        ref_info = [int(round(ref_w)), int(round(ref_h))]

    for ly in out.get("text_layers", []):
        if not isinstance(ly, dict):
            continue
        if "x" in ly:
            ly["x"] = round(float(ly["x"]) * sx + tx, 2)
        if "y" in ly:
            ly["y"] = round(float(ly["y"]) * sy + ty, 2)
        if "bounds" in ly:
            ly["bounds"] = _scale_bounds(ly["bounds"], sx, sy, tx, ty)
        if "box_w" in ly:
            ly["box_w"] = _scale_num(ly["box_w"], sx, 1.0)
        if "box_h" in ly:
            ly["box_h"] = _scale_num(ly["box_h"], sy, 1.0)
        if "area_w" in ly:
            ly["area_w"] = _scale_num(ly["area_w"], sx, 1.0)
        if "area_h" in ly:
            ly["area_h"] = _scale_num(ly["area_h"], sy, 1.0)
        if "size" in ly:
            ly["size"] = _scale_num(ly["size"], s, 1.0)
        if "leading" in ly:
            ly["leading"] = _scale_positive_num(ly["leading"], s, 1.0)
        if "line2_prefix_size" in ly:
            ly["line2_prefix_size"] = _scale_num(ly["line2_prefix_size"], s, 1.0)
        if "line2_name_size" in ly:
            ly["line2_name_size"] = _scale_num(ly["line2_name_size"], s, 1.0)
        if "line2_leading" in ly:
            ly["line2_leading"] = _scale_positive_num(ly["line2_leading"], s, 1.0)
        if "gloss_size" in ly:
            ly["gloss_size"] = _scale_num(ly["gloss_size"], s, 1.0)
        for sp in ly.get("spans", []):
            if not isinstance(sp, dict):
                continue
            if "size" in sp:
                sp["size"] = _scale_num(sp["size"], s, 1.0)
            if "leading" in sp:
                sp["leading"] = _scale_positive_num(sp["leading"], s, 1.0)
        if isinstance(ly.get("ruby"), dict):
            rb = ly["ruby"]
            if "size" in rb:
                rb["size"] = _scale_num(rb["size"], s, 1.0)
            if "gap" in rb:
                rb["gap"] = _scale_num(rb["gap"], s)
        if isinstance(ly.get("effects"), dict):
            ly["effects"] = _scale_effects(ly["effects"], s)
        for fx_key in _EFFECT_NESTED_KEYS:
            if isinstance(ly.get(fx_key), dict):
                ly[fx_key] = _scale_effects(ly[fx_key], s)

    for vf in out.get("vector_frames", []):
        if not isinstance(vf, dict):
            continue
        if "bounds" in vf:
            vf["bounds"] = _scale_bounds(vf["bounds"], sx, sy, tx, ty)
        if "x" in vf:
            vf["x"] = round(float(vf["x"]) * sx + tx, 2)
        if "y" in vf:
            vf["y"] = round(float(vf["y"]) * sy + ty, 2)
        if "w" in vf:
            vf["w"] = _scale_num(vf["w"], sx, 1.0)
        if "h" in vf:
            vf["h"] = _scale_num(vf["h"], sy, 1.0)
        if "min_w" in vf:
            vf["min_w"] = _scale_num(vf["min_w"], sx, 0.0)
        if "min_h" in vf:
            vf["min_h"] = _scale_num(vf["min_h"], sy, 0.0)
        if "pad_x" in vf:
            vf["pad_x"] = _scale_num(vf["pad_x"], sx, 0.0)
        if "pad_y" in vf:
            vf["pad_y"] = _scale_num(vf["pad_y"], sy, 0.0)
        if "radius" in vf:
            vf["radius"] = _scale_num(vf["radius"], s, 0.0)
        if "stroke_width" in vf:
            vf["stroke_width"] = _scale_num(vf["stroke_width"], s, 0.0)
        if isinstance(vf.get("effects"), dict):
            vf["effects"] = _scale_effects(vf["effects"], s)
        for fx_key in _EFFECT_NESTED_KEYS:
            if isinstance(vf.get(fx_key), dict):
                vf[fx_key] = _scale_effects(vf[fx_key], s)

    for sh in (*out.get("shapes", []), *out.get("vector_shapes", [])):
        if not isinstance(sh, dict):
            continue
        if "bounds" in sh:
            sh["bounds"] = _scale_bounds(sh["bounds"], sx, sy, tx, ty)
        if isinstance(sh.get("ellipse"), dict):
            el = sh["ellipse"]
            if "cx" in el:
                el["cx"] = round(float(el["cx"]) * sx + tx, 2)
            if "cy" in el:
                el["cy"] = round(float(el["cy"]) * sy + ty, 2)
            if "rx" in el or "ry" in el:
                rot_val = el.get("rotation", 0.0)
                theta = math.radians(float(rot_val) if not isinstance(rot_val, bool) and isinstance(rot_val, (int, float)) else 0.0)
                r_sx = math.hypot(sx * math.cos(theta), sy * math.sin(theta))
                r_sy = math.hypot(sx * math.sin(theta), sy * math.cos(theta))
                if "rx" in el:
                    el["rx"] = _scale_num(el["rx"], r_sx, 0.0)
                if "ry" in el:
                    el["ry"] = _scale_num(el["ry"], r_sy, 0.0)
                if "width" in el:
                    el["width"] = _scale_num(el["width"], s, 0.0)
            elif "width" in el:
                el["width"] = _scale_num(el["width"], sx, 0.0)
            if "x" in el:
                el["x"] = round(float(el["x"]) * sx + tx, 2)
            if "y" in el:
                el["y"] = round(float(el["y"]) * sy + ty, 2)
            if "height" in el:
                el["height"] = _scale_num(el["height"], sy, 0.0)
        if isinstance(sh.get("points"), list):
            scaled_pts = []
            for pt in sh["points"]:
                if isinstance(pt, list) and len(pt) >= 2:
                    scaled_pts.append([round(float(pt[0]) * sx + tx, 2), round(float(pt[1]) * sy + ty, 2)])
                else:
                    scaled_pts.append(pt)
            sh["points"] = scaled_pts
        for sub_key in ("outer_points", "inner_points"):
            if isinstance(sh.get(sub_key), list):
                sh[sub_key] = [
                    [round(float(pt[0]) * sx + tx, 2), round(float(pt[1]) * sy + ty, 2)]
                    if isinstance(pt, list) and len(pt) >= 2 else pt
                    for pt in sh[sub_key]
                ]
        if isinstance(sh.get("effects"), dict):
            sh["effects"] = _scale_effects(sh["effects"], s)
        for fx_key in _EFFECT_NESTED_KEYS:
            if isinstance(sh.get(fx_key), dict):
                sh[fx_key] = _scale_effects(sh[fx_key], s)

    for dc in out.get("donor_clones", []):
        if not isinstance(dc, dict):
            continue
        if "x" in dc:
            dc["x"] = round(float(dc["x"]) * sx + tx, 2)
        if "y" in dc:
            dc["y"] = round(float(dc["y"]) * sy + ty, 2)
        if "target_w" in dc:
            dc["target_w"] = _scale_num(dc["target_w"], sx, 1.0)
        if "target_h" in dc:
            dc["target_h"] = _scale_num(dc["target_h"], sy, 1.0)
        if "scale" in dc and not dc.get("target_w") and not dc.get("target_h"):
            dc["scale"] = _scale_positive_num(dc["scale"], s, 0.001)
        if "bounds" in dc:
            dc["bounds"] = _scale_bounds(dc["bounds"], sx, sy, tx, ty)

    out["ref_canvas"] = [actual_w, actual_h]
    out["_scaled_from"] = {
        "ref_canvas": ref_info,
        "actual_canvas": [actual_w, actual_h],
        "sx": round(sx, 6),
        "sy": round(sy, 6),
        "tx": round(tx, 2),
        "ty": round(ty, 2),
    }
    return out
