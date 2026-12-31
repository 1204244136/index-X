"""CLI for open-source JPEG encoding, batch lossless PSD export prep, and benchmark comparison."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import (  # noqa: E402
    AUDIT_DIR,
    EPUB_DIR,
    INDEX_X_ROOT,
    OUT_ROOT,
    PSD_ROOT,
    STAGING_LOSSLESS_DIR,
    TYPESET_ROOT,
)
from lib.jpg_compress import (  # noqa: E402
    CompressorUnavailableError,
    EncodeResult,
    ExportSpec,
    batch_jpg_path_for,
    encode_image,
    infer_series_from_img,
    measure_ssimulacra2,
    probe_compression_env,
)
from lib.psd_locate import resolve_psd  # noqa: E402
from lib.rules import JPG_EXPORT_DEFAULTS  # noqa: E402


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _maybe_reexec_venv(*, require_imagecodecs: bool = True) -> int | None:
    try:
        import PIL  # noqa: F401
        if require_imagecodecs:
            import imagecodecs  # noqa: F401
        return None
    except ModuleNotFoundError:
        for cand in (
            INDEX_X_ROOT / ".venv-typeset" / "Scripts" / "python.exe",
            INDEX_X_ROOT / ".venv-typeset" / "bin" / "python",
        ):
            if cand.is_file() and Path(sys.executable).resolve() != cand.resolve():
                return subprocess.run([str(cand), str(Path(__file__).resolve()), *sys.argv[1:]], check=False).returncode
        return None


def _infer_vol(img_name: str) -> str:
    stem = Path(img_name).name
    if stem.lower().startswith("s6."):
        stem = "S6_" + stem[3:]
    m = re.match(r"^(S6_\d{2}\.\d{2}\.\d{2}|S\d+(?:_\d+){0,2})[-_]", stem)
    return m.group(1) if m else stem.split("-")[0]


def _classify_role(img_name: str) -> str:
    nl = img_name.lower()
    if "deputy_cover" in nl:
        return "Deputy_cover"
    if "cover" in nl:
        return "Cover"
    if "contents" in nl:
        return "Contents"
    if "illustrations" in nl:
        return "Illustrations"
    return "Other"


def _norm_img_name(raw: str) -> str:
    p = Path(raw)
    name = p.name
    if "." not in name:
        return f"{name}.jpg"
    if name.lower().endswith((".psd", ".png", ".tif", ".tiff")):
        return f"{p.stem}.jpg"
    return name


def _images_from_commit(commit_ref: str) -> list[str]:
    out = subprocess.check_output(
        ["git", "-c", "core.quotePath=false", "diff-tree", "--no-commit-id", "--name-only", "-r", commit_ref],
        cwd=str(INDEX_X_ROOT),
        text=True,
        encoding="utf-8",
        errors="replace",
    ).splitlines()
    return sorted({Path(p).name for p in out if p.lower().endswith((".jpg", ".jpeg"))})


def _epub_jpg_index() -> dict[str, Path]:
    idx: dict[str, Path] = {}
    if EPUB_DIR.is_dir():
        for p in sorted(EPUB_DIR.rglob("*.jpg")):
            idx.setdefault(p.name, p)
    return idx


def _staged_lossless_index() -> dict[str, Path]:
    idx: dict[str, Path] = {}
    if STAGING_LOSSLESS_DIR.is_dir():
        for ext in ("*.tif", "*.tiff", "*.png"):
            for p in sorted(STAGING_LOSSLESS_DIR.rglob(ext)):
                idx.setdefault(f"{p.stem}.jpg", p)
    return idx


def _rendered_indexes() -> tuple[dict[str, Path], dict[str, Path]]:
    jpgs: dict[str, Path] = {}
    psds: dict[str, Path] = {}
    if OUT_ROOT.is_dir():
        for p in sorted(OUT_ROOT.rglob("*")):
            if "_stamps" in p.parts or not p.is_file():
                continue
            low = p.suffix.lower()
            if low == ".jpg":
                jpgs.setdefault(p.name, p)
            elif low == ".psd":
                psds.setdefault(f"{p.stem}.jpg", p)
    return jpgs, psds


def _rendered_jpg_index() -> dict[str, Path]:
    return _rendered_indexes()[0]


def _rendered_psd_index() -> dict[str, Path]:
    return _rendered_indexes()[1]


def _resolve_encode_source(
    img_name: str,
    *,
    from_psd: bool,
    rendered_psds: dict[str, Path],
    staged: dict[str, Path],
    allow_external_fallback: bool = True,
) -> Path | None:
    if from_psd:
        return resolve_psd(img_name)
    cands = [p for p in (rendered_psds.get(img_name), staged.get(img_name)) if p is not None and p.is_file()]
    if cands:
        return max(cands, key=lambda p: p.stat().st_mtime)
    if allow_external_fallback:
        return resolve_psd(img_name)
    return None


def cmd_check_env(args: argparse.Namespace) -> int:
    report = probe_compression_env()
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"Python: {report['python']}")
        print(f"Pillow: {'OK ' + str(report['pillow']['version']) if report['pillow']['available'] else 'MISSING'}")
        print(f"numpy : {'OK ' + str(report['numpy']['version']) if report['numpy']['available'] else 'MISSING'}")
        ic = report["imagecodecs"]
        if ic["available"]:
            j_st = ic["jpegli"]["version"] if ic["jpegli"]["available"] else "unavailable"
            m_st = ic["mozjpeg"]["version"] if ic["mozjpeg"]["available"] else "unavailable"
            print(f"imagecodecs {ic['version']}: jpegli={j_st}, mozjpeg={m_st}")
        else:
            print(f"imagecodecs: MISSING ({ic['error']})")
        print(f"ssimulacra2 bin: {report['binaries']['ssimulacra2'] or 'MISSING'}")
        print(f"cjpegli bin    : {report['binaries']['cjpegli'] or 'not configured (optional)'}")
        print(f"Mode readiness : ssimulacra2={report['ok_ssim2_mode']}, distance={report['ok_distance_mode']}, quality={report['ok_quality_mode']}")
        if report["missing"]:
            print("Missing items:")
            for m in report["missing"]:
                print(f"  - {m}")
            venv_py = INDEX_X_ROOT / ".venv-typeset" / "Scripts" / "python.exe"
            if venv_py.is_file() and Path(sys.executable).resolve() != venv_py.resolve():
                print(f"Tip: try `{venv_py} typeset/scripts/workflow.py check-env`")
    return 0 if report["ok_ssim2_mode"] else 2


def _build_spec(args: argparse.Namespace) -> ExportSpec:
    spec = ExportSpec(
        encoder=args.encoder or str(JPG_EXPORT_DEFAULTS.get("encoder", "jpegli")),
        mode=args.mode or str(JPG_EXPORT_DEFAULTS.get("mode", "ssimulacra2")),
        target_ssimulacra2=(
            float(args.target_ssim2)
            if args.target_ssim2 is not None
            else float(JPG_EXPORT_DEFAULTS.get("target_ssimulacra2", 85.0))
        ),
        distance=(
            float(args.distance)
            if args.distance is not None
            else float(JPG_EXPORT_DEFAULTS.get("distance", 1.0))
        ),
        quality=(
            int(args.quality)
            if args.quality is not None
            else int(JPG_EXPORT_DEFAULTS.get("mozjpeg_quality", 88))
        ),
        subsampling=args.subsampling or str(JPG_EXPORT_DEFAULTS.get("subsampling", "444")),
        progressive=(False if args.baseline else bool(JPG_EXPORT_DEFAULTS.get("progressive", True))),
        preserve_icc=(False if args.no_icc else bool(JPG_EXPORT_DEFAULTS.get("preserve_icc", True))),
    )
    spec.validate()
    return spec


def cmd_encode(args: argparse.Namespace) -> int:
    rc_venv = _maybe_reexec_venv(require_imagecodecs=True)
    if rc_venv is not None:
        return rc_venv

    try:
        spec = _build_spec(args)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    tasks: list[tuple[str, Path, Path]] = []
    if args.input:
        in_p = Path(args.input).resolve()
        if not args.output:
            out_p = batch_jpg_path_for(in_p.name)
        else:
            out_p = Path(args.output).resolve()
        tasks.append((_norm_img_name(in_p.name), in_p, out_p))
    else:
        staged = _staged_lossless_index()
        rendered_psds = _rendered_psd_index()
        candidates: list[str] = []
        if args.all_staged:
            candidates = sorted(staged.keys())
        elif args.all_rendered_psd:
            candidates = sorted(rendered_psds.keys())
        elif args.all_epub_psd:
            candidates = sorted(_epub_jpg_index().keys())
        elif args.from_commit:
            candidates = _images_from_commit(args.from_commit)
        elif args.series or args.vol or args.images:
            if args.from_psd:
                known = sorted(_epub_jpg_index().keys())
            else:
                known = sorted(set(rendered_psds.keys()) | set(staged.keys()))
            seen: set[str] = set()
            if args.series:
                ser = args.series.upper()
                for nm in known:
                    if infer_series_from_img(nm) == ser and nm not in seen:
                        seen.add(nm)
                        candidates.append(nm)
            if args.vol:
                vols = {v.lower() for v in args.vol}
                for nm in known:
                    if _infer_vol(nm).lower() in vols and nm not in seen:
                        seen.add(nm)
                        candidates.append(nm)
            for raw in args.images:
                nm = _norm_img_name(raw)
                if nm not in seen:
                    seen.add(nm)
                    candidates.append(nm)
        else:
            print(
                "ERROR: 请提供图片名、--vol、--series、--all-rendered-psd、--all-epub-psd、--all-staged、--from-commit 或 --input。",
                file=sys.stderr,
            )
            return 2

        missing_src: list[str] = []
        for nm in candidates:
            src_p = _resolve_encode_source(
                nm,
                from_psd=bool(args.from_psd),
                rendered_psds=rendered_psds,
                staged=staged,
                allow_external_fallback=not args.all_staged,
            )
            if not src_p or not src_p.is_file():
                missing_src.append(nm)
                continue
            out_p = batch_jpg_path_for(nm)
            if args.skip_existing and out_p.is_file() and out_p.stat().st_mtime >= src_p.stat().st_mtime:
                continue
            tasks.append((nm, src_p, out_p))
        if missing_src and not args.all_epub_psd:
            print(
                f"ERROR: 以下 {len(missing_src)} 张图片找不到无损源图（`.psd` 或 `{STAGING_LOSSLESS_DIR}`）：{missing_src[:10]}",
                file=sys.stderr,
            )
            return 2

    if not tasks:
        print("没有需要编码的图片（可能均已被 --skip-existing 跳过）。")
        return 0

    t0 = time.perf_counter()
    results: list[EncodeResult] = []
    errors: list[tuple[str, str]] = []

    def _run_one(item: tuple[str, Path, Path]) -> tuple[str, EncodeResult | None, str | None, bool]:
        nm, src_p, dst_p = item
        try:
            res = encode_image(src_p, dst_p, spec, measure_final_score=args.measure_score)
            return nm, res, None, False
        except CompressorUnavailableError as exc:
            return nm, None, str(exc), True
        except Exception as exc:
            return nm, None, f"{type(exc).__name__}: {exc}", False

    # Pre-check first task in main thread so missing binaries/dependencies fail immediately and cleanly.
    first_nm, first_res, first_err, fatal = _run_one(tasks[0])
    if first_err is not None:
        print(f"ERROR [{first_nm}]: {first_err}", file=sys.stderr)
        return 2
    assert first_res is not None
    results.append(first_res)

    remaining = tasks[1:]
    workers = args.workers or min(8, max(1, len(remaining)), max(2, os.cpu_count() or 4))
    if remaining:
        if workers > 1 and len(remaining) > 1:
            with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
                for nm, res, err, is_fatal in pool.map(_run_one, remaining):
                    if err is not None:
                        errors.append((nm, err))
                        if is_fatal:
                            print(f"ERROR [{nm}]: {err}", file=sys.stderr)
                            return 2
                    elif res is not None:
                        results.append(res)
        else:
            for item in remaining:
                nm, res, err, is_fatal = _run_one(item)
                if err is not None:
                    errors.append((nm, err))
                    if is_fatal:
                        print(f"ERROR [{nm}]: {err}", file=sys.stderr)
                        return 2
                elif res is not None:
                    results.append(res)

    results.sort(key=lambda r: Path(r.out_path).name)
    total_src = sum(r.src_bytes for r in results)
    total_out = sum(r.out_bytes for r in results)
    scores = [r.ssimulacra2 for r in results if r.ssimulacra2 is not None]
    elapsed = time.perf_counter() - t0

    print(
        f"Encoded {len(results)}/{len(tasks)} JPG(s) in {elapsed:.2f}s | "
        f"encoder={spec.encoder}, mode={spec.mode}, subsampling={spec.subsampling}, progressive={spec.progressive}"
    )
    print(f"  Lossless in  : {total_src / (1024 * 1024):.2f} MB -> JPG total: {total_out / (1024 * 1024):.2f} MB")
    if scores:
        print(
            f"  SSIMULACRA2: mean={statistics.mean(scores):.2f}, median={statistics.median(scores):.2f}, "
            f"min={min(scores):.2f}, max={max(scores):.2f}"
        )
    if len(results) <= 10:
        for r in results:
            sc_txt = f", ssim2={r.ssimulacra2:.2f}" if r.ssimulacra2 is not None else ""
            warn_txt = f" [WARN: {'; '.join(r.warnings)}]" if r.warnings else ""
            print(
                f"  - {Path(r.out_path).name}: {r.out_bytes / 1024:.1f} KB "
                f"(param={r.param_value}, {r.color_mode}/{r.subsampling}{sc_txt}, iters={r.iterations}){warn_txt}"
            )
    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "spec": spec.__dict__,
            "count": len(results),
            "errors": [{"img": n, "error": e} for n, e in errors],
            "total_src_bytes": total_src,
            "total_out_bytes": total_out,
            "elapsed_sec": round(elapsed, 3),
            "results": [r.to_dict() for r in results],
        }
        rp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  Report written: {rp}")
    if errors:
        print(f"ERROR: {len(errors)} 张编码失败：{errors[:5]}", file=sys.stderr)
        return 1
    return 0


def _git_blob_size(commit_ref: str, rel_path: str) -> int | None:
    try:
        out = subprocess.check_output(
            ["git", "cat-file", "-s", f"{commit_ref}:{rel_path}"],
            cwd=str(INDEX_X_ROOT),
            stderr=subprocess.DEVNULL,
        )
        return int(out.strip())
    except Exception:
        return None


def _git_blob_sizes(commit_ref: str, prefix: str = "EPUB") -> dict[str, int] | None:
    try:
        out = subprocess.check_output(
            ["git", "ls-tree", "-r", "-l", "-z", commit_ref, "--", prefix],
            cwd=str(INDEX_X_ROOT),
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        return None
    sizes: dict[str, int] = {}
    for entry in out.split(b"\0"):
        if not entry or b"\t" not in entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        parts = meta.split()
        if len(parts) < 4 or parts[3] == b"-":
            continue
        try:
            sizes[raw_path.decode("utf-8", "replace")] = int(parts[3])
        except ValueError:
            continue
    return sizes


def cmd_benchmark(args: argparse.Namespace) -> int:
    rc_venv = _maybe_reexec_venv(require_imagecodecs=False)
    if rc_venv is not None:
        return rc_venv

    from PIL import Image

    epub_idx = _epub_jpg_index()
    rendered_idx, rendered_psds = _rendered_indexes()
    staged_idx = _staged_lossless_index()
    baseline_sizes = _git_blob_sizes(args.baseline_commit) if args.baseline_commit else None

    if args.from_commit:
        candidates = _images_from_commit(args.from_commit)
    elif args.series or args.vol or args.images:
        known = sorted(set(rendered_idx.keys()) & set(epub_idx.keys()))
        seen: set[str] = set()
        candidates = []
        if args.series:
            ser = args.series.upper()
            for nm in known:
                if infer_series_from_img(nm) == ser and nm not in seen:
                    seen.add(nm)
                    candidates.append(nm)
        if args.vol:
            vols = {v.lower() for v in args.vol}
            for nm in known:
                if _infer_vol(nm).lower() in vols and nm not in seen:
                    seen.add(nm)
                    candidates.append(nm)
        for raw in args.images:
            nm = _norm_img_name(raw)
            if nm not in seen:
                seen.add(nm)
                candidates.append(nm)
    else:
        candidates = sorted(set(rendered_idx.keys()) & set(epub_idx.keys()))

    encode_report_map: dict[str, dict[str, Any]] = {}
    if args.encode_report:
        er_p = Path(args.encode_report)
        if er_p.is_file():
            er_data = json.loads(er_p.read_text(encoding="utf-8"))
            for r in er_data.get("results", []):
                encode_report_map[Path(r["out_path"]).name] = r

    rows: list[dict[str, Any]] = []
    missing_new: list[str] = []
    missing_epub: list[str] = []

    for nm in candidates:
        new_p = rendered_idx.get(nm)
        old_p = epub_idx.get(nm)
        if not new_p or not new_p.is_file():
            missing_new.append(nm)
            continue
        if not old_p or not old_p.is_file():
            missing_epub.append(nm)
            continue
        with Image.open(old_p) as im_old:
            old_mode = im_old.mode
            old_dim = im_old.size
        with Image.open(new_p) as im_new:
            new_mode = im_new.mode
            new_dim = im_new.size
        rel_epub = old_p.relative_to(INDEX_X_ROOT).as_posix()
        if not args.baseline_commit:
            base_bytes = None
        elif baseline_sizes is not None:
            base_bytes = baseline_sizes.get(rel_epub)
        else:
            base_bytes = _git_blob_size(args.baseline_commit, rel_epub)
        er_item = encode_report_map.get(nm, {})
        ref_src = staged_idx.get(nm) or rendered_psds.get(nm)
        if ref_src is None and args.measure_old_ssim2:
            ref_src = resolve_psd(nm)
        rows.append({
            "img_name": nm,
            "series": infer_series_from_img(nm),
            "role": _classify_role(nm),
            "old_mode": old_mode,
            "new_mode": new_mode,
            "old_dim": list(old_dim),
            "new_dim": list(new_dim),
            "dim_match": old_dim == new_dim,
            "old_bytes": old_p.stat().st_size,
            "new_bytes": new_p.stat().st_size,
            "baseline_bytes": base_bytes,
            "png_path": str(ref_src) if ref_src else None,
            "old_path": str(old_p),
            "new_path": str(new_p),
            "new_ssim2": er_item.get("ssimulacra2"),
            "old_ssim2": None,
            "param_value": er_item.get("param_value"),
        })

    if args.measure_old_ssim2 and rows:
        def _measure_pair(row: dict[str, Any]) -> None:
            png_s = row.get("png_path")
            if not png_s:
                return
            png_p = Path(png_s)
            if not png_p.is_file():
                return
            if row.get("dim_match"):
                row["old_ssim2"] = round(measure_ssimulacra2(png_p, Path(row["old_path"])), 3)
            if row["new_ssim2"] is None:
                row["new_ssim2"] = round(measure_ssimulacra2(png_p, Path(row["new_path"])), 3)

        workers = args.workers or min(8, len(rows), max(2, os.cpu_count() or 4))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(_measure_pair, rows))

    if not rows:
        print("ERROR: 没有可对比的图片。", file=sys.stderr)
        return 2

    old_sum = sum(r["old_bytes"] for r in rows)
    new_sum = sum(r["new_bytes"] for r in rows)
    save_bytes = old_sum - new_sum
    save_pct = (save_bytes / old_sum * 100.0) if old_sum else 0.0

    print(f"=== Benchmark Summary ({len(rows)} images) ===")
    print(f"  EPUB current : {old_sum / (1024 * 1024):.2f} MB ({old_sum:,} B)")
    print(f"  New pipeline : {new_sum / (1024 * 1024):.2f} MB ({new_sum:,} B)")
    print(f"  Saved vs EPUB: {save_bytes / (1024 * 1024):.2f} MB ({save_pct:.2f}%)")

    same_dim_rows = [r for r in rows if r["dim_match"]]
    if len(same_dim_rows) < len(rows):
        sd_old = sum(r["old_bytes"] for r in same_dim_rows)
        sd_new = sum(r["new_bytes"] for r in same_dim_rows)
        sd_save = sd_old - sd_new
        sd_pct = (sd_save / sd_old * 100.0) if sd_old else 0.0
        print(
            f"  Same-dim only ({len(same_dim_rows)}/{len(rows)} imgs): "
            f"{sd_old / (1024 * 1024):.2f} MB -> {sd_new / (1024 * 1024):.2f} MB | "
            f"saved {sd_save / (1024 * 1024):.2f} MB ({sd_pct:.2f}%)"
        )
        diff_rows = [r for r in rows if not r["dim_match"]]
        print(f"  Dim-mismatch ({len(diff_rows)} imgs): old={sum(r['old_bytes'] for r in diff_rows)/1024/1024:.2f} MB -> new={sum(r['new_bytes'] for r in diff_rows)/1024/1024:.2f} MB")
        for dr in diff_rows[:10]:
            print(f"    * {dr['img_name']}: {tuple(dr['old_dim'])} -> {tuple(dr['new_dim'])}")

    base_rows = [r for r in rows if r["baseline_bytes"] is not None]
    if base_rows:
        base_sum = sum(int(r["baseline_bytes"]) for r in base_rows)
        vs_base = new_sum - base_sum
        vs_base_pct = (vs_base / base_sum * 100.0) if base_sum else 0.0
        print(
            f"  Baseline ({args.baseline_commit}, {len(base_rows)} imgs): "
            f"{base_sum / (1024 * 1024):.2f} MB | New vs Baseline: {vs_base / (1024 * 1024):+.2f} MB ({vs_base_pct:+.2f}%)"
        )

    def _print_group(title: str, key_fn: Any) -> None:
        buckets: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            buckets.setdefault(key_fn(r), []).append(r)
        print(f"\n--- By {title} ---")
        for k in sorted(buckets):
            items = buckets[k]
            o_s = sum(x["old_bytes"] for x in items)
            n_s = sum(x["new_bytes"] for x in items)
            pct = ((o_s - n_s) / o_s * 100.0) if o_s else 0.0
            print(f"  {k:<14} n={len(items):>3} | old={o_s/1024/1024:6.2f} MB -> new={n_s/1024/1024:6.2f} MB | saved={(o_s-n_s)/1024/1024:6.2f} MB ({pct:5.2f}%)")

    _print_group("Series", lambda r: r["series"])
    _print_group("Mode", lambda r: r["old_mode"])
    _print_group("Role", lambda r: r["role"])

    old_scores = [r["old_ssim2"] for r in rows if r["old_ssim2"] is not None]
    new_scores = [r["new_ssim2"] for r in rows if r["new_ssim2"] is not None]
    if old_scores or new_scores:
        print("\n--- Perceptual Quality (SSIMULACRA2) ---")
        for label, vals in (("EPUB old", old_scores), ("New pipe", new_scores)):
            if not vals:
                continue
            sv = sorted(vals)
            p5 = sv[max(0, int(len(sv) * 0.05))]
            print(
                f"  {label}: n={len(sv)}, mean={statistics.mean(sv):.2f}, "
                f"median={statistics.median(sv):.2f}, p5={p5:.2f}, min={sv[0]:.2f}, max={sv[-1]:.2f}"
            )

    rows_by_save = sorted(rows, key=lambda r: r["old_bytes"] - r["new_bytes"], reverse=True)
    print("\n--- Top 5 Saved ---")
    for r in rows_by_save[:5]:
        d = r["old_bytes"] - r["new_bytes"]
        print(f"  {r['img_name']}: {r['old_bytes']/1024:.1f} KB -> {r['new_bytes']/1024:.1f} KB (-{d/r['old_bytes']*100:.1f}%)")
    enlarged = [r for r in rows if r["new_bytes"] > r["old_bytes"]]
    if enlarged:
        print(f"\n--- Enlarged Images ({len(enlarged)}) ---")
        for r in enlarged[:10]:
            print(f"  {r['img_name']}: {r['old_bytes']/1024:.1f} KB -> {r['new_bytes']/1024:.1f} KB (+{(r['new_bytes']-r['old_bytes'])/1024:.1f} KB)")

    if missing_new or missing_epub:
        print(f"\nMissing counts: new={len(missing_new)}, epub={len(missing_epub)}")

    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(
            json.dumps(
                {
                    "count": len(rows),
                    "old_bytes": old_sum,
                    "new_bytes": new_sum,
                    "saved_bytes": save_bytes,
                    "saved_pct": round(save_pct, 4),
                    "missing_new": missing_new,
                    "missing_epub": missing_epub,
                    "rows": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nBenchmark report written: {rp}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Open-source JPEG compression & benchmark CLI for index-X/typeset")
    sub = p.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("check-env", help="Probe optional imagecodecs & ssimulacra2 availability (read-only)")
    pc.add_argument("--json", action="store_true", help="Emit JSON report")

    pe = sub.add_parser("encode", help="Encode PSD composite / lossless TIFF / PNG directly to optimized JPEG")
    pe.add_argument("images", nargs="*", help="Target image filename(s) or stem(s)")
    pe.add_argument("--vol", nargs="+", help="Encode images in volume ID(s)")
    pe.add_argument("--series", help="Encode images in a series (e.g. S1)")
    pe.add_argument("--from-psd", action="store_true", help="Read source PSDs directly from external PSD_ROOT")
    pe.add_argument("--all-rendered-psd", action="store_true", help="Encode all PSDs under .cache/typeset/batch_out/")
    pe.add_argument("--all-epub-psd", action="store_true", help="Encode all EPUB images matching external PSD_ROOT")
    pe.add_argument("--all-staged", action="store_true", help="Encode all intermediate files under .cache/typeset/staging_lossless/")
    pe.add_argument("--from-commit", help="Select image filenames touched by a git commit")
    pe.add_argument("--input", help="Explicit lossless PSD/TIFF/PNG input path")
    pe.add_argument("--output", help="Explicit output JPG path (used with --input)")
    pe.add_argument("--encoder", choices=("jpegli", "mozjpeg", "cjpegli"))
    pe.add_argument("--mode", choices=("ssimulacra2", "distance", "quality"))
    pe.add_argument("--target-ssim2", type=float)
    pe.add_argument("--distance", type=float)
    pe.add_argument("--quality", type=int)
    pe.add_argument("--subsampling", choices=("444", "422", "420"))
    pe.add_argument("--baseline", action="store_true", help="Use baseline sequential JPEG instead of progressive")
    pe.add_argument("--no-icc", action="store_true", help="Do not embed ICC profile")
    pe.add_argument("--measure-score", action="store_true", help="Also compute SSIMULACRA2 in distance/quality mode")
    pe.add_argument("--skip-existing", action="store_true", help="Skip images whose batch_out JPG is newer than lossless source")
    pe.add_argument("--workers", type=int, default=None, help="Concurrent worker count")
    pe.add_argument("--report", help="Write JSON encode report to path")

    pb = sub.add_parser("benchmark", help="Compare batch_out/ new-pipeline JPGs against EPUB/")
    pb.add_argument("images", nargs="*", help="Target image filename(s)")
    pb.add_argument("--vol", nargs="+", help="Filter by volume ID(s)")
    pb.add_argument("--series", help="Filter by series (e.g. S1)")
    pb.add_argument("--from-commit", help="Select images touched by a git commit")
    pb.add_argument("--baseline-commit", help="Optional git ref for historical size comparison (e.g. 4fea0b47~1)")
    pb.add_argument("--encode-report", help="Optional JSON report from `encode --report`")
    pb.add_argument("--measure-old-ssim2", action="store_true", help="Measure SSIMULACRA2 of EPUB old JPGs vs lossless source")
    pb.add_argument("--workers", type=int, default=None)
    pb.add_argument("--report", help="Write JSON benchmark report to path")
    return p


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    if args.cmd == "check-env":
        return cmd_check_env(args)
    if args.cmd == "encode":
        return cmd_encode(args)
    if args.cmd == "benchmark":
        return cmd_benchmark(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
