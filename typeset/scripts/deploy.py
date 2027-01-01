"""Deploy rendered typeset illustrations to EPUB/ (guarded by tools/edit_safety.py) and sync mapping/gates."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any
from PIL import Image

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from config import (  # noqa: E402
    DATA_DIR,
    EPUB_DIR,
    INDEX_X_ROOT,
    INDEX_X_RULINGS,
    INDEX_X_TOOLS,
    JP_CACHE_DIR,
    MAPPING_DOC,
    MAPPING_TSV,
    OUT_ROOT,
    PSD_ROOT,
)
from lib.jpg_compress import find_stale_staging_png  # noqa: E402
from lib.psd_locate import PSD_OVERRIDE, resolve_onedrive_psd, resolve_psd  # noqa: E402

if str(INDEX_X_TOOLS) not in sys.path:
    sys.path.insert(0, str(INDEX_X_TOOLS))
import check_illustration_mapping as cim  # noqa: E402
import illustration_hosts as hosts  # noqa: E402
import edit_safety  # noqa: E402
from epub_ids import book_id  # noqa: E402


_SECTION_HEADER_RE = re.compile(r"^##\s+")
_RUBY_VOL_PREFIX_RE = re.compile(r"^(S6_\d{2}\.\d{2}\.\d{2}|S\d+(?:_\d+){0,2})[-_]")
_VALID_RETYPESET_COLS = ("无需重嵌", "待重新嵌字", "同图它处待重嵌", "已无中文图", "无中文对照")


def _configure_stdio() -> None:
    """Ensure UTF-8 console output on Windows."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def infer_vol_from_name(img_name: str) -> str:
    """Extract canonical work ID (`S1_16`, `S5_01_03`, `S6_24.06.07`) from image filename."""
    stem = Path(img_name).name
    if stem.lower().startswith("s6."):
        stem = "S6_" + stem[3:]
    m = _RUBY_VOL_PREFIX_RE.match(stem)
    if m:
        return m.group(1)
    return stem.split("-")[0]


def infer_series_from_vol(vol: str) -> str:
    """Extract series ID (`S1`..`S6`) from work ID."""
    return vol.split("_")[0]


def _image_size(path: Path) -> tuple[int, int]:
    """Read image dimensions while closing real Pillow handles and accepting simple test mocks."""
    im = Image.open(path)
    if hasattr(im, "__enter__"):
        with im as opened:
            return opened.size
    return im.size


def _index_out_root() -> tuple[dict[str, Path], dict[str, Path]]:
    jpgs: dict[str, Path] = {}
    psds: dict[str, Path] = {}
    if not OUT_ROOT.is_dir():
        return jpgs, psds
    stack = [OUT_ROOT]
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for entry in it:
                if entry.is_dir(follow_symlinks=False):
                    stack.append(Path(entry.path))
                elif entry.is_file():
                    lower = entry.name.lower()
                    if lower.endswith(".jpg"):
                        jpgs.setdefault(entry.name, Path(entry.path))
                    elif lower.endswith(".psd"):
                        psds.setdefault(entry.name, Path(entry.path))
    return jpgs, psds


def find_rendered_jpg(img_name: str, *, index: dict[str, Path] | None = None) -> Path | None:
    """Locate rendered .jpg in local batch_out/ by series or recursive lookup."""
    if index is not None:
        return index.get(img_name)
    vol = infer_vol_from_name(img_name)
    series = infer_series_from_vol(vol)
    direct = OUT_ROOT / series / img_name
    if direct.is_file():
        return direct
    for p in OUT_ROOT.rglob(img_name):
        if p.is_file():
            return p
    return None


def find_rendered_psd(img_name: str) -> Path | None:
    """Locate rendered .psd in local batch_out/ matching image stem."""
    vol = infer_vol_from_name(img_name)
    series = infer_series_from_vol(vol)
    stem_psd = f"{Path(img_name).stem}.psd"
    direct = OUT_ROOT / series / stem_psd
    if direct.is_file():
        return direct
    for p in OUT_ROOT.rglob(stem_psd):
        if p.is_file():
            return p
    return None


