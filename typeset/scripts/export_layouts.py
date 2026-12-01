"""Export lightweight static layout recipes (typeset/data/layouts/s1..s6.json) from PSDs."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import EPUB_DIR, LAYOUTS_DIR, PSD_ROOT  # noqa: E402
from lib.psd_binary import parse_psd_detailed  # noqa: E402
from lib.psd_locate import PSD_OVERRIDE  # noqa: E402

_INV_PSD_OVERRIDE = {v.lower(): k for k, v in PSD_OVERRIDE.items()}
_SERIES_LIST = ("S1", "S2", "S3", "S4", "S5", "S6")
_VOL_RE = re.compile(r"^(S\d+)", re.I)
_STANDARD_STEM_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _canonical_img_name(psd_path: Path) -> str:
    nl = psd_path.name.lower()
    if nl in _INV_PSD_OVERRIDE:
        raw_stem = _INV_PSD_OVERRIDE[nl]
        parts = raw_stem.split("-")
        return parts[0].upper() + "-" + parts[1].capitalize() if len(parts) == 2 else raw_stem
    stem = psd_path.stem
    if stem.lower().startswith("s6."):
        stem = "S6_" + stem[3:]
    if stem.lower().startswith("s2_23-nt22r_"):
        stem = "S2_23-" + stem[len("S2_23-nt22r_"):]
    return f"{stem}.jpg"


def _infer_series(img_name: str) -> str:
    m = _VOL_RE.match(img_name)
    return m.group(1).upper() if m else "OTHER"


def _norm_text(s: str) -> str:
    return (s or "").replace("\r\n", "\n").replace("\r", "\n")


def _extract_image_recipe(psd_path: Path) -> tuple[str, str, dict[str, Any]]:
    img_name = _canonical_img_name(psd_path)
    series = _infer_series(img_name)
    parsed = parse_psd_detailed(psd_path, use_cache=False)
    if parsed.get("error"):
        raise RuntimeError(parsed["error"])

    layers_out: list[dict[str, Any]] = []
    for ly in parsed.get("layers", []):
        if not ly.get("is_text") or not ly.get("visible", True):
            continue
        txt = _norm_text(ly.get("text") or "")
        raw_ori = str(ly.get("orientation") or "H").upper()
        ori = "vertical" if raw_ori.startswith("V") else "horizontal"
        entry: dict[str, Any] = {
            "name": ly.get("name") or "",
            "orient": ori,
            "bounds": ly.get("bounds") or [],
        }
        gp = ly.get("group_path") or []
        if gp:
            entry["group"] = list(gp)
        runs = ly.get("runs") or []
        sz = next((r.get("eff_size") for r in runs if isinstance(r, dict) and r.get("eff_size")), None)
        if isinstance(sz, (int, float)):
            entry["size"] = round(float(sz), 1)
        fonts = list(dict.fromkeys(ly.get("active_fonts") or []))
        if fonts:
            entry["fonts"] = fonts
        rgb = ly.get("primary_rgb")
        if isinstance(rgb, list) and len(rgb) == 3:
            entry["color"] = rgb
        fx_all = []
        for src_fx in (ly.get("effects"), ly.get("inherited_effects")):
            if isinstance(src_fx, dict):
                for fk, fv in src_fx.items():
                    if isinstance(fv, dict) and fv.get("enabled", True):
                        fx_all.append(fk)
        if fx_all:
            entry["fx"] = sorted(set(fx_all))
        entry["text"] = txt
        layers_out.append(entry)

    recipe = {
        "ref_canvas": list(parsed.get("size") or [0, 0]),
        "layers": layers_out,
    }
    return series, img_name, recipe


def _collect_psd_sources(
    source_dir: Path | None,
    psd_root: Path | None,
    series_filter: set[str] | None,
) -> dict[str, Path]:
    """Collect unique canonical image -> PSD path (source_dir overrides psd_root)."""
    by_img: dict[str, Path] = {}
    epub_imgs = {p.name for p in EPUB_DIR.rglob("*.jpg")} if EPUB_DIR.is_dir() else set()

    def scan_dir(root: Path | None, overwrite: bool) -> None:
        if not root or not root.is_dir():
            return
        for p in sorted(root.rglob("*.psd")):
            if "_typeset_assets" in p.parts or p.name.lower().endswith(".bak.psd"):
                continue
            # Skip non-book raw helper PSDs, draft files with spaces/non-ASCII stems unless present in EPUB/
            if not re.match(r"^S[1-6](?:[._])", p.name, re.I):
                continue
            if " " in p.stem or not _STANDARD_STEM_RE.match(p.stem):
                continue
            img_name = _canonical_img_name(p)
            if img_name not in epub_imgs and (
                "-p2." in img_name.lower() or "wonderland" in img_name.lower()
            ):
                continue
            ser = _infer_series(img_name)
            if series_filter and ser not in series_filter:
                continue
            if overwrite or img_name not in by_img:
                by_img[img_name] = p

    scan_dir(psd_root, overwrite=False)
    scan_dir(source_dir, overwrite=True)
    return by_img


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(encoding="utf-8", errors="replace")

    p = argparse.ArgumentParser(description="Export lightweight per-series layout recipes to typeset/data/layouts/")
    p.add_argument("--source-dir", type=Path, default=None, help="Preferred rendered PSD directory")
    p.add_argument("--psd-root", type=Path, default=PSD_ROOT, help="Fallback canonical source PSD root")
    p.add_argument("--series", nargs="*", help="Filter series, e.g. S1 S3")
    p.add_argument("--out-dir", type=Path, default=LAYOUTS_DIR, help="Output directory (default: typeset/data/layouts)")
    p.add_argument("--workers", type=int, default=8, help="Thread/process worker count")
    args = p.parse_args(argv)

    ser_filter = {s.upper() for s in args.series} if args.series else None
    sources = _collect_psd_sources(args.source_dir, args.psd_root, ser_filter)
    if not sources:
        print("未找到任何符合条件的源 PSD。", file=sys.stderr)
        return 2

    by_series: dict[str, dict[str, dict[str, Any]]] = {s: {} for s in _SERIES_LIST}
    errors: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = {pool.submit(_extract_image_recipe, psd_p): iname for iname, psd_p in sources.items()}
        for fut in concurrent.futures.as_completed(futs):
            iname = futs[fut]
            try:
                ser, cname, recipe = fut.result()
                by_series.setdefault(ser, {})[cname] = recipe
            except Exception as exc:
                errors.append(f"{iname}: {exc}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    total_imgs = 0
    total_bytes = 0
    for ser in sorted(by_series):
        imgs_map = dict(sorted(by_series[ser].items()))
        if not imgs_map:
            continue
        payload = {
            "schema_version": 1,
            "series": ser,
            "images": imgs_map,
        }
        out_p = args.out_dir / f"{ser.lower()}.json"
        raw_txt = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
        out_p.write_text(raw_txt, encoding="utf-8")
        sz = out_p.stat().st_size
        total_imgs += len(imgs_map)
        total_bytes += sz
        print(f"  {out_p.name}: {len(imgs_map)} images, {sz / 1024:.1f} KB")

    print(f"Total exported: {total_imgs} images, {total_bytes / 1024:.1f} KB (errors={len(errors)})")
    for err in errors:
        print(f"  ERR: {err}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
