"""Generate 3-panel comparison sheets (1. 原图 | 2. 改之后 | 3. 改之前) + zoomed crops
from batch_out/<series>/*.jpg for strict visual verification.

Panel order is USER-LOCKED (2026-11-23): 原图 -> 改之后 -> 改之前.
"""
import atexit
import concurrent.futures
import csv
import json
import os
import re
import sys
import tempfile
import threading
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import (
    AUDIT_DIR,
    CMP_DIR,
    EPUB_DIR as EPUB,
    INBOX_DIR,
    JP_CACHE_DIR as JP,
    LOCAL_PRINT_JP,
    MAPPING_DOC as DOC,
    MAPPING_TSV,
    OUT_ROOT,
    SOURCE_ONLY_JP_IMAGES,
    SOURCE_PREVIEW_DIR,
)

_JP_CACHE_PATH = AUDIT_DIR / "jp_match_cache.json"
_JP_CACHE_LOCK = threading.Lock()
_JP_CACHE: dict[str, str] | None = None
_JP_CACHE_DIRTY = False


def _load_jp_cache() -> dict[str, str]:
    global _JP_CACHE
    with _JP_CACHE_LOCK:
        if _JP_CACHE is None:
            if _JP_CACHE_PATH.is_file():
                try:
                    raw = json.loads(_JP_CACHE_PATH.read_text(encoding="utf-8"))
                    _JP_CACHE = raw if isinstance(raw, dict) else {}
                except Exception:
                    _JP_CACHE = {}
            else:
                _JP_CACHE = {}
        return _JP_CACHE


def flush_jp_cache() -> None:
    """Persist shared JP match cache atomically if modified."""
    global _JP_CACHE_DIRTY
    with _JP_CACHE_LOCK:
        if _JP_CACHE is None or not _JP_CACHE_DIRTY:
            return
        _JP_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(_JP_CACHE, ensure_ascii=False, separators=(",", ":"))
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=_JP_CACHE_PATH.parent, prefix=".jp_cache_", suffix=".tmp", delete=False
        ) as tf:
            tf.write(payload)
            tmp_p = Path(tf.name)
        os.replace(tmp_p, _JP_CACHE_PATH)
        _JP_CACHE_DIRTY = False


atexit.register(flush_jp_cache)

EXPLICIT_JP = {
    "S1_11-Contents.jpg": "S1_11-toc-001.jpg",
    "S1_16-Illustrations1.jpg": "S1_16-kuchie-002.jpg",
    "S1_18-Illustrations2.jpg": "S1_18-kuchie-003.jpg",
    "S1_18-Illustrations3.jpg": "S1_18-kuchie-004.jpg",
    "S2_01-Contents.jpg": "S2_01-kuchie-002.jpg",
    "S2_04-Phase10.jpg": "S2_04-t234.jpg",
    "S2_16-Illustrations2.jpg": "S2_16-kuchie-004.jpg",
    "S3_02-Illustrations2.jpg": "S3_02-kuchie-004.jpg",
    "S3_06-Contents.jpg": "S3_06-kuchie-002.jpg",
    "S4_01-Illustrations1.jpg": "S4_01-kuchie-006-008.jpg",
    "S6_22.06.10-Contents.jpg": "S6_22.06.10-kuchie-008.jpg",
    "S6_24.06.07-Illustrations1.jpg": "S6_24.06.07-kuchie-003-005.jpg",
}


def load_doc_jp_map():
    mp = {}
    if MAPPING_TSV.is_file():
        with MAPPING_TSV.open("r", encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter="\t"):
                cn_img = (row.get("中文图片") or "").strip()
                jp_img = (row.get("日文图片") or "").strip()
                if cn_img.endswith(".jpg") and jp_img.endswith(".jpg"):
                    mp[cn_img] = jp_img
    elif DOC.is_file():
        for ln in DOC.read_text("utf-8").splitlines():
            if not ln.startswith("|"):
                continue
            cols = [c.strip() for c in ln.split("|")]
            if len(cols) > 8 and cols[7].endswith(".jpg") and cols[2].endswith(".jpg"):
                mp[cols[7]] = cols[2]
    for img_name, jp_name in SOURCE_ONLY_JP_IMAGES.items():
        mp.setdefault(img_name, jp_name)
    mp.update(EXPLICIT_JP)
    mp.update({img_name: path.name for img_name, path in LOCAL_PRINT_JP.items()})
    return mp


