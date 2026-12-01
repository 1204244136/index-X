"""Compile Agent JSON typesetting plans into ExtendScript for compose_from_plan.jsx and verify outputs."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import (  # noqa: E402
    ACTIVE_PLAN_JSX,
    ASSETS_DIR,
    ASSETS_EXT_DIR,
    AUDIT_DIR,
    CMP_DIR,
    EPUB_DIR,
    INBOX_DIR,
    INDEX_X_ROOT,
    JP_CACHE_DIR,
    OUT_ROOT,
    PLANS_DIR,
    PSD_ROOT,
    RENDER_REPORTS_DIR,
    STAGING_LOSSLESS_DIR,
    TYPESET_ROOT,
)
from align_jp_ref import find_best_jp_for_clean, render_overlay  # noqa: E402
from lib.jpg_compress import find_stale_staging_png  # noqa: E402
from lib.plan_scale import scale_plan_to_canvas  # noqa: E402
from lib.rules import JPG_EXPORT_DEFAULTS, UTF8_BOM  # noqa: E402
from make_compare_sheets import build_sheet  # noqa: E402


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _resolve_repo_path(p_str: str) -> Path:
    """Resolve logical prefixes ($PSD_ROOT, $ASSETS, $JP_CACHE) and relative paths safely."""
    raw = str(p_str).strip()
    if raw.startswith("$PSD_ROOT/"):
        return (PSD_ROOT / raw[len("$PSD_ROOT/"):]).resolve()
    if raw.startswith("$ASSETS/"):
        return (ASSETS_EXT_DIR / raw[len("$ASSETS/"):]).resolve()
    if raw.startswith("$JP_CACHE/"):
        return (JP_CACHE_DIR / raw[len("$JP_CACHE/"):]).resolve()
    # Compatibility with legacy cross-repo relative paths (../index-X/.cache/...)
    legacy_jp = "../index-X/.cache/epub-work/japanese-text/"
    if raw.startswith(legacy_jp):
        return (JP_CACHE_DIR / raw[len(legacy_jp):]).resolve()
    if raw.startswith(".cache/"):
        return (INDEX_X_ROOT / raw).resolve()

    p = Path(raw)
    if p.is_absolute():
        return p
    cand = (TYPESET_ROOT / p).resolve()
    if cand.exists():
        return cand
    # Optional fallback into external _typeset_assets/inbox for clean plates & donor PSDs
    if raw.startswith("inbox/"):
        ext_cand = (ASSETS_EXT_DIR / raw).resolve()
        if ext_cand.exists():
            return ext_cand
    return cand


def _es3_string(s: str) -> str:
    """Serialize string to pure ExtendScript ES3 string literal with normalized \\r linebreaks."""
    s = s.replace("\r\n", "\r").replace("\n", "\r")
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 0x20:
            out.append(f"\\u{o:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def to_es3_literal(obj, indent: int = 0) -> str:
    """Convert Python JSON data structure cleanly into valid ExtendScript ES3 source."""
    pad = "    " * indent
    if obj is None:
        return "null"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float)):
        return repr(obj)
    if isinstance(obj, str):
        return _es3_string(obj)
    if isinstance(obj, list):
        if not obj:
            return "[]"
        if all(isinstance(x, (int, float, bool, str)) for x in obj) and len(obj) <= 6:
            return "[" + ", ".join(to_es3_literal(x) for x in obj) + "]"
        items = [f"{pad}    {to_es3_literal(x, indent + 1)}" for x in obj]
        return "[\n" + ",\n".join(items) + f"\n{pad}]"
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = [
            f"{pad}    {k}: {to_es3_literal(v, indent + 1)}"
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(k))
            else f"{pad}    {_es3_string(str(k))}: {to_es3_literal(v, indent + 1)}"
            for k, v in obj.items()
        ]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    raise TypeError(f"Unsupported type for ES3 literal: {type(obj)}")


def load_and_normalize_plan(plan_path: Path, *, auto_scale: bool = True, legacy_ps_jpg: bool = False) -> dict:
    """Load plan JSON, validate required fields, apply canvas scaling if needed, and fill defaults."""
    raw = json.loads(plan_path.read_text("utf-8"))
    for req in ("img_name", "series", "base_image"):
        if not raw.get(req):
            raise ValueError(f"Plan missing required field: {req}")

    stem = Path(raw["img_name"]).stem
    series = raw["series"]
    base_p = _resolve_repo_path(raw["base_image"])
    if not base_p.is_file():
        raise FileNotFoundError(f"base_image not found: {base_p}")

    plan = dict(raw)
    if auto_scale and isinstance(plan.get("ref_canvas"), list) and len(plan["ref_canvas"]) == 2:
        with Image.open(base_p) as im:
            actual_w, actual_h = im.size
        plan = scale_plan_to_canvas(plan, actual_w, actual_h)

    plan["base_image"] = base_p.as_posix()
    plan["out_psd"] = _resolve_repo_path(raw["out_psd"]).as_posix() if raw.get("out_psd") else (OUT_ROOT / series / f"{stem}.psd").as_posix()
    lossless_raw = raw.get("out_lossless") or raw.get("out_png")
    plan["out_lossless"] = _resolve_repo_path(lossless_raw).as_posix() if lossless_raw else (STAGING_LOSSLESS_DIR / series / f"{stem}.tif").as_posix()
    plan["out_jpg"] = _resolve_repo_path(raw["out_jpg"]).as_posix() if raw.get("out_jpg") else (OUT_ROOT / series / raw["img_name"]).as_posix()
    has_target_resize = bool(plan.get("target_w") and plan.get("target_h"))
    default_mode = "lossless_tiff" if has_target_resize else "psd_composite"
    plan["export_mode"] = "ps_jpg" if legacy_ps_jpg else str(raw.get("export_mode") or default_mode)
    if "jpg_quality" not in plan:
        plan["jpg_quality"] = int(JPG_EXPORT_DEFAULTS.get("legacy_ps_quality", 10))
    plan["render_report"] = _resolve_repo_path(raw["render_report"]).as_posix() if raw.get("render_report") else (RENDER_REPORTS_DIR / f"{stem}.render_report.txt").as_posix()

    if raw.get("jp_ref"):
        plan["jp_ref"] = _resolve_repo_path(raw["jp_ref"]).as_posix()

    if raw.get("pentagram_svg"):
        plan["pentagram_svg"] = _resolve_repo_path(raw["pentagram_svg"]).as_posix()

    if "tcy_first_tsume" in raw:
        tsume = raw["tcy_first_tsume"]
        if type(tsume) not in (int, float) or not 0 <= tsume <= 1:
            raise ValueError("tcy_first_tsume 必须为 0 至 1 之间的数字")

    for dc in plan.get("donor_clones", []):
        if dc.get("psd_path"):
            dc["psd_path"] = _resolve_repo_path(dc["psd_path"]).as_posix()

    return plan


def cmd_prepare(args: argparse.Namespace) -> int:
    plan_p = Path(args.plan).resolve()
    plan = load_and_normalize_plan(plan_p, auto_scale=not args.no_scale, legacy_ps_jpg=args.legacy_ps_jpg)
    ACTIVE_PLAN_JSX.parent.mkdir(parents=True, exist_ok=True)
    header = "// Auto-generated by typeset/scripts/plan_runner.py from " + plan_p.name + "\nvar COMPOSE_PLAN = "
    ACTIVE_PLAN_JSX.write_bytes(UTF8_BOM + (header + to_es3_literal(plan) + ";\n").encode("utf-8"))
    compose_jsx = (SCRIPTS_DIR / "compose_from_plan.jsx").as_posix()
    print(f"Prepared: {ACTIVE_PLAN_JSX}")
    if "_scaled_from" in plan:
        sf = plan["_scaled_from"]
        print(f"  scaled : {sf['ref_canvas']} -> {sf['actual_canvas']} (sx={sf['sx']}, sy={sf['sy']})")
    print(f"  mode        : {plan['export_mode']}")
    print(f"  out_psd     : {plan['out_psd']}")
    if plan["export_mode"] in ("lossless_tiff", "lossless_png"):
        print(f"  out_lossless: {plan['out_lossless']}")
    print(f"  out_jpg     : {plan['out_jpg']}")
    print(f"  report      : {plan['render_report']}")
    print("\n1) Run via photoshop_execute_script:")
    print(f'$.evalFile(File("{compose_jsx}"));\nreturn "DONE";')
    if plan["export_mode"] != "ps_jpg":
        print("\n2) Then encode final JPG via open-source encoder:")
        print(f"./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode {plan['img_name']}")
    return 0


def cmd_probe(args: argparse.Namespace) -> int:
    from plan_probe import probe_clean_image

    try:
        evidence = probe_clean_image(
            _resolve_repo_path(args.clean),
            _resolve_repo_path(args.jp) if args.jp else None,
            args.vol,
            args.engine,
        )
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        print(f"探测失败：{exc}", file=sys.stderr)
        return 2
    status = "可供目视核对" if evidence["alignment_reliable"] else "低相关性，先核对叠图和日文参考图"
    print(f"配准 {evidence['alignment']['score']:.3f}，{status}")
    print(f"识别区域 {len(evidence['boxes'])} 个：{evidence['report']}")
    print(f"底图标注：{evidence['annotated']}")
    print(f"日文叠图：{evidence['overlay']}")
    return 0


def _parse_render_bboxes(report_path: Path) -> list[tuple[str, list[int]]]:
    if not report_path.is_file():
        return []
    out: list[tuple[str, list[int]]] = []
    rx = re.compile(r"^(TEXT|DONOR|FRAME|SHAPE):\s+(.+?)\s+bbox=\[(-?\d+),(-?\d+),(-?\d+),(-?\d+)\]")
    for ln in report_path.read_text("utf-8", errors="replace").splitlines():
        m = rx.match(ln.strip())
        if m and m.group(1) in ("TEXT", "SHAPE"):
            out.append((m.group(2), [int(m.group(3)), int(m.group(4)), int(m.group(5)), int(m.group(6))]))
    return out


def cmd_verify(args: argparse.Namespace) -> int:
    plan_p = Path(args.plan).resolve()
    plan = load_and_normalize_plan(plan_p)
    img_name = plan["img_name"]
    stem = Path(img_name).stem
    vol = plan.get("vol") or re.sub(r"[-_].*$", "", stem)

    out_jpg = Path(plan["out_jpg"])
    base_img = Path(plan["base_image"])
    stale_png = find_stale_staging_png(img_name, out_jpg)
    if stale_png is not None:
        print(
            f"ERROR: 检测到无损中间图更新但尚未编码最终 JPG：{stale_png}\n"
            f"请先运行：`./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode {img_name}`",
            file=sys.stderr,
        )
        return 2
    if not out_jpg.is_file():
        print(f"ERROR: out_jpg not yet rendered: {out_jpg}", file=sys.stderr)
        return 2

    jp_p = Path(plan["jp_ref"]) if plan.get("jp_ref") else find_best_jp_for_clean(base_img, vol)
    ep_hits = list(EPUB_DIR.rglob(img_name))
    panel2_p = ep_hits[0] if ep_hits else base_img
    panel2_label = None if ep_hits else "3. 无字底图 (输入)"

    CMP_DIR.mkdir(parents=True, exist_ok=True)
    AUDIT_DIR.mkdir(parents=True, exist_ok=True)

    cmp_out = CMP_DIR / f"compare_{stem}.jpg"
    build_sheet(stem, jp_p if (jp_p and jp_p.is_file()) else None, panel2_p, out_jpg, cmp_out, old_label=panel2_label)
    print(f"Compare sheet : {cmp_out}")

    if jp_p and jp_p.is_file():
        ov_out = AUDIT_DIR / f"ov_{stem}.jpg"
        ov_meta = render_overlay(jp_p, out_jpg, ov_out, fit_canvas=plan.get("jp_ref_fit_canvas", False))
        if ov_meta.get("mode") == "fit_canvas":
            print(f"50% JP overlay: {ov_out} (配准后的整幅画布)")
        else:
            print(f"50% JP overlay: {ov_out} (scale={ov_meta['scale']}, tx={ov_meta['tx']}, ty={ov_meta['ty']})")

    bboxes = _parse_render_bboxes(Path(plan["render_report"]))
    if bboxes:
        im_out = Image.open(out_jpg).convert("RGB")
        W, H = im_out.size
        strips = []
        target_h = 560
        try:
            font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 18)
        except Exception:
            font = ImageFont.load_default()
        for name, (l, t, r, b) in bboxes:
            pad = 45
            x0, y0 = max(0, l - pad), max(0, t - pad)
            x1, y1 = min(W, r + pad), min(H, b + pad)
            crop = im_out.crop((x0, y0, x1, y1))
            sc = min(3.0, target_h / max(1, crop.height))
            nw = max(40, int(round(crop.width * sc)))
            nh = max(40, int(round(crop.height * sc)))
            strips.append((name, crop.resize((nw, nh), Image.Resampling.LANCZOS)))
        gap, hdr = 14, 34
        tw = sum(im.width for _, im in strips) + gap * (len(strips) + 1)
        th = max(im.height for _, im in strips) + hdr + 12
        canvas = Image.new("RGB", (tw, th), (242, 244, 248))
        draw = ImageDraw.Draw(canvas)
        cx = gap
        for name, im in strips:
            draw.text((cx, 8), name[:22], fill=(20, 30, 50), font=font)
            canvas.paste(im, (cx, hdr))
            cx += im.width + gap
        crops_out = AUDIT_DIR / f"crops_{stem}.jpg"
        canvas.save(crops_out, quality=92)
        print(f"Zoom crops    : {crops_out} ({len(strips)} text blocks)")

    return 0


def main() -> int:
    _configure_stdio()
    p = argparse.ArgumentParser(description="Probe sources, compile and verify JSON typesetting plans")
    sub = p.add_subparsers(dest="cmd", required=True)
    pb = sub.add_parser("probe", help="Register Japanese OCR boxes on a clean image")
    pb.add_argument("--clean", required=True, help="Clean base image")
    jp = pb.add_mutually_exclusive_group(required=True)
    jp.add_argument("--jp", help="Explicit Japanese reference image")
    jp.add_argument("--vol", help="Work ID to find the Japanese reference from cache")
    pb.add_argument("--engine", choices=("ndlocr", "rapidocr"), default="ndlocr")
    pp = sub.add_parser("prepare", help="Validate plan.json and generate .cache/typeset/active_plan.jsx")
    pp.add_argument("plan", help="Path to *.plan.json")
    pp.add_argument("--no-scale", action="store_true", help="Disable automatic ref_canvas scaling")
    pp.add_argument("--legacy-ps-jpg", action="store_true", help="Export JPG directly via Photoshop JPEGSaveOptions instead of lossless PNG")
    pv = sub.add_parser("verify", help="Build compare sheet, 50%% JP overlay, and zoomed text crops")
    pv.add_argument("plan", help="Path to *.plan.json")
    args = p.parse_args()
    if args.cmd == "probe":
        return cmd_probe(args)
    if args.cmd == "prepare":
        return cmd_prepare(args)
    if args.cmd == "verify":
        return cmd_verify(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
