"""Shared PSD binary structure, FontSet, TySh EngineData & SoCo vector parser.

Used by typeset/scripts/export_layouts.py, patch_text.py, and ocr_audit.py
so balanced EngineDict / FontSet parsing is maintained in a single module.
"""
from __future__ import annotations

import atexit
import json
import math
import os
import re
import struct
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from config import AUDIT_DIR  # noqa: E402

PSD_CACHE_VERSION = 5
_PSD_CACHE_PATH = AUDIT_DIR / "psd_meta_cache.json"
_PSD_CACHE_LOCK = threading.Lock()
_PSD_CACHE: dict[str, dict[str, Any]] | None = None
_PSD_CACHE_DIRTY = False


def _load_psd_cache() -> dict[str, dict[str, Any]]:
    global _PSD_CACHE
    with _PSD_CACHE_LOCK:
        if _PSD_CACHE is None:
            if _PSD_CACHE_PATH.is_file():
                try:
                    raw = json.loads(_PSD_CACHE_PATH.read_text(encoding="utf-8"))
                    _PSD_CACHE = raw if isinstance(raw, dict) else {}
                except Exception:
                    _PSD_CACHE = {}
            else:
                _PSD_CACHE = {}
        return _PSD_CACHE


def flush_psd_cache() -> None:
    """Persist dirty in-memory PSD metadata cache atomically to disk."""
    global _PSD_CACHE_DIRTY
    with _PSD_CACHE_LOCK:
        if _PSD_CACHE is None or not _PSD_CACHE_DIRTY:
            return
        _PSD_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(_PSD_CACHE, ensure_ascii=False, separators=(",", ":"))
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=_PSD_CACHE_PATH.parent, prefix=".psd_cache_", suffix=".tmp", delete=False
        ) as tf:
            tf.write(payload)
            tmp_p = Path(tf.name)
        os.replace(tmp_p, _PSD_CACHE_PATH)
        _PSD_CACHE_DIRTY = False


atexit.register(flush_psd_cache)


def find_balanced_block(
    buf: bytes, start: int, open_tok: bytes, close_tok: bytes
) -> tuple[bytes, int]:
    """Extract balanced << ... >> or [ ... ] block starting at or right after open_tok."""
    depth = 0
    i = start
    n = len(buf)
    lo = len(open_tok)
    lc = len(close_tok)
    b_start = -1
    in_str = False
    while i < n:
        if in_str:
            if buf[i] == 0x5C:  # backslash escape
                i += 2
                continue
            if buf[i] == 0x29:  # ')'
                in_str = False
            i += 1
            continue
        if buf[i] == 0x28:  # '('
            in_str = True
            i += 1
            continue
        if buf[i : i + lo] == open_tok:
            if depth == 0:
                b_start = i + lo
            depth += 1
            i += lo
            continue
        if buf[i : i + lc] == close_tok and depth > 0:
            depth -= 1
            if depth == 0:
                return buf[b_start:i], i + lc
            i += lc
            continue
        i += 1
    return b"", n


_find_balanced_block = find_balanced_block


def decode_pdf_str(raw: bytes) -> str:
    """Decode PDF-style EngineData parenthesized string (UTF-16-BE BOM or Latin1)."""
    raw = re.sub(rb"\\([\\()])", rb"\1", raw)
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", errors="replace").rstrip("\x00")
    return raw.decode("latin1", errors="replace").rstrip("\x00")


_decode_pdf_str = decode_pdf_str


def extract_fontset(payload: bytes) -> list[str]:
    """Extract ordered /FontSet /Name entries using balanced bracket scanning."""
    idx_fs = payload.find(b"/FontSet")
    search_buf = b""
    if idx_fs != -1:
        search_buf, _ = find_balanced_block(payload, idx_fs + len(b"/FontSet"), b"[", b"]")
    if not search_buf:
        search_buf = payload
    fontset: list[str] = []
    for m in re.finditer(rb"/Name\s*\(((?:\\.|[^\\)])*)\)", search_buf, re.S):
        fontset.append(decode_pdf_str(m.group(1)))
    return fontset


_PROP_REGEX_CACHE: dict[bytes, re.Pattern[bytes]] = {}
_FC_RE = re.compile(
    rb"/FillColor\s*<<[^<>]*/Values\s*\[\s*([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s+([0-9.]+)\s*\]",
    re.S,
)


def _extract_run_prop(sd: bytes, key: bytes) -> bytes | None:
    rx = _PROP_REGEX_CACHE.get(key)
    if rx is None:
        rx = re.compile(key + rb"\s+([^\s\]>]+)")
        _PROP_REGEX_CACHE[key] = rx
    m = rx.search(sd)
    return m.group(1) if m else None