def source_preview(img_name: str) -> Path | None:
    if img_name in SOURCE_ONLY_JP_IMAGES:
        path = SOURCE_PREVIEW_DIR / img_name
        if path.is_file():
            return path
    return None


def comparison_baseline(img_name: str, epub_jpg: Path | None) -> tuple[Path | None, str | None]:
    if epub_jpg is not None:
        return epub_jpg, None
    preview = source_preview(img_name)
    if preview is not None:
        return preview, "3. 改之前 (源 PSD 合成)"
    clean = INBOX_DIR / img_name
    if clean.is_file():
        return clean, "3. 无字底图 (输入)"
    return None, None


def _is_jp_cand_compatible(cand_p: Path, ref_ar: float) -> bool:
    try:
        with Image.open(cand_p) as jim:
            jw, jh = jim.size
    except Exception:
        return False
    if min(jw, jh) < 200:
        return False
    j_ar = jw / max(1, jh)
    return max(ref_ar / j_ar, j_ar / ref_ar) <= 1.30


def local_print_jp_reference(img_name: str) -> Path | None:
    path = LOCAL_PRINT_JP[img_name]
    return path if path.is_file() else None


def find_best_jp_image(cn_path: Path, vol: str, jp_name_hint: str | None, use_cache: bool = True) -> Path | None:
    global _JP_CACHE_DIRTY
    img_name = cn_path.with_suffix(".jpg").name
    if img_name in LOCAL_PRINT_JP:
        # 缺纸版彩页时留空，避免将合订本黑白扉页误认作同一张图。
        return local_print_jp_reference(img_name)
    if jp_name_hint is None and cn_path.name in EXPLICIT_JP:
        return None
    jp_name_hint = jp_name_hint or SOURCE_ONLY_JP_IMAGES.get(cn_path.name)
    if jp_name_hint:
        hits = list(JP.glob(f"*{vol}*/**/{jp_name_hint}"))
        if hits:
            return hits[0]

    with Image.open(cn_path) as cim:
        ref_w, ref_h = cim.size
        if cim.format == "JPEG":
            cim.draft("RGB", (128, 128))
        ref = cim.convert("RGB").resize((64, 64))
    ref_ar = ref_w / max(1, ref_h)

    cache_key = f"{cn_path.name}|{vol}"
    can_cache = use_cache and bool(vol) and not cn_path.name.startswith("tmp")
    if can_cache:
        cache = _load_jp_cache()
        with _JP_CACHE_LOCK:
            cached = cache.get(cache_key)
        if cached:
            cand = Path(cached)
            if cand.is_file() and _is_jp_cand_compatible(cand, ref_ar):
                return cand

    # Scan all JP illustration directories (kuchie, toc, interior illustrations)
    raw_cands: list[Path] = []
    seen_cands: set[Path] = set()
    for vdir in sorted(JP.glob(f"*{vol}*")):
        if not vdir.is_dir():
            continue
        for pat in ("item/image/*.jpg", "image/*.jpg", "OEBPS/Images/*.jpg", "*.jpg"):
            for p in sorted(vdir.glob(pat)):
                if p not in seen_cands:
                    seen_cands.add(p)
                    raw_cands.append(p)
    if not raw_cands:
        return None

    is_cover = cn_path.stem.lower().endswith("-cover") or cn_path.stem.lower() == "cover"
    filtered = [
        p for p in raw_cands
        if not any(tok in p.stem.lower() for tok in ("bookwalker", "hyou4", "okuduke", "colophon"))
        and (is_cover or not (p.stem.lower().endswith("-cover") or p.stem.lower() == "cover"))
    ]
    pool = filtered or raw_cands

    best_p, best_mad = None, 1e18
    for c in pool:
        try:
            with Image.open(c) as jim:
                jw, jh = jim.size
                if min(jw, jh) < 200:
                    continue
                j_ar = jw / max(1, jh)
                if max(ref_ar / j_ar, j_ar / ref_ar) > 1.30:
                    continue
                if jim.format == "JPEG":
                    jim.draft("RGB", (128, 128))
                im = jim.convert("RGB").resize((64, 64))
        except Exception:
            continue
        diff = ImageChops.difference(ref, im)
        mad = sum(diff.tobytes()) / (64 * 64 * 3)
        if mad < best_mad:
            best_mad = mad
            best_p = c

    if best_p is None or best_mad > 65.0:
        return None
    if can_cache and best_p.is_file():
        cache = _load_jp_cache()
        with _JP_CACHE_LOCK:
            cache[cache_key] = str(best_p)
            _JP_CACHE_DIRTY = True
    return best_p