def _extract_nav_titles(cn_vol_dir: Path | None) -> list[str]:
    """Read chapter/TOC labels from nav.xhtml or toc.ncx inside EPUB book directory."""
    if not cn_vol_dir or not cn_vol_dir.is_dir():
        return []
    nav_candidates = list(cn_vol_dir.rglob("nav.xhtml")) or list(cn_vol_dir.rglob("toc.ncx"))
    if not nav_candidates:
        return []
    nav = nav_candidates[0]
    txt = nav.read_text("utf-8-sig", errors="replace")
    rx = r"<a[^>]*>(.*?)</a>" if nav.suffix == ".xhtml" else r"<text>(.*?)</text>"
    out: list[str] = []
    for m in re.finditer(rx, txt, re.S):
        label = re.sub(r"<[^>]+>", " ", m.group(1))
        label = re.sub(r"\s+", " ", label).strip()
        if label:
            out.append(label)
    return out


def _read_raw_xhtml_lines(xdir: Path | None, fname: str, line_spec: str) -> list[dict[str, Any]]:
    """Read verbatim raw XML lines (preserving <ruby>/<rt>) for line or line range."""
    if not xdir or fname in ("", "—", "-") or line_spec in ("", "—", "-"):
        return []
    xpath = xdir / fname
    if not xpath.is_file():
        return []
    span = cim.parse_line_spec(line_spec)
    if not span:
        return []
    raw_lines = xpath.read_text("utf-8-sig", errors="replace").splitlines()
    res: list[dict[str, Any]] = []
    for ln in range(span[0], min(span[1], len(raw_lines)) + 1):
        raw = raw_lines[ln - 1]
        plain = re.sub(r"<(?:rt|rp)\b[^>]*>.*?</(?:rt|rp)\s*>", "", raw, flags=re.S | re.I)
        plain = re.sub(r"<[^>]+>", "", plain).strip()
        res.append({"line": ln, "raw_xml": raw.strip(), "plain": plain})
    return res


def _rank_jp_images(jp_imgs: list[Path], clean_img: Path | None) -> list[dict[str, Any]]:
    """List JP reference images, optionally ranked by visual L1 similarity to a clean base image."""
    if not jp_imgs:
        return []
    if clean_img is None or not clean_img.is_file():
        return [{"name": p.name, "path": str(p), "score": None} for p in jp_imgs]

    from PIL import ImageChops

    with Image.open(clean_img) as ref_im:
        if ref_im.format == "JPEG":
            ref_im.draft("RGB", (128, 128))
        ref = ref_im.convert("RGB").resize((64, 64))
    scored: list[tuple[int, Path]] = []
    for p in jp_imgs:
        try:
            with Image.open(p) as cand_im:
                if cand_im.format == "JPEG":
                    cand_im.draft("RGB", (128, 128))
                cand = cand_im.convert("RGB").resize((64, 64))
            diff = sum(ImageChops.difference(ref, cand).tobytes())
            scored.append((diff, p))
        except Exception:
            scored.append((10**12, p))
    scored.sort(key=lambda t: t[0])
    return [{"name": p.name, "path": str(p), "l1_64x64": s} for s, p in scored]


def _classify_role(name: str) -> str:
    nl = name.lower()
    if "deputy_cover" in nl:
        return "Deputy_cover"
    if "contents" in nl:
        return "Contents"
    if "phase" in nl:
        return "Phase"
    if "illustrations" in nl:
        return "Illustrations"
    return "Other"