def parse_engine_runs(payload: bytes, fontset: list[str], txt_len: int) -> list[dict[str, Any]]:
    """Parse /EngineDict /StyleRun into per-character slices with StyleSheetData attributes."""
    idx_ed = payload.find(b"/EngineDict")
    if idx_ed == -1:
        return []
    sub = payload[idx_ed:]
    idx_sr = sub.find(b"/StyleRun")
    if idx_sr == -1:
        return []
    sub_sr = sub[idx_sr:]
    idx_ra = sub_sr.find(b"/RunArray")
    idx_rla = sub_sr.find(b"/RunLengthArray")
    if idx_ra == -1 or idx_rla == -1:
        return []

    ra_bytes, _ = find_balanced_block(sub_sr, idx_ra + len(b"/RunArray"), b"[", b"]")
    rla_bytes, _ = find_balanced_block(sub_sr, idx_rla + len(b"/RunLengthArray"), b"[", b"]")
    lengths = [int(x) for x in re.findall(rb"-?\d+", rla_bytes)]
    if not lengths:
        return []

    run_blocks: list[bytes] = []
    pos = 0
    n = len(ra_bytes)
    while pos < n:
        nxt = ra_bytes.find(b"<<", pos)
        if nxt == -1:
            break
        blk, end_p = find_balanced_block(ra_bytes, nxt, b"<<", b">>")
        run_blocks.append(blk)
        pos = end_p

    runs: list[dict[str, Any]] = []
    cur = 0
    for idx, rlen in enumerate(lengths):
        blk = run_blocks[idx] if idx < len(run_blocks) else b""
        idx_sd = blk.find(b"/StyleSheetData")
        sd = blk
        if idx_sd != -1:
            sd_blk, _ = find_balanced_block(blk, idx_sd + len(b"/StyleSheetData"), b"<<", b">>")
            if sd_blk:
                sd = sd_blk

        def _f(key: bytes, default: float | None = None) -> float | None:
            v = _extract_run_prop(sd, key)
            if v is None:
                return default
            try:
                return float(v)
            except ValueError:
                return default

        def _i(key: bytes, default: int | None = None) -> int | None:
            v = _extract_run_prop(sd, key)
            if v is None:
                return default
            try:
                return int(float(v))
            except ValueError:
                return default

        def _b(key: bytes, default: bool | None = None) -> bool | None:
            v = _extract_run_prop(sd, key)
            if v is None:
                return default
            return v == b"true"

        f_idx = _i(b"/Font", 0)
        f_name = fontset[f_idx] if (f_idx is not None and 0 <= f_idx < len(fontset)) else ""
        bdir = _i(b"/BaselineDirection", None)
        fc_m = _FC_RE.search(sd)
        run_rgb: list[int] | None = None
        if fc_m:
            run_rgb = [
                max(0, min(255, int(round(float(fc_m.group(2)) * 255.0)))),
                max(0, min(255, int(round(float(fc_m.group(3)) * 255.0)))),
                max(0, min(255, int(round(float(fc_m.group(4)) * 255.0)))),
            ]
        runs.append(
            {
                "from": cur,
                "to": min(txt_len, cur + rlen) if cur < txt_len else txt_len,
                "raw_to": cur + rlen,
                "font": f_name,
                "font_size": _f(b"/FontSize", None),
                "tsume": _f(b"/Tsume", 0.0),
                "tracking": _f(b"/Tracking", 0.0),
                "baseline_dir": bdir,
                "baseline_shift": _f(b"/BaselineShift", 0.0),
                "leading": _f(b"/Leading", None),
                "auto_leading": _b(b"/AutoLeading", True),
                "h_scale": _f(b"/HorizontalScale", 1.0),
                "faux_bold": _b(b"/FauxBold", False),
                "rgb": run_rgb,
                "auto_kern": None,
            }
        )
        cur += rlen
    return runs


_TXT2_AK_MAP = {0: "manual", 1: "metricsKern", 2: "opticalKern"}


def _txt2_get_key(buf: bytes, target_key: bytes) -> bytes | None:
    """Shallow-scan a Txt2 dictionary buffer and return the raw value block for `/target_key`."""
    i = 0
    ln = len(buf)
    t_len = len(target_key)
    while i < ln:
        while i < ln and buf[i : i + 1] in b" \t\r\n":
            i += 1
        if i >= ln:
            break
        if buf[i : i + 1] == b"/":
            m = re.match(rb"/([A-Za-z0-9_]+)", buf[i : i + 32])
            if not m:
                i += 1
                continue
            key_b = m.group(1)
            i += len(m.group(0))
            while i < ln and buf[i : i + 1] in b" \t\r\n":
                i += 1
            is_match = len(key_b) == t_len and key_b == target_key
            if buf[i : i + 2] == b"<<":
                blk, i = find_balanced_block(buf, i, b"<<", b">>")
                if is_match:
                    return blk
            elif buf[i : i + 1] == b"[":
                blk, i = find_balanced_block(buf, i, b"[", b"]")
                if is_match:
                    return blk
            elif buf[i : i + 1] == b"(":
                i += 1
                while i < ln:
                    if buf[i] == 0x5C:
                        i += 2
                    elif buf[i] == 0x29:
                        i += 1
                        break
                    else:
                        i += 1
            else:
                st = i
                while i < ln and buf[i : i + 1] not in b" \t\r\n/<>[]":
                    i += 1
                if is_match:
                    return buf[st:i]
        else:
            i += 1
    return None


