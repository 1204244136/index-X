"""Unified stateless workflow CLI for the index-X/typeset module."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import AUDIT_DIR, CMP_DIR, EPUB_DIR, INDEX_X_ROOT, LAYOUTS_DIR, OUT_ROOT, TYPESET_ROOT  # noqa: E402
from lib.jpg_compress import find_stale_staging_png  # noqa: E402
from lib.rules import compile_rules_jsx, verify_jsx_boms  # noqa: E402


def _configure_stdio() -> None:
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            try:
                s.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _infer_vol(img_name: str) -> str:
    stem = Path(img_name).name
    if stem.lower().startswith("s6."):
        stem = "S6_" + stem[3:]
    m = re.match(r"^(S6_\d{2}\.\d{2}\.\d{2}|S\d+(?:_\d+){0,2})[-_]", stem)
    return m.group(1) if m else stem.split("-")[0]


def _norm_img_name(raw: str) -> str:
    p = Path(raw)
    name = p.name
    if "." not in name:
        name = f"{name}.jpg"
    elif name.lower().endswith(".psd"):
        name = f"{p.stem}.jpg"
    return name


def _maybe_reexec_venv() -> int | None:
    try:
        import cv2  # noqa: F401
        import PIL  # noqa: F401
        return None
    except ModuleNotFoundError:
        for cand in (
            INDEX_X_ROOT / ".venv-typeset" / "Scripts" / "python.exe",
            INDEX_X_ROOT / ".venv-typeset" / "bin" / "python",
        ):
            if cand.is_file() and Path(sys.executable).resolve() != cand.resolve():
                return subprocess.run([str(cand), str(Path(__file__).resolve()), *sys.argv[1:]], check=False).returncode
        return None


def _known_images() -> list[str]:
    names: set[str] = set()
    if LAYOUTS_DIR.is_dir():
        for lf in sorted(LAYOUTS_DIR.glob("s*.json")):
            data = json.loads(lf.read_text(encoding="utf-8"))
            names.update(data.get("images", {}).keys())
    if OUT_ROOT.is_dir():
        for p in OUT_ROOT.rglob("*.jpg"):
            if "_stamps" not in p.parts:
                names.add(p.name)
    return sorted(names)


def cmd_build() -> int:
    out = compile_rules_jsx()
    missing = verify_jsx_boms(fix=False)
    print(f"Compiled: {out}")
    if missing:
        print(f"ERROR: 发现 {len(missing)} 个 .jsx 缺少 UTF-8 BOM：", file=sys.stderr)
        for p in missing:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("JSX UTF-8 BOM check passed (0 missing).")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    rc_venv = _maybe_reexec_venv()
    if rc_venv is not None:
        return rc_venv

    import align_jp_ref as ajr
    import make_compare_sheets as mcs
    from lib.psd_binary import flush_psd_cache, parse_psd_detailed, summarize_psd_text_effects

    oa = None
    if not args.no_pixel_gate:
        import ocr_audit as oa  # noqa: WPS433

    all_known = _known_images()
    targets: list[str] = []
    seen: set[str] = set()
    if args.series:
        ser = args.series.upper()
        for nm in all_known:
            if _infer_vol(nm).split("_")[0].upper() == ser and nm not in seen:
                seen.add(nm)
                targets.append(nm)
    if args.vol:
        vol_set = {v.lower() for v in args.vol}
        for nm in all_known:
            if _infer_vol(nm).lower() in vol_set and nm not in seen:
                seen.add(nm)
                targets.append(nm)
    for raw in args.images:
        nm = _norm_img_name(raw)
        if nm not in seen:
            seen.add(nm)
            targets.append(nm)
    if not targets:
        print("ERROR: 未解析到任何待核验图片。", file=sys.stderr)
        return 1

    all_rendered = {p.name: p for p in OUT_ROOT.rglob("*.jpg") if "_stamps" not in p.parts} if OUT_ROOT.is_dir() else {}
    stale_imgs = [
        nm for nm in targets
        if find_stale_staging_png(nm, all_rendered.get(nm)) is not None
    ]
    if stale_imgs:
        print(
            f"ERROR: 检测到 {len(stale_imgs)} 张图片已有更新的无损中间图但尚未编码最终 JPG：{stale_imgs[:10]}\n"
            f"请先运行：`./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode {' '.join(stale_imgs[:5])}`",
            file=sys.stderr,
        )
        return 2
    epub_index: dict[str, Path] = {}
    if EPUB_DIR.is_dir():
        for p in EPUB_DIR.rglob("*.jpg"):
            epub_index.setdefault(p.name, p)
    jp_map = mcs.load_doc_jp_map()

    def _verify_one(iname: str) -> tuple[str, Path, Path | None, list[Path], Path, list[dict[str, Any]]] | None:
        new_p = all_rendered.get(iname)
        if not new_p or not new_p.is_file():
            return None
        stem = new_p.stem
        vol = _infer_vol(iname)
        old_p, old_label = mcs.comparison_baseline(iname, epub_index.get(iname))
        jp_hint = jp_map.get(iname, "__AUTO__")
        jp_p = None if jp_hint is None else mcs.find_best_jp_image(old_p or new_p, vol, None if jp_hint == "__AUTO__" else jp_hint)

        out_cmp = CMP_DIR / f"compare_{stem}.jpg"
        mcs.build_sheet(stem, jp_p, old_p, new_p, out_cmp, old_label=old_label)
        for old_crop in CMP_DIR.glob(f"crop_{stem}_*.jpg"):
            old_crop.unlink()
        if old_p:
            mcs.build_zoom_crops(stem, jp_p, old_p, new_p)
        crops = sorted(CMP_DIR.glob(f"crop_{stem}_*.jpg"))

        ov_p: Path | None = None
        if args.overlay and jp_p and jp_p.is_file():
            ov_p = AUDIT_DIR / f"ov_{stem}.jpg"
            ajr.render_overlay(jp_p, new_p, ov_p)

        gate_findings: list[dict[str, Any]] = []
        if oa is not None:
            arow = oa.audit_one_image(iname, {}, source_mode="batch_out", run_render_ocr=False, run_jp_ocr=False)
            gate_findings = list(arow.get("findings", []))
        psd_p_v = new_p.with_suffix(".psd")
        if psd_p_v.is_file():
            _fx_sum_v, _fx_alerts_v = summarize_psd_text_effects(parse_psd_detailed(psd_p_v), is_contents=("Contents" in iname))
            for _al in _fx_alerts_v:
                gate_findings.append({"code": "DIRTY_LAYER_FX", "msg": _al})
        return (iname, out_cmp, ov_p, crops, new_p, gate_findings)

    t0 = time.perf_counter()
    results_map: dict[str, Any] = {}
    missing_out: list[str] = []
    workers = args.workers or min(8, len(targets), max(2, os.cpu_count() or 4))
    if workers > 1 and len(targets) > 1:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            for nm, res in zip(targets, pool.map(_verify_one, targets)):
                if res is None:
                    missing_out.append(nm)
                else:
                    results_map[nm] = res
    else:
        for nm in targets:
            res = _verify_one(nm)
            if res is None:
                missing_out.append(nm)
            else:
                results_map[nm] = res

    print("=== 核验汇总 ===")
    pixel_gate_warn = 0
    for nm in targets:
        if nm not in results_map:
            continue
        iname, out_cmp, ov_p, crops, new_p, gate_findings = results_map[nm]
        if oa is not None:
            if gate_findings:
                pixel_gate_warn += len(gate_findings)
                gate_str = "异常=" + "; ".join(f"{f['code']}({f['msg']})" for f in gate_findings[:3])
            else:
                gate_str = "通过"
        else:
            gate_str = "已跳过"
        print(f"* {iname} | 像素/结构快检={gate_str}")
        print(f"    JPG:     {new_p}")
        if new_p.with_suffix(".psd").is_file():
            print(f"    PSD:     {new_p.with_suffix('.psd')}")
        print(f"    Compare: {out_cmp}")
        for c in crops:
            print(f"    Crop:    {c}")
        if ov_p:
            print(f"    Overlay: {ov_p}")

    if args.ocr:
        ocr_cmd = [sys.executable, str(SCRIPTS_DIR / "ocr_audit.py")]
        if args.vol:
            ocr_cmd.extend(["--vol", *args.vol])
        elif args.series:
            ocr_cmd.extend(["--series", args.series])
        else:
            ocr_cmd.extend(["--img", *targets])
        ocr_cmd.append("--annotate")
        if args.workers:
            ocr_cmd.extend(["--workers", str(args.workers)])
        subprocess.run(ocr_cmd, check=False)

    mcs.flush_jp_cache()
    flush_psd_cache()
    print(f"Verify completed in {time.perf_counter() - t0:.2f}s (missing={len(missing_out)}, pixel_alerts={pixel_gate_warn})")
    if missing_out:
        print(f"ERROR: .cache/typeset/batch_out 缺少成品图：{missing_out}", file=sys.stderr)
        return 1
    return 0


def _delegate(script_name: str, extra: list[str]) -> int:
    return subprocess.run([sys.executable, str(SCRIPTS_DIR / script_name), *extra], check=False).returncode


_PASSTHROUGH_TARGETS: dict[str, tuple[str, list[str], str]] = {
    "export-layouts": ("export_layouts.py", [], "Export lightweight per-series layout recipes to typeset/data/layouts/"),
    "check-env": ("compress_jpg.py", ["check-env"], "Probe optional JPEG compressor & SSIMULACRA2 availability"),
    "encode": ("compress_jpg.py", ["encode"], "Encode PSD composite / lossless staging directly to optimized JPG"),
    "benchmark": ("compress_jpg.py", ["benchmark"], "Compare batch_out/ new-pipeline JPGs against EPUB/"),
    "locate": ("patch_text.py", ["locate"], "Locate PSD text layers for Requirement 1"),
    "hosts": ("audit_layer_hosts.py", [], "Inspect layer host evidence and refresh mapping hints"),
    "patch": ("patch_text.py", ["prepare"], "Prepare Requirement 1 in-place text patch payload"),
    "sync-diff": ("patch_text.py", ["sync-from-diff"], "Inspect main repo diff for impacted illustrations"),
    "probe": ("plan_runner.py", ["probe"], "Requirement 2: OCR probe on clean plate + JP reference"),
    "prepare": ("plan_runner.py", ["prepare"], "Requirement 2: validate & scale *.plan.json into active_plan.jsx"),
    "status": ("deploy.py", ["status"], "Check mapping Section 5 status vs local batch_out/"),
    "context": ("deploy.py", ["context"], "Fetch live EPUB XML, nav titles, rulings & JP refs"),
    "deploy": ("deploy.py", ["deploy"], "Preview or apply rendered JPGs to EPUB/"),
    "gate": ("deploy.py", ["gate"], "Run index-X illustration mapping & preflight gates"),
}


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    # Forward passthrough subcommands verbatim before argparse runs so leading flags
    # (e.g. --img, --vol, -h/--help) reach the target script without REMAINDER errors.
    if raw_argv and raw_argv[0] in _PASSTHROUGH_TARGETS:
        script_name, prefix_args, _ = _PASSTHROUGH_TARGETS[raw_argv[0]]
        return _delegate(script_name, [*prefix_args, *raw_argv[1:]])

    ap = argparse.ArgumentParser(description="Stateless workflow CLI for index-X/typeset")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("build", help="Compile rules_config.jsx and verify UTF-8 BOM across .jsx files")

    p_v = sub.add_parser("verify", help="Build compare sheets (+ optional JP overlay & pixel/OCR gate)")
    p_v.add_argument("images", nargs="*", help="Target image name(s) or stem(s)")
    p_v.add_argument("--vol", nargs="+", help="Verify all rendered images in volume ID(s)")
    p_v.add_argument("--series", help="Verify all rendered images in a series (e.g. S1)")
    p_v.add_argument("--overlay", action="store_true", help="Generate 50%% JP overlay under .cache/typeset/audit/")
    p_v.add_argument("--ocr", action="store_true", help="Run OCR + CV audit via ocr_audit.py --annotate")
    p_v.add_argument("--no-pixel-gate", action="store_true", help="Skip default in-process pixel/structure gate")
    p_v.add_argument("--workers", type=int, default=None, help="Concurrent worker count")

    for passthrough, (_, _, help_txt) in _PASSTHROUGH_TARGETS.items():
        sub.add_parser(passthrough, help=help_txt)

    args = ap.parse_args(raw_argv)
    if args.cmd == "build":
        return cmd_build()
    if args.cmd == "verify":
        if not args.images and not args.vol and not args.series:
            ap.error("请至少传入图片名、--vol 或 --series")
        return cmd_verify(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
