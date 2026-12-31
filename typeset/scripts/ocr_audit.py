"""OCR + CV dual-channel audit & triage tool for index-X/typeset.

Combines:
1. PSD binary structure (true EngineData FontSet/Tracking/Scale/Frames + clean Layer 0 background).
2. NDLOCR-Lite ONNX (DEIM layout + PARSEQ Japanese text + block_rubi separation) on JP refs.
3. Align_jp_ref coarse-to-fine FFT-NCC registration mapping JP boxes into CN PSD coordinates.
4. RapidOCR ONNX on rendered batch_out/*.jpg (plus backup JP Latin/TOC detection).
5. Artwork collision checks on de-texted PSD Layer 0 + Japanese ruby/cluster/annotation logic.

Outputs machine-readable JSON, a Markdown review queue and optional diagnostic images.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
import re
import struct
import sys
import tempfile
import threading
import time
import zlib
from contextlib import suppress
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import cache
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import align_jp_ref as ajr  # noqa: E402
import deploy as bx  # noqa: E402
from lib import psd_locate as am  # noqa: E402
import config  # noqa: E402
from lib.psd_binary import _decode_pdf_str, _find_balanced_block, extract_fontset, parse_psd_detailed  # noqa: E402
from lib.rules import (  # noqa: E402
    FONT_SIZE_STANDARDS,
    VERT_PUNCT_CHARS,
    VERT_PUNCT_TSUME,
    is_s3_illustration_display_text,
    is_s3_11_locked_ruby,
)
import make_compare_sheets as mcs  # noqa: E402

# ---------------------------------------------------------------------------
# Constants & Series Rules
# ---------------------------------------------------------------------------

IGNORE_FALLBACK_FONTS = {
    "AdobeInvisFont",
    "PhotoshopKinsokuHard",
    "PhotoshopKinsokuSoft",
}

SPACE_ONLY_CHARS = set(" \t\r\n\u3000\xa0")

# Series legacy fonts that signal un-updated / stale S1 text layers
S1_LEGACY_BAD_FONTS = {
    "SourceHanSansCN-Medium",
    "SourceHanSansCN-Bold",
    "SourceHanSansCN-Heavy",
    "SourceHanSerifCN-Regular",
    "SourceHanSerifCN-Medium",
    "SourceHanSerifCN-SemiBold",
    "SourceHanSerifCN-Bold",
    "SourceHanSerifCN-Heavy",
    "SimHei",
    "SimSun",
    "DFPHeiW9",
    "FangSong",
    "FZLTHK--GBK1-0",
    "MicrosoftYaHei",
}

FONT_PATH_UI = r"C:\Windows\Fonts\msyh.ttc"


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")


@cache
def load_batch_tasks() -> dict[str, dict[str, Any]]:
    tasks: dict[str, dict[str, Any]] = {}
    if config.LAYOUTS_DIR.is_dir():
        for lf in sorted(config.LAYOUTS_DIR.glob("s*.json")):
            raw = json.loads(lf.read_text("utf-8"))
            ser = raw.get("series") or lf.stem.upper()
            for img_name in raw.get("images", {}):
                tasks[img_name] = {
                    "img_name": img_name,
                    "out_stem": Path(img_name).stem,
                    "series": ser,
                    "edits": [],
                    "manual_flags": [],
                }
    if config.EPUB_DIR.is_dir():
        for jpg in sorted(config.EPUB_DIR.rglob("*.jpg")):
            if "-cover" in jpg.name.lower() and "deputy" not in jpg.name.lower():
                continue
            if jpg.name not in tasks:
                vol = bx.infer_vol_from_name(jpg.name)
                ser = vol.split("_")[0] if vol else "OTHER"
                tasks[jpg.name] = {
                    "img_name": jpg.name,
                    "out_stem": jpg.stem,
                    "series": ser,
                    "edits": [],
                    "manual_flags": [],
                }
    return tasks


# ---------------------------------------------------------------------------
# PSD Binary + EngineData Parser & Clean Layer 0 Extractor
# ---------------------------------------------------------------------------

@dataclass
class PsdTextLayer:
    index: int
    name: str
    visible: bool
    bounds: list[int]  # [l, t, r, b]
    group_path: list[str]
    text: str
    orientation: str  # "vertical" | "horizontal"
    primary_fonts: list[str]
    all_fonts: list[str]
    min_tracking: float
    max_tracking: float
    min_scale_x: float
    min_scale_y: float
    font_sizes: list[float]
    rotated: bool
    matrix: list[float]
    punct_zume_vals: list[float] = field(default_factory=list)
    base_font_size: float | None = None
    min_cjk_body_tracking: float = 0.0
    auth_font_sizes: list[float] | None = None


@dataclass
class PsdFrameLayer:
    index: int
    name: str
    bounds: list[int]  # [l, t, r, b]
    group_path: list[str]


def _unpack_packbits(buf: bytes, expected_len: int) -> bytes:
    out = bytearray()
    i = 0
    while i < len(buf):
        h = buf[i]
        i += 1
        if h < 128:
            cnt = h + 1
            if i + cnt > len(buf):
                raise ValueError("Truncated PSD PackBits literal run")
            out.extend(buf[i : i + cnt])
            i += cnt
        elif h > 128:
            cnt = 257 - h
            if i >= len(buf):
                raise ValueError("Truncated PSD PackBits repeat run")
            out.extend(bytes([buf[i]]) * cnt)
            i += 1
        if len(out) > expected_len:
            raise ValueError("PSD PackBits row exceeds the layer width")
    if len(out) != expected_len:
        raise ValueError("PSD PackBits row is shorter than the layer width")
    return bytes(out)


def _read_psd_plane(data: bytes, width: int, height: int, version: int) -> np.ndarray:
    compression, = struct.unpack_from(">H", data)
    expected_size = width * height
    if compression == 0:
        pixels = data[2:]
    elif compression == 1:
        count_size = 2 if version == 1 else 4
        count_fmt = "H" if version == 1 else "I"
        row_sizes = struct.unpack_from(f">{height}{count_fmt}", data, 2)
        offset = 2 + height * count_size
        rows = []
        for size in row_sizes:
            if offset + size > len(data):
                raise ValueError("Truncated PSD PackBits row")
            rows.append(_unpack_packbits(data[offset : offset + size], width))
            offset += size
        pixels = b"".join(rows)
    elif compression in (2, 3):
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(data[2:], expected_size + 1)
        if not decoder.eof:
            raise ValueError("Truncated or oversized PSD ZIP channel")
    else:
        raise ValueError(f"Unsupported PSD channel compression {compression}")
    if len(pixels) != expected_size:
        raise ValueError("PSD channel size does not match layer bounds")
    plane = np.frombuffer(pixels, dtype=np.uint8).reshape(height, width)
    return np.cumsum(plane, axis=1, dtype=np.uint8) if compression == 3 else plane


def _parse_tysh_engine_data(payload: bytes, text: str) -> dict[str, Any]:
    """Extract true FontSet, per-run font usage, body tracking, scale, font sizes, direction."""
    fontset: list[str] = extract_fontset(payload)

    wd_m = re.search(rb"/WritingDirection\s+(-?\d+)", payload)
    writing_dir = int(wd_m.group(1)) if wd_m else None
    orientation = re.search(rb"Orntenum(?:\x00\x00\x00[\x00\x04])?Ornt(?:\x00\x00\x00[\x00\x04])?(Hrzn|Vrtc)", payload)
    if orientation:
        writing_dir = 2 if orientation[1] == b"Vrtc" else 0

    # Locate exact /StyleRun -> /RunArray and /RunLengthArray to stay aligned 1:1
    sr_m = re.search(rb"/StyleRun\s*<<(.*?)>>\s*/(?:ParagraphRun|GridInfo)", payload, re.S)
    if not sr_m:
        sr_m = re.search(rb"/StyleRun\s*<<(.*)", payload, re.S)
    sr_block = sr_m.group(1) if sr_m else payload

    ra_m = re.search(rb"/RunArray\s*\[(.*?)\]\s*/RunLengthArray\s*\[(.*?)\]", sr_block, re.S)
    if ra_m:
        sheet_blocks = re.findall(rb"/StyleSheetData\s*<<(.*?)>>", ra_m.group(1), re.S)
        run_lens = [int(x) for x in re.findall(rb"-?\d+", ra_m.group(2))]
    else:
        rla_m = re.search(rb"/RunLengthArray\s*\[(.*?)\]", sr_block, re.S)
        run_lens = [int(x) for x in re.findall(rb"-?\d+", rla_m.group(1))] if rla_m else []
        sheet_blocks = re.findall(rb"/StyleSheetData\s*<<(.*?)>>", sr_block, re.S)

    used_fonts_non_ws: list[str] = []
    all_used_fonts: list[str] = []
    body_trackings: list[float] = []
    scales_x: list[float] = []
    scales_y: list[float] = []
    font_sizes: list[float] = []
    tsume_vals: list[float] = []
    cjk_fs_weights: dict[float, int] = {}
    cjk_body_trks: list[float] = []
    re_cjk = re.compile(r"[\u4e00-\u9fff]")
    re_gloss = re.compile(r"（(?:[A-Za-z][A-Za-z0-9 \-]*|[？！]+)）")
    gloss_mask = [False] * len(text)
    for gm in re_gloss.finditer(text):
        if not re.fullmatch(r"（[？！]+）", gm.group(0)):
            for gi in range(gm.start(), gm.end()):
                gloss_mask[gi] = True

    punct_or_ws = set(" \t\r\n\u3000\xa0「」『』（）()【】[]—…—·•，。！？!?：:；;、")
    # Run lengths are UTF-16 code units and may include the final editor newline.
    utf16 = text.encode("utf-16-be")
    cursor = 0
    char_cursor = 0
    tracking_pattern = re.compile(rb"/Tracking\s+(-?\d*\.?\d+)")
    for run_index, (sb, rlen) in enumerate(zip(sheet_blocks, run_lens)):
        end = cursor + 2 * max(0, rlen)
        seg = utf16[cursor:end].decode("utf-16-be", errors="replace")
        cursor = end
        seg_start = char_cursor
        char_cursor += len(seg)
        if not seg:
            continue
        is_ws_only = all(c in SPACE_ONLY_CHARS for c in seg)
        body_chars = sum(1 for c in seg if c not in punct_or_ws)

        f_m = re.search(rb"/Font\s+(\d+)", sb)
        fname = None
        if f_m:
            fi = int(f_m.group(1))
            if 0 <= fi < len(fontset):
                fname = fontset[fi]

        if fname:
            if fname not in all_used_fonts and fname not in IGNORE_FALLBACK_FONTS:
                all_used_fonts.append(fname)
            if not is_ws_only and fname not in used_fonts_non_ws and fname not in IGNORE_FALLBACK_FONTS:
                used_fonts_non_ws.append(fname)

        trk_m = tracking_pattern.search(sb)
        trk_val = float(trk_m.group(1)) if trk_m else 0.0
        if trk_m and body_chars > 0:
            # Upright +α uses equal and opposite tracking to recenter α.
            compensated_plus = False
            next_run = run_index + 1
            if (
                writing_dir == 2 and seg == "+" and trk_val == -200
                and text[char_cursor:char_cursor + 1] == "α"
                and next_run < min(len(sheet_blocks), len(run_lens)) and run_lens[next_run] == 1
            ):
                alpha_tracking = tracking_pattern.search(sheet_blocks[next_run])
                compensated_plus = bool(
                    alpha_tracking and float(alpha_tracking.group(1)) == 200
                    and re.search(rb"/BaselineDirection\s+1\b", sb)
                    and re.search(rb"/BaselineDirection\s+1\b", sheet_blocks[next_run])
                )
            if not compensated_plus:
                body_trackings.append(trk_val)

        hs_m = re.search(rb"/HorizontalScale\s+(-?\d*\.?\d+)", sb)
        if hs_m and body_chars > 0:
            scales_x.append(float(hs_m.group(1)))

        vs_m = re.search(rb"/VerticalScale\s+(-?\d*\.?\d+)", sb)
        if vs_m and body_chars > 0:
            scales_y.append(float(vs_m.group(1)))

        fsz_m = re.search(rb"/FontSize\s+(-?\d*\.?\d+)", sb)
        fsz_val = float(fsz_m.group(1)) if fsz_m else None
        if fsz_val is not None and not is_ws_only:
            font_sizes.append(fsz_val)

        cjk_n = sum(
            1
            for off, ch in enumerate(seg)
            if (seg_start + off) < len(gloss_mask) and not gloss_mask[seg_start + off] and re_cjk.match(ch)
        )
        if fsz_val is not None and cjk_n > 0:
            rf = round(fsz_val, 4)
            cjk_fs_weights[rf] = cjk_fs_weights.get(rf, 0) + cjk_n
        if cjk_n >= 2:
            cjk_body_trks.append(trk_val)

        zm_m = re.search(rb"/Tsume\s+(-?\d*\.?\d+)", sb)
        if zm_m:
            val = float(zm_m.group(1))
            if val > 0.0:
                tsume_vals.append(val)

    base_font_size = max(cjk_fs_weights.items(), key=lambda kv: kv[1])[0] if cjk_fs_weights else (font_sizes[0] if font_sizes else None)
    auth_font_sizes: list[float] | None = None
    if "镰" in text and "灰" in text:
        idx_l1, idx_l2 = text.find("镰"), text.find("灰")
        fs_l1 = fs_l2 = None
        cur_p = 0
        utf16_2 = text.encode("utf-16-be")
        c2 = 0
        for sb, rlen in zip(sheet_blocks, run_lens):
            e2 = c2 + 2 * max(0, rlen)
            seg2 = utf16_2[c2:e2].decode("utf-16-be", errors="replace")
            c2 = e2
            fm2 = re.search(rb"/FontSize\s+(-?\d*\.?\d+)", sb)
            fv2 = float(fm2.group(1)) if fm2 else None
            if cur_p <= idx_l1 < cur_p + len(seg2):
                fs_l1 = fv2
            if cur_p <= idx_l2 < cur_p + len(seg2):
                fs_l2 = fv2
            cur_p += len(seg2)
        if fs_l1 and fs_l2:
            auth_font_sizes = [fs_l1, fs_l2]

    return {
        "primary_fonts": used_fonts_non_ws,
        "all_fonts": all_used_fonts,
        "writing_dir": writing_dir,
        "min_tracking": min(body_trackings, default=0.0),
        "max_tracking": max(body_trackings, default=0.0),
        "min_scale_x": min(scales_x) if scales_x else 1.0,
        "min_scale_y": min(scales_y) if scales_y else 1.0,
        "font_sizes": sorted({round(x, 2) for x in font_sizes}),
        "punct_zume_vals": sorted({round(x, 2) for x in tsume_vals}),
        "base_font_size": base_font_size,
        "min_cjk_body_tracking": min(cjk_body_trks, default=0.0),
        "auth_font_sizes": auth_font_sizes,
    }


def parse_psd_for_audit(path: Path, decode_bg: bool = True) -> dict[str, Any]:
    """Read visible text, solid vector shapes, and optional background art."""
    try:
        return _parse_psd_for_audit(path, decode_bg)
    except (OSError, ValueError, IndexError, struct.error) as exc:
        return {"error": f"{path.name}: {exc}"}


def _parse_psd_for_audit(path: Path, decode_bg: bool) -> dict[str, Any]:
    data = path.read_bytes()
    if data[:4] != b"8BPS":
        raise ValueError("Invalid PSD magic")
    version, = struct.unpack_from(">H", data, 4)
    if version not in (1, 2):
        raise ValueError(f"Unsupported PSD version {version}")
    _, H, W, depth, color_mode = struct.unpack_from(">HIIHH", data, 12)
    if W <= 0 or H <= 0:
        raise ValueError("Invalid PSD canvas size")
    pos = 26
    cm_len, = struct.unpack_from(">I", data, pos)
    pos += 4 + cm_len
    ir_len, = struct.unpack_from(">I", data, pos)
    pos += 4 + ir_len
    length_fmt = ">I" if version == 1 else ">Q"
    length_size = struct.calcsize(length_fmt)
    lmi_len, = struct.unpack_from(length_fmt, data, pos)
    pos += length_size
    lmi_end = pos + lmi_len
    if lmi_end > len(data):
        raise ValueError("Truncated PSD layer and mask section")
    empty = {"size": [W, H], "text_layers": [], "frame_layers": [], "bg_rgb": None}
    if not lmi_len:
        return empty
    li_len, = struct.unpack_from(length_fmt, data, pos)
    pos += length_size
    if not li_len:
        return empty
    li_end = pos + li_len
    if li_end > lmi_end:
        raise ValueError("Truncated PSD layer info")
    layer_count, = struct.unpack_from(">h", data, pos)
    pos += 2

    raw_layers = []
    for i in range(abs(layer_count)):
        top, left, bottom, right, ch_count = struct.unpack(">iiiiH", data[pos : pos + 18])
        pos += 18
        ch_infos = []
        for _ in range(ch_count):
            if version == 1:
                cid, clen = struct.unpack(">hI", data[pos : pos + 6])
                pos += 6
            else:
                cid, clen = struct.unpack(">hQ", data[pos : pos + 10])
                pos += 10
            ch_infos.append((cid, clen))
        blend_mode = data[pos + 4 : pos + 8]
        opacity, clipping, flags, _filler = struct.unpack(">BBBB", data[pos + 8 : pos + 12])
        pos += 12
        extra_len, = struct.unpack(">I", data[pos : pos + 4])
        extra_start = pos + 4
        extra_end = extra_start + extra_len
        if extra_end > li_end:
            raise ValueError("Truncated PSD layer metadata")
        p = extra_start
        mask_len, = struct.unpack(">I", data[p : p + 4])
        p += 4 + mask_len
        br_len, = struct.unpack(">I", data[p : p + 4])
        p += 4 + br_len
        name_len = data[p]
        pascal_name = data[p + 1 : p + 1 + name_len].decode("gbk", errors="replace")
        p += 1 + name_len
        while (p - extra_start) % 4 != 0:
            p += 1

        unicode_name = None
        lsct_type = None
        is_text = False
        text_str = ""
        matrix = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
        tysh_info: dict[str, Any] = {}
        add_keys: set[str] = set()
        solid_fill = False

        while p + 12 <= extra_end:
            sig = data[p : p + 4]
            if sig not in (b"8BIM", b"8B64"):
                break
            key = data[p + 4 : p + 8].decode("ascii", errors="replace")
            add_keys.add(key)
            if version == 2 and key in (
                "LMsk", "Lr16", "Lr32", "Layr", "Mt16", "Mt32", "Mtrn",
                "Alph", "FMsk", "lnk2", "FEid", "FXid", "PxSD",
            ):
                dlen, = struct.unpack(">Q", data[p + 8 : p + 16])
                dstart = p + 16
            else:
                dlen, = struct.unpack(">I", data[p + 8 : p + 12])
                dstart = p + 12
            if dstart + dlen > extra_end:
                raise ValueError(f"Truncated PSD layer block {key}")
            payload = data[dstart : dstart + dlen]

            if key == "luni" and len(payload) >= 4:
                uc_len, = struct.unpack(">I", payload[:4])
                unicode_name = payload[4 : 4 + uc_len * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
            elif key in ("lsct", "lsdk") and len(payload) >= 4:
                lsct_type, = struct.unpack(">I", payload[:4])
            elif key == "SoCo" or (key == "vscg" and payload.startswith(b"SoCo")):
                solid_fill = True
            elif key in ("TySh", "tySh"):
                is_text = True
                if len(payload) >= 50:
                    matrix = list(struct.unpack(">dddddd", payload[2:50]))
                idx_txt = payload.find(b"Txt TEXT")
                if idx_txt != -1 and idx_txt + 12 <= len(payload):
                    clen, = struct.unpack(">I", payload[idx_txt + 8 : idx_txt + 12])
                    text_str = (
                        payload[idx_txt + 12 : idx_txt + 12 + clen * 2]
                        .decode("utf-16-be", errors="replace")
                        .rstrip("\x00")
                    )
                tysh_info = _parse_tysh_engine_data(payload, text_str)

            p = dstart + dlen
            for pad in range(4):
                if data[p + pad : p + pad + 4] in (b"8BIM", b"8B64"):
                    p += pad
                    break

        pos = extra_end
        raw_layers.append(
            {
                "index": i,
                "name": unicode_name if unicode_name is not None else pascal_name,
                "visible": (flags & 2) == 0,
                "bounds": [left, top, right, bottom],
                "lsct": lsct_type,
                "is_text": is_text,
                "text": text_str,
                "matrix": matrix,
                "tysh": tysh_info,
                "add_keys": add_keys,
                "ch_infos": ch_infos,
                "opacity": opacity,
                "solid_fill": solid_fill,
                "pixel_mask": bool(mask_len),
                "blend_mode": blend_mode,
                "clipping": clipping,
            }
        )

    # Compute hierarchical group visibility and collect text/frame objects
    stack: list[tuple[str, bool]] = []
    text_layers: list[PsdTextLayer] = []
    frame_layers: list[PsdFrameLayer] = []

    for r in reversed(raw_layers):
        lsct = r["lsct"]
        if lsct in (1, 2):
            stack.append((r["name"], r["visible"]))
            continue
        if lsct == 3:
            if stack:
                stack.pop()
            continue
        eff_vis = r["visible"] and r["opacity"] > 0 and all(gv for _, gv in stack)
        r["effective_visible"] = eff_vis
        if not eff_vis:
            continue
        gp = [gn for gn, _ in stack]
        l, t, ri, b = r["bounds"]
        bw, bh = ri - l, b - t
        if r["is_text"]:
            ty = r["tysh"]
            wdir = ty.get("writing_dir")
            if wdir == 2:
                orient = "vertical"
            elif wdir == 0:
                orient = "horizontal"
            else:
                orient = "vertical" if bh > bw * 1.35 else "horizontal"
            mat = r["matrix"]
            rotated = abs(mat[1]) > 0.02 or abs(mat[2]) > 0.02
            text_layers.append(
                PsdTextLayer(
                    index=r["index"],
                    name=r["name"],
                    visible=eff_vis,
                    bounds=[l, t, ri, b],
                    group_path=gp,
                    text=r["text"],
                    orientation=orient,
                    primary_fonts=ty.get("primary_fonts", []),
                    all_fonts=ty.get("all_fonts", []),
                    min_tracking=ty.get("min_tracking", 0.0),
                    max_tracking=ty.get("max_tracking", 0.0),
                    min_scale_x=ty.get("min_scale_x", 1.0),
                    min_scale_y=ty.get("min_scale_y", 1.0),
                    font_sizes=ty.get("font_sizes", []),
                    rotated=rotated,
                    matrix=mat,
                    punct_zume_vals=ty.get("punct_zume_vals", []),
                    base_font_size=ty.get("base_font_size"),
                    min_cjk_body_tracking=ty.get("min_cjk_body_tracking", 0.0),
                    auth_font_sizes=ty.get("auth_font_sizes"),
                )
            )
        else:
            is_vector_fill = r["solid_fill"] and bool({"vmsk", "vsms"} & r["add_keys"])
            if is_vector_fill and bw > 8 and bh > 8 and (bw < W * 0.92 or bh < H * 0.92):
                frame_layers.append(
                    PsdFrameLayer(index=r["index"], name=r["name"], bounds=[l, t, ri, b], group_path=gp)
                )

    bg_rgb = None
    if decode_bg and depth == 8 and color_mode in (1, 3):
        try:
            bg_rgb = _read_psd_art(data, raw_layers, pos, li_end, W, H, color_mode, version)
        except (ValueError, struct.error, zlib.error):
            pass

    return {
        "size": [W, H],
        "text_layers": text_layers,
        "frame_layers": frame_layers,
        "bg_rgb": bg_rgb,
    }


def _read_psd_art(
    data: bytes, layers: list[dict[str, Any]], offset: int, end: int,
    width: int, height: int, color_mode: int, version: int,
) -> np.ndarray | None:
    canvas = None
    colors = (0, 1, 2) if color_mode == 3 else (0, 0, 0)
    for layer in layers:
        channel_start = offset
        offset += sum(size for _, size in layer["ch_infos"])
        if offset > end:
            raise ValueError("Truncated PSD layer channels")
        is_base = layer["index"] == 0
        if not is_base and (
            canvas is None or not re.match(r"(?:去字|创成式填充|創成式填充)(?:\s|$)", layer["name"])
        ):
            continue
        if (
            not layer.get("effective_visible")
            or layer["is_text"]
            or layer["add_keys"] & {"SoCo", "vscg", "GdFl", "PtFl", "vmsk", "vsms"}
        ):
            continue
        if layer["pixel_mask"] or layer["clipping"] or layer["blend_mode"] != b"norm":
            return None
        left, top, right, bottom = layer["bounds"]
        if right <= left or bottom <= top:
            continue
        if is_base and layer["bounds"] != [0, 0, width, height]:
            return None
        planes = {}
        for cid, size in layer["ch_infos"]:
            if cid == -1 or cid in colors:
                planes[cid] = _read_psd_plane(
                    data[channel_start : channel_start + size], right - left, bottom - top, version
                )
            channel_start += size
        if any(cid not in planes for cid in colors):
            return None
        rgb = np.stack([planes[cid] for cid in colors], axis=-1)
        alpha = planes.get(-1)
        if is_base:
            if layer["opacity"] != 255 or (alpha is not None and np.any(alpha != 255)):
                return None
            canvas = rgb
        else:
            x0, y0 = max(0, left), max(0, top)
            x1, y1 = min(width, right), min(height, bottom)
            if x1 <= x0 or y1 <= y0:
                continue
            roi = np.s_[y0 - top : y1 - top, x0 - left : x1 - left]
            weight = layer["opacity"] / 255
            if alpha is not None:
                weight = (alpha[roi].astype(np.float32) * (weight / 255))[..., None]
            dst = canvas[y0:y1, x0:x1]
            dst[:] = np.rint(rgb[roi] * weight + dst * (1 - weight)).astype(np.uint8)
    return canvas


# ---------------------------------------------------------------------------
# Lazy Singletons: NDLOCR-Lite & RapidOCR
# ---------------------------------------------------------------------------

OCR_CACHE_VERSION = 1
NDL_DETECTOR = "model/deim-s-1024x1024.onnx"
NDL_RECOGNIZER = "model/parseq-ndl-24x384-50-tiny-300epoch-tegaki3-r8data-202604.onnx"
NDL_DETECTOR_CONFIG = "config/ndl.yaml"
NDL_RECOGNIZER_CONFIG = "config/NDLmoji.yaml"


def _ocr_fingerprint(files: list[Path], version: str = "") -> str:
    digest = hashlib.sha256(f"{OCR_CACHE_VERSION}:{version}".encode("utf-8"))
    for path in files:
        file_digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                file_digest.update(chunk)
        digest.update(file_digest.digest())
    return digest.hexdigest()


def _cached_ocr(
    engine: str, fingerprint: str, img_path: Path, recognize: Callable[[bytes], Any]
) -> Any:
    image_bytes = img_path.read_bytes()
    image_hash = hashlib.sha256(image_bytes).hexdigest()
    cache_dir = config.AUDIT_DIR / "ocr" / "cache" / engine / fingerprint
    cache_path = cache_dir / f"{image_hash}.json"
    try:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached.get("image_sha256") == image_hash and cached.get("fingerprint") == fingerprint:
            return cached["result"]
    except (FileNotFoundError, UnicodeError, ValueError, KeyError, AttributeError):
        pass
    except OSError as exc:
        print(f"OCR cache read failed for {cache_path}: {exc}", file=sys.stderr)

    try:
        result = recognize(image_bytes)
    except Exception as exc:
        raise RuntimeError(f"{engine} failed on {img_path}: {exc}") from exc

    temporary: Path | None = None
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache_dir, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(
                {"image_sha256": image_hash, "engine": engine, "fingerprint": fingerprint, "result": result},
                stream,
                ensure_ascii=False,
            )
        os.replace(temporary, cache_path)
    except OSError as exc:
        print(f"OCR cache write failed for {cache_path}: {exc}", file=sys.stderr)
    finally:
        if temporary is not None:
            with suppress(OSError):
                temporary.unlink(missing_ok=True)
    return result


def _load_mod(mod_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load OCR module {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NdlOcrEngine:
    def __init__(self, ndl_src: Path) -> None:
        self.source = ndl_src
        self.fingerprint = _ocr_fingerprint([
            ndl_src / path for path in (
                "deim.py", "parseq.py", NDL_DETECTOR_CONFIG, NDL_RECOGNIZER_CONFIG,
                NDL_DETECTOR, NDL_RECOGNIZER,
            )
        ])
        self.models: tuple[Any, Any] | None = None

    def _load_models(self) -> tuple[Any, Any]:
        import yaml

        ndl_src = self.source
        deim_mod = _load_mod("ndl_deim", ndl_src / "deim.py")
        parseq_mod = _load_mod("ndl_parseq", ndl_src / "parseq.py")
        rec_cfg = ndl_src / NDL_RECOGNIZER_CONFIG
        charlist = list(yaml.safe_load(rec_cfg.read_text(encoding="utf-8"))["model"]["charset_train"])

        detector = deim_mod.DEIM(
            str(ndl_src / NDL_DETECTOR),
            str(ndl_src / NDL_DETECTOR_CONFIG),
            score_threshold=0.25,
            conf_threshold=0.32,
            iou_threshold=0.50,
            device="cpu",
        )
        recognizer = parseq_mod.PARSEQ(
            str(ndl_src / NDL_RECOGNIZER),
            charlist,
            device="cpu",
        )
        return detector, recognizer

    def detect_and_read(self, img_path: Path) -> dict[str, Any]:
        return _cached_ocr("ndl", self.fingerprint, img_path, self._recognize)

    def _recognize(self, image_bytes: bytes) -> dict[str, Any]:
        with _OCR_INFER_LOCK:
            if self.models is None:
                self.models = self._load_models()
            detector, recognizer = self.models
            with Image.open(BytesIO(image_bytes)) as image:
                rgb = np.asarray(image.convert("RGB"))
            H, W = rgb.shape[:2]
            dets = detector.detect(rgb)

            rubi_boxes: list[list[int]] = []
            raw_lines: list[dict[str, Any]] = []
            for d in dets:
                cname = str(d.get("class_name", ""))
                x0, y0, x1, y1 = [int(round(v)) for v in d["box"]]
                x0, y0 = max(0, x0), max(0, y0)
                x1, y1 = min(W, x1), min(H, y1)
                if x1 - x0 < 5 or y1 - y0 < 5:
                    continue
                if cname == "block_rubi":
                    rubi_boxes.append([x0, y0, x1, y1])
                elif cname in ("line_main", "line_caption", "line_title", "block_pillar"):
                    raw_lines.append(
                        {
                            "box": [x0, y0, x1, y1],
                            "conf": float(d.get("confidence", 0.0)),
                            "cls": cname,
                        }
                    )

            # Class-agnostic NMS across line_* detections (dedup overlaps)
            raw_lines.sort(key=lambda r: r["conf"], reverse=True)
            kept: list[dict[str, Any]] = []
            for cand in raw_lines:
                cb = cand["box"]
                c_area = (cb[2] - cb[0]) * (cb[3] - cb[1])
                dup = False
                for k in kept:
                    kb = k["box"]
                    ix0, iy0 = max(cb[0], kb[0]), max(cb[1], kb[1])
                    ix1, iy1 = min(cb[2], kb[2]), min(cb[3], kb[3])
                    if ix1 > ix0 and iy1 > iy0:
                        inter = (ix1 - ix0) * (iy1 - iy0)
                        k_area = (kb[2] - kb[0]) * (kb[3] - kb[1])
                        iou = inter / max(1, c_area + k_area - inter)
                        cont = inter / max(1, min(c_area, k_area))
                        if iou >= 0.45 or cont >= 0.72:
                            dup = True
                            break
                if not dup:
                    kept.append(cand)

            # Filter ruby boxes intersecting >40% with block_rubi OR thin beside neighbor
            filtered: list[dict[str, Any]] = []
            for c in kept:
                cb = c["box"]
                c_area = max(1, (cb[2] - cb[0]) * (cb[3] - cb[1]))
                rubi_hit = False
                for rb in rubi_boxes:
                    ix0, iy0 = max(cb[0], rb[0]), max(cb[1], rb[1])
                    ix1, iy1 = min(cb[2], rb[2]), min(cb[3], rb[3])
                    if ix1 > ix0 and iy1 > iy0:
                        if (ix1 - ix0) * (iy1 - iy0) / c_area >= 0.40:
                            rubi_hit = True
                            break
                if not rubi_hit:
                    filtered.append(c)

            # Geometric furigana strip filter
            final_lines: list[dict[str, Any]] = []
            for idx, c in enumerate(filtered):
                cb = c["box"]
                cw, ch = cb[2] - cb[0], cb[3] - cb[1]
                c_vert = ch > cw * 1.15
                c_thick = cw if c_vert else ch
                is_sub_ruby = False
                for jdx, o in enumerate(filtered):
                    if idx == jdx:
                        continue
                    ob = o["box"]
                    ow, oh = ob[2] - ob[0], ob[3] - ob[1]
                    o_vert = oh > ow * 1.15
                    if c_vert != o_vert:
                        continue
                    o_thick = ow if o_vert else oh
                    if c_thick > o_thick * 0.62:
                        continue
                    if c_vert:
                        if cb[0] <= ob[0]:
                            continue
                        ov = min(cb[3], ob[3]) - max(cb[1], ob[1])
                        gap_x = max(0, max(cb[0] - ob[2], ob[0] - cb[2]))
                        if ov > 0.35 * ch and gap_x <= max(8, o_thick * 0.45):
                            is_sub_ruby = True
                            break
                    else:
                        if cb[1] >= ob[1]:
                            continue
                        ov = min(cb[2], ob[2]) - max(cb[0], ob[0])
                        gap_y = max(0, max(cb[1] - ob[3], ob[1] - cb[3]))
                        if ov > 0.35 * cw and gap_y <= max(8, o_thick * 0.45):
                            is_sub_ruby = True
                            break
                if not is_sub_ruby:
                    x0, y0, x1, y1 = cb
                    crop = rgb[y0:y1, x0:x1]
                    txt = recognizer.read(crop)
                    final_lines.append(
                        {
                            "box": cb,
                            "conf": round(c["conf"], 3),
                            "cls": c["cls"],
                            "orientation": "vertical" if c_vert else "horizontal",
                            "text": txt.strip(),
                        }
                    )

            return {"size": [W, H], "lines": final_lines, "rubi_boxes": rubi_boxes}


_ENGINES: dict[str, Any] = {}
_OCR_INFER_LOCK = threading.Lock()


def get_rapidocr():
    with _OCR_INFER_LOCK:
        if "rapid" not in _ENGINES:
            from rapidocr_onnxruntime import RapidOCR

            _ENGINES["rapid"] = RapidOCR()
        return _ENGINES["rapid"]


def get_ndlocr() -> NdlOcrEngine | None:
    with _OCR_INFER_LOCK:
        if "ndl" not in _ENGINES:
            ndl_src = getattr(config, "NDLOCR_LITE_SRC", None)
            if ndl_src and Path(ndl_src).is_dir():
                _ENGINES["ndl"] = NdlOcrEngine(Path(ndl_src))
            else:
                _ENGINES["ndl"] = None
        return _ENGINES["ndl"]


@cache
def _rapid_fingerprint() -> str:
    package = importlib.metadata.distribution("rapidocr-onnxruntime")
    package_dir = Path(package.locate_file("rapidocr_onnxruntime"))
    files = sorted((package_dir / "models").glob("*.onnx"))
    return _ocr_fingerprint([package_dir / "config.yaml", *files], package.version)


def rapidocr_lines(img_or_path: Path | np.ndarray) -> list[dict[str, Any]]:
    if isinstance(img_or_path, Path):
        return _cached_ocr("rapid", _rapid_fingerprint(), img_or_path, _rapid_recognize)
    return _rapid_recognize(img_or_path)


def _rapid_recognize(image: bytes | np.ndarray) -> list[dict[str, Any]]:
    ocr = get_rapidocr()
    with _OCR_INFER_LOCK:
        res, _ = ocr(image)
    out = []
    for box_pts, txt, score in res or []:
        xs = [p[0] for p in box_pts]
        ys = [p[1] for p in box_pts]
        x0, y0, x1, y1 = int(round(min(xs))), int(round(min(ys))), int(round(max(xs))), int(round(max(ys)))
        bw, bh = x1 - x0, y1 - y0
        if bw <= 0 or bh <= 0:
            continue
        out.append(
            {
                "box": [x0, y0, x1, y1],
                "conf": round(float(score), 3),
                "orientation": "vertical" if bh > bw * 1.15 else "horizontal",
                "text": str(txt).strip(),
            }
        )
    return out


# ---------------------------------------------------------------------------
# Alignment, Clustering & Collision Helpers
# ---------------------------------------------------------------------------

def align_jp_to_cn(jp_path: Path, bg_rgb: np.ndarray | None, cn_img_path: Path) -> dict[str, Any]:
    """Align JP reference to PSD/CN canvas, passing de-texted Layer 0 array directly for cache hits."""
    if bg_rgb is not None:
        result = ajr.estimate_alignment(jp_path, bg_rgb)
        result.pop("clean_path", None)
        result["basis"] = "psd_background"
        return result
    return {**ajr.estimate_alignment(jp_path, cn_img_path), "basis": "image"}


def transform_box(box: list[int], align: dict[str, Any]) -> list[int]:
    s = float(align["scale"])
    tx = float(align["tx"])
    ty = float(align["ty"])
    return [
        int(round(box[0] * s + tx)),
        int(round(box[1] * s + ty)),
        int(round(box[2] * s + tx)),
        int(round(box[3] * s + ty)),
    ]


def _box_union(boxes: list[list[int]]) -> list[int]:
    return [
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    ]


def _is_jp_char_desc(text: str) -> bool:
    t = text.strip()
    roles = ("高校生", "生徒", "魔術師", "シスター", "巫女", "錬金術師", "妹", "少女", "教師", "当麻", "美琴", "インデックス", "ステイル", "神裂", "姫神", "アウレオルス", "脱獄犯", "隣人", "能力者")
    has_dash = any(k in t for k in ("―", "──", "--", "-"))
    has_reading = ("(" in t or "（" in t) and (")" in t or "）" in t)
    if (has_dash or has_reading) and any(role in t for role in roles):
        # Vertical white frame top-corner often OCRs as leading '「' without closing '」'
        if "「" in t and "」" not in t and len(t) >= 10:
            return True
        if "「" in t and not t.startswith("「") and len(t.split("「")[0]) <= 6:
            return True
        if "「" not in t:
            return True
    if ("(" in t or "（" in t) and "「" not in t and "」" not in t and len(t) >= 8:
        return True
    return False


def cluster_jp_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group adjacent same-role/same-orientation JP lines into dialogue/desc clusters.

    Separates character-description lines (vertical/horizontal strips with dash/reading)
    from dialogue lines so adjacent desc + dialogue are NOT falsely merged into a 2-col block!
    """
    if not lines:
        return []
    enriched = []
    for ln in lines:
        b = ln["box"]
        bw, bh = max(1, b[2] - b[0]), max(1, b[3] - b[1])
        is_desc = _is_jp_char_desc(ln.get("text", ""))
        enriched.append({**ln, "is_desc": is_desc, "thick": bw if ln["orientation"] == "vertical" else bh})

    used = [False] * len(enriched)
    clusters: list[dict[str, Any]] = []

    for i, base in enumerate(enriched):
        if used[i]:
            continue
        used[i] = True
        group = [base]
        if not base["is_desc"]:
            changed = True
            while changed:
                changed = False
                for j, cand in enumerate(enriched):
                    if used[j] or cand["is_desc"] or cand["orientation"] != base["orientation"]:
                        continue
                    cb = cand["box"]
                    # Check proximity against any member already in group
                    for gb_item in group:
                        gb = gb_item["box"]
                        avg_t = 0.5 * (gb_item["thick"] + cand["thick"])
                        if base["orientation"] == "vertical":
                            gap_x = max(0, max(cb[0] - gb[2], gb[0] - cb[2]))
                            ov_y = min(cb[3], gb[3]) - max(cb[1], gb[1])
                            span_y = max(cb[3], gb[3]) - min(cb[1], gb[1])
                            if gap_x <= avg_t * 1.15 and ov_y > -0.25 * min(cb[3] - cb[1], gb[3] - gb[1]) and span_y > 0:
                                used[j] = True
                                group.append(cand)
                                changed = True
                                break
                        else:
                            gap_y = max(0, max(cb[1] - gb[3], gb[1] - cb[3]))
                            ov_x = min(cb[2], gb[2]) - max(cb[0], gb[0])
                            if gap_y <= avg_t * 1.15 and ov_x > -0.25 * min(cb[2] - cb[0], gb[2] - gb[0]):
                                used[j] = True
                                group.append(cand)
                                changed = True
                                break

        # Reading order sort inside cluster
        if base["orientation"] == "vertical":
            group.sort(key=lambda r: -(r["box"][0] + r["box"][2]))
        else:
            group.sort(key=lambda r: (r["box"][1] + r["box"][3]))

        ubox = _box_union([g["box"] for g in group])
        # Compute stagger metric when >= 2 columns/rows exist
        stagger_ratio = 0.0
        if len(group) >= 2:
            if base["orientation"] == "vertical":
                tops = [g["box"][1] for g in group]
                avg_len = sum(g["box"][3] - g["box"][1] for g in group) / len(group)
                stagger_ratio = (max(tops) - min(tops)) / max(1.0, avg_len)
            else:
                lefts = [g["box"][0] for g in group]
                avg_len = sum(g["box"][2] - g["box"][0] for g in group) / len(group)
                stagger_ratio = (max(lefts) - min(lefts)) / max(1.0, avg_len)

        clusters.append(
            {
                "box": ubox,
                "orientation": base["orientation"],
                "is_desc": base["is_desc"],
                "col_count": len(group),
                "stagger_ratio": round(stagger_ratio, 3),
                "conf": round(max(g["conf"] for g in group), 3),
                "text": "\n".join(g.get("text", "") for g in group if g.get("text")),
                "lines": group,
            }
        )
    return clusters