def _parse_txt2_story_autokerns(txt2_raw: bytes) -> list[list[tuple[int, int, str]]]:
    """Return per-story list of `(from, to, auto_kern_str)` from global `8BIMTxt2`."""
    if not txt2_raw:
        return []
    default_ak_id = 1
    sec0 = _txt2_get_key(txt2_raw, b"0")
    if sec0:
        s5 = _txt2_get_key(sec0, b"5")
        arr0 = _txt2_get_key(s5, b"0") if s5 else None
        if arr0:
            nx0 = arr0.find(b"<<")
            if nx0 != -1:
                blk0, _ = find_balanced_block(arr0, nx0, b"<<", b">>")
                d0 = _txt2_get_key(blk0, b"0")
                d6 = _txt2_get_key(d0, b"6") if d0 else None
                ak_b = _txt2_get_key(d6, b"11") if d6 else None
                if ak_b is not None:
                    try:
                        default_ak_id = int(ak_b)
                    except ValueError:
                        pass

    sec1 = _txt2_get_key(txt2_raw, b"1")
    arr11 = _txt2_get_key(sec1, b"1") if sec1 else None
    if not arr11:
        return []

    stories: list[list[tuple[int, int, str]]] = []
    p = 0
    n_arr = len(arr11)
    while p < n_arr:
        nx = arr11.find(b"<<", p)
        if nx == -1:
            break
        sblk, p = find_balanced_block(arr11, nx, b"<<", b">>")
        s0 = _txt2_get_key(sblk, b"0")
        s6 = _txt2_get_key(s0, b"6") if s0 else None
        sr_arr = _txt2_get_key(s6, b"0") if s6 else None
        story_runs: list[tuple[int, int, str]] = []
        if sr_arr:
            rp = 0
            cur = 0
            n_sr = len(sr_arr)
            while rp < n_sr:
                rnx = sr_arr.find(b"<<", rp)
                if rnx == -1:
                    break
                rblk, rp = find_balanced_block(sr_arr, rnx, b"<<", b">>")
                r0 = _txt2_get_key(rblk, b"0")
                r0_0 = _txt2_get_key(r0, b"0") if r0 else None
                r6 = _txt2_get_key(r0_0, b"6") if r0_0 else (_txt2_get_key(r0, b"6") if r0 else None)
                ak_b = _txt2_get_key(r6, b"11") if r6 else None
                rl_b = _txt2_get_key(rblk, b"1")
                try:
                    ak_id = int(ak_b) if ak_b is not None else default_ak_id
                except ValueError:
                    ak_id = default_ak_id
                try:
                    rlen = int(rl_b) if rl_b is not None else 0
                except ValueError:
                    rlen = 0
                ak_str = _TXT2_AK_MAP.get(ak_id, "metricsKern")
                story_runs.append((cur, cur + max(0, rlen), ak_str))
                cur += max(0, rlen)
        stories.append(story_runs)
    return stories


def _desc_u32(b: bytes, pos: int) -> tuple[int, int]:
    return struct.unpack_from(">I", b, pos)[0], pos + 4


def _desc_i32(b: bytes, pos: int) -> tuple[int, int]:
    return struct.unpack_from(">i", b, pos)[0], pos + 4


def _desc_f64(b: bytes, pos: int) -> tuple[float, int]:
    return struct.unpack_from(">d", b, pos)[0], pos + 8