def _find_donor_psds(vol: str, img_name: str | None) -> list[dict[str, Any]]:
    """Find same-series donor/reference PSDs prioritizing matching role and nearest volume."""
    series = infer_series_from_vol(vol)
    role = _classify_role(img_name) if img_name else None
    db_path = DATA_DIR / "all_epub_psds_db.json"
    cands: list[tuple[int, int, str, dict[str, Any]]] = []

    def _vol_num(v: str) -> int:
        m = re.search(r"_(\d+)", v)
        return int(m.group(1)) if m else 999

    target_vn = _vol_num(vol)
    if db_path.is_file():
        db = json.loads(db_path.read_text("utf-8"))
        for iname, info in db.items():
            if not iname.startswith(f"{series}_"):
                continue
            iv = infer_vol_from_name(iname)
            r_match = 0 if (role and _classify_role(iname) == role) else 1
            v_dist = 0 if iv == vol else (1 + abs(_vol_num(iv) - target_vn))
            layers_summary = [
                L["name"] for L in info.get("layers", [])
                if L.get("visible") and (L.get("is_text") or L.get("lsct") is not None)
            ][:12]
            cands.append((
                r_match,
                v_dist,
                iname,
                {
                    "img_name": iname,
                    "role": _classify_role(iname),
                    "psd": info.get("psd"),
                    "size": info.get("size"),
                    "sample_layers": layers_summary,
                },
            ))
    else:
        for p in sorted(PSD_ROOT.rglob(f"{series}_*.psd")):
            if "cover" in p.name.lower() and "deputy" not in p.name.lower():
                continue
            r_match = 0 if (role and _classify_role(p.name) == role) else 1
            v_dist = abs(_vol_num(infer_vol_from_name(p.name)) - target_vn)
            cands.append((r_match, v_dist, p.name, {"img_name": p.name, "role": _classify_role(p.name), "psd": str(p)}))

    cands.sort(key=lambda t: (t[0], t[1], t[2]))
    return [t[3] for t in cands[:8]]


def _extract_rulings_hints(texts: list[str]) -> list[str]:
    """Scan translation-name-rulings.md for keyword lines matching relevant terms if present."""
    if not INDEX_X_RULINGS.is_file():
        return []
    joined = "\n".join(texts)
    keywords = [
        kw for kw in (
            "Level", "超能力者", "大能力", "无能力", "风纪委员", "暗部",
            "ITEM", "SCHOOL", "BLOCK", "GROUP", "MEMBER", "克隆人", "检体",
            "魔导书", "魔法结社", "必要之恶", "学园都市", "蕾薇妮雅", "柏德蔚",
        )
        if kw in joined
    ]
    if not keywords:
        return []
    lines = INDEX_X_RULINGS.read_text("utf-8-sig", errors="replace").splitlines()
    hits: list[str] = []
    for ln in lines:
        if ln.startswith("|") and any(k in ln for k in keywords):
            hits.append(ln[:180])
            if len(hits) >= 12:
                break
    return hits