def build_sheet(name: str, jp_p: Path | None, old_p: Path | None, new_p: Path, out_p: Path, target_h: int = 1100, old_label: str | None = None):
    """Panel order is USER-LOCKED (2026-11-23): 原图 -> 改之后 -> 改之前.

    Rationale: the result is what the user judges first; the old baseline is
    kept last for reference only. Do not reorder back to 原图/改前/改后.
    """
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 22)
    except Exception:
        font = ImageFont.load_default()

    panels = []
    if jp_p and jp_p.exists():
        with Image.open(jp_p) as im_jp:
            panels.append(("1. 原图 (参考)", im_jp.convert("RGB")))
    with Image.open(new_p) as im_new:
        panels.append(("2. 改之后 (新字型+排版)", im_new.convert("RGB")))
    if old_p and old_p.exists():
        with Image.open(old_p) as im_old:
            panels.append((old_label or "3. 改之前 (现行 EPUB)", im_old.convert("RGB")))

    resized = []
    for title, im in panels:
        w = int(im.width * (target_h / im.height))
        resized.append((title, im.resize((w, target_h), Image.Resampling.LANCZOS)))

    gap = 16
    hdr = 42
    total_w = sum(im.width for _, im in resized) + gap * (len(resized) + 1)
    canvas = Image.new("RGB", (total_w, target_h + hdr + 16), (242, 244, 248))
    draw = ImageDraw.Draw(canvas)
    x = gap
    for title, im in resized:
        draw.text((x, 10), f"{name} — {title}", fill=(20, 30, 50), font=font)
        canvas.paste(im, (x, hdr))
        x += im.width + gap
    out_p.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_p, quality=90)