def _desc_unicode_str(b: bytes, pos: int) -> tuple[str, int]:
    n, pos = _desc_u32(b, pos)
    s = b[pos : pos + n * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
    return s, pos + n * 2


def _desc_class_id(b: bytes, pos: int) -> tuple[str, int]:
    n, pos = _desc_u32(b, pos)
    sz = 4 if n == 0 else n
    return b[pos : pos + sz].decode("latin1", errors="replace"), pos + sz


def _desc_read_ostype(b: bytes, pos: int) -> tuple[Any, int]:
    """Decode one tagged value inside a Photoshop ActionDescriptor."""
    ost = b[pos : pos + 4].decode("latin1", errors="replace")
    pos += 4
    if ost in ("Objc", "GlbO"):
        return _desc_read_object(b, pos)
    if ost == "VlLs":
        cnt, pos = _desc_u32(b, pos)
        items: list[Any] = []
        for _ in range(cnt):
            v, pos = _desc_read_ostype(b, pos)
            items.append(v)
        return items, pos
    if ost == "doub":
        return _desc_f64(b, pos)
    if ost == "UntF":
        unit = b[pos : pos + 4].decode("latin1", errors="replace")
        val, pos = _desc_f64(b, pos + 4)
        return {"unit": unit, "value": val}, pos
    if ost == "TEXT":
        return _desc_unicode_str(b, pos)
    if ost == "enum":
        t_id, pos = _desc_class_id(b, pos)
        e_id, pos = _desc_class_id(b, pos)
        return f"{t_id}.{e_id}", pos
    if ost == "long":
        return _desc_i32(b, pos)
    if ost == "comp":
        return struct.unpack_from(">q", b, pos)[0], pos + 8
    if ost == "bool":
        return bool(b[pos]), pos + 1
    if ost in ("type", "GlbC"):
        _, pos = _desc_unicode_str(b, pos)
        cid, pos = _desc_class_id(b, pos)
        return cid, pos
    if ost in ("alis", "tdta"):
        n, pos = _desc_u32(b, pos)
        return b[pos : pos + n], pos + n
    if ost == "obj ":
        cnt, pos = _desc_u32(b, pos)
        for _ in range(cnt):
            rt = b[pos : pos + 4].decode("latin1", errors="replace")
            pos += 4
            if rt == "prop":
                _, pos = _desc_unicode_str(b, pos)
                _, pos = _desc_class_id(b, pos)
                _, pos = _desc_class_id(b, pos)
            elif rt == "Clss":
                _, pos = _desc_unicode_str(b, pos)
                _, pos = _desc_class_id(b, pos)
            elif rt == "Enmr":
                _, pos = _desc_unicode_str(b, pos)
                _, pos = _desc_class_id(b, pos)
                _, pos = _desc_class_id(b, pos)
                _, pos = _desc_class_id(b, pos)
            elif rt == "rele":
                _, pos = _desc_unicode_str(b, pos)
                _, pos = _desc_class_id(b, pos)
                _, pos = _desc_i32(b, pos)
            elif rt in ("Idnt", "indx"):
                _, pos = _desc_i32(b, pos)
            elif rt == "name":
                _, pos = _desc_unicode_str(b, pos)
        return None, pos
    raise ValueError(f"Unsupported ActionDescriptor ostype: {ost!r}")


def _desc_read_object(b: bytes, pos: int) -> tuple[dict[str, Any], int]:
    """Decode a Photoshop ActionDescriptor object into a dict."""
    _, pos = _desc_unicode_str(b, pos)
    cid, pos = _desc_class_id(b, pos)
    cnt, pos = _desc_u32(b, pos)
    out: dict[str, Any] = {"__class__": cid}
    for _ in range(cnt):
        key, pos = _desc_class_id(b, pos)
        val, pos = _desc_read_ostype(b, pos)
        out[key] = val
    return out, pos


def _fx_color_rgb(c: Any) -> list[int] | None:
    if not isinstance(c, dict):
        return None
    if "Rd  " in c and "Grn " in c and "Bl  " in c:
        return [
            max(0, min(255, int(round(float(c["Rd  "]))))),
            max(0, min(255, int(round(float(c["Grn "]))))),
            max(0, min(255, int(round(float(c["Bl  "]))))),
        ]
    if "Gry " in c:
        g = max(0, min(255, int(round(float(c["Gry "])))))
        return [g, g, g]
    return None


def _fx_num(v: Any) -> float | None:
    if isinstance(v, dict) and "value" in v:
        return round(float(v["value"]), 2)
    if isinstance(v, (int, float)):
        return round(float(v), 2)
    return None


def _extract_fx_summary(desc: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize enabled layer effects (stroke/outer_glow/drop_shadow/color_overlay/etc.)."""
    if not isinstance(desc, dict) or desc.get("masterFXSwitch") is False:
        return None
    out: dict[str, Any] = {}
    spec_map = (
        ("FrFX", "frameFXMulti", "stroke"),
        ("OrGl", "outerGlowMulti", "outer_glow"),
        ("DrSh", "dropShadowMulti", "drop_shadow"),
        ("SoFi", "solidFillMulti", "color_overlay"),
        ("ebbl", None, "bevel_emboss"),
        ("IrSh", "innerShadowMulti", "inner_shadow"),
        ("IrGl", None, "inner_glow"),
        ("ChFX", None, "satin"),
        ("GrFl", "gradientFillMulti", "gradient_overlay"),
        ("patternFill", None, "pattern_overlay"),
    )
    for key, multi_key, out_name in spec_map:
        raw_multi = desc.get(multi_key) if multi_key else None
        if isinstance(raw_multi, list):
            raw_list = raw_multi
        elif isinstance(desc.get(key), dict):
            raw_list = [desc[key]]
        else:
            raw_list = []
        items: list[dict[str, Any]] = []
        for it in raw_list:
            if not isinstance(it, dict) or not it.get("enab", False):
                continue
            entry: dict[str, Any] = {}
            rgb = _fx_color_rgb(it.get("Clr "))
            if rgb is not None:
                entry["rgb"] = rgb
            sz = _fx_num(it.get("Sz  "))
            if sz is not None:
                entry["size"] = sz
            blur = _fx_num(it.get("blur"))
            if blur is not None:
                entry["blur"] = blur
            opct = _fx_num(it.get("Opct"))
            if opct is not None:
                entry["opacity"] = opct
            if not entry:
                entry["enabled"] = True
            items.append(entry)
        if items:
            out[out_name] = items if len(items) > 1 else items[0]
    return out or None


def parse_layer_effects_raw(payload: bytes) -> dict[str, Any] | None:
    """Parse raw `8BIMlfx2` or `8BIMlmfx` payload into a compact normalized effects dict."""
    if not payload or len(payload) <= 8:
        return None
    try:
        desc, _ = _desc_read_object(payload, 8)
        return _extract_fx_summary(desc)
    except Exception:
        return None


def _merge_fx_dicts(fx_list: list[dict[str, Any] | None]) -> dict[str, Any] | None:
    merged: dict[str, Any] = {}
    for fx in fx_list:
        if fx:
            merged.update(fx)
    return merged or None


_FX_SKIP_GROUPS = ("去字", "素材", "参考", "日文", "原图", "INDEX", "设计", "新约", "创约")
_FX_GENERIC_GROUPS = frozenset({"竖", "横", "竖排", "横排", "嵌字", "文字", "对白", "对话", "正文", "目录"})
_FX_KEY_ORDER = (
    "stroke",
    "outer_glow",
    "drop_shadow",
    "color_overlay",
    "bevel_emboss",
    "inner_shadow",
    "inner_glow",
    "satin",
    "gradient_overlay",
    "pattern_overlay",
)
_FX_PAIR_COMPARE_KEYS = ("stroke", "outer_glow", "drop_shadow", "color_overlay")
_DIRTY_TEXT_FX = ("bevel_emboss", "inner_shadow", "satin", "pattern_overlay")


def _fx_first_entry(fx: dict[str, Any], key: str) -> dict[str, Any] | None:
    val = fx.get(key)
    if isinstance(val, list):
        return val[0] if val else None
    return val if isinstance(val, dict) else None


def _format_fx_brief(fx: dict[str, Any]) -> str:
    parts: list[str] = []
    for k in _FX_KEY_ORDER:
        if k not in fx:
            continue
        ent = _fx_first_entry(fx, k)
        if not ent:
            continue
        segs = [k]
        if ent.get("rgb") is not None:
            r, g, b = ent["rgb"]
            segs.append(f"rgb=[{r},{g},{b}]")
        if ent.get("size") is not None:
            segs.append(f"sz={ent['size']}")
        if ent.get("blur") is not None:
            segs.append(f"blur={ent['blur']}")
        parts.append(" ".join(segs))
    return " + ".join(parts)


def _fx_signature(fx: dict[str, Any]) -> str:
    return json.dumps({k: fx[k] for k in _FX_KEY_ORDER if k in fx}, sort_keys=True, ensure_ascii=False)


def _primary_fx_rgb(fx: dict[str, Any]) -> tuple[str, list[int]] | None:
    for k in ("stroke", "outer_glow", "color_overlay", "drop_shadow"):
        ent = _fx_first_entry(fx, k)
        if ent and ent.get("rgb") is not None:
            return k, ent["rgb"]
    return None


def _strip_role_prefix(name: str) -> tuple[str, str]:
    nm = name.strip()
    for pfx in ("右", "左", "上", "下"):
        if nm == pfx or nm.startswith(pfx + " "):
            return pfx, nm[len(pfx):]
    return "", nm


def summarize_psd_text_effects(
    parsed: dict[str, Any],
    *,
    is_contents: bool = False,
) -> tuple[list[str], list[str]]:
    """Summarize visible text layer effects and detect stroke/glow mixing or color drift.

    Returns (summary_lines, anomaly_alerts).
    """
    if not parsed or "layers" not in parsed:
        return [], []

    items: list[dict[str, Any]] = []
    for L in parsed.get("layers", []):
        if not L.get("visible") or not L.get("is_text"):
            continue
        gp = L.get("group_path") or []
        gp_str = "/".join(gp)
        if any(sk in gp_str for sk in _FX_SKIP_GROUPS):
            continue
        eff = _merge_fx_dicts([L.get("inherited_effects"), L.get("effects")])
        if not eff:
            continue
        nm = str(L.get("name") or "").strip()
        lbl = f"{gp_str}/{nm}" if gp_str else nm
        items.append({
            "label": lbl,
            "name": nm,
            "text": str(L.get("text") or "").strip(),
            "gp": tuple(gp),
            "eff": eff,
            "sig": _fx_signature(eff),
            "brief": _format_fx_brief(eff),
        })

    if not items:
        return [], []

    by_sig: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        by_sig.setdefault(it["sig"], []).append(it)

    summary_lines: list[str] = []
    if len(by_sig) == 1:
        only = items[0]["brief"]
        summary_lines.append(f"全图 {len(items)} 个带特效文字层统一: {only}")
    else:
        for grp in by_sig.values():
            brief = grp[0]["brief"]
            lbls = ", ".join(x["label"] for x in grp[:8])
            if len(grp) > 8:
                lbls += f" 等共{len(grp)}层"
            summary_lines.append(f"{brief}: {lbls}")

    alerts: list[str] = []
    comparable_items = []
    for it in items:
        nm_t = it["name"]
        txt_t = it.get("text") or ""
        is_vol_badge = (
            nm_t.isdigit()
            or txt_t.isdigit()
            or nm_t in ("SS", "SS2", "SP")
            or txt_t in ("SS", "SS2", "SP")
        )
        if is_vol_badge:
            continue
        comparable_items.append(it)
        dirty_hits = [dk for dk in _DIRTY_TEXT_FX if dk in it["eff"]]
        if dirty_hits:
            alerts.append(f"异常脏图层样式({','.join(dirty_hits)}): {it['label']} -> {it['brief']}")

    if is_contents:
        return summary_lines, alerts
    stroke_only = [it for it in comparable_items if "stroke" in it["eff"] and "outer_glow" not in it["eff"]]
    glow_no_stroke = [it for it in comparable_items if "outer_glow" in it["eff"] and "stroke" not in it["eff"]]
    if stroke_only and glow_no_stroke:
        for it in glow_no_stroke:
            alerts.append(f"混用外发光（同图其余层为纯描边）: {it['label']} -> {it['brief']}")

    def _compare_pair(a: dict[str, Any], b: dict[str, Any], ctx: str) -> None:
        if "outer_glow" in a["eff"] and "stroke" not in a["eff"] and a in glow_no_stroke and stroke_only:
            return
        if "outer_glow" in b["eff"] and "stroke" not in b["eff"] and b in glow_no_stroke and stroke_only:
            return
        ka_set = {k for k in _FX_PAIR_COMPARE_KEYS if k in a["eff"]}
        kb_set = {k for k in _FX_PAIR_COMPARE_KEYS if k in b["eff"]}
        if ka_set != kb_set:
            alerts.append(f"{ctx}特效类型不一致: {a['label']} ({a['brief']}) vs {b['label']} ({b['brief']})")
            return
        pa = _primary_fx_rgb(a["eff"])
        pb = _primary_fx_rgb(b["eff"])
        if pa and pb:
            diff = max(abs(pa[1][i] - pb[1][i]) for i in range(3))
            if diff > 15:
                alerts.append(f"{ctx}描边/发光颜色不一致: {a['label']} ({a['brief']}) vs {b['label']} ({b['brief']})")

    # Check within non-empty, non-generic single-character component groups
    by_gp: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for it in items:
        if it["gp"]:
            by_gp.setdefault(it["gp"], []).append(it)
    for gp, grp in by_gp.items():
        if gp[-1].strip() in _FX_GENERIC_GROUPS:
            continue
        if not (2 <= len(grp) <= 3):
            continue
        if len({x["name"] for x in grp}) != len(grp):
            continue
        anchor = grp[0]
        for other in grp[1:]:
            _compare_pair(anchor, other, f"同组({'/'.join(gp)})")

    # Check paired sibling layers (e.g. 右/左, 上/下 + matching suffix)
    by_pair_key: dict[tuple[tuple[str, ...], str, str], dict[str, dict[str, Any]]] = {}
    for it in items:
        role_pfx, suffix = _strip_role_prefix(it["name"])
        if role_pfx in ("右", "左"):
            by_pair_key.setdefault((it["gp"], "RL", suffix), {})[role_pfx] = it
        elif role_pfx in ("上", "下"):
            by_pair_key.setdefault((it["gp"], "TB", suffix), {})[role_pfx] = it
    for pair_map in by_pair_key.values():
        if "右" in pair_map and "左" in pair_map:
            _compare_pair(pair_map["右"], pair_map["左"], "配对图层")
        if "上" in pair_map and "下" in pair_map:
            _compare_pair(pair_map["上"], pair_map["下"], "配对图层")

    return summary_lines, alerts


def parse_psd_detailed(path: Path, use_cache: bool = True) -> dict[str, Any]:
    """Stream PSD headers & layer metadata records with mtime/size-keyed persistent cache."""
    global _PSD_CACHE_DIRTY
    path = Path(path)
    try:
        st = path.stat()
    except OSError as exc:
        return {"error": f"stat failed: {exc}"}

    cache_key = f"v{PSD_CACHE_VERSION}|{path.resolve()}"
    if use_cache:
        cache = _load_psd_cache()
        with _PSD_CACHE_LOCK:
            hit = cache.get(cache_key)
        if hit and hit.get("size_bytes") == st.st_size and hit.get("mtime_ns") == st.st_mtime_ns:
            layers_cached = hit["layers"]
            return {
                "size": hit["size"],
                "layers": layers_cached,
                "top_to_bot": list(reversed(layers_cached)),
            }

    with path.open("rb") as f:
        hdr = f.read(26)
        if len(hdr) < 26 or hdr[:4] != b"8BPS":
            return {"error": f"bad magic {hdr[:4]!r}"}
        version, = struct.unpack(">H", hdr[4:6])
        if version not in (1, 2):
            return {"error": f"unsupported PSD version {version}"}
        _, height, width, _, _ = struct.unpack(">HIIHH", hdr[12:26])

        cm_len_b = f.read(4)
        if len(cm_len_b) < 4:
            return {"error": "truncated color mode"}
        cm_len, = struct.unpack(">I", cm_len_b)
        if cm_len:
            f.seek(cm_len, 1)

        ir_len_b = f.read(4)
        if len(ir_len_b) < 4:
            return {"error": "truncated image resources"}
        ir_len, = struct.unpack(">I", ir_len_b)
        if ir_len:
            f.seek(ir_len, 1)

        lmi_len_b = f.read(4)
        if len(lmi_len_b) < 4:
            return {"error": "truncated layer & mask section"}
        lmi_len, = struct.unpack(">I", lmi_len_b)
        if not lmi_len:
            layers = []
            res = {"size": [width, height], "layers": layers, "top_to_bot": []}
            if use_cache:
                cache = _load_psd_cache()
                with _PSD_CACHE_LOCK:
                    cache[cache_key] = {"size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns, "size": [width, height], "layers": layers}
                    _PSD_CACHE_DIRTY = True
            return res

        li_hdr_len = 4 if version == 1 else 8
        li_fmt = ">I" if version == 1 else ">Q"
        li_len_b = f.read(li_hdr_len)
        if len(li_len_b) < li_hdr_len:
            return {"error": "truncated layer info"}
        li_len, = struct.unpack(li_fmt, li_len_b)
        if not li_len:
            layers = []
            res = {"size": [width, height], "layers": layers, "top_to_bot": []}
            if use_cache:
                cache = _load_psd_cache()
                with _PSD_CACHE_LOCK:
                    cache[cache_key] = {"size_bytes": st.st_size, "mtime_ns": st.st_mtime_ns, "size": [width, height], "layers": layers}
                    _PSD_CACHE_DIRTY = True
            return res

        lmi_end = f.tell() + lmi_len - li_hdr_len
        li_end = f.tell() + li_len
        lc_b = f.read(2)
        if len(lc_b) < 2:
            return {"error": "truncated layer count"}
        layer_count, = struct.unpack(">h", lc_b)
        n_layers = abs(layer_count)
        ch_rec_sz = 6 if version == 1 else 10

        layers: list[dict[str, Any]] = []
        for li in range(n_layers):
            rec = f.read(18)
            if len(rec) < 18:
                return {"error": f"truncated layer record {li}"}
            top, left, bottom, right, ch_count = struct.unpack(">iiiiH", rec)
            if ch_count:
                f.seek(ch_count * ch_rec_sz, 1)
            blend_hdr = f.read(16)
            if len(blend_hdr) < 16:
                return {"error": f"truncated layer blend hdr {li}"}
            flags = blend_hdr[10]
            extra_len, = struct.unpack(">I", blend_hdr[12:16])
            extra = f.read(extra_len) if extra_len else b""
            if len(extra) < extra_len:
                return {"error": f"truncated layer extra {li}"}

            p = 0
            extra_end = len(extra)
            mask_len, = struct.unpack(">I", extra[p : p + 4])
            p += 4 + mask_len
            br_len, = struct.unpack(">I", extra[p : p + 4])
            p += 4 + br_len
            name_len = extra[p]
            pascal_name = extra[p + 1 : p + 1 + name_len].decode("gbk", errors="replace")
            p += 1 + name_len
            while p % 4 != 0:
                p += 1

            unicode_name = None
            tysh_texts: list[str] = []
            fallback_texts: list[str] = []
            fontset: list[str] = []
            active_fonts: list[str] = []
            runs: list[dict[str, Any]] = []
            raw_orientation = None
            matrix = None
            text_index = None
            layer_id = None
            add_keys: list[str] = []
            lsct_type = None
            lmfx_payload: bytes | None = None
            lfx2_payload: bytes | None = None

            while p + 12 <= extra_end:
                sig = extra[p : p + 4]
                if sig not in (b"8BIM", b"8B64"):
                    break
                key = extra[p + 4 : p + 8].decode("ascii", errors="replace")
                add_keys.append(key)
                if version == 2 and key in (
                    "LMsk", "Lr16", "Lr32", "Layr", "Mt16", "Mt32", "Mtrn",
                    "Alph", "FMsk", "lnk2", "FEid", "FXid", "PxSD",
                ):
                    dlen, = struct.unpack(">Q", extra[p + 8 : p + 16])
                    dstart = p + 16
                else:
                    dlen, = struct.unpack(">I", extra[p + 8 : p + 12])
                    dstart = p + 12
                payload = extra[dstart : dstart + dlen]

                if key == "lyid" and len(payload) == 4:
                    layer_id, = struct.unpack(">I", payload)
                elif key == "luni" and len(payload) >= 4:
                    uc_len, = struct.unpack(">I", payload[:4])
                    unicode_name = payload[4 : 4 + uc_len * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
                elif key in ("lsct", "lsdk") and len(payload) >= 4:
                    lsct_type, = struct.unpack(">I", payload[:4])
                elif key == "lmfx" and len(payload) > 8:
                    lmfx_payload = payload
                elif key == "lfx2" and len(payload) > 8:
                    lfx2_payload = payload
                elif key in ("TySh", "tySh"):
                    if len(payload) >= 50:
                        try:
                            matrix = [round(v, 4) for v in struct.unpack(">6d", payload[2:50])]
                        except Exception:
                            pass
                    m_ti = re.search(rb"TextIndexlong(.{4})", payload, re.S)
                    if m_ti:
                        text_index, = struct.unpack(">I", m_ti.group(1))
                    idx_txt = payload.find(b"Txt TEXT")
                    if idx_txt != -1 and idx_txt + 12 <= len(payload):
                        clen, = struct.unpack(">I", payload[idx_txt + 8 : idx_txt + 12])
                        raw_t = payload[idx_txt + 12 : idx_txt + 12 + clen * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
                        tysh_texts.append(raw_t)
                    if not tysh_texts and b"/Text" in payload:
                        for m in re.finditer(rb"/Text\s*\(\xfe\xff(.*?)\)", payload, re.S):
                            fallback_texts.append(m.group(1).decode("utf-16-be", errors="replace"))
                    m_ornt = re.search(rb"Ornt.{0,16}(Vrtc|Hrzn)", payload, re.S)
                    if m_ornt:
                        raw_orientation = "V" if m_ornt.group(1) == b"Vrtc" else "H"
                    fontset = extract_fontset(payload)
                    full_txt = "\r".join(tysh_texts)
                    runs = parse_engine_runs(payload, fontset, len(full_txt))
                    mat_scale = math.hypot(matrix[0], matrix[1]) if (matrix and len(matrix) >= 2) else 1.0
                    if mat_scale <= 0:
                        mat_scale = 1.0
                    for rn in runs:
                        if rn.get("font_size") is not None:
                            rn["eff_size"] = round(rn["font_size"] * mat_scale, 2)
                        if rn["font"] and rn["font"] not in active_fonts:
                            active_fonts.append(rn["font"])
                    if not active_fonts and fontset:
                        active_fonts = list(dict.fromkeys(fontset))

                p = dstart + dlen
                for pad in (0, 1, 2, 3):
                    if p + pad + 4 <= extra_end and extra[p + pad : p + pad + 4] in (b"8BIM", b"8B64"):
                        p += pad
                        break

            text = "\r".join(tysh_texts)
            primary_rgb = [0, 0, 0]
            for rn in runs:
                if rn.get("rgb") is None:
                    continue
                seg = text[rn["from"] : rn["to"]]
                if seg.strip("\r\n\t \u3000\xa0"):
                    primary_rgb = rn["rgb"]
                    break
            else:
                for rn in runs:
                    if rn.get("rgb") is not None:
                        primary_rgb = rn["rgb"]
                        break
            orientation = raw_orientation
            if ("TySh" in add_keys or "tySh" in add_keys) and orientation is None:
                bw, bh = right - left, bottom - top
                orientation = "V" if (bh > bw * 1.4 and len(text) >= 2 and "\r" not in text) else "H"

            layer_fx = parse_layer_effects_raw(lmfx_payload or lfx2_payload or b"")

            layers.append(
                {
                    "idx": li,
                    "layer_id": layer_id,
                    "name": unicode_name if unicode_name is not None else pascal_name,
                    "visible": not bool(flags & 2),
                    "bounds": [left, top, right, bottom],
                    "is_text": ("TySh" in add_keys or "tySh" in add_keys),
                    "is_solid_fill": ("SoCo" in add_keys or "vscg" in add_keys),
                    "lsct": lsct_type,
                    "text": text,
                    "raw_texts": tysh_texts,
                    "fallback_texts": fallback_texts,
                    "orientation": orientation,
                    "raw_orientation": raw_orientation,
                    "matrix": matrix,
                    "fontset": fontset,
                    "active_fonts": active_fonts,
                    "primary_rgb": primary_rgb,
                    "runs": runs,
                    "text_index": text_index,
                    "effects": layer_fx,
                    "inherited_effects": None,
                }
            )

        # Jump past layer pixel data to Global Additional Layer Info and extract 8BIMTxt2
        txt2_raw = None
        if li_end < lmi_end:
            f.seek(li_end, 0)
            if f.tell() + 4 <= lmi_end:
                gm_len, = struct.unpack(">I", f.read(4))
                if gm_len:
                    f.seek(gm_len, 1)
            while f.tell() + 12 <= lmi_end:
                sig = f.read(4)
                if sig not in (b"8BIM", b"8B64"):
                    if f.tell() >= 2:
                        f.seek(-2, 1)
                        sig = f.read(4)
                    if sig not in (b"8BIM", b"8B64"):
                        break
                gkey = f.read(4)
                if len(gkey) < 4:
                    break
                if version == 2 and gkey in (
                    b"LMsk", b"Lr16", b"Lr32", b"Layr", b"Mt16", b"Mt32", b"Mtrn",
                    b"Alph", b"FMsk", b"lnk2", b"FEid", b"FXid", b"PxSD",
                ):
                    if f.tell() + 8 > lmi_end:
                        break
                    gdlen, = struct.unpack(">Q", f.read(8))
                else:
                    if f.tell() + 4 > lmi_end:
                        break
                    gdlen, = struct.unpack(">I", f.read(4))
                if gkey == b"Txt2":
                    txt2_raw = f.read(gdlen)
                    break
                pad = (4 - (gdlen % 4)) % 4
                f.seek(gdlen + pad, 1)

        if txt2_raw:
            stories_ak = _parse_txt2_story_autokerns(txt2_raw)
            for L in layers:
                ti = L.get("text_index")
                if ti is None or not (0 <= ti < len(stories_ak)) or not L["runs"]:
                    continue
                ak_runs = stories_ak[ti]
                for rn in L["runs"]:
                    pos_c = rn["from"]
                    for a_s, a_e, a_val in ak_runs:
                        if a_s <= pos_c < a_e:
                            rn["auto_kern"] = a_val
                            break
                    else:
                        if ak_runs:
                            rn["auto_kern"] = ak_runs[-1][2]

    # Nesting group paths & inherited effects (PSD layer order is bottom-to-top)
    stack: list[str] = []
    fx_stack: list[dict[str, Any] | None] = []
    for L in reversed(layers):
        if L["lsct"] in (1, 2):
            L["group_path"] = list(stack)
            L["inherited_effects"] = _merge_fx_dicts(fx_stack)
            stack.append(L["name"])
            fx_stack.append(L.get("effects"))
        elif L["lsct"] == 3:
            if stack:
                stack.pop()
            if fx_stack:
                fx_stack.pop()
            L["group_path"] = list(stack)
            L["inherited_effects"] = _merge_fx_dicts(fx_stack)
        else:
            L["group_path"] = list(stack)
            L["inherited_effects"] = _merge_fx_dicts(fx_stack)

    if use_cache:
        cache = _load_psd_cache()
        with _PSD_CACHE_LOCK:
            cache[cache_key] = {
                "size_bytes": st.st_size,
                "mtime_ns": st.st_mtime_ns,
                "size": [width, height],
                "layers": layers,
            }
            _PSD_CACHE_DIRTY = True

    top_to_bot = list(reversed(layers))
    return {"size": [width, height], "layers": layers, "top_to_bot": top_to_bot}


def parse_psd_rich(path: Path) -> dict[str, Any]:
    """Compatibility wrapper returning legacy deep_audit.parse_psd_rich dict schema."""
    res = parse_psd_detailed(path)
    if "error" in res:
        return res
    rich_layers = []
    for L in res["layers"]:
        src_texts = L["raw_texts"] if L["raw_texts"] else L["fallback_texts"]
        rich_layers.append(
            {
                "name": L["name"],
                "visible": L["visible"],
                "bounds": L["bounds"],
                "is_text": L["is_text"],
                "lsct": L["lsct"],
                "active_fonts": L["active_fonts"],
                "texts": [t.replace("\r", "\\n") for t in src_texts],
                "orientation": L["raw_orientation"],
                "matrix": L["matrix"],
                "group_path": L["group_path"],
            }
        )
    return {"size": res["size"], "layers": rich_layers}