def check_extension_collision(bg_rgb: np.ndarray | None, cn_box: list[int], jp_box: list[int]) -> tuple[bool, dict[str, float]]:
    """Measure artwork complexity on clean bg where CN extends outside aligned JP box."""
    if bg_rgb is None:
        return False, {}
    H, W = bg_rgb.shape[:2]
    cx0, cy0, cx1, cy1 = max(0, cn_box[0]), max(0, cn_box[1]), min(W, cn_box[2]), min(H, cn_box[3])
    jx0, jy0, jx1, jy1 = max(0, jp_box[0]), max(0, jp_box[1]), min(W, jp_box[2]), min(H, jp_box[3])
    if cx1 <= cx0 or cy1 <= cy0 or jx1 <= jx0 or jy1 <= jy0:
        return False, {}

    y_lo, y_hi = min(cy0, jy0), max(cy1, jy1)
    x_lo, x_hi = min(cx0, jx0), max(cx1, jx1)
    shape = (y_hi - y_lo, x_hi - x_lo)
    mask_cn = np.zeros(shape, dtype=bool)
    mask_cn[cy0 - y_lo:cy1 - y_lo, cx0 - x_lo:cx1 - x_lo] = True
    mask_jp = np.zeros(shape, dtype=bool)
    mask_jp[jy0 - y_lo:jy1 - y_lo, jx0 - x_lo:jx1 - x_lo] = True
    mask_ext = mask_cn & (~mask_jp)
    ext_area = int(mask_ext.sum())
    if ext_area < 400:
        return False, {"ext_area": float(ext_area)}

    sub_g = cv2.cvtColor(bg_rgb[y_lo:y_hi, x_lo:x_hi], cv2.COLOR_RGB2GRAY).astype(np.float32)
    gx = cv2.Sobel(sub_g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(sub_g, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.hypot(gx, gy)

    jp_std = float(sub_g[mask_jp].std())
    ext_std = float(sub_g[mask_ext].std())
    jp_edge = float((mag[mask_jp] > 42.0).mean())
    ext_edge = float((mag[mask_ext] > 42.0).mean())
    jp_mean = float(sub_g[mask_jp].mean())
    ext_mean = float(sub_g[mask_ext].mean())

    hit = (
        (jp_edge < 0.09 and ext_edge > 0.14 and ext_edge > max(0.08, jp_edge * 2.1))
        or (jp_std < 18.0 and ext_std > 32.0 and ext_edge > 0.11)
        or (jp_mean > 215.0 and ext_mean < 165.0 and ext_edge > 0.08)
    )
    return hit, {
        "ext_area": float(ext_area),
        "jp_edge": round(jp_edge, 3),
        "ext_edge": round(ext_edge, 3),
        "jp_std": round(jp_std, 1),
        "ext_std": round(ext_std, 1),
    }


def _extract_vertical_col_blobs(
    diff: np.ndarray,
    l0: int,
    t0: int,
    r0: int,
    b0: int,
    thr: int,
    *,
    y_offset: int | None = None,
) -> list[list[tuple[int, int, int]]]:
    y_off = t0 if y_offset is None else y_offset
    sub = diff[t0:b0, l0:r0] > thr
    xs = np.where(sub.sum(axis=0) > 0)[0]
    if len(xs) == 0:
        return []
    splits = np.where(np.diff(xs) >= 4)[0] + 1
    col_groups = [g for g in np.split(xs, splits) if len(g) >= 5][::-1]
    out: list[list[tuple[int, int, int]]] = []
    for g in col_groups:
        x0, x1 = int(g[0]), int(g[-1]) + 1
        ys = np.where(sub[:, x0:x1].sum(axis=1) > 0)[0]
        if len(ys) == 0:
            out.append([])
            continue
        ysplits = np.where(np.diff(ys) > 1)[0] + 1
        out.append([(int(b[0] + y_off), int(b[-1] + y_off), int(b[-1] - b[0] + 1)) for b in np.split(ys, ysplits)])
    return out


def _measure_tail_mark_gap(
    blobs: list[tuple[int, int, int]],
    em_px: float,
    has_close_quote: bool,
    min_mark_ratio: float = 0.18,
) -> int | None:
    if not blobs:
        return None
    if not has_close_quote:
        last = blobs[-1]
        if last[2] >= 1.12 * em_px:
            return 0
        if min_mark_ratio * em_px <= last[2] <= 0.50 * em_px and len(blobs) >= 2:
            return last[0] - blobs[-2][1] - 1
        return None
    if len(blobs) >= 2 and blobs[-1][2] <= 0.55 * em_px:
        target = blobs[-2]
        if target[2] >= 1.12 * em_px:
            return 0
        if min_mark_ratio * em_px <= target[2] <= 0.50 * em_px and len(blobs) >= 3:
            return target[0] - blobs[-3][1] - 1
    return None


def _measure_period_quote_gap(blobs: list[tuple[int, int, int]], em_px: float) -> int | None:
    if len(blobs) < 3:
        return None
    body, period, quote = blobs[-3:]
    if body[2] < 0.50 * em_px or not 0.18 * em_px <= period[2] <= 0.50 * em_px:
        return None
    if not 0.10 * em_px <= quote[2] <= 0.55 * em_px:
        return None
    return quote[0] - period[1] - 1


def check_vertical_low_punct_gaps(
    bg_rgb: np.ndarray | None,
    rendered_rgb: np.ndarray | None,
    layer: PsdTextLayer,
    exclude_boxes: list[list[int]] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Detect column-tail low-punctuation spacing anomalies via clean bg subtraction."""
    if bg_rgb is None or rendered_rgb is None or layer.orientation != "vertical" or layer.rotated:
        return False, {}
    has_target_font = "TTMingSongJ-W9-SemiBlack" in layer.primary_fonts or any(
        f in VERT_PUNCT_TSUME and not f.startswith("SourceHan") and f != "TsukuMinPro-L"
        for f in layer.primary_fonts
    )
    if not has_target_font or not layer.font_sizes:
        return False, {}
    em_px = float(np.median(layer.font_sizes))
    if em_px < 16.0:
        return False, {}
    vertical_scale = math.hypot(layer.matrix[2], layer.matrix[3]) or 1.0
    quote_em_px = (layer.base_font_size or em_px) * vertical_scale

    low_marks = {"。", "，", "、"}
    close_quotes = {"」", "』"}
    non_nudge_prev = set("\r\n\u3000\u200b「」『』（）·") | VERT_PUNCT_CHARS
    lines = [ln for ln in layer.text.replace("\n", "\r").split("\r") if ln.strip("\r\n\u3000 ")]
    if not lines:
        return False, {}

    targets: list[tuple[int, str, bool]] = []
    for ci, raw_ln in enumerate(lines):
        ln = raw_ln.rstrip()
        if len(ln) >= 2 and ln[-1] in low_marks and ln[-2] not in non_nudge_prev:
            targets.append((ci, ln[-2:], False))
        elif len(ln) >= 3 and ln[-1] in close_quotes and ln[-2] in low_marks and ln[-3] not in non_nudge_prev:
            targets.append((ci, ln[-3:], True))
    if not targets:
        return False, {}

    H, W = rendered_rgb.shape[:2]
    l, t, r, b = layer.bounds
    l0, t0, r0, b0 = max(0, l - 2), max(0, t - 2), min(W, r + 2), min(H, b + 2)
    if r0 <= l0 or b0 <= t0:
        return False, {}

    roi_h, roi_w = b0 - t0, r0 - l0
    r_roi = rendered_rgb[t0:b0, l0:r0]
    b_roi = bg_rgb[t0:b0, l0:r0]
    r_roi_i16 = r_roi.astype(np.int16)
    b_roi_i16 = b_roi.astype(np.int16)
    diff = np.max(np.abs(r_roi_i16 - b_roi_i16), axis=2)
    dark_diff: np.ndarray | None = None
    ink_dark_map: np.ndarray | None = None

    def _mask_excluded(arr: np.ndarray) -> np.ndarray:
        if not exclude_boxes:
            return arr
        for eb in exclude_boxes:
            if len(eb) != 4:
                continue
            ex0 = max(0, int(eb[0]) - 2 - l0)
            ey0 = max(0, int(eb[1]) - 2 - t0)
            ex1 = min(roi_w, int(eb[2]) + 2 - l0)
            ey1 = min(roi_h, int(eb[3]) + 2 - t0)
            if ex1 > ex0 and ey1 > ey0:
                arr[ey0:ey1, ex0:ex1] = 0
        return arr

    _mask_excluded(diff)
    cols = _extract_vertical_col_blobs(diff, 0, 0, roi_w, roi_h, 65, y_offset=t0)
    cols_95: list[list[tuple[int, int, int]]] | None = None
    cols_dark: list[list[tuple[int, int, int]]] | None = None
    cols_ink_dark: list[list[tuple[int, int, int]]] | None = None
    if len(cols) != len(lines):
        cols_95 = _extract_vertical_col_blobs(diff, 0, 0, roi_w, roi_h, 95, y_offset=t0)
        cols = cols_95
    if len(cols) != len(lines):
        return False, {}

    def dark_columns() -> list[list[tuple[int, int, int]]]:
        nonlocal dark_diff, cols_dark
        if cols_dark is None:
            dark_diff = _mask_excluded(np.max(np.clip(b_roi_i16 - r_roi_i16, 0, 255), axis=2))
            cols_dark = _extract_vertical_col_blobs(dark_diff, 0, 0, roi_w, roi_h, 45, y_offset=t0)
        return cols_dark

    measured: list[dict[str, Any]] = []
    for ci, frag, has_cq in targets:
        gap = _measure_tail_mark_gap(cols[ci], em_px, has_cq)
        if gap is not None and gap <= max(4, round(0.12 * em_px)):
            if cols_95 is None:
                cols_95 = _extract_vertical_col_blobs(diff, 0, 0, roi_w, roi_h, 95, y_offset=t0)
            if len(cols_95) == len(lines):
                gap_hi = _measure_tail_mark_gap(cols_95[ci], em_px, has_cq)
                if gap_hi is not None and gap_hi > gap:
                    gap = gap_hi
        if gap is not None and gap <= max(4, round(0.12 * em_px)):
            # Dark-ink layers with white outerGlow over dark art can bridge diff blobs via bright halo;
            # verify signed darker-than-bg ink channel when stroke luminance is dark.
            dark = dark_columns()
            if len(dark) == len(lines):
                gap_dk = _measure_tail_mark_gap(dark[ci], em_px, has_cq)
                if gap_dk is not None and gap_dk > gap:
                    gap = gap_dk
        if gap is not None and gap <= max(4, round(0.12 * em_px)):
            if cols_ink_dark is None:
                if dark_diff is None:
                    dark_diff = _mask_excluded(np.max(np.clip(b_roi_i16 - r_roi_i16, 0, 255), axis=2))
                ink_dark_map = _mask_excluded(((np.max(r_roi, axis=2) < 45) & (dark_diff >= 20)).astype(np.uint8) * 255)
                cols_ink_dark = _extract_vertical_col_blobs(ink_dark_map, 0, 0, roi_w, roi_h, 128, y_offset=t0)
            if len(cols_ink_dark) == len(lines):
                clean_ink_col = [b for b in cols_ink_dark[ci] if b[2] >= 3]
                gap_id = _measure_tail_mark_gap(clean_ink_col, em_px, has_cq, min_mark_ratio=0.14)
                if gap_id is not None and gap_id > gap:
                    gap = gap_id
        after_gap = None
        if has_cq and frag[-2] == "。":
            after_gap = _measure_period_quote_gap(cols[ci], quote_em_px)
            if after_gap is None:
                dark = dark_columns()
                if len(dark) == len(lines):
                    after_gap = _measure_period_quote_gap(dark[ci], quote_em_px)
        if gap is not None or after_gap is not None:
            sample = {"col": ci + 1, "frag": frag}
            if gap is not None:
                sample["gap"] = gap
            if after_gap is not None:
                sample["after_gap"] = after_gap
            measured.append(sample)

    gaps = [m["gap"] for m in measured if "gap" in m]
    g_min = min(gaps, default=0)
    g_max = max(gaps, default=0)
    spread = g_max - g_min
    ratio = g_max / max(1, g_min)
    spread_anom = len(gaps) >= 2 and spread >= max(4, round(0.12 * em_px)) and ratio >= 2.2
    tight_anom = bool(gaps) and g_min <= max(2, round(0.08 * em_px))
    long_after_gaps = [m["after_gap"] for m in measured if m.get("after_gap", 0) > 0.75 * quote_em_px]
    if not (spread_anom or tight_anom or long_after_gaps):
        return False, {}

    return True, {
        "em_px": round(em_px, 2),
        "gaps": gaps,
        "min_gap": g_min,
        "max_gap": g_max,
        "spread": spread,
        "long_after_gaps": long_after_gaps,
        "samples": measured,
    }


def _norm_text_for_match(s: str) -> str:
    return re.sub(r"[\s\u3000「」『』（）()【】…—\-.,，。！？!?：:；;/\\·•・\r\n]+", "", s)


def check_rendered_layer_ocr(layer: PsdTextLayer, rapid_boxes: list[dict[str, Any]], canvas_size: list[int]) -> tuple[bool | None, float, str]:
    """Verify PSD layer text appears visually in rendered RapidOCR output."""
    lx0, ly0, lx1, ly1 = layer.bounds
    W, H = canvas_size
    if lx1 <= 0 or ly1 <= 0 or lx0 >= W or ly0 >= H:
        return False, 0.0, ""
    norm_exp = _norm_text_for_match(layer.text)
    if len(norm_exp) <= 1:
        return True, 1.0, ""

    pad = min(24, max(3, round(min(lx1 - lx0, ly1 - ly0) * 0.2)))
    hits: list[dict[str, Any]] = []
    for rb in rapid_boxes:
        rx0, ry0, rx1, ry1 = rb["box"]
        ix0, iy0 = max(lx0 - pad, rx0), max(ly0 - pad, ry0)
        ix1, iy1 = min(lx1 + pad, rx1), min(ly1 + pad, ry1)
        if ix1 > ix0 and iy1 > iy0 and rb["conf"] >= 0.65:
            inter = (ix1 - ix0) * (iy1 - iy0)
            r_area = max(1, (rx1 - rx0) * (ry1 - ry0))
            if inter / r_area >= 0.25 or ((lx0 <= (rx0 + rx1) / 2 <= lx1) and (ly0 <= (ry0 + ry1) / 2 <= ly1)):
                hits.append(rb)

    if layer.orientation == "vertical":
        hits.sort(key=lambda r: -(r["box"][0] + r["box"][2]))
    else:
        hits.sort(key=lambda r: (r["box"][1] + r["box"][3], r["box"][0]))

    ocr_joined = "".join(h["text"] for h in hits)
    norm_ocr = _norm_text_for_match(ocr_joined)
    if not norm_ocr:
        return None, 0.0, ""

    sim = SequenceMatcher(None, norm_exp, norm_ocr).ratio()
    # Very short detections are partial evidence, common on decorated and vertical text.
    if len(norm_ocr) < max(2, len(norm_exp) * 0.5):
        return None, round(sim, 3), ocr_joined
    return sim >= 0.55, round(sim, 3), ocr_joined


# ---------------------------------------------------------------------------
# CN Layer Grouping & Bipartite Matching to JP Clusters
# ---------------------------------------------------------------------------

def _is_author_layer(layer: PsdTextLayer) -> bool:
    return any(k in layer.name or k in layer.text for k in ("镰池", "鎌池", "灰村", "冬川"))


def _is_desc_layer(layer: PsdTextLayer, frame_map: dict[int, PsdFrameLayer]) -> bool:
    if layer.index in frame_map:
        return True
    if any(k in layer.name for k in ("名称", "姓名", "名字", "人物")) or any(
        k in "/".join(layer.group_path) for k in ("竖排", "横排")
    ):
        if "（" in layer.text or "(" in layer.text or "—" in layer.text or "-" in layer.text or "·" in layer.text:
            return True
    return False


def _cn_col_count(layer: PsdTextLayer) -> int:
    lines = [ln for ln in layer.text.replace("\n", "\r").split("\r") if ln.strip("\u3000 ")]
    return max(1, len(lines))


def _cn_has_col_stagger(layer: PsdTextLayer) -> bool:
    lines = [ln for ln in layer.text.replace("\n", "\r").split("\r") if ln.strip("\u3000 ")]
    if len(lines) < 2:
        return False
    max_len = max(len(ln) for ln in lines)
    for ln in lines[1:]:
        lead = len(ln) - len(ln.lstrip("\u3000 "))
        if lead >= 2 or lead >= max_len * 0.18:
            return True
    return False


def _boxes_near_or_overlap(a: list[int], b: list[int], tol: int = 60) -> bool:
    return (
        a[0] <= b[2] + tol
        and b[0] <= a[2] + tol
        and a[1] <= b[3] + tol
        and b[1] <= a[3] + tol
    )


def _box_center(b: list[int]) -> tuple[float, float]:
    return (b[0] + b[2]) / 2.0, (b[1] + b[3]) / 2.0


def _box_iou(a: list[int], b: list[int]) -> float:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = max(1, (a[2] - a[0]) * (a[3] - a[1]))
    area_b = max(1, (b[2] - b[0]) * (b[3] - b[1]))
    return inter / max(1, area_a + area_b - inter)


def match_frames_to_layers(text_layers: list[PsdTextLayer], frame_layers: list[PsdFrameLayer]) -> dict[int, PsdFrameLayer]:
    out: dict[int, PsdFrameLayer] = {}
    used_frames: set[int] = set()
    for tl in text_layers:
        tx, ty = _box_center(tl.bounds)
        tb = tl.bounds
        best_f = None
        best_score = (9, 1e12)
        for fl in frame_layers:
            if fl.index in used_frames:
                continue
            same_group = fl.group_path == tl.group_path
            fb = fl.bounds
            fx, fy = _box_center(fb)
            # Frame must roughly overlap or surround the text layer
            iou_or_near = _box_iou(tb, fb)
            dist = math.hypot(fx - tx, fy - ty)
            same_orient = ((tb[2] - tb[0]) > (tb[3] - tb[1])) == ((fb[2] - fb[0]) > (fb[3] - fb[1]))
            contains_center = fb[0] <= tx <= fb[2] and fb[1] <= ty <= fb[3]
            if same_group:
                ok = same_orient and (contains_center or iou_or_near > 0.15)
                tier = 0
            else:
                ok = same_orient and contains_center
                tier = 1
            if ok and (tier, dist) < best_score:
                best_score = (tier, dist)
                best_f = fl
        if best_f is not None:
            out[tl.index] = best_f
            used_frames.add(best_f.index)
    return out


# ---------------------------------------------------------------------------
# Annotation Sheet & Anomaly Crop Builder (non-overlapping)
# ---------------------------------------------------------------------------

def _load_font(size: int = 18) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_PATH_UI, size=size)
    except OSError:
        return ImageFont.load_default()


def _draw_arrow(draw: ImageDraw.ImageDraw, p0: tuple[float, float], p1: tuple[float, float], color=(255, 140, 0), width: int = 3) -> None:
    draw.line([p0, p1], fill=color, width=width)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 8:
        return
    ux, uy = dx / dist, dy / dist
    px, py = -uy, ux
    head = 14
    side = 7
    a = (p1[0] - head * ux + side * px, p1[1] - head * uy + side * py)
    b = (p1[0] - head * ux - side * px, p1[1] - head * uy - side * py)
    draw.polygon([p1, a, b], fill=color)


def render_audit_annotation(
    img_name: str,
    rendered_path: Path,
    jp_clusters: list[dict[str, Any]],
    text_layers: list[PsdTextLayer],
    frame_layers: list[PsdFrameLayer],
    pairs: list[tuple[int, int]],
    findings: list[dict[str, Any]],
    out_dir: Path,
    *,
    baseline: bool = False,
) -> tuple[Path, list[Path]]:
    """Save visual diagnostic overlay (top-padded header, color-coded boxes) + zoomed anomaly crops."""
    out_dir.mkdir(parents=True, exist_ok=True)
    with Image.open(rendered_path) as _im:
        im = _im.convert("RGB")
    W, H = im.size

    source = "EPUB baseline + PSD metadata" if baseline else "batch_out rendering"
    header_lines = [
        f"{img_name} ({W}x{H}) | {source} | findings={len(findings)}",
        "CN layers: red | JP registered regions: blue | vector frames: green",
    ]
    for f in findings[:6]:
        header_lines.append(f"#{f['id']} [{f['bucket']}] {f['code']}: {f['msg']}")
    if len(findings) > 6:
        header_lines.append(f"... +{len(findings) - 6} more")

    pad_top = 18 + 24 * len(header_lines)
    canvas = Image.new("RGB", (W, H + pad_top), (24, 24, 28))
    canvas.paste(im, (0, pad_top))
    draw = ImageDraw.Draw(canvas)
    f_hdr = _load_font(17)
    f_lbl = _load_font(15)

    for idx, line in enumerate(header_lines):
        col = (240, 240, 245) if idx < 2 else ((255, 120, 120) if "[AGENT_REVIEW]" in line else (255, 210, 90))
        draw.text((12, 8 + idx * 24), line, font=f_hdr, fill=col)

    def shift_b(b: list[int]) -> list[int]:
        return [b[0], b[1] + pad_top, b[2], b[3] + pad_top]

    # Green frames
    for fl in frame_layers:
        sb = shift_b(fl.bounds)
        draw.rectangle(sb, outline=(40, 200, 90), width=2)

    labels = []
    # Cyan JP clusters
    for idx, jc in enumerate(jp_clusters):
        sb = shift_b(jc["box"])
        draw.rectangle(sb, outline=(0, 175, 255), width=3)
        lbl = f"JP{idx+1} c={jc['col_count']}"
        labels.append((lbl, sb[0], sb[1] - 20, (0, 120, 200)))

    # Red CN layers
    for idx, tl in enumerate(text_layers):
        sb = shift_b(tl.bounds)
        draw.rectangle(sb, outline=(235, 45, 45), width=3)
        lbl = f"CN{idx+1}"
        labels.append((lbl, sb[2] - 45, sb[3] + 2, (200, 30, 30)))

    # Drift arrows between paired clusters
    for cn_i, jp_i in pairs:
        cb = shift_b(text_layers[cn_i].bounds)
        jb = shift_b(jp_clusters[jp_i].get("box"))
        c0 = _box_center(cb)
        c1 = _box_center(jb)
        if math.hypot(c1[0] - c0[0], c1[1] - c0[1]) > 50:
            _draw_arrow(draw, c0, c1, color=(255, 165, 0), width=4)

    label_boxes = []
    for label, x, y, color in labels:
        width = math.ceil(draw.textlength(label, font=f_lbl)) + 6
        x = max(0, min(W - width, x))
        y = max(pad_top, min(H + pad_top - 20, y))
        offsets = [0, -22, 22, -44, 44, -66, 66]
        for offset in offsets:
            top = y + offset
            rect = [x, top, x + width, top + 20]
            if top < pad_top or rect[3] > H + pad_top or any(_box_iou(rect, box) for box in label_boxes):
                continue
            draw.rectangle(rect, fill=color)
            draw.text((x + 3, top + 1), label, font=f_lbl, fill=(255, 255, 255))
            label_boxes.append(rect)
            break

    stem = Path(img_name).stem
    ann_path = out_dir / f"{stem}_audit.png"
    canvas.save(ann_path)

    crop_paths: list[Path] = []
    if any(f["bucket"] == "AGENT_REVIEW" for f in findings):
        crops_dir = out_dir / "crops"
        crops_dir.mkdir(exist_ok=True)
        seen_regions: list[list[int]] = []
        for f in findings:
            if f["bucket"] != "AGENT_REVIEW" or "box" not in f:
                continue
            boxes = [f["box"]]
            jp_box = f.get("metrics", {}).get("jp_box")
            if jp_box:
                boxes.append(jp_box)
            bx0, by0, bx1, by1 = region = _box_union(boxes)
            # Avoid duplicate crop for nearly identical box
            if any(_box_iou(region, sb) > 0.65 for sb in seen_regions):
                continue
            seen_regions.append(region)
            cx0, cy0 = max(0, bx0 - 50), max(0, by0 - 50)
            cx1, cy1 = min(W, bx1 + 50), min(H, by1 + 50)
            if cx1 > cx0 + 10 and cy1 > cy0 + 10:
                crop = im.crop((cx0, cy0, cx1, cy1))
                scale = 2 if max(crop.size) < 700 else 1
                if scale > 1:
                    crop = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
                cp = crops_dir / f"{stem}_{f['id']:02d}_{f['code']}.png"
                crop.save(cp)
                crop_paths.append(cp)

    return ann_path, crop_paths


# ---------------------------------------------------------------------------
# Core Single-Image Audit Routine
# ---------------------------------------------------------------------------

@cache
def _epub_jpg_index() -> dict[str, Path]:
    idx: dict[str, Path] = {}
    for p in config.EPUB_DIR.rglob("*.jpg"):
        idx.setdefault(p.name, p)
    return idx


def resolve_cn_assets(img_name: str, source_mode: str) -> tuple[Path | None, Path | None, Path | None, str]:
    """Locate the active PSD, rendered JPG and pre-edit comparison image."""
    vol = bx.infer_vol_from_name(img_name)
    series = vol.split("_")[0] if vol else "OTHER"
    task = load_batch_tasks().get(img_name)
    stem = task["out_stem"] if task else Path(img_name).stem

    baseline_jpg = _epub_jpg_index().get(img_name) or mcs.source_preview(img_name)

    batch_psd = config.OUT_ROOT / series / f"{stem}.psd"
    batch_jpg = config.OUT_ROOT / series / img_name
    root_psd = Path(task["psd_path"]) if (task and task.get("psd_path")) else am.resolve_psd(img_name)
    if root_psd is not None and not root_psd.is_file():
        root_psd = None
    if root_psd is None and task is not None:
        root_psd = am.resolve_psd(img_name)

    if source_mode == "batch_out":
        active_psd = batch_psd if batch_psd.is_file() else None
        active_jpg = batch_jpg if batch_jpg.is_file() else None
    elif source_mode == "auto" and batch_psd.is_file() and batch_jpg.is_file():
        active_psd, active_jpg = batch_psd, batch_jpg
    else:
        active_psd, active_jpg = root_psd, None

    return active_psd, active_jpg, baseline_jpg, series


def audit_one_image(
    img_name: str,
    doc_jp_map: dict[str, str],
    source_mode: str = "auto",
    run_render_ocr: bool = True,
    run_jp_ocr: bool = True,
    annotate_dir: Path | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    vol = bx.infer_vol_from_name(img_name) or ""
    active_psd, active_jpg, epub_jpg, series = resolve_cn_assets(img_name, source_mode)
    task = load_batch_tasks().get(img_name, {})
    is_deputy = "Deputy_cover" in img_name
    is_contents = "Contents" in img_name

    findings: list[dict[str, Any]] = []
    checks = {
        "psd": "unavailable",
        "render_ocr": "disabled" if not run_render_ocr else "unavailable",
        "jp_ocr": "disabled" if not run_jp_ocr else "unavailable",
    }

    def add_finding(bucket: str, code: str, msg: str, box: list[int] | None = None, metrics: dict[str, Any] | None = None):
        entry: dict[str, Any] = {"bucket": bucket, "code": code, "msg": msg}
        if box is not None:
            entry["box"] = box
        if metrics:
            entry["metrics"] = metrics
        entry["id"] = len(findings) + 1
        findings.append(entry)

    def result() -> dict[str, Any]:
        buckets = {f["bucket"] for f in findings}
        if "AGENT_REVIEW" in buckets:
            triage = "AGENT_REVIEW"
        elif "AUTO_MECH" in buckets:
            triage = "AUTO_MECH"
        elif any(check in {"unavailable", "limited", "disabled"} for check in checks.values()):
            triage = "PARTIAL"
        else:
            triage = "PASS"
        return {
            "img": img_name,
            "vol": vol,
            "series": series,
            "psd": str(active_psd) if active_psd else None,
            "jpg": str(active_jpg) if active_jpg else None,
            "baseline_jpg": str(epub_jpg) if epub_jpg else None,
            "triage": triage,
            "checks": checks,
            "findings": findings,
            "elapsed_s": round(time.perf_counter() - t0, 2),
        }

    # 0. Check batch_out completeness & freshness
    stem = task.get("out_stem", Path(img_name).stem)
    batch_psd = config.OUT_ROOT / series / f"{stem}.psd"
    batch_jpg = config.OUT_ROOT / series / img_name
    if source_mode in ("auto", "batch_out"):
        if not batch_psd.is_file() or not batch_jpg.is_file():
            add_finding("AUTO_MECH", "MISSING_BATCH_OUT", f"batch_out missing psd/jpg for {img_name}")
        elif batch_jpg.stat().st_mtime + 2.0 < batch_psd.stat().st_mtime:
            add_finding("AUTO_MECH", "STALE_BATCH_OUT", "batch_out JPG older than batch_out PSD")

    if active_jpg is None or source_mode == "psd_root":
        for flag in task.get("manual_flags", []):
            add_finding("AGENT_REVIEW", "MANIFEST_MANUAL_STEP", flag)

    if active_psd is None:
        source_path = task.get("psd_path")
        if source_mode != "batch_out" or not (
            (source_path and Path(source_path).is_file()) or am.resolve_psd(img_name)
        ):
            add_finding("AGENT_REVIEW", "MISSING_PSD", f"No PSD found for {img_name}")
        return result()

    psd_info = parse_psd_for_audit(active_psd, decode_bg=run_jp_ocr or (active_jpg is not None))
    if "error" in psd_info:
        add_finding("AGENT_REVIEW", "PSD_PARSE_ERR", psd_info["error"])
        return result()

    checks["psd"] = "done"
    W, H = psd_info["size"]
    text_layers: list[PsdTextLayer] = psd_info["text_layers"]
    frame_layers: list[PsdFrameLayer] = psd_info["frame_layers"]
    bg_rgb: np.ndarray | None = psd_info["bg_rgb"]
    frame_map = match_frames_to_layers(text_layers, frame_layers)

    # 1. PSD-intrinsic structural & font checks (works across ALL pages)
    if not text_layers:
        add_finding("AGENT_REVIEW", "NO_EDITABLE_TEXT", "No visible editable text layers")

    if is_contents and vol not in {"S1_11", "S1_25"}:
        def _is_s2_page_layer(tl: PsdTextLayer) -> bool:
            if tl.name.strip() in ("页码", "页码2"):
                return True
            t_clean = tl.text.replace("\n", "\r").strip()
            return bool(t_clean and re.fullmatch(r"\d{1,3}(?:[\r\s]+\d{1,3})*", t_clean))

        def _is_s2_chap_layer(tl: PsdTextLayer) -> bool:
            if tl.name.strip() in ("章节", "章节2", "章节名"):
                return True
            if tl.orientation != "horizontal":
                return False
            lns = [ln for ln in tl.text.replace("\n", "\r").split("\r") if ln.strip("\u3000 ")]
            p_rows = sum(bool(re.match(r"\s*\d{1,3}\s*\D", ln.strip())) for ln in lns)
            c_rows = sum(bool(re.match(r"\s*(?:序\s*章|终\s*章|第[一二三四五六七八九十百〇零]+章)\s+\S", ln)) for ln in lns)
            return c_rows >= 3 and p_rows == 0

        has_split_toc = sum(1 for tl in text_layers if "目录-" in tl.name) >= 3
        has_split_s2 = any(_is_s2_page_layer(tl) for tl in text_layers) and any(
            _is_s2_chap_layer(tl) for tl in text_layers
        )
        if not has_split_toc:
            for tl in text_layers:
                lines = [ln for ln in tl.text.replace("\n", "\r").split("\r") if ln.strip("\u3000 ")]
                page_rows = sum(bool(re.match(r"\s*\d{1,3}\s*\D", ln.strip())) for ln in lines)
                chapter_rows = sum(bool(re.match(r"\s*(?:序\s*章|终\s*章|第[一二三四五六七八九十百〇零]+章)\s+\S", ln)) for ln in lines)
                if tl.orientation == "horizontal" and len(lines) >= 4 and page_rows >= 3:
                    auto_split = series == "S1" and re.search(r"c\s*o\s*n\s*t\s*e\s*n\s*t\s*s", tl.text, re.I)
                    bucket = "AUTO_MECH" if auto_split else "AGENT_REVIEW"
                    add_finding(bucket, "MERGED_TOC_LAYER", f"TOC layer '{tl.name}' has {page_rows} lines starting with a page number", tl.bounds)
                elif series != "S1" and tl.orientation == "horizontal" and chapter_rows >= 3 and not (has_split_s2 and _is_s2_chap_layer(tl)):
                    add_finding("AGENT_REVIEW", "MERGED_TOC_LAYER", f"TOC layer '{tl.name}' combines chapter labels and titles in {chapter_rows} rows", tl.bounds)

    for tl in text_layers:
        is_auth = is_deputy and _is_author_layer(tl)
        is_deputy_dlg = is_deputy and ("正文" in tl.name or "「" in tl.text)
        skip_deco = (is_deputy and not is_auth and not is_deputy_dlg) or (len(tl.text) > 60 and ("\u3010" in tl.text or "「伯利恒之星」" in tl.text)) or ("_注音_" in tl.name)
        is_desc = _is_desc_layer(tl, frame_map)

        # S1 Series Font & Author Bar Check
        if series == "S1" and not task.get("skip_fonts"):
            if is_auth:
                if img_name != "S1_25-Deputy_cover.jpg":
                    supported = vol in {"S1_01", "S1_02", "S1_10", "S1_14", "S1_18"}
                    author_bucket = "AUTO_MECH" if supported else "AGENT_REVIEW"
                    if tl.primary_fonts and "DengXian" not in tl.primary_fonts:
                        add_finding(
                            author_bucket,
                            "AUTHOR_BAR_FONT",
                            f"Author bar uses {tl.primary_fonts} instead of DengXian",
                            tl.bounds,
                            {"fonts": tl.primary_fonts},
                        )
                    if "\\" in tl.text:
                        add_finding(author_bucket, "AUTHOR_BAR_BACKSLASH", "Author bar contains '\\' instead of '/'", tl.bounds)
            elif not is_contents and not skip_deco and "Phase" not in img_name:
                bad_fonts = [f for f in tl.primary_fonts if f in S1_LEGACY_BAD_FONTS]
                if img_name in {"S1_19-Illustrations1.jpg", "S1_19-Illustrations2.jpg"}:
                    bad_fonts = [f for f in bad_fonts if f != "STKaiti"]
                if is_desc and "SourceHanSansCN-Regular" not in tl.primary_fonts and bad_fonts:
                    add_finding(
                        "AUTO_MECH",
                        "STALE_FONT_DESC",
                        f"Desc layer '{tl.name}' has legacy fonts {bad_fonts}",
                        tl.bounds,
                        {"fonts": tl.primary_fonts},
                    )
                elif not is_desc and bad_fonts and "TTMingSongJ-W9-SemiBlack" not in tl.primary_fonts:
                    has_cjk_dialogue = any("\u4e00" <= ch <= "\u9fff" for ch in tl.text)
                    if has_cjk_dialogue:
                        add_finding(
                            "AUTO_MECH",
                            "STALE_FONT",
                            f"Dialogue layer '{tl.name}' uses legacy font {bad_fonts} ('{tl.text[:24]}')",
                            tl.bounds,
                            {"fonts": tl.primary_fonts},
                        )

        if skip_deco or "着重号" in tl.name or tl.name == "_typeset_stamp":
            continue

        # Body Tracking / Scaling / Rotation Check
        # STKAITI.TTF has a 1.301em vertical glyph box, so vertical STKaiti uses -300 tracking compensation.
        is_vert_stkaiti = (tl.orientation == "vertical" and tl.primary_fonts == ["STKaiti"])
        squeeze_trk_thr = -375 if is_vert_stkaiti else -75
        is_s3_designer_credit = (
            series == "S3" and is_contents
            and tl.name.strip() == "Designed by Hirokazu Watanabe"
            and tl.text.lstrip().startswith("Designed by Hirokazu Watanabe")
        )
        if tl.min_tracking <= squeeze_trk_thr and not is_auth and not is_s3_designer_credit and not is_s3_11_locked_ruby(img_name, tl.text):
            add_finding(
                "AGENT_REVIEW",
                "SQUEEZE_TRACKING",
                f"Layer '{tl.name}' body tracked ({tl.min_tracking}) -> check character squeeze ('{tl.text[:24]}')",
                tl.bounds,
                {"min_tracking": tl.min_tracking},
            )
        if tl.min_scale_x < 0.88 or tl.min_scale_y < 0.88:
            add_finding(
                "AGENT_REVIEW",
                "SQUEEZE_SCALE",
                f"Layer '{tl.name}' compressed scale ({tl.min_scale_x:.2f}x{tl.min_scale_y:.2f})",
                tl.bounds,
            )
        if tl.rotated and not is_deputy and not task.get("skip_fonts"):
            add_finding("AGENT_REVIEW", "ROTATED_TEXT", f"Layer '{tl.name}' rotated matrix", tl.bounds)

    # 1b. Series Font Size Consistency Gate (normalized to H=1600px on batch_out)
    if source_mode == "batch_out" and not task.get("skip_fonts") and "Phase" not in img_name and not img_name.startswith("S1_18-"):
        ref_h = float(FONT_SIZE_STANDARDS.get("canvas_ref_height", 1600.0))
        tol = float(FONT_SIZE_STANDARDS.get("series_tolerance", 0.04))
        max_intra = float(FONT_SIZE_STANDARDS.get("intra_image_max_ratio", 1.04))
        min_body_trk_thr = float(FONT_SIZE_STANDARDS.get("min_body_tracking", -20.0))
        ser_std = (FONT_SIZE_STANDARDS.get("series") or {}).get(series) or {}
        wl_entry = (FONT_SIZE_STANDARDS.get("whitelist") or {}).get(img_name) or {}
        wl_roles = set(wl_entry.get("roles") or [])
        wl_all = bool(wl_entry) and not wl_roles

        dlg_effs: list[tuple[PsdTextLayer, float]] = []
        chr_effs: list[tuple[PsdTextLayer, float]] = []
        chr_name_effs: list[tuple[PsdTextLayer, float]] = []
        chr_intro_effs: list[tuple[PsdTextLayer, float]] = []
        glossary_needles = [
            str(op.get("needle") or "")
            for op in (task.get("layout_ops") or [])
            if op.get("op") == "s1_glossary_box" and op.get("needle")
        ]
        for tl in text_layers:
            if "_注音_" in tl.name or "着重号" in tl.name or tl.name == "_typeset_stamp":
                continue
            if is_s3_11_locked_ruby(img_name, tl.text) or is_s3_illustration_display_text(img_name, tl.name, tl.text):
                continue
            if glossary_needles and any(nd in tl.text or nd in tl.name for nd in glossary_needles):
                continue
            is_auth = is_deputy and _is_author_layer(tl)
            is_deputy_dlg = is_deputy and ("正文" in tl.name or "「" in tl.text)
            if (is_deputy and not is_auth and not is_deputy_dlg) or (len(tl.text) > 60 and ("\u3010" in tl.text or "「伯利恒之星」" in tl.text)):
                continue
            mat_sc = math.hypot(tl.matrix[0], tl.matrix[1]) or 1.0
            sc_ref = mat_sc * (ref_h / float(H))
            if tl.base_font_size is None:
                continue
            eff_px = round(tl.base_font_size * sc_ref, 2)
            ln_t = tl.name.strip()
            is_s3_box_intro = (
                series == "S3" and vol in {"S3_11", "S3_12", "S3_13", "S3_14", "S3_15"}
                and tl.primary_fonts == ["SourceHanSansCN-Bold"]
            )
            if is_auth:
                role_k = "DEPUTY_AUTHOR_BAR"
            elif is_contents and ln_t in ("目录-正文", "目录-章节"):
                role_k = "TOC_BODY"
            elif is_contents and ln_t not in ("名称", "名字", "称呼", "左", "中", "下"):
                continue
            elif img_name in {"S1_19-Illustrations1.jpg", "S1_19-Illustrations2.jpg"}:
                role_k = "DIALOGUE_VERT"
            elif ln_t in ("正文", "右", "上") or ln_t.startswith(("右 ", "上 ")):
                role_k = "DIALOGUE_VERT" if tl.orientation == "vertical" else "DIALOGUE_HORIZ"
            elif img_name != "S2_18-Illustrations2.jpg" and (is_s3_box_intro or _is_desc_layer(tl, frame_map) or ln_t in ("名称", "名字", "称呼", "左", "中", "下") or ln_t.startswith(("左 ", "中 ", "下 ")) or (img_name == "S2_23-Illustrations2.jpg" and (ln_t == "【龙】" or "地底" in ln_t)) or ("——" in tl.text and ln_t != "正文" and not tl.text.lstrip().startswith(("「", "『", "（")))):
                if series == "S2":
                    role_k = "CHAR_BOX_NAME" if (ln_t in ("名字", "左", "下") or ln_t.startswith(("左 ", "下 ")) or (img_name == "S2_23-Illustrations2.jpg" and ln_t == "【龙】")) else "CHAR_BOX_INTRO"
                else:
                    role_k = "CHAR_BOX"
            else:
                role_k = "DIALOGUE_VERT" if tl.orientation == "vertical" else "DIALOGUE_HORIZ"

            base_role_k = "CHAR_BOX" if role_k in ("CHAR_BOX", "CHAR_BOX_NAME", "CHAR_BOX_INTRO") else role_k
            if wl_all or base_role_k in wl_roles or role_k in wl_roles:
                continue
            if role_k == "DEPUTY_AUTHOR_BAR" and "DEPUTY_AUTHOR_BAR" in ser_std and tl.auth_font_sizes:
                a1, a2 = tl.auth_font_sizes[0] * sc_ref, tl.auth_font_sizes[1] * sc_ref
                s1, s2 = ser_std["DEPUTY_AUTHOR_BAR"]
                if abs(a1 / float(s1) - 1.0) > tol or abs(a2 / float(s2) - 1.0) > tol:
                    add_finding(
                        "AGENT_REVIEW",
                        "FONT_SIZE_DRIFT",
                        f"Author bar size {a1:.2f}/{a2:.2f}px deviates from {s1}/{s2}px",
                        tl.bounds,
                    )
            elif role_k == "TOC_BODY" and "TOC_BODY" in ser_std:
                std_t = float(ser_std["TOC_BODY"])
                if abs(eff_px / std_t - 1.0) > tol:
                    add_finding(
                        "AGENT_REVIEW",
                        "FONT_SIZE_DRIFT",
                        f"TOC layer '{tl.name}' size {eff_px:.2f}px deviates from {std_t:.2f}px",
                        tl.bounds,
                    )
            elif role_k in ("DIALOGUE_VERT", "DIALOGUE_HORIZ", "CHAR_BOX", "CHAR_BOX_NAME", "CHAR_BOX_INTRO"):
                if role_k in ser_std:
                    std_v = float(ser_std[role_k])
                    if abs(eff_px / std_v - 1.0) > tol:
                        add_finding(
                            "AGENT_REVIEW",
                            "FONT_SIZE_DRIFT",
                            f"Layer '{tl.name}' size {eff_px:.2f}px deviates from {series} {role_k}={std_v:.2f}px",
                            tl.bounds,
                        )
                if tl.min_cjk_body_tracking <= min_body_trk_thr:
                    add_finding(
                        "AGENT_REVIEW",
                        "SQUEEZE_TRACKING",
                        f"Layer '{tl.name}' body CJK tracking {tl.min_cjk_body_tracking:.0f} <= {min_body_trk_thr:.0f} ('{tl.text[:24]}')",
                        tl.bounds,
                        {"min_cjk_body_tracking": tl.min_cjk_body_tracking},
                    )
                if role_k == "CHAR_BOX_NAME":
                    chr_name_effs.append((tl, eff_px))
                elif role_k == "CHAR_BOX_INTRO":
                    chr_intro_effs.append((tl, eff_px))
                elif role_k == "CHAR_BOX":
                    chr_effs.append((tl, eff_px))
                else:
                    dlg_effs.append((tl, eff_px))

        if ser_std:
            for bucket_name, items in (
                ("DIALOGUE", dlg_effs),
                ("CHAR_BOX", chr_effs),
                ("CHAR_BOX_NAME", chr_name_effs),
                ("CHAR_BOX_INTRO", chr_intro_effs),
            ):
                if len(items) >= 2:
                    vals = [v for _, v in items]
                    if max(vals) / max(0.1, min(vals)) > max_intra:
                        add_finding(
                            "AGENT_REVIEW",
                            "FONT_SIZE_INTRA_MISMATCH",
                            f"Intra-image {bucket_name} font sizes inconsistent: {sorted(set(vals))}px",
                            items[0][0].bounds,
                        )

    # 1c. S1 Deputy Cover Logo Glyph Width Gate (catches outerGlow bounds distortion)
    if is_deputy and source_mode == "batch_out":
        logo_op = next((op for op in (task.get("layout_ops") or []) if op.get("op") == "s1_logo_emblem"), None)
        target_logo_w = logo_op.get("logo_w") if isinstance(logo_op, dict) else None
        if isinstance(target_logo_w, (int, float)) and not isinstance(target_logo_w, bool) and target_logo_w > 0:
            parsed_logo = parse_psd_detailed(active_psd)
            l_xs: list[int] = []
            l_ys: list[int] = []
            l_xe: list[int] = []
            l_ye: list[int] = []
            for pl in parsed_logo.get("layers") or []:
                if not pl.get("visible"):
                    continue
                gp_s = "/".join(pl.get("group_path") or [])
                if not gp_s.startswith("某魔法的禁书目录"):
                    continue
                b = pl.get("bounds") or [0, 0, 0, 0]
                if len(b) == 4 and b[2] > b[0] and b[3] > b[1]:
                    l_xs.append(int(b[0]))
                    l_ys.append(int(b[1]))
                    l_xe.append(int(b[2]))
                    l_ye.append(int(b[3]))
            if l_xs:
                actual_w = max(l_xe) - min(l_xs)
                tgt_wf = float(target_logo_w)
                if actual_w > 0 and abs(actual_w - tgt_wf) / tgt_wf > 0.06:
                    add_finding(
                        "AGENT_REVIEW",
                        "LOGO_SCALE_DRIFT",
                        f"Deputy cover logo glyph width {actual_w}px deviates from target logo_w={tgt_wf:.0f}px ({(actual_w / tgt_wf - 1.0) * 100:+.1f}%)",
                        [min(l_xs), min(l_ys), max(l_xe), max(l_ye)],
                        {"actual_w": actual_w, "target_w": tgt_wf},
                    )

    # 2. Rendered JPG RapidOCR Check + Vertical Low-Punctuation Pixel Gap Check
    active_size = None
    target_size = (task.get("target_w"), task.get("target_h"))
    render_size_ok = False
    if active_jpg:
        with Image.open(active_jpg) as rendered:
            active_size = rendered.size
        expected_size = target_size if all(target_size) else (W, H)
        render_size_ok = active_size == expected_size
        if not render_size_ok:
            add_finding("AGENT_REVIEW", "RENDER_SIZE_MISMATCH", f"JPG {active_size} does not match export size {expected_size}")
    if bg_rgb is not None and active_jpg and active_size == (W, H) and any(
        tl.orientation == "vertical" and any(ch in tl.text for ch in ("。", "，", "、"))
        for tl in text_layers
    ):
        rendered_rgb = np.asarray(Image.open(active_jpg).convert("RGB"))
        excl_boxes = [t.bounds for t in text_layers if "_注音_" in t.name or "着重号" in t.name]
        for tl in text_layers:
            hit_gap, gap_metrics = check_vertical_low_punct_gaps(bg_rgb, rendered_rgb, tl, excl_boxes)
            if hit_gap:
                long_after_gaps = gap_metrics["long_after_gaps"]
                message = f"「{tl.name}」竖排低标点墨迹间距异常"
                if long_after_gaps:
                    message += f"，句号至闭引号间距过大 {long_after_gaps} px"
                if gap_metrics["gaps"]:
                    message += f"，标点前距 {gap_metrics['gaps']} px（极差 {gap_metrics['spread']} px，最小 {gap_metrics['min_gap']} px）"
                add_finding(
                    "AGENT_REVIEW",
                    "VERT_PUNCT_GAP_ANOMALY",
                    message,
                    tl.bounds,
                    gap_metrics,
                )
    render_evidence: list[dict[str, Any]] = []
    if run_render_ocr and active_jpg and render_size_ok:
        rapid_rendered = rapidocr_lines(active_jpg)
        if active_size != (W, H):
            scale_x, scale_y = W / active_size[0], H / active_size[1]
            rapid_rendered = [
                {**row, "box": [round(value * scale) for value, scale in zip(row["box"], (scale_x, scale_y, scale_x, scale_y))]}
                for row in rapid_rendered
            ]
        checks["render_ocr"] = "done"
        for tl in text_layers:
            if tl.rotated or len(_norm_text_for_match(tl.text)) <= 1:
                continue
            if is_contents or (is_deputy and not (_is_author_layer(tl) or "正文" in tl.name or "「" in tl.text)):
                continue
            ok_ocr, sim, got = check_rendered_layer_ocr(tl, rapid_rendered, [W, H])
            render_evidence.append({"layer": tl.index, "similarity": sim, "text": got, "matched": ok_ocr})
            if ok_ocr is False:
                add_finding(
                    "AGENT_REVIEW",
                    "RENDER_OCR_MISMATCH",
                    f"Rendered JPG OCR mismatch on '{tl.name}': exp='{tl.text[:24]}', got='{got[:24]}' (sim={sim})",
                    tl.bounds,
                    {"sim": sim, "expected": tl.text, "ocr_got": got},
                )
        if not render_evidence or any(item["matched"] is None for item in render_evidence):
            checks["render_ocr"] = "limited"

    # 3. JP Reference Registration + Dual-Channel Layout Comparison
    ref_for_jp = active_jpg if render_size_ok else epub_jpg
    jp_path = (
        mcs.find_best_jp_image(ref_for_jp, vol, doc_jp_map.get(img_name))
        if run_jp_ocr and ref_for_jp
        else None
    )
    jp_clusters: list[dict[str, Any]] = []
    raw_jp_lines: list[dict[str, Any]] = []
    pairs: list[tuple[int, int]] = []
    align_meta: dict[str, Any] = {}

    if run_jp_ocr and jp_path and jp_path.is_file():
        with Image.open(ref_for_jp) as reference:
            ref_size = reference.size
        if bg_rgb is not None or ref_size == (W, H):
            align_meta = align_jp_to_cn(jp_path, bg_rgb, ref_for_jp)
        align_ok = ajr.is_reliable_alignment(align_meta)
        if not align_ok:
            add_finding(
                "AGENT_REVIEW",
                "ALIGN_LOW_CONF",
                f"JP registration is unreliable (NCC={align_meta.get('score', 'unavailable')})",
                metrics=align_meta,
            )

        ndl = get_ndlocr()
        if ndl is not None:
            ndl_res = ndl.detect_and_read(jp_path)
            raw_jp_lines.extend(ndl_res["lines"])
        if is_contents or is_deputy or ndl is None:
            # Supplement with RapidOCR for Latin headers/page numbers & fallback
            for rl in rapidocr_lines(jp_path):
                if all(_box_iou(rl["box"], x["box"]) < 0.30 for x in raw_jp_lines):
                    raw_jp_lines.append({**rl, "cls": "rapid"})

        # Transform JP boxes into CN PSD space
        mapped_lines = []
        for ln in raw_jp_lines if align_ok else []:
            l, t, r, b = transform_box(ln["box"], align_meta)
            tb = [max(0, l), max(0, t), min(W, r), min(H, b)]
            if tb[2] - tb[0] < 6 or tb[3] - tb[1] < 6 or ln.get("conf", 0.0) < 0.4:
                continue
            mapped_lines.append({**ln, "box": tb})

        jp_clusters = cluster_jp_lines(mapped_lines)

        checks["jp_ocr"] = (
            "done" if jp_clusters and ndl is not None and not (is_contents or is_deputy) and bg_rgb is not None
            else "limited"
        )
        if jp_clusters and not (is_contents or is_deputy):
            # Rank spatial candidates and use each JP cluster at most once.
            cand_pairs: list[tuple[float, int, int]] = []
            for ci, tl in enumerate(text_layers):
                # Use enclosing frame center if desc layer has a vector frame
                cb = frame_map[tl.index].bounds if tl.index in frame_map else tl.bounds
                cx, cy = _box_center(cb)
                c_desc = _is_desc_layer(tl, frame_map)
                for ji, jc in enumerate(jp_clusters):
                    jx, jy = _box_center(jc["box"])
                    dist = math.hypot(cx - jx, cy - jy)
                    iou = _box_iou(cb, jc["box"])
                    cost = dist - iou * 400.0
                    if tl.orientation != jc["orientation"]:
                        cost += 350.0
                    if c_desc != jc["is_desc"]:
                        cost += 220.0
                    cand_pairs.append((cost, ci, ji))

            cand_pairs.sort()
            used_cn: set[int] = set()
            used_jp: set[int] = set()
            for cost, ci, ji in cand_pairs:
                if ci in used_cn or ji in used_jp:
                    continue
                tl = text_layers[ci]
                jc = jp_clusters[ji]
                diag = math.hypot(W, H)
                cb = frame_map[tl.index].bounds if tl.index in frame_map else tl.bounds
                dist = math.hypot(_box_center(cb)[0] - _box_center(jc["box"])[0], _box_center(cb)[1] - _box_center(jc["box"])[1])
                if dist > diag * 0.45 and _box_iou(cb, jc["box"]) == 0.0:
                    continue
                used_cn.add(ci)
                used_jp.add(ji)
                pairs.append((ci, ji))

                # Evaluate matched pair geometry
                jb = jc["box"]
                iou = _box_iou(cb, jb)
                drift_limit = max(60.0, min(W, H) * 0.07)
                if dist > drift_limit and iou < 0.05:
                    add_finding(
                        "AGENT_REVIEW",
                        "POS_DRIFT",
                        f"'{tl.name}' ({tl.text[:16]}) drift={int(dist)}px (IoU={iou:.2f}) vs JP {jb}",
                        cb,
                        {"drift_px": round(dist, 1), "iou": round(iou, 3), "jp_box": jb, "jp_text": jc["text"]},
                    )

                if tl.orientation != jc["orientation"]:
                    add_finding(
                        "AGENT_REVIEW",
                        "ORIENTATION_MISMATCH",
                        f"'{tl.name}' is {tl.orientation} while JP {jb} is {jc['orientation']}",
                        cb,
                        {"cn_orient": tl.orientation, "jp_orient": jc["orientation"]},
                    )

                cn_cols = _cn_col_count(tl)
                jp_cols = jc["col_count"]
                if not _is_desc_layer(tl, frame_map):
                    if jp_cols >= 2 and (cn_cols != jp_cols or (jc["stagger_ratio"] >= 0.25 and not _cn_has_col_stagger(tl))):
                        add_finding(
                            "AGENT_REVIEW",
                            "COLUMN_OR_STAGGER_DIFF",
                            f"JP has {jp_cols} cols (stagger={jc['stagger_ratio']:.2f}) vs CN {cn_cols} col(s) on '{tl.text[:18]}'",
                            cb,
                            {"jp_cols": jp_cols, "cn_cols": cn_cols, "stagger": jc["stagger_ratio"], "jp_box": jb},
                        )

                # Edge proximity compared to JP
                cn_edge = min(tl.bounds[0], tl.bounds[1], W - tl.bounds[2], H - tl.bounds[3])
                jp_edge = min(jb[0], jb[1], W - jb[2], H - jb[3])
                if cn_edge < 18 and jp_edge >= 28:
                    add_finding(
                        "AGENT_REVIEW",
                        "CANVAS_EDGE_CLOSE",
                        f"CN box margin={cn_edge}px near border while JP margin={jp_edge}px",
                        cb,
                        {"cn_edge": cn_edge, "jp_edge": jp_edge},
                    )

                # Artwork collision in clean PSD Layer 0 where CN extends past JP
                if iou >= 0.05 and tl.orientation == jc["orientation"] and not _is_desc_layer(tl, frame_map):
                    hit_art, coll_metrics = check_extension_collision(bg_rgb, tl.bounds, jb)
                    if hit_art:
                        add_finding(
                            "AGENT_REVIEW",
                            "ARTWORK_COLLISION",
                            f"CN extends onto high-detail/dark artwork beyond JP box (edge {coll_metrics['jp_edge']}->{coll_metrics['ext_edge']}, std {coll_metrics['jp_std']}->{coll_metrics['ext_std']})",
                            tl.bounds,
                            coll_metrics,
                        )

            # Check unpaired high-confidence JP bubbles (skip if spatially covered by an existing CN layer)
            for ji, jc in enumerate(jp_clusters):
                if ji in used_jp:
                    continue
                if any(_boxes_near_or_overlap(jc["box"], tl.bounds, tol=35) for tl in text_layers):
                    continue
                norm_j = _norm_text_for_match(jc["text"])
                if jc["conf"] >= 0.60 and len(norm_j) >= 3:
                    add_finding(
                        "AGENT_REVIEW",
                        "UNPAIRED_JP_TEXT",
                        f"Unpaired JP text cluster ({jc['orientation']}, conf={jc['conf']}): '{jc['text'][:24]}'",
                        jc["box"],
                        {"jp_box": jc["box"], "jp_text": jc["text"]},
                    )
            for ci, tl in enumerate(text_layers):
                if ci in used_cn:
                    continue
                if any(_boxes_near_or_overlap(tl.bounds, jc["box"], tol=55) for jc in jp_clusters):
                    continue
                add_finding(
                    "AGENT_REVIEW",
                    "UNPAIRED_CN_LAYER",
                    f"CN layer '{tl.name}' ('{tl.text[:20]}') has no nearby JP text match",
                    tl.bounds,
                )

    ann_path_str = None
    crop_path_strs: list[str] = []
    preview_path = active_jpg if active_size == (W, H) else None
    if not preview_path and epub_jpg:
        with Image.open(epub_jpg) as baseline:
            if baseline.size == (W, H):
                preview_path = epub_jpg
    if annotate_dir is not None and (findings or "limited" in checks.values()) and preview_path:
        ann_p, crops_p = render_audit_annotation(
            img_name, preview_path, jp_clusters, text_layers, frame_layers, pairs, findings, annotate_dir,
            baseline=preview_path != active_jpg,
        )
        ann_path_str = str(ann_p)
        crop_path_strs = [str(p) for p in crops_p]

    return {
        **result(),
        "jp_ref": str(jp_path) if jp_path else None,
        "align": align_meta,
        "ann_path": ann_path_str,
        "crop_paths": crop_path_strs,
        "render_evidence": render_evidence,
        "jp_raw_lines": raw_jp_lines,
        "pairs": [{"cn": ci + 1, "jp": ji + 1} for ci, ji in pairs],
        "cn_layers": [
            {
                "layer_index": tl.index,
                "name": tl.name,
                "bounds": tl.bounds,
                "orient": tl.orientation,
                "fonts": tl.primary_fonts,
                "min_trk": tl.min_tracking,
                "text": tl.text,
            }
            for tl in text_layers
        ],
        "jp_clusters": [
            {"box": jc["box"], "orient": jc["orientation"], "cols": jc["col_count"], "stagger": jc["stagger_ratio"], "text": jc["text"]}
            for jc in jp_clusters
        ],
    }


def collect_target_images(args: argparse.Namespace) -> list[str]:
    if args.img:
        selected = list(dict.fromkeys(args.img))
        return selected[: args.limit] if args.limit else selected

    all_imgs = load_batch_tasks()
    if args.vol:
        vols = set(args.vol)
        selected = [n for n in all_imgs if (bx.infer_vol_from_name(n) or "") in vols]
    elif args.series:
        sers = set(args.series)
        selected = [n for n in all_imgs if ((bx.infer_vol_from_name(n) or "").split("_")[0] in sers)]
    elif args.all:
        selected = all_imgs
    else:
        raise ValueError("Specify --img, --vol, --series, or --all")

    return sorted(selected)[: args.limit or None]


def write_render_jobs(results: list[dict[str, Any]], tag: str, out_dir: Path) -> tuple[Path, int]:
    path = out_dir / f"render_{tag}.jsx"
    manifest = load_batch_tasks()
    names = []
    output_paths = []
    for row in results:
        name = row["img"]
        task = manifest.get(name)
        if (
            row["triage"] != "AUTO_MECH" or task is None or task.get("manual_flags")
            or row["checks"].get("psd") != "done" or row["checks"].get("jp_ocr") != "done"
        ):
            continue
        folder = config.OUT_ROOT / task["series"]
        outputs = [folder / f"{task['out_stem']}{suffix}" for suffix in (".psd", ".jpg")]
        if any(output.exists() for output in outputs):
            continue
        names.append(name)
        output_paths.extend(output.as_posix() for output in outputs)
    source = (
        "// Mechanical candidate list (use typeset/scripts/patch_text.py or plan_runner.py per target)\n"
        f"// Targets: {json.dumps(names, ensure_ascii=False)}\n"
        if names else '// No new mechanical render jobs in this audit.\n'
    )
    path.write_text(source, encoding="utf-8-sig")
    return path, len(names)


def write_reports(results: list[dict[str, Any]], tag: str, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_p = out_dir / f"audit_{tag}.json"
    md_p = out_dir / f"audit_{tag}.md"

    json_p.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    counts = dict.fromkeys(("PASS", "PARTIAL", "AUTO_MECH", "AGENT_REVIEW"), 0)
    code_counts: dict[str, int] = {}
    for r in results:
        counts[r["triage"]] = counts.get(r["triage"], 0) + 1
        for f in r["findings"]:
            code_counts[f["code"]] = code_counts.get(f["code"], 0) + 1

    lines = [
        f"# OCR + CV Triage Report (`{tag}`)",
        "",
        f"- Total images audited: **{len(results)}**",
        "- " + " | ".join(f"`{key}` **{value}**" for key, value in reversed(counts.items())),
        "- `PASS` = covered machine checks found no anomaly. Final acceptance still uses the visual comparison.",
        "- Issue breakdown: " + ", ".join(f"`{k}`={v}" for k, v in sorted(code_counts.items())),
        "",
        "## Agent Review",
        "",
        "| Image | Findings | Evidence |",
        "| --- | --- | --- |",
    ]
    def escape(s: str) -> str:
        return s.replace("|", r"\|").replace("\n", " ").replace("\r", " ")

    def evidence(r: dict[str, Any]) -> str:
        return " · ".join(
            f"[{label}](<{Path(path).relative_to(out_dir).as_posix()}>)"
            for label, path in [("overlay", r.get("ann_path")), *((f"crop {i}", p) for i, p in enumerate(r.get("crop_paths", []), 1))]
            if path
        )

    for bucket in ("AGENT_REVIEW", "AUTO_MECH"):
        if bucket == "AUTO_MECH":
            lines.extend(["", "## Mechanical Findings", "", "| Image | Findings | Evidence |", "| --- | --- | --- |"])
        for r in results:
            findings = [f for f in r["findings"] if f["bucket"] == bucket]
            if findings:
                text = "<br>".join(f"#{f['id']} `{f['code']}` {escape(f['msg'])}" for f in findings)
                lines.append(f"| `{r['img']}` | {text} | {evidence(r)} |")

    lines.extend(["", "## Coverage Gaps", "", "| Image | Checks | Evidence |", "| --- | --- | --- |"])
    for r in results:
        gaps = [f"`{key}={value}`" for key, value in r["checks"].items() if value != "done"]
        if gaps:
            lines.append(f"| `{r['img']}` | {', '.join(gaps)} | {evidence(r)} |")

    lines.extend(["", "## Covered Checks Clear", ""])
    lines.append(", ".join(f"`{r['img']}`" for r in results if r["triage"] == "PASS") or "(none)")
    md_p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_p, md_p


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    p = argparse.ArgumentParser(description=__doc__)
    scope = p.add_mutually_exclusive_group(required=True)
    scope.add_argument("--img", nargs="+", help="Explicit image names (e.g. S1_02-Illustrations3.jpg)")
    scope.add_argument("--vol", nargs="+", help="Work IDs (e.g. S1_03)")
    scope.add_argument("--series", nargs="+", help="Series prefixes (e.g. S1)")
    scope.add_argument("--all", action="store_true", help="Audit all mapped non-Cover images")
    p.add_argument("--limit", type=int, default=0, help="Limit number of images")
    p.add_argument("--source", choices=("auto", "batch_out", "psd_root"), default="auto")
    p.add_argument("--out-dir", type=Path, default=config.AUDIT_DIR / "ocr")
    p.add_argument("--annotate", action="store_true", help="Write diagnostic overlay & crop images for flagged items")
    p.add_argument("--skip-render-ocr", action="store_true")
    p.add_argument("--skip-jp-ocr", action="store_true")
    p.add_argument("--render-jobs", action="store_true", help="Export new render jobs after completed PSD and JP checks")
    p.add_argument("--workers", type=int, default=min(4, max(2, os.cpu_count() or 4)), help="Concurrent audit threads")
    p.add_argument("--tag", help="Report tag name (auto-derived if omitted)")
    args = p.parse_args(argv)
    if args.limit < 0:
        p.error("--limit must be non-negative")
    if args.img and any(not re.fullmatch(r"[\w.-]+\.jpg", name, flags=re.I) for name in args.img):
        p.error("--img accepts JPG file names without directories")

    targets = collect_target_images(args)
    if not targets:
        print("No matching target images found.")
        return 1

    tag = args.tag or (
        "_".join(args.vol) if args.vol else ("_".join(args.series) if args.series else ("all" if args.all else Path(targets[0]).stem))
    )
    if not re.fullmatch(r"[\w.-]+", tag):
        p.error("--tag must be a single file-name component")
    ann_dir = (args.out_dir / f"vis_{tag}") if args.annotate else None
    doc_jp_map = {} if args.skip_jp_ocr else mcs.load_doc_jp_map()

    def _run_target(img_name: str) -> dict[str, Any]:
        try:
            return audit_one_image(
                img_name,
                doc_jp_map,
                source_mode=args.source,
                run_render_ocr=not args.skip_render_ocr,
                run_jp_ocr=not args.skip_jp_ocr,
                annotate_dir=ann_dir,
            )
        except (OSError, ValueError, RuntimeError, ImportError, struct.error) as exc:
            return {
                "img": img_name,
                "triage": "AGENT_REVIEW",
                "checks": {"audit": "unavailable"},
                "findings": [{"id": 1, "bucket": "AGENT_REVIEW", "code": "AUDIT_ERROR", "msg": str(exc)}],
                "elapsed_s": 0.0,
            }

    results: list[dict[str, Any]] = []
    t_all = time.perf_counter()
    workers = max(1, min(args.workers, len(targets)))
    if workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for i, res in enumerate(pool.map(_run_target, targets), 1):
                results.append(res)
                codes = ", ".join(f["code"] for f in res["findings"]) or "clean"
                print(f"[{i:3d}/{len(targets):3d}] {res['img']:28s} | {res['triage']:12s} | {res['elapsed_s']:4.2f}s | {codes}", flush=True)
    else:
        for i, img_name in enumerate(targets, 1):
            res = _run_target(img_name)
            results.append(res)
            codes = ", ".join(f["code"] for f in res["findings"]) or "clean"
            print(f"[{i:3d}/{len(targets):3d}] {res['img']:28s} | {res['triage']:12s} | {res['elapsed_s']:4.2f}s | {codes}", flush=True)
    mcs.flush_jp_cache()

    json_p, md_p = write_reports(results, tag, args.out_dir)
    if args.render_jobs:
        jobs_path, count = write_render_jobs(results, tag, args.out_dir)
        print(f"Mechanical render jobs: {count} -> {jobs_path}")
    print(f"\nDone in {time.perf_counter() - t_all:.1f}s -> {md_p} & {json_p}")
    return int(any(f["code"] == "AUDIT_ERROR" for r in results for f in r["findings"]))


if __name__ == "__main__":
    raise SystemExit(main())