def cmd_status(args: argparse.Namespace) -> int:
    """List pending retypeset items from index-X mapping doc alongside local render status."""
    rows, retypeset_rows, errors = cim.read_doc(MAPPING_DOC)
    if errors:
        print("文档解析错误：", errors, file=sys.stderr)
        return 2

    vol_filter = args.vol
    filtered_ret = [r for r in retypeset_rows if not vol_filter or r["卷号"] == vol_filter]
    jpg_index, _psd_index = _index_out_root()
    ready_count = 0
    print(f"# index-X 重嵌任务对接状态（映射库：{MAPPING_DOC}）")
    print(f"- 全库第 5 节待重嵌总计：{len(retypeset_rows)} 张 | 过滤范围（{vol_filter or 'ALL'}）：{len(filtered_ret)} 张")
    print("")
    print("| 卷号 | 中文图片 | 优先级 | 类别 | 本地渲染状态 (`batch_out/`) | 锚点/问题摘要 |")
    print("| --- | --- | --- | --- | --- | --- |")
    for r in filtered_ret:
        img = r["中文图片"]
        rendered = find_rendered_jpg(img, index=jpg_index)
        if rendered:
            ready_count += 1
            st_str = f"已就绪 (`{rendered.relative_to(OUT_ROOT.parent)}`)"
        else:
            st_str = "待处理"
        prob = r["当前图上问题"][:75].replace("|", "\\|")
        print(f"| {r['卷号']} | {img} | {r['优先级']} | {r['类别']} | {st_str} | {prob} |")
    print(f"\n本地 `batch_out/` 已就绪（范围内）：{ready_count}/{len(filtered_ret)}")
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    """Fetch complete creative/typesetting context from main index-X repo for a volume/image."""
    vol = args.vol
    img_filter = args.img
    clean_path = Path(args.clean).resolve() if args.clean else None

    rows, retypeset_rows, errors = cim.read_doc(MAPPING_DOC)
    if errors:
        print("文档解析错误：", errors, file=sys.stderr)
        return 2

    cn_vol = cim.volume_dir(EPUB_DIR, vol)
    cn_xdir = cim.xhtml_dir(cn_vol) if cn_vol else None
    cn_idir = cim.image_dir(cn_vol) if cn_vol else None
    jp_vol = cim.volume_dir(JP_CACHE_DIR, vol)
    jp_xdir = cim.xhtml_dir(jp_vol) if jp_vol else None
    jp_idir = cim.image_dir(jp_vol) if jp_vol else None

    jp_imgs = sorted(jp_idir.glob("*.jpg")) + sorted(jp_idir.glob("*.png")) if jp_idir else []
    ranked_jp = _rank_jp_images(jp_imgs, clean_path)

    matched_s4 = [
        r for r in rows
        if r["卷号"] == vol and (not img_filter or r["中文图片"] == img_filter or r["日文图片"] == img_filter)
    ]
    matched_s5 = [
        r for r in retypeset_rows
        if r["卷号"] == vol and (not img_filter or r["中文图片"] == img_filter)
    ]

    enriched_s4: list[dict[str, Any]] = []
    all_text_snippets: list[str] = []
    for r in matched_s4:
        cn_xml = _read_raw_xhtml_lines(cn_xdir, r["中文正文文件"], r["中文行号"])
        jp_xml = _read_raw_xhtml_lines(jp_xdir, r["日文正文文件"], r["日文行号"])
        all_text_snippets.extend([r["中文正文原句"], r["中文图片文字"], r["日文正文原句"]])
        all_text_snippets.extend([x["raw_xml"] for x in cn_xml])
        enriched_s4.append({
            "doc_line": r["_doc_line"],
            "jp_img": r["日文图片"],
            "jp_img_text": r["日文图片文字"],
            "jp_file": r["日文正文文件"],
            "jp_line": r["日文行号"],
            "jp_text": r["日文正文原句"],
            "jp_raw_xml": jp_xml,
            "cn_img": r["中文图片"],
            "cn_img_text": r["中文图片文字"],
            "cn_file": r["中文正文文件"],
            "cn_line": r["中文行号"],
            "cn_text": r["中文正文原句"],
            "cn_raw_xml": cn_xml,
            "state": r["嵌字状态"],
            "note": r["备注"],
        })

    nav_titles = _extract_nav_titles(cn_vol)
    all_text_snippets.extend(nav_titles)
    donors = _find_donor_psds(vol, img_filter or (clean_path.name if clean_path else None))
    existing_psd = resolve_psd(img_filter) if img_filter else None

    payload = {
        "vol": vol,
        "img_filter": img_filter,
        "clean_image": str(clean_path) if clean_path else None,
        "cn_vol_dir": str(cn_vol) if cn_vol else None,
        "jp_vol_dir": str(jp_vol) if jp_vol else None,
        "existing_psd": str(existing_psd) if existing_psd else None,
        "nav_titles": nav_titles,
        "jp_images": ranked_jp,
        "section4_anchors": enriched_s4,
        "section5_issues": matched_s5,
        "donor_psds": donors,
        "rulings_hints": _extract_rulings_hints(all_text_snippets),
    }

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"# 作品上下文：{vol}" + (f" / {img_filter}" if img_filter else ""))
    print(f"- 中文书目录：{payload['cn_vol_dir'] or '（未入库 / 仅新书草稿）'}")
    print(f"- 日文书目录：{payload['jp_vol_dir'] or '（无日文工作源）'}")
    if existing_psd:
        print(f"- 现有对应 PSD：{existing_psd}")
    if clean_path:
        print(f"- 无字底图：{clean_path}")

    if ranked_jp:
        print("\n## 日文参考图（按相似度/文件名）")
        for item in ranked_jp[:5]:
            extra = f" (64x64_L1={item['l1_64x64']})" if "l1_64x64" in item else ""
            print(f"- `{item['name']}`{extra} -> {item['path']}")

    if nav_titles:
        print(f"\n## 中文目录章节标题（nav/ncx 共 {len(nav_titles)} 项）")
        for t in nav_titles[:24]:
            print(f"- {t}")

    if matched_s5:
        print("\n## 第五节待重嵌问题清单")
        for s5 in matched_s5:
            print(f"- [{s5['优先级']}] `{s5['中文图片']}` ({s5['类别']})")
            print(f"  - 问题：{s5['当前图上问题']}")
            print(f"  - 建议：{s5['建议修改／参考文本']}")

    if enriched_s4:
        print(f"\n## 第四节正文映射与原文 XML（共 {len(enriched_s4)} 条，保留 `<ruby>` 注音）")
        for a in enriched_s4:
            print(f"- **L{a['doc_line']}** `[{a['state']}]` `{a['jp_img']}` ↔ `{a['cn_img']}`")
            print(f"  - 日图文字：{a['jp_img_text']}")
            print(f"  - 中图现字：{a['cn_img_text']}")
            print(f"  - 中文锚点 `{a['cn_file']}:{a['cn_line']}`：{a['cn_text']}")
            for x in a["cn_raw_xml"]:
                print(f"    - RAW XML L{x['line']}: `{x['raw_xml']}`")
            if a["note"]:
                print(f"  - 备注：{a['note']}")

    if donors:
        print("\n## 同系列参考/Donor PSD（可用于字体、特效与 Logo 克隆）")
        for d in donors:
            sz = d.get("size", "")
            print(f"- `{d['img_name']}` ({d['role']}, size={sz}) -> {d.get('psd')}")
            if d.get("sample_layers"):
                print(f"  - 图层样例：{d['sample_layers']}")

    if payload["rulings_hints"]:
        print("\n## 命中译名裁定提示")
        for h in payload["rulings_hints"]:
            print(f"- {h}")

    return 0


