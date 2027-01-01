"""Requirement 1 CLI: locate & patch existing PSD text layers without moving layout positions."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import (  # noqa: E402
    ACTIVE_PATCH_JSX,
    EPUB_DIR,
    INDEX_X_ROOT,
    INDEX_X_TOOLS,
    LAYOUTS_DIR,
    OUT_ROOT,
    PSD_ROOT,
    RENDER_REPORTS_DIR,
    STAGING_LOSSLESS_DIR,
    TYPESET_ROOT,
)
from lib.es3_literal import to_es3_literal as _to_es3_literal  # noqa: E402
from lib.layer_hosts import Source, hosts, identified_layers, select_source, target_advice  # noqa: E402
from lib.psd_binary import parse_psd_detailed  # noqa: E402
from lib.rules import JPG_EXPORT_DEFAULTS, UTF8_BOM  # noqa: E402


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _infer_series(img_name: str) -> str:
    stem = Path(img_name).name
    if stem.lower().startswith("s6."):
        return "S6"
    return stem.split("_")[0].upper()


def _load_layout_layers(img_name: str) -> tuple[str, dict[str, Any] | None]:
    series = _infer_series(img_name).lower()
    layout_file = LAYOUTS_DIR / f"{series}.json"
    if not layout_file.is_file():
        return str(layout_file), None
    data = json.loads(layout_file.read_text(encoding="utf-8"))
    images = data.get("images", data)
    return str(layout_file), images.get(img_name)


def _norm_nl(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _extract_layers_from_psd(psd_path: Path) -> list[dict[str, Any]]:
    parsed = parse_psd_detailed(psd_path)
    layers: list[dict[str, Any]] = []
    for ly, lid, flags in identified_layers(parsed):
        runs = ly.get("runs") or []
        eff_sz = next((r.get("eff_size") for r in runs if isinstance(r, dict) and r.get("eff_size")), None)
        raw_ori = str(ly.get("orientation") or "H").upper()
        ori = "vertical" if raw_ori.startswith("V") else "horizontal"
        layers.append({
            "index": ly["idx"],
            "lid": lid,
            "flags": flags,
            "name": ly.get("name", ""),
            "group": "/".join(ly.get("group_path") or []),
            "orient": ori,
            "bounds": ly.get("bounds") or [],
            "size": round(float(eff_sz), 1) if isinstance(eff_sz, (int, float)) else None,
            "fonts": ly.get("active_fonts") or [],
            "text": _norm_nl(ly.get("text") or ""),
        })
    return layers


def _image_name(value: str) -> str:
    if not value or re.search(r'[\\/:*?"<>|\[\]]', value):
        raise argparse.ArgumentTypeError("--img 只接受图片文件名，不能包含路径或通配符")
    # S6 work IDs themselves contain periods.
    return value if "." in value.partition("-")[2] else value + ".jpg"


def _project(name: str, catalog: dict, explicit: str | None = None) -> tuple[str, dict, Source | None]:
    """Use the registered spelling before locating files or computing output paths."""
    name = next((key for key in catalog if key.casefold() == name.casefold()), name)
    record = catalog.get(name, {})
    image = next(EPUB_DIR.glob(f"【{name.split('-')[0]}】*/OEBPS/Images/{name}"), None)
    source = select_source(name, image, record, explicit=Path(explicit).resolve() if explicit else None)
    return name, record, source


def cmd_locate(args: argparse.Namespace) -> int:
    img_name, record, source = _project(args.img, hosts.load_catalog(), args.psd)
    verified = source and source.matches(record)
    source_desc = ""
    layers: list[dict[str, Any]] = []

    if source:
        source_desc = f"PSD: {source.path}"
        layers = _extract_layers_from_psd(source.path)
    else:
        layout_file, entry = _load_layout_layers(img_name)
        if not entry:
            print(f"未找到 {img_name} 的源 PSD 或静态布局索引（PSD_ROOT={PSD_ROOT}，布局文件={layout_file}）。", file=sys.stderr)
            return 2
        source_desc = f"静态布局索引: {layout_file} (canvas={entry.get('ref_canvas')})"
        for idx, ly in enumerate(entry.get("layers", [])):
            layers.append({
                "index": idx,
                "name": ly.get("name", ""),
                "group": "/".join(ly.get("group") or []) if isinstance(ly.get("group"), list) else str(ly.get("group") or ""),
                "orient": ly.get("orient", ""),
                "bounds": ly.get("bounds", []),
                "size": ly.get("size"),
                "fonts": ly.get("fonts", []),
                "text": _norm_nl(ly.get("text") or ""),
            })

    filt = (args.text or "").strip()
    target = getattr(args, "new_text", None)
    if target is not None and not filt:
        print("--new-text 需用 --text 指定拟替换原文。", file=sys.stderr)
        return 2
    print(f"=== {img_name} | {source_desc} ===")
    if not verified:
        print("待核：当前工程或成图未经配对验证。静态布局不证明排版属性，请用 hosts --img 查登记版本。")
    matched = 0
    for ly in layers:
        if filt and filt not in ly["text"] and filt not in ly["name"]:
            continue
        matched += 1
        grp = f" [{ly['group']}]" if ly["group"] else ""
        sz = f" {ly['size']}px" if ly.get("size") else ""
        fnt = f" fonts={','.join(ly['fonts'][:2])}" if ly.get("fonts") else ""
        preview = ly["text"].replace("\n", "\\n")
        lid = ly.get("lid", "?")
        entry = record.get("layers", {}).get(lid) if verified else None
        reason = hosts.describe(entry[1]) if entry and entry[0] == ly["index"] else hosts.PENDING
        if not verified and ly.get("flags") not in (None, "?", "ok"):
            reason += f"（当前输入含{hosts.describe(ly['flags'])}）"
        print(f"  #{ly['index']:02d} {lid} [{reason}] ({ly['orient']}{sz}{fnt}) '{ly['name']}'{grp} bounds={ly['bounds']} :: {preview}")
        if target is not None and filt in ly["text"]:
            print(f"    替换前复核：{target_advice(ly['text'], ly['text'].replace(filt, target))}")
    if matched == 0:
        print("  （无匹配可见文本图层）")
    return 0


def _load_edits_spec(args: argparse.Namespace) -> list[dict[str, Any]]:
    edits: list[dict[str, Any]] = []
    if args.patch_json:
        raw = json.loads(Path(args.patch_json).read_text(encoding="utf-8-sig"))
        items = raw.get("edits", raw) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise ValueError("patch-json 须为列表或含 edits 列表的对象")
        for it in items:
            if not isinstance(it, dict) or "old" not in it or "new" not in it:
                raise ValueError(f"无效编辑项：{it!r}")
            edits.append({
                "old": str(it["old"]),
                "new": str(it["new"]),
                "layer": it.get("layer") or args.layer or "",
                "exact": bool(it.get("exact", False)),
                "fit_frame": bool(it.get("fit_frame", args.fit_frame)),
            })
    for pair in args.replace or []:
        edits.append({
            "old": str(pair[0]),
            "new": str(pair[1]),
            "layer": args.layer or "",
            "exact": bool(args.exact),
            "fit_frame": bool(args.fit_frame),
        })
    if not edits:
        raise ValueError("至少提供一组 --replace OLD NEW 或 --patch-json")
    return edits


def cmd_prepare(args: argparse.Namespace) -> int:
    img_name, record, source = _project(args.img, hosts.load_catalog(), args.psd)
    series = _infer_series(img_name)
    stem = Path(img_name).stem
    if source is None:
        print(f"找不到 {img_name} 对应的源 PSD（可通过 --psd 显式传入，或设置 INDEX_X_PSD_ROOT）。", file=sys.stderr)
        return 2
    if record and not source.matches(record):
        print("预检失败：工程与登记版本不符或缺少当前成图，请核对后指定对应 PSD。", file=sys.stderr)
        return 2
    psd_path = source.path
    out_psd = OUT_ROOT / series / f"{stem}.psd"
    if out_psd.exists() and out_psd.samefile(psd_path):
        print("预检失败：源 PSD 与输出是同一文件，请用 --psd 指定独立的输入副本。", file=sys.stderr)
        return 2

    edits = _load_edits_spec(args)
    layers = _extract_layers_from_psd(psd_path)

    # Pre-validate against real PSD text layers before handing off to Photoshop
    for ei, ed in enumerate(edits):
        old_norm = _norm_nl(ed["old"])
        layer_filter = (ed.get("layer") or "").strip()
        hits = []
        for ly in layers:
            if layer_filter and ly["name"].strip() != layer_filter:
                continue
            if ed["exact"]:
                ok = ly["text"] == old_norm
            else:
                ok = old_norm in ly["text"]
            if ok:
                hits.append(ly)
        if not hits:
            print(
                f"预检失败：编辑 #{ei + 1} 未在 {psd_path.name} 中命中任何可见文本层："
                f"old={ed['old']!r}, layer={layer_filter!r}",
                file=sys.stderr,
            )
            return 2
        if len(hits) > 1 and not layer_filter and not args.allow_multi:
            names = [f"#{h['index']} '{h['name']}'" for h in hits]
            print(
                f"预检歧义：编辑 #{ei + 1} 命中多个图层 ({', '.join(names)})，请补充 --layer 或 --allow-multi。",
                file=sys.stderr,
            )
            return 2
        print(f"  编辑 #{ei + 1}：{target_advice(ed['old'], ed['new'], fit_frame=ed['fit_frame'])}")

    out_lossless = (STAGING_LOSSLESS_DIR / series / f"{stem}.tif").as_posix()
    out_jpg = (OUT_ROOT / series / img_name).as_posix()
    report_path = (RENDER_REPORTS_DIR / f"{stem}.patch_report.txt").as_posix()
    export_mode = "ps_jpg" if args.legacy_ps_jpg else "psd_composite"
    ps_quality = int(args.ps_quality if args.ps_quality is not None else JPG_EXPORT_DEFAULTS.get("legacy_ps_quality", 10))

    payload = {
        "img_name": img_name,
        "out_stem": stem,
        "series": series,
        "psd_path": psd_path.as_posix(),
        "out_psd": out_psd.as_posix(),
        "out_lossless": out_lossless,
        "out_jpg": out_jpg,
        "export_mode": export_mode,
        "jpg_quality": ps_quality,
        "report_path": report_path,
        "fit_frame": bool(args.fit_frame),
        "pad_x": args.pad_x,
        "pad_y": args.pad_y,
        "edits": edits,
    }

    ACTIVE_PATCH_JSX.parent.mkdir(parents=True, exist_ok=True)
    header = "// Auto-generated by typeset/scripts/patch_text.py — DO NOT HAND EDIT\nvar TEXT_PATCH = "
    ACTIVE_PATCH_JSX.write_bytes(UTF8_BOM + (header + _to_es3_literal(payload) + ";\n").encode("utf-8"))

    patch_jsx = (TYPESET_ROOT / "patch_text.jsx").as_posix()
    print(f"Prepared patch : {ACTIVE_PATCH_JSX}")
    print(f"  source psd   : {psd_path}")
    print(f"  edits count  : {len(edits)}")
    print(f"  export_mode  : {export_mode}")
    print(f"  out_psd      : {out_psd}")
    print(f"  out_jpg      : {out_jpg}")
    print("\n1) Run via Photoshop ExtendScript:")
    print(f'$.evalFile(File("{patch_jsx}"));\nreturn "DONE";')
    if export_mode != "ps_jpg":
        print("\n2) Then encode final JPG directly from saved PSD composite:")
        print(f"./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode {img_name}")
    return 0


def cmd_sync_from_diff(args: argparse.Namespace) -> int:
    """Inspect main repo git diff against illustration-text-mapping.md and report impacted images."""
    if str(INDEX_X_TOOLS) not in sys.path:
        sys.path.insert(0, str(INDEX_X_TOOLS))
    cmd = [sys.executable, str(INDEX_X_TOOLS / "check_illustration_mapping.py"), "--diff", args.diff]
    res = subprocess.run(cmd, cwd=str(INDEX_X_ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.stdout:
        print(res.stdout.rstrip())
    if res.stderr:
        print(res.stderr.rstrip(), file=sys.stderr)

    # Parse impacted image filenames from output if any
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    imgs = sorted(set(re.findall(r"S\d+(?:_\d+(?:\.\d+)*)+-[\w.-]+\.jpg", combined)))
    if imgs:
        print("\n=== 待同步修嵌图片与源 PSD 状态 ===")
        catalog = hosts.load_catalog()
        for im in imgs:
            im, record, source = _project(im, catalog)
            st = f"已核对源 PSD: {source.path}" if source and source.matches(record) else "待核：缺源或源版本未匹配"
            print(f"  - {im} | {st} | 逐层查询：workflow.py hosts --img {im}")
    return res.returncode


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Requirement 1: locate and patch PSD text layers in-place")
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("locate", help="List visible text layers from source PSD or static layout index")
    pl.add_argument("--img", required=True, type=_image_name, help="Target image filename, e.g. S1_01-Illustrations1.jpg")
    pl.add_argument("--psd", help="Optional explicit PSD file path")
    pl.add_argument("--text", help="Optional substring filter on layer text or name")
    pl.add_argument("--new-text", help="Preview layout implications of replacing --text, without writing a patch")

    pp = sub.add_parser("prepare", help="Pre-validate text edits and generate .cache/typeset/active_patch.jsx")
    pp.add_argument("--img", required=True, type=_image_name, help="Target image filename")
    pp.add_argument("--psd", help="Optional explicit PSD file path")
    pp.add_argument("--replace", nargs=2, action="append", metavar=("OLD", "NEW"), help="Text replacement pair")
    pp.add_argument("--patch-json", help="Optional JSON file containing edits list [{old, new, layer?, exact?, fit_frame?}]")
    pp.add_argument("--layer", help="Optional exact layer name filter")
    pp.add_argument("--exact", action="store_true", help="Require exact full-layer text match for --replace")
    pp.add_argument("--allow-multi", action="store_true", help="Allow a rule to match multiple layers")
    pp.add_argument("--fit-frame", action="store_true", help="Resize enclosing SOLIDFILL vector frame after edit")
    pp.add_argument("--pad-x", type=float, default=None, help="Optional horizontal symmetric frame padding (px)")
    pp.add_argument("--pad-y", type=float, default=None, help="Optional vertical symmetric frame padding (px)")
    pp.add_argument("--legacy-ps-jpg", action="store_true", help="Export JPG directly via Photoshop JPEGSaveOptions instead of lossless PNG")
    pp.add_argument("--ps-quality", type=int, default=None, help="Photoshop JPEG quality (0-12) when --legacy-ps-jpg is set")

    ps = sub.add_parser("sync-from-diff", help="Inspect main repo diff via check_illustration_mapping.py --diff")
    ps.add_argument("--diff", default="HEAD", help="Git ref to diff against (default: HEAD)")
    return p


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    args = build_parser().parse_args(argv)
    if args.cmd == "locate":
        return cmd_locate(args)
    if args.cmd == "prepare":
        return cmd_prepare(args)
    if args.cmd == "sync-from-diff":
        return cmd_sync_from_diff(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