def build_zoom_crops(name: str, jp_p: Path | None, old_p: Path, new_p: Path):
    """Save enlarged detail strips for tricky regions (S1_11 TOC, S1_16 boxes, S1_18 swap/166/174, S3_06 box/italic, S6_22 TOC)."""
    regions = {
        "S1_10-Deputy_cover": [(0.0, 0.34, 0.50, 0.74, "logo_author"), (0.0, 0.68, 0.50, 1.0, "glossary")],
        "S1_11-Contents": [(0.05, 0.05, 0.78, 0.52, "toc"), (0.45, 0.48, 0.98, 0.68, "name_box")],
        "S1_14-Deputy_cover": [(0.24, 0.0, 0.78, 0.34, "logo"), (0.76, 0.21, 1.0, 0.82, "right_text"), (0.28, 0.87, 0.74, 1.0, "author")],
        "S1_16-Illustrations1": [(0.0, 0.48, 0.32, 0.96, "school_block"), (0.37, 0.34, 0.50, 0.78, "member"), (0.68, 0.48, 0.98, 0.96, "item_group")],
        "S1_18-Deputy_cover": [(0.48, 0.67, 1.0, 1.0, "logo"), (0.0, 0.0, 0.62, 0.28, "top10")],
        "S1_18-Illustrations2": [(0.74, 0.04, 1.0, 0.88, "swap_right"), (0.16, 0.65, 0.26, 0.84, "tabigake"), (0.24, 0.29, 0.34, 0.50, "uiharu")],
        "S1_18-Illustrations3": [(0.0, 0.0, 0.52, 0.42, "174_box"), (0.26, 0.62, 0.62, 1.0, "166_box")],
        "S2_04-Phase10": [(0.55, 0.03, 1.0, 0.96, "phase_cards")],
        "S2_16-Illustrations2": [(0.34, 0.42, 0.50, 0.92, "kaming_gap")],
        "S3_06-Contents": [(0.10, 0.08, 0.85, 0.88, "toc_box")],
        "S6_22.06.10-Contents": [(0.08, 0.06, 0.92, 0.88, "toc_star")],
    }
    if name not in regions:
        return
    CMP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 20)
    except Exception:
        font = ImageFont.load_default()

    has_jp = bool(jp_p and jp_p.exists())
    from contextlib import ExitStack
    with ExitStack() as stack:
        im_jp = stack.enter_context(Image.open(jp_p)) if has_jp else None
        im_new = stack.enter_context(Image.open(new_p))
        im_old = stack.enter_context(Image.open(old_p))
        for x0, y0, x1, y1, tag in regions[name]:
            crops = []
            # USER-LOCKED order (2026-11-23): 原图 -> 改之后 -> 改之前
            for label, im in [("1.原图", im_jp), ("2.改之后", im_new), ("3.改之前", im_old)]:
                if im is None:
                    continue
                w, h = im.size
                c = im.crop((int(x0 * w), int(y0 * h), int(x1 * w), int(y1 * h))).convert("RGB")
                crops.append((label, c))
            th = 900
            rs = [(lbl, c.resize((int(c.width * th / c.height), th), Image.Resampling.LANCZOS)) for lbl, c in crops]
            gap = 12
            hdr = 36
            tw = sum(c.width for _, c in rs) + gap * (len(rs) + 1)
            cv = Image.new("RGB", (tw, th + hdr + 12), (242, 244, 248))
            dr = ImageDraw.Draw(cv)
            x = gap
            for lbl, c in rs:
                dr.text((x, 8), f"{name} [{tag}] — {lbl}", fill=(20, 30, 50), font=font)
                cv.paste(c, (x, hdr))
                x += c.width + gap
            out_z = CMP_DIR / f"crop_{name}_{tag}.jpg"
            cv.save(out_z, quality=92)


def main():
    CMP_DIR.mkdir(parents=True, exist_ok=True)
    targets = {Path(a).name for a in sys.argv[1:]}
    jp_map = load_doc_jp_map()
    epub_index: dict[str, Path] = {}
    for p in EPUB.rglob("*.jpg"):
        epub_index.setdefault(p.name, p)
    all_imgs = sorted(p for p in OUT_ROOT.rglob("*.jpg") if "_stamps" not in p.parts)
    new_imgs = [p for p in all_imgs if not targets or p.name in targets]
    if not targets:
        for oldf in list(CMP_DIR.glob("compare_*.jpg")) + list(CMP_DIR.glob("crop_*.jpg")):
            oldf.unlink()
    else:
        for t in targets:
            st = Path(t).stem
            for oldf in list(CMP_DIR.glob(f"compare_{st}.jpg")) + list(CMP_DIR.glob(f"crop_{st}_*.jpg")):
                oldf.unlink()
    print(f"Found {len(new_imgs)} rendered JPGs in {OUT_ROOT}" + (f" (filtered from {len(all_imgs)})" if targets else ""))

    def _run_one(new_p: Path) -> str:
        iname = new_p.name
        stem = new_p.stem
        vol = iname.split("-")[0]
        old_p, old_label = comparison_baseline(iname, epub_index.get(iname))
        jp_hint = jp_map.get(iname, "__AUTO__")
        jp_p = None if jp_hint is None else find_best_jp_image(old_p or new_p, vol, None if jp_hint == "__AUTO__" else jp_hint)
        out_cmp = CMP_DIR / f"compare_{stem}.jpg"
        build_sheet(stem, jp_p, old_p, new_p, out_cmp, old_label=old_label)
        if old_p:
            build_zoom_crops(stem, jp_p, old_p, new_p)
        return f"  -> {out_cmp.name} (jp={jp_p.name if jp_p else 'None'})"

    workers = min(6, len(new_imgs), max(2, os.cpu_count() or 4)) if len(new_imgs) > 1 else 1
    if workers > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for line in pool.map(_run_one, new_imgs):
                print(line)
    else:
        for new_p in new_imgs:
            print(_run_one(new_p))
    flush_jp_cache()


if __name__ == "__main__":
    main()