def _update_mapping_doc(
    deployed_items: list[tuple[str, str]],
    apply_write: bool,
    *,
    mapping_doc: Path | None = None,
    mapping_tsv: Path | None = None,
    changed_images: set[str] | None = None,
) -> tuple[bool, list[str]]:
    """Update mapping status (TSV or legacy single-MD) and Section 5/6 counts cleanly for deployed images."""
    doc_path = mapping_doc or MAPPING_DOC
    tsv_path = mapping_tsv if mapping_tsv is not None else cim.resolve_tsv_path(doc_path)
    use_tsv = tsv_path is not None and tsv_path.is_file()

    lines = doc_path.read_text("utf-8-sig").splitlines()
    target_keys = {(vol, img) for vol, img in deployed_items}
    changed_notes: list[str] = []

    tsv_rows: list[dict[str, str]] = []
    s4_rows_data: list[list[str]] = []
    if use_tsv:
        tsv_rows, tsv_errs = cim.read_tsv_rows(tsv_path)
        if tsv_errs:
            return False, tsv_errs
        for row in tsv_rows:
            vol, cn_img, state = row["卷号"], row["中文图片"], row["嵌字状态"]
            if (vol, cn_img) in target_keys and cn_img in (changed_images or set()):
                if row[hosts.COLUMN] != hosts.PENDING:
                    row[hosts.COLUMN] = hosts.PENDING
                    changed_notes.append(f"TSV {vol}/{cn_img} 重核文字层：workflow.py hosts --scan --img {cn_img}")
            if (vol, cn_img) in target_keys and state in ("待重新嵌字", "同图它处待重嵌"):
                changed_notes.append(f"TSV {vol}/{cn_img}: {state} -> 无需重嵌")
                row["嵌字状态"] = "无需重嵌"
            s4_rows_data.append([row[col] for col in cim.COLUMNS])

    section = None
    out_lines: list[str] = []
    s5_remaining: list[tuple[str, str, str]] = []

    for line in lines:
        if line.startswith(("## 4.", "## 四、")):
            section = 4
            out_lines.append(line)
            continue
        if line.startswith(("## 5.", "## 五、")):
            section = 5
            out_lines.append(line)
            continue
        if line.startswith(("## 6.", "## 六、")):
            section = 6
            out_lines.append(line)
            continue
        if line.startswith(("## 7.", "## 七、")):
            section = 7
            out_lines.append(line)
            continue

        if not use_tsv and section == 4 and line.startswith("|") and not line.startswith("| 卷号") and not line.startswith("| ---"):
            cells = cim._split_md_row(line)
            if len(cells) in (len(cim.LEGACY_COLUMNS), len(cim.COLUMNS)):
                vol, cn_img, state = cells[0], cells[6], cells[11]
                if (vol, cn_img) in target_keys and state in ("待重新嵌字", "同图它处待重嵌"):
                    parts = line.split("|")
                    if len(parts) >= 14:
                        parts[12] = " 无需重嵌 "
                        line = "|".join(parts)
                        changed_notes.append(f"S4 {vol}/{cn_img}: {state} -> 无需重嵌")
                        cells[11] = "无需重嵌"
                s4_rows_data.append(cells)
        elif section == 5 and line.startswith("|") and not line.startswith("| 卷号") and not line.startswith("| ---"):
            cells = cim._split_md_row(line)
            if len(cells) == len(cim.RETYPESET_COLUMNS):
                vol, cn_img, prio = cells[0], cells[1], cells[2]
                if (vol, cn_img) in target_keys:
                    changed_notes.append(f"S5 DROP {vol}/{cn_img}: {cells[3]}")
                    continue
                s5_remaining.append((vol, cn_img, prio))

        out_lines.append(line)

    state_counts = Counter(c[11] for c in s4_rows_data)
    ret_by_vol: Counter[str] = Counter()
    prio_by_img: dict[tuple[str, str], str] = {}
    for vol, img, prio in s5_remaining:
        key = (vol, img)
        if key not in prio_by_img:
            prio_by_img[key] = prio
            ret_by_vol[vol] += 1
    total_retypeset = len(prio_by_img)
    prio_counts = Counter(prio_by_img.values())

    final_lines: list[str] = []
    sec = 0
    for line in out_lines:
        if line.startswith(("## 5.", "## 五、")):
            sec = 5
        elif line.startswith(("## 6.", "## 六、")):
            sec = 6
        elif line.startswith(("## 7.", "## 七、")):
            sec = 7

        if "**需要重新嵌字的图片清单**（共 **" in line:
            line = re.sub(
                r"(\*\*需要重新嵌字的图片清单\*\*（共 \*\*)\d+( 张\*\*）)",
                rf"\g<1>{total_retypeset}\g<2>",
                line,
            )
        elif sec == 5 and line.startswith("现行中文彩图有 **") and "待重新嵌字" in line:
            if total_retypeset > 0:
                parts_desc = [
                    f"**{label} {prio_counts[label]} 张**"
                    for label in ("高", "中", "低")
                    if prio_counts[label] > 0
                ]
                detail = f"（{'、'.join(parts_desc)}）" if parts_desc else ""
                line = f"现行中文彩图有 **{total_retypeset} 张**待重新嵌字{detail}。"
            else:
                line = "现行中文彩图有 **0 张**待重新嵌字。"
        elif line.startswith("- 嵌字状态分布："):
            line = (
                f"- 嵌字状态分布：`无需重嵌` {state_counts['无需重嵌']} 条、"
                f"`待重新嵌字` {state_counts['待重新嵌字']} 条、"
                f"`同图它处待重嵌` {state_counts['同图它处待重嵌']} 条、"
                f"`已无中文图` {state_counts['已无中文图']} 条、"
                f"`无中文对照` {state_counts['无中文对照']} 条。"
            )
        elif "第五节列出待重新嵌字图片 **" in line:
            line = re.sub(
                r"(第五节列出待重新嵌字图片 \*\*)\d+( 张\*\*)",
                rf"\g<1>{total_retypeset}\g<2>",
                line,
            )
        elif sec == 6 and line.startswith("|") and not line.startswith("| 卷号") and not line.startswith("| ---"):
            parts = line.split("|")
            if len(parts) >= 7:
                vol = parts[1].strip()
                new_cnt = ret_by_vol.get(vol, 0)
                parts[5] = f" {new_cnt} "
                line = "|".join(parts)

        final_lines.append(line)

    if not changed_notes:
        return True, ["(mapping doc/tsv has no matching 待重新嵌字/S5 rows for target images)"]

    if apply_write:
        if use_tsv and tsv_path is not None:
            cim.write_tsv_rows(tsv_path, tsv_rows)
        doc_path.write_text("\n".join(final_lines) + "\n", encoding="utf-8", newline="\n")
    return True, changed_notes


