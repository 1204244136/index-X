"""JP reference registration, coordinate grid rendering, and 50% overlay generation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import AUDIT_DIR, JP_CACHE_DIR  # noqa: E402


MIN_RELIABLE_NCC = 0.65
ALIGN_CACHE_VERSION = 1
_ALIGN_CACHE_PATH = AUDIT_DIR / "align_cache.json"
_ALIGN_CACHE_LOCK = threading.Lock()
_ALIGN_CACHE: dict[str, dict] | None = None


def _load_align_cache() -> dict[str, dict]:
    global _ALIGN_CACHE
    with _ALIGN_CACHE_LOCK:
        if _ALIGN_CACHE is None:
            if _ALIGN_CACHE_PATH.is_file():
                try:
                    data = json.loads(_ALIGN_CACHE_PATH.read_text(encoding="utf-8"))
                    _ALIGN_CACHE = data if isinstance(data, dict) else {}
                except Exception:
                    _ALIGN_CACHE = {}
            else:
                _ALIGN_CACHE = {}
        return _ALIGN_CACHE


def _save_align_cache() -> None:
    with _ALIGN_CACHE_LOCK:
        if _ALIGN_CACHE is None:
            return
        _ALIGN_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(_ALIGN_CACHE, ensure_ascii=False, separators=(",", ":"))
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=_ALIGN_CACHE_PATH.parent, prefix=".align_cache_", suffix=".tmp", delete=False
        ) as tf:
            tf.write(payload)
            tmp_p = Path(tf.name)
        os.replace(tmp_p, _ALIGN_CACHE_PATH)


def is_reliable_alignment(alignment: dict) -> bool:
    return alignment.get("score", 0.0) >= MIN_RELIABLE_NCC and not alignment.get("note")


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def find_best_jp_for_clean(clean_path: Path, vol: str) -> Path | None:
    """Auto-select best matching JP image inside JP_CACHE_DIR for a given volume."""
    cands: list[Path] = []
    seen_cands: set[Path] = set()
    for vdir in sorted(JP_CACHE_DIR.glob(f"【{vol}】*")):
        if not vdir.is_dir():
            continue
        for pat in ("item/image/*.jpg", "item/image/*.png", "image/*.jpg", "image/*.png", "OEBPS/Images/*.jpg", "*.jpg"):
            for p in sorted(vdir.glob(pat)):
                if p not in seen_cands:
                    seen_cands.add(p)
                    cands.append(p)
    is_cover = clean_path.stem.lower().endswith("-cover") or clean_path.stem.lower() == "cover"
    filtered = [
        p for p in cands
        if not any(tok in p.stem.lower() for tok in ("bookwalker", "hyou4", "okuduke", "colophon"))
        and (is_cover or not (p.stem.lower().endswith("-cover") or p.stem.lower() == "cover"))
    ]
    pool = filtered or cands
    if not pool:
        return None
    with Image.open(clean_path) as cim:
        cim_rgb = cim.convert("RGB")
        ref_w, ref_h = cim_rgb.size
        ref = np.asarray(cim_rgb.resize((64, 64)), dtype=np.float32)
    ref_ar = ref_w / max(1, ref_h)
    best_p, best_mad = None, 1e18
    for p in pool:
        try:
            with Image.open(p) as jim:
                jw, jh = jim.size
                if min(jw, jh) < 200:
                    continue
                j_ar = jw / max(1, jh)
                if max(ref_ar / j_ar, j_ar / ref_ar) > 1.30:
                    continue
                cand = np.asarray(jim.convert("RGB").resize((64, 64)), dtype=np.float32)
            mad = float(np.abs(ref - cand).mean())
            if mad < best_mad:
                best_mad = mad
                best_p = p
        except Exception:
            continue
    if best_p is None or best_mad > 65.0:
        return None
    return best_p


def _fft_ncc_best_offset(cn_g: np.ndarray, jp_g: np.ndarray) -> tuple[float, int, int]:
    """Compute peak normalized cross-correlation (score, tx, ty) placing jp_g over cn_g."""
    H, W = cn_g.shape
    h, w = jp_g.shape
    # Pad template & target so arbitrary crop/shift aligns within margin
    pad = max(32, int(max(W, H, w, h) * 0.15))
    cn_p = np.pad(cn_g, ((pad, pad), (pad, pad)), mode="edge")
    PH, PW = cn_p.shape

    # Zero-mean template (flipped for FFT correlation), zero-mean energy
    tpl = jp_g - float(jp_g.mean())
    tpl_norm = float(np.sqrt(np.sum(tpl * tpl))) + 1e-8

    # Integral images for local cn energy over window (h, w)
    csum = np.zeros((PH + 1, PW + 1), dtype=np.float64)
    csum2 = np.zeros((PH + 1, PW + 1), dtype=np.float64)
    csum[1:, 1:] = np.cumsum(np.cumsum(cn_p, axis=0), axis=1)
    csum2[1:, 1:] = np.cumsum(np.cumsum(cn_p * cn_p, axis=0), axis=1)

    fh = PH + h
    fw = PW + w
    F_cn = np.fft.rfft2(cn_p, s=(fh, fw))
    F_tpl = np.fft.rfft2(tpl[::-1, ::-1], s=(fh, fw))
    conv = np.fft.irfft2(F_cn * F_tpl, s=(fh, fw))

    # Valid placements of top-left corner inside padded cn_p: y in [0..PH-h], x in [0..PW-w]
    # In conv, sliding window anchored at (y, x) sits at conv[y + h - 1, x + w - 1]
    y_max = PH - h + 1
    x_max = PW - w + 1
    if y_max <= 0 or x_max <= 0:
        return 0.0, 0, 0

    num = conv[h - 1 : h - 1 + y_max, w - 1 : w - 1 + x_max]
    s1 = csum[h : h + y_max, w : w + x_max] - csum[0:y_max, w : w + x_max] - csum[h : h + y_max, 0:x_max] + csum[0:y_max, 0:x_max]
    s2 = csum2[h : h + y_max, w : w + x_max] - csum2[0:y_max, w : w + x_max] - csum2[h : h + y_max, 0:x_max] + csum2[0:y_max, 0:x_max]
    n_pix = float(h * w)
    var = np.maximum(s2 - (s1 * s1) / n_pix, 1e-6)
    ncc = num / (np.sqrt(var) * tpl_norm)

    iy, ix = np.unravel_index(int(np.argmax(ncc)), ncc.shape)
    return float(ncc[iy, ix]), int(ix - pad), int(iy - pad)


def _crop_deltas(cw: int, ch: int, jw: int, jh: int, scale: float, tx: float, ty: float) -> dict[str, float]:
    return {
        "left": round(float(tx), 1),
        "right": round(float(cw - (tx + jw * scale)), 1),
        "top": round(float(ty), 1),
        "bottom": round(float(ch - (ty + jh * scale)), 1),
    }


def _refine_fullres_local(
    cn_full: np.ndarray,
    jp_full: np.ndarray,
    sc0: float,
    tx0: int,
    ty0: int,
    mask_boxes: list[list[int]] | None = None,
    search_rad: int = 10,
) -> tuple[float, float, int, int]:
    """Refine (scale, tx, ty) via 2-pass (0.5x -> 1x) masked local matching, ignoring text masks."""
    ch, cw = cn_full.shape
    jh, jw = jp_full.shape
    try:
        import cv2  # noqa: WPS433
    except ImportError:
        cv2 = None

    base_mask = np.full((jh, jw), 255, dtype=np.uint8)
    has_mask = False
    if mask_boxes:
        for b in mask_boxes:
            if len(b) < 4:
                continue
            bx0 = max(0, int(b[0]) - 5)
            by0 = max(0, int(b[1]) - 5)
            bx1 = min(jw, int(b[2]) + 5)
            by1 = min(jh, int(b[3]) + 5)
            if bx1 > bx0 and by1 > by0:
                base_mask[by0:by1, bx0:bx1] = 0
                has_mask = True

    best = (-1.0, float(sc0), int(tx0), int(ty0))
    if cv2 is not None:
        # Pass 3a (0.5x masked): scan full +-0.6% scale grid at quarter pixel count
        cw_h, ch_h = max(32, cw // 2), max(32, ch // 2)
        cn_h = cv2.resize(cn_full, (cw_h, ch_h), interpolation=cv2.INTER_AREA)
        tx_h0, ty_h0 = int(round(tx0 * 0.5)), int(round(ty0 * 0.5))
        rad_h = max(4, (search_rad + 1) // 2)
        pass3a_best = (-1.0, float(sc0), int(tx0), int(ty0))

        for ds in (-0.006, -0.004, -0.002, 0.0, 0.002, 0.004, 0.006):
            sc = round(float(sc0) + ds, 4)
            if sc <= 0.1:
                continue
            nw_h = max(32, int(round(jw * sc * 0.5)))
            nh_h = max(32, int(round(jh * sc * 0.5)))
            ix0 = max(0, -tx_h0 + rad_h)
            iy0 = max(0, -ty_h0 + rad_h)
            ix1 = min(nw_h, cw_h - tx_h0 - rad_h)
            iy1 = min(nh_h, ch_h - ty_h0 - rad_h)
            if ix1 - ix0 < 32 or iy1 - iy0 < 32:
                continue
            jp_h = cv2.resize(jp_full, (nw_h, nh_h), interpolation=cv2.INTER_AREA)
            tpl_h = jp_h[iy0:iy1, ix0:ix1]
            cx0 = tx_h0 + ix0 - rad_h
            cy0 = ty_h0 + iy0 - rad_h
            cx1 = tx_h0 + ix1 + rad_h
            cy1 = ty_h0 + iy1 + rad_h
            if cx0 < 0 or cy0 < 0 or cx1 > cw_h or cy1 > ch_h:
                continue
            roi_h = cn_h[cy0:cy1, cx0:cx1]
            if has_mask:
                mk_h = cv2.resize(base_mask, (nw_h, nh_h), interpolation=cv2.INTER_NEAREST)[iy0:iy1, ix0:ix1]
                if float((mk_h > 0).mean()) > 0.25:
                    res_h = cv2.matchTemplate(roi_h, tpl_h, cv2.TM_CCOEFF_NORMED, mask=mk_h)
                else:
                    res_h = cv2.matchTemplate(roi_h, tpl_h, cv2.TM_CCOEFF_NORMED)
            else:
                res_h = cv2.matchTemplate(roi_h, tpl_h, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res_h)
            if float(max_val) > pass3a_best[0] and np.isfinite(max_val):
                pass3a_best = (
                    float(max_val),
                    sc,
                    int((cx0 + int(max_loc[0]) - ix0) * 2),
                    int((cy0 + int(max_loc[1]) - iy0) * 2),
                )

        sc_mid, tx_mid, ty_mid = pass3a_best[1], pass3a_best[2], pass3a_best[3]
        rad_f = min(4, search_rad)
        for ds in (-0.002, 0.0, 0.002):
            sc = round(float(sc_mid) + ds, 4)
            if sc <= 0.1:
                continue
            nw = max(32, int(round(jw * sc)))
            nh = max(32, int(round(jh * sc)))
            ix0 = max(0, -tx_mid + rad_f)
            iy0 = max(0, -ty_mid + rad_f)
            ix1 = min(nw, cw - tx_mid - rad_f)
            iy1 = min(nh, ch - ty_mid - rad_f)
            if ix1 - ix0 < 48 or iy1 - iy0 < 48:
                continue
            jp_s = cv2.resize(jp_full, (nw, nh), interpolation=cv2.INTER_LINEAR)
            tpl = jp_s[iy0:iy1, ix0:ix1]
            cx0 = tx_mid + ix0 - rad_f
            cy0 = ty_mid + iy0 - rad_f
            cx1 = tx_mid + ix1 + rad_f
            cy1 = ty_mid + iy1 + rad_f
            if cx0 < 0 or cy0 < 0 or cx1 > cw or cy1 > ch:
                continue
            roi = cn_full[cy0:cy1, cx0:cx1]
            if has_mask:
                mk_s = cv2.resize(base_mask, (nw, nh), interpolation=cv2.INTER_NEAREST)
                mk_tpl = mk_s[iy0:iy1, ix0:ix1]
                if float((mk_tpl > 0).mean()) > 0.25:
                    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED, mask=mk_tpl)
                else:
                    res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
            else:
                res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if float(max_val) > best[0] and np.isfinite(max_val):
                tx_new = cx0 + int(max_loc[0]) - ix0
                ty_new = cy0 + int(max_loc[1]) - iy0
                best = (float(max_val), sc, tx_new, ty_new)
        return best

    for ds in (-0.006, -0.004, -0.002, 0.0, 0.002, 0.004, 0.006):
        sc = round(float(sc0) + ds, 4)
        if sc <= 0.1:
            continue
        nw = max(32, int(round(jw * sc)))
        nh = max(32, int(round(jh * sc)))
        ix0 = max(0, -int(tx0) + search_rad)
        iy0 = max(0, -int(ty0) + search_rad)
        ix1 = min(nw, cw - int(tx0) - search_rad)
        iy1 = min(nh, ch - int(ty0) - search_rad)
        if ix1 - ix0 < 48 or iy1 - iy0 < 48:
            continue

        jp_s = np.asarray(
            Image.fromarray(jp_full.astype(np.uint8)).resize((nw, nh), Image.Resampling.BILINEAR),
            dtype=np.float32,
        )
        tpl = jp_s[iy0:iy1, ix0:ix1]
        mk_bool = None
        if has_mask:
            mk_s = np.asarray(
                Image.fromarray(base_mask).resize((nw, nh), Image.Resampling.NEAREST),
                dtype=np.uint8,
            )
            mk_bool = mk_s[iy0:iy1, ix0:ix1] > 0
            if float(mk_bool.mean()) <= 0.25:
                mk_bool = None
        t_vec = tpl[mk_bool] if mk_bool is not None else tpl.ravel()
        t_zm = t_vec - float(t_vec.mean())
        t_norm = float(np.sqrt(np.sum(t_zm * t_zm))) + 1e-8
        for dy in range(-search_rad, search_rad + 1, 2):
            for dx in range(-search_rad, search_rad + 1, 2):
                cx0 = int(tx0) + ix0 + dx
                cy0 = int(ty0) + iy0 + dy
                roi = cn_full[cy0 : cy0 + (iy1 - iy0), cx0 : cx0 + (ix1 - ix0)]
                r_vec = roi[mk_bool] if mk_bool is not None else roi.ravel()
                r_zm = r_vec - float(r_vec.mean())
                r_norm = float(np.sqrt(np.sum(r_zm * r_zm))) + 1e-8
                ncc = float(np.sum(r_zm * t_zm) / (r_norm * t_norm))
                if ncc > best[0]:
                    best = (ncc, sc, int(tx0) + dx, int(ty0) + dy)
    return best


def estimate_alignment(
    jp_path: Path,
    clean_path: Path | np.ndarray,
    mask_boxes: list[list[int]] | None = None,
    refine_fullres: bool = True,
    use_cache: bool = True,
) -> dict:
    """Coarse-to-fine (+ optional masked 1x) scale & translation placing JP ref over clean/CN canvas."""
    with Image.open(jp_path) as source:
        jw, jh = source.size
        im_jp_cache_probe = None

    if isinstance(clean_path, np.ndarray):
        clean_str = "<array>"
        ch, cw = int(clean_path.shape[0]), int(clean_path.shape[1])
    else:
        clean_str = str(clean_path)
        with Image.open(clean_path) as source:
            cw, ch = source.size

    st = jp_path.stat()
    jp_sig = f"{jp_path.name}|{st.st_size}|{st.st_mtime_ns}"
    mask_sig = (
        hashlib.md5(json.dumps(sorted([list(map(int, b[:4])) for b in mask_boxes])).encode()).hexdigest()[:12]
        if mask_boxes
        else "none"
    )
    exact_key = f"v{ALIGN_CACHE_VERSION}|{jp_sig}|{cw}x{ch}|{mask_sig}|{int(refine_fullres)}"
    best_key = f"v{ALIGN_CACHE_VERSION}|{jp_sig}|{cw}x{ch}|best_masked|1"

    if use_cache:
        cache = _load_align_cache()
        with _ALIGN_CACHE_LOCK:
            hit = cache.get(exact_key)
            if hit is None and mask_boxes is None and refine_fullres:
                hit = cache.get(best_key)
            if hit is not None:
                return {
                    **hit,
                    "jp_path": str(jp_path),
                    "clean_path": clean_str,
                }

    with Image.open(jp_path) as source:
        im_jp = source.convert("L")
    if isinstance(clean_path, np.ndarray):
        if clean_path.ndim == 2:
            cn_arr = clean_path.astype(np.float32, copy=False)
            im_cn = Image.fromarray(clean_path.astype(np.uint8, copy=False), mode="L")
        else:
            im_cn = Image.fromarray(clean_path).convert("L")
            cn_arr = np.asarray(im_cn, dtype=np.float32)
    else:
        with Image.open(clean_path) as source:
            im_cn = source.convert("L")
        cn_arr = np.asarray(im_cn, dtype=np.float32)

    jp_arr = np.asarray(im_jp, dtype=np.float32)

    def _finish(out: dict, reliable: bool = True) -> dict:
        if use_cache and reliable:
            stored = {k: v for k, v in out.items() if k not in ("jp_path", "clean_path")}
            cache = _load_align_cache()
            with _ALIGN_CACHE_LOCK:
                cache[exact_key] = stored
                if mask_boxes and refine_fullres:
                    cache[best_key] = stored
            _save_align_cache()
        return out

    if (jw, jh) == (cw, ch):
        quarter_size = (max(1, cw // 4), max(1, ch // 4))
        arr_c = np.asarray(im_cn.resize(quarter_size), dtype=np.float64)
        arr_j = np.asarray(im_jp.resize(quarter_size), dtype=np.float64)
        score, tx4, ty4 = _fft_ncc_best_offset(arr_c, arr_j)
        if score >= MIN_RELIABLE_NCC and abs(tx4 * 4) <= 24 and abs(ty4 * 4) <= 24:
            tx_f, ty_f = int(tx4 * 4), int(ty4 * 4)
            if refine_fullres:
                r_sc, r_s, r_tx, r_ty = _refine_fullres_local(
                    cn_arr,
                    jp_arr,
                    1.0,
                    tx_f,
                    ty_f,
                    mask_boxes=mask_boxes,
                    search_rad=8,
                )
                if r_sc >= score - 0.01:
                    return _finish({
                        "jp_path": str(jp_path),
                        "clean_path": clean_str,
                        "jp_size": [jw, jh],
                        "cn_size": [cw, ch],
                        "scale": float(r_s),
                        "tx": int(r_tx),
                        "ty": int(r_ty),
                        "score": round(float(r_sc), 4),
                        "crop_deltas": _crop_deltas(cw, ch, jw, jh, r_s, r_tx, r_ty),
                    })
            return _finish({
                "jp_path": str(jp_path),
                "clean_path": clean_str,
                "jp_size": [jw, jh],
                "cn_size": [cw, ch],
                "scale": 1.0,
                "tx": tx_f,
                "ty": ty_f,
                "score": round(score, 4),
                "crop_deltas": _crop_deltas(cw, ch, jw, jh, 1.0, tx_f, ty_f),
            })

    # Coarse stage (1/8 res): scan scales around min/max aspect ratios +/-6%
    f1 = 8
    cw1, ch1 = max(32, cw // f1), max(32, ch // f1)
    cn1 = np.asarray(im_cn.resize((cw1, ch1), Image.Resampling.BILINEAR), dtype=np.float64)
    s_h = ch / max(1, jh)
    s_w = cw / max(1, jw)
    base_scales = sorted({round(s_h * k, 4) for k in (0.94, 0.97, 1.0, 1.03, 1.06)} | {round(s_w * k, 4) for k in (0.94, 0.97, 1.0, 1.03, 1.06)})

    coarse_best = (-1.0, s_h, 0, 0)
    for sc in base_scales:
        jw1 = max(16, int(round(jw * sc / f1)))
        jh1 = max(16, int(round(jh * sc / f1)))
        jp1 = np.asarray(im_jp.resize((jw1, jh1), Image.Resampling.BILINEAR), dtype=np.float64)
        score, tx1, ty1 = _fft_ncc_best_offset(cn1, jp1)
        if score > coarse_best[0]:
            coarse_best = (score, sc, tx1 * f1, ty1 * f1)

    # Fine stage (1/2 res): fast local cv2.matchTemplate (+-24 px at 0.5x = +-48 px full-res)
    f2 = 2
    cw2, ch2 = max(64, cw // f2), max(64, ch // f2)
    sc0 = coarse_best[1]
    fine_best = (-1.0, sc0, coarse_best[2], coarse_best[3])
    ds_grid = (-0.025, -0.02, -0.015, -0.01, -0.005, 0.0, 0.005, 0.01, 0.015, 0.02, 0.025)

    try:
        import cv2  # noqa: WPS433
    except ImportError:
        cv2 = None

    used_local_s2 = False
    if cv2 is not None and coarse_best[0] >= 0.35:
        cn2_f = cv2.resize(cn_arr, (cw2, ch2), interpolation=cv2.INTER_AREA)
        tx_c2 = int(round(coarse_best[2] / f2))
        ty_c2 = int(round(coarse_best[3] / f2))
        rad2 = 24
        local_hits = 0
        for ds in ds_grid:
            sc = round(sc0 + ds, 4)
            if sc <= 0.1:
                continue
            jw2 = max(32, int(round(jw * sc / f2)))
            jh2 = max(32, int(round(jh * sc / f2)))
            ix0 = max(0, -tx_c2 + rad2)
            iy0 = max(0, -ty_c2 + rad2)
            ix1 = min(jw2, cw2 - tx_c2 - rad2)
            iy1 = min(jh2, ch2 - ty_c2 - rad2)
            if ix1 - ix0 < 32 or iy1 - iy0 < 32:
                continue
            cx0 = tx_c2 + ix0 - rad2
            cy0 = ty_c2 + iy0 - rad2
            cx1 = tx_c2 + ix1 + rad2
            cy1 = ty_c2 + iy1 + rad2
            if cx0 < 0 or cy0 < 0 or cx1 > cw2 or cy1 > ch2:
                continue
            jp2_f = cv2.resize(jp_arr, (jw2, jh2), interpolation=cv2.INTER_AREA)
            res2 = cv2.matchTemplate(cn2_f[cy0:cy1, cx0:cx1], jp2_f[iy0:iy1, ix0:ix1], cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res2)
            if np.isfinite(max_val):
                local_hits += 1
                if float(max_val) > fine_best[0]:
                    fine_best = (
                        float(max_val),
                        sc,
                        (cx0 + int(max_loc[0]) - ix0) * f2,
                        (cy0 + int(max_loc[1]) - iy0) * f2,
                    )
        used_local_s2 = local_hits > 0

    if not used_local_s2:
        cn2 = np.asarray(im_cn.resize((cw2, ch2), Image.Resampling.BILINEAR), dtype=np.float64)
        for ds in ds_grid:
            sc = round(sc0 + ds, 4)
            if sc <= 0.1:
                continue
            jw2 = max(32, int(round(jw * sc / f2)))
            jh2 = max(32, int(round(jh * sc / f2)))
            jp2 = np.asarray(im_jp.resize((jw2, jh2), Image.Resampling.BILINEAR), dtype=np.float64)
            score, tx2, ty2 = _fft_ncc_best_offset(cn2, jp2)
            if score > fine_best[0]:
                fine_best = (score, sc, tx2 * f2, ty2 * f2)

    # Optional Stage 3: 2-pass masked refinement (0.5x -> 1x)
    if refine_fullres and fine_best[0] >= 0.45:
        r_sc, r_s, r_tx, r_ty = _refine_fullres_local(
            cn_arr,
            jp_arr,
            fine_best[1],
            int(fine_best[2]),
            int(fine_best[3]),
            mask_boxes=mask_boxes,
            search_rad=10,
        )
        if r_sc >= fine_best[0] - 0.015:
            fine_best = (r_sc, r_s, r_tx, r_ty)

    # Guard against low-correlation random shift
    if fine_best[0] < 0.20:
        fallback_sc = min(cw / jw, ch / jh)
        fb_tx = int((cw - jw * fallback_sc) * 0.5)
        fb_ty = int((ch - jh * fallback_sc) * 0.5)
        return _finish(
            {
                "jp_path": str(jp_path),
                "clean_path": clean_str,
                "jp_size": [jw, jh],
                "cn_size": [cw, ch],
                "scale": round(fallback_sc, 4),
                "tx": fb_tx,
                "ty": fb_ty,
                "score": round(fine_best[0], 4),
                "crop_deltas": _crop_deltas(cw, ch, jw, jh, fallback_sc, fb_tx, fb_ty),
                "note": "low_ncc_fallback_centered",
            },
            reliable=False,
        )

    return _finish({
        "jp_path": str(jp_path),
        "clean_path": clean_str,
        "jp_size": [jw, jh],
        "cn_size": [cw, ch],
        "scale": float(fine_best[1]),
        "tx": int(fine_best[2]),
        "ty": int(fine_best[3]),
        "score": round(float(fine_best[0]), 4),
        "crop_deltas": _crop_deltas(cw, ch, jw, jh, fine_best[1], fine_best[2], fine_best[3]),
    })


def render_grid(img_path: Path, out_path: Path, step: int = 100) -> dict:
    """Draw coordinate grid & pixel tick labels onto an image for accurate visual planning."""
    base = Image.open(img_path).convert("RGBA")
    w, h = base.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\consola.ttf", max(16, int(min(w, h) * 0.014)))
    except Exception:
        font = ImageFont.load_default()

    minor = max(25, step // 2)
    for x in range(0, w, minor):
        is_major = (x % step == 0)
        col = (0, 210, 255, 130) if is_major else (0, 210, 255, 45)
        draw.line([(x, 0), (x, h)], fill=col, width=2 if is_major else 1)
        if is_major and x > 0:
            lbl = str(x)
            draw.rectangle([x + 2, 2, x + 56, 26], fill=(0, 0, 0, 175))
            draw.text((x + 5, 4), lbl, fill=(0, 255, 255, 255), font=font)

    for y in range(0, h, minor):
        is_major = (y % step == 0)
        col = (255, 70, 210, 130) if is_major else (255, 70, 210, 45)
        draw.line([(0, y), (w, y)], fill=col, width=2 if is_major else 1)
        if is_major and y > 0:
            lbl = str(y)
            draw.rectangle([2, y + 2, 58, y + 26], fill=(0, 0, 0, 175))
            draw.text((5, y + 4), lbl, fill=(255, 140, 240, 255), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    composed = Image.alpha_composite(base, overlay).convert("RGB")
    composed.save(out_path, quality=92)
    return {"img": str(img_path), "size": [w, h], "step": step, "out": str(out_path)}


def render_overlay(
    jp_path: Path,
    cn_path: Path,
    out_path: Path,
    scale: float | None = None,
    tx: int | None = None,
    ty: int | None = None,
    fit_canvas: bool = False,
) -> dict:
    """Create 50% opacity blend placing JP original over CN image."""
    im_cn = Image.open(cn_path).convert("RGB")
    im_jp = Image.open(jp_path).convert("RGB")
    cw, ch = im_cn.size
    jw, jh = im_jp.size

    if fit_canvas:
        jp_canvas = im_jp.resize((cw, ch), Image.Resampling.LANCZOS)
        meta = {"mode": "fit_canvas", "cn_size": [cw, ch], "jp_size": [jw, jh]}
    else:
        if scale is None or tx is None or ty is None:
            est = estimate_alignment(jp_path, cn_path)
            scale = est["scale"] if scale is None else scale
            tx = est["tx"] if tx is None else tx
            ty = est["ty"] if ty is None else ty
            meta = est
        else:
            meta = {"scale": scale, "tx": tx, "ty": ty, "cn_size": [cw, ch], "jp_size": [jw, jh]}
        nw = max(1, int(round(jw * scale)))
        nh = max(1, int(round(jh * scale)))
        jp_scaled = im_jp.resize((nw, nh), Image.Resampling.LANCZOS)
        jp_canvas = Image.new("RGB", (cw, ch), (255, 255, 255))
        jp_canvas.paste(jp_scaled, (int(tx), int(ty)))

    blended = Image.blend(im_cn, jp_canvas, alpha=0.5)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    blended.save(out_path, quality=92)
    meta["out"] = str(out_path)
    return meta


def main() -> int:
    _configure_stdio()
    p = argparse.ArgumentParser(description="JP registration, coordinate grid & 50% overlay tool")
    sub = p.add_subparsers(dest="cmd", required=True)

    pm = sub.add_parser("match", help="Estimate scale & offset aligning JP ref to CN/clean image")
    pm.add_argument("--clean", required=True, help="Clean/CN target image")
    pm.add_argument("--jp", help="Explicit JP image path")
    pm.add_argument("--vol", help="Work ID to auto-find best JP ref when --jp is omitted")
    pm.add_argument("--json", action="store_true", help="Output JSON")

    pg = sub.add_parser("grid", help="Render pixel coordinate grid onto image")
    pg.add_argument("--img", required=True, help="Source image")
    pg.add_argument("--out", required=True, help="Output gridded image")
    pg.add_argument("--step", type=int, default=100, help="Major grid interval in px (default 100)")

    po = sub.add_parser("overlay", help="Render 50%% JP + CN overlay")
    po.add_argument("--jp", required=True, help="JP reference image")
    po.add_argument("--cn", required=True, help="CN or clean image")
    po.add_argument("--out", required=True, help="Output overlay image")
    po.add_argument("--scale", type=float, help="Optional explicit scale")
    po.add_argument("--tx", type=int, help="Optional explicit X offset")
    po.add_argument("--ty", type=int, help="Optional explicit Y offset")
    po.add_argument("--fit-canvas", action="store_true", help="Stretch JP directly to CN size")

    args = p.parse_args()
    if args.cmd == "match":
        clean_p = Path(args.clean)
        jp_p = Path(args.jp) if args.jp else (find_best_jp_for_clean(clean_p, args.vol) if args.vol else None)
        if not jp_p or not jp_p.is_file():
            print("ERROR: 未找到可用的日文参考图（请传 --jp 或检查 --vol）。", file=sys.stderr)
            return 2
        res = estimate_alignment(jp_p, clean_p)
        print(json.dumps(res, ensure_ascii=False, indent=2) if args.json else res)
        return 0

    if args.cmd == "grid":
        res = render_grid(Path(args.img), Path(args.out), args.step)
        print(json.dumps(res, ensure_ascii=False))
        return 0

    if args.cmd == "overlay":
        res = render_overlay(
            Path(args.jp),
            Path(args.cn),
            Path(args.out),
            scale=args.scale,
            tx=args.tx,
            ty=args.ty,
            fit_canvas=args.fit_canvas,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