def cmd_deploy(args: argparse.Namespace) -> int:
    """Preview or apply deployment of rendered JPGs (and optional PSD/mapping updates) into index-X."""
    mode_tag = "APPLY" if args.apply else "DRY-RUN"
    print(f"=== deploy ({mode_tag}) | items={len(args.images)} ===")

    deployed_keys: list[tuple[str, str]] = []
    plan_ops: list[tuple[Path, Path, str]] = []

    for img_name in args.images:
        src_jpg = find_rendered_jpg(img_name)
        stale_png = find_stale_staging_png(img_name, src_jpg)
        if stale_png is not None:
            print(
                f"ERROR: 检测到 {img_name} 已有更新的无损中间图但尚未编码最终 JPG：{stale_png}\n"
                f"请先运行：`./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode {img_name}`",
                file=sys.stderr,
            )
            return 2
        if not src_jpg:
            print(f"ERROR: 未在 {OUT_ROOT} 找到已渲染 JPG：{img_name}", file=sys.stderr)
            return 2

        vol = infer_vol_from_name(img_name)
        if args.out_dir:
            dst_dir = Path(args.out_dir)
        else:
            cn_vol = cim.volume_dir(EPUB_DIR, vol)
            if not cn_vol:
                print(f"ERROR: 未在 {EPUB_DIR} 找到中文书目录（作品号 {vol}）；新卷导入请传 --out-dir", file=sys.stderr)
                return 2
            dst_dir = cim.image_dir(cn_vol) or (cn_vol / "OEBPS" / "Images")

        dst_jpg = dst_dir / img_name
        src_sz = _image_size(src_jpg)
        if dst_jpg.exists():
            old_sz = _image_size(dst_jpg)
            desc = f"UPDATE JPG ({old_sz[0]}x{old_sz[1]} -> {src_sz[0]}x{src_sz[1]}, {src_jpg.stat().st_size // 1024} KB)"
        else:
            desc = f"NEW JPG ({src_sz[0]}x{src_sz[1]}, {src_jpg.stat().st_size // 1024} KB)"
        plan_ops.append((src_jpg, dst_jpg, desc))
        deployed_keys.append((vol, img_name))

        if args.sync_psd:
            src_psd = find_rendered_psd(img_name)
            if src_psd:
                target_psd = resolve_onedrive_psd(img_name)
                if not target_psd:
                    cand_dir = next((d for d in PSD_ROOT.glob(f"【{vol}】*") if d.is_dir()), None)
                    target_psd = (cand_dir / f"{Path(img_name).stem}.psd") if cand_dir else None
                if target_psd:
                    plan_ops.append((src_psd, target_psd, "SYNC PSD (direct overwrite; OneDrive keeps version history, no *.bak.psd)"))

    for src, dst, desc in plan_ops:
        print(f"  [{mode_tag}] {desc}")
        print(f"    src: {src}")
        print(f"    dst: {dst}")
        if args.apply:
            if dst.suffix.lower() == ".psd":
                # 外部工程目录依托 OneDrive 线上版本历史留档，直接覆写，不生成 *.bak.psd
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            else:
                safe_dst = edit_safety.require_edit_target(dst, staging=bool(args.out_dir), epub_root=EPUB_DIR)
                safe_dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, safe_dst)

    if args.update_mapping:
        catalog = hosts.load_catalog()
        changed_images = {
            src.name for src, _, _ in plan_ops
            if src.suffix.lower() == ".jpg"
            and hosts.fingerprint(src) != catalog.get(src.name, {}).get("jpg")
        }
        ok, notes = _update_mapping_doc(deployed_keys, apply_write=args.apply, changed_images=changed_images)
        print(f"\n  [{mode_tag}] mapping preview ({MAPPING_TSV} + {MAPPING_DOC}):")
        for n in notes:
            print(f"    - {n}")
        if not ok:
            return 1

    if args.apply and not args.out_dir and not getattr(args, "no_gate", False):
        print("\n=== 运行 index-X 映射核对门禁 ===")
        res = subprocess.run(
            [sys.executable, str(INDEX_X_TOOLS / "check_illustration_mapping.py")],
            cwd=str(INDEX_X_ROOT),
            check=False,
        )
        if res.returncode != 0:
            print("ERROR: check_illustration_mapping.py 返回非零退出码！", file=sys.stderr)
            return res.returncode

    if not args.apply:
        print("\n提示：以上为 DRY-RUN 预览，未修改任何文件；确认后追加 `--apply` 执行写入。")
    return 0


def _only_books_for_work_ids(raw_books: str | None) -> str | None:
    if not raw_books:
        return None
    wanted = {w.strip().upper() for w in raw_books.split(",") if w.strip()}
    if not wanted or not EPUB_DIR.is_dir():
        return None
    keys: list[str] = []
    for d in sorted(EPUB_DIR.iterdir()):
        if not d.is_dir():
            continue
        wid = book_id(d.name)
        if wid and wid in wanted:
            keys.append(f"chinese-text/{d.name}")
    return ",".join(keys) if keys else None


def cmd_gate(args: argparse.Namespace) -> int:
    """Run unified index-X preflight gate (includes illustration mapping, diff scan and EPUB checks)."""
    raw_books = getattr(args, "book", None) or getattr(args, "books", None)
    only_books = _only_books_for_work_ids(raw_books)
    cmd = [
        sys.executable,
        str(INDEX_X_TOOLS / "publish_preflight.py"),
        "--source",
        str(EPUB_DIR),
        "--diff",
        args.diff,
    ]
    if only_books:
        cmd.extend(["--only-books", only_books])
    elif raw_books:
        # 找不到匹配书目录时回退 check_illustration_mapping --book，显式报出。
        fb = [
            sys.executable,
            str(INDEX_X_TOOLS / "check_illustration_mapping.py"),
            "--book",
            raw_books,
        ]
        print("RUN:", " ".join(fb))
        return subprocess.run(fb, cwd=str(INDEX_X_ROOT), check=False).returncode
    else:
        cmd.append("--from-git")
    print("RUN:", " ".join(cmd))
    return subprocess.run(cmd, cwd=str(INDEX_X_ROOT), check=False).returncode


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Deploy rendered illustrations to EPUB/, update mapping doc, and run index-X gates")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("status", help="Inspect Section 5 retypeset queue vs local batch_out/")
    p_st.add_argument("--vol", help="Filter by work ID (e.g. S1_16)")

    p_ctx = sub.add_parser("context", help="Fetch live EPUB XML, nav titles, JP refs, and donor PSDs")
    p_ctx.add_argument("--vol", required=True, help="Work ID (e.g. S1_18, S3_12)")
    p_ctx.add_argument("--img", help="Optional target CN or JP image filename")
    p_ctx.add_argument("--clean", help="Optional path to clean base image for visual JP ranking")
    p_ctx.add_argument("--json", action="store_true", help="Emit structured JSON output")

    p_dep = sub.add_parser("deploy", help="Deploy rendered JPGs (dry-run by default) to index-X")
    p_dep.add_argument("images", nargs="+", help="Image filenames (e.g. S1_16-Illustrations1.jpg)")
    p_dep.add_argument("--apply", action="store_true", help="Actually write files (default is dry-run)")
    p_dep.add_argument("--sync-psd", action="store_true", help="Also overwrite layered PSD in external PSD_ROOT (direct overwrite, no .bak.psd; relies on OneDrive version history)")
    p_dep.add_argument("--update-mapping", action="store_true", help="Update mapping status in illustration-text-mapping.tsv and S5/S6 counts in illustration-text-mapping.md")
    p_dep.add_argument("--no-gate", action="store_true", help="Skip built-in mapping check when running unified `workflow.py gate` immediately after")
    p_dep.add_argument("--out-dir", help="Explicit staging/materials dir (for brand-new volumes via volume-import)")

    p_gt = sub.add_parser("gate", help="Run unified index-X publish_preflight (--from-git / --diff) gate")
    p_gt.add_argument("--book", help="Comma-separated work IDs (e.g. S1_01)")
    p_gt.add_argument("--books", help="Alias for --book (deprecated)")
    p_gt.add_argument("--diff", default="HEAD", help="Git ref for --diff (default HEAD)")
    return p


def main() -> int:
    _configure_stdio()
    args = build_parser().parse_args()
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "context":
        return cmd_context(args)
    if args.cmd == "deploy":
        return cmd_deploy(args)
    if args.cmd == "gate":
        return cmd_gate(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
