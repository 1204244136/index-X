"""Scan existing layered illustrations or project their host requirements without a graphics app."""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from config import EPUB_DIR, INDEX_X_TOOLS, MAPPING_TSV
from lib.layer_hosts import hosts, scan_image

if str(INDEX_X_TOOLS) not in sys.path:
    sys.path.insert(0, str(INDEX_X_TOOLS))
import check_illustration_mapping as cim  # noqa: E402


def write_catalog(images: dict, path: Path) -> None:
    # One deterministic line per image, without source text, workstation paths or timestamps.
    lines = [json.dumps(name, ensure_ascii=False) + ":" +
             json.dumps(images[name], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
             for name in sorted(images)]
    text = '{"schema":1,"images":{\n' + ",\n".join(lines) + "\n}}\n"
    if not path.exists() or path.read_bytes() != text.encode("utf-8"):
        path.write_text(text, encoding="utf-8", newline="\n")


def inventory(book_dirs: list[Path]) -> dict[str, Path]:
    files = {}
    for book in [*sorted(EPUB_DIR.glob("【*】*")), *book_dirs]:
        if not book.is_dir() or not (book / "OEBPS/Images").is_dir():
            if book in book_dirs:
                raise ValueError(f"缺少书籍图片目录：{book}")
            continue
        for img in (book / "OEBPS/Images").iterdir():
            if img.suffix.lower() not in {".jpg", ".jpeg", ".png"} or not img.is_file():
                continue
            if img.name in files and files[img.name].resolve() != img.resolve():
                raise ValueError(f"重复成图：{img.name}，预发布仅指定新增卷")
            files[img.name] = img
    return files


def annotate(record: dict, lid: str, flag: str) -> None:
    if not lid.startswith("L") or lid not in record["layers"]:
        raise ValueError(f"不存在可复核的持久层号：{lid}")
    if flag not in (*hosts.MANUAL, "auto"):
        raise ValueError(f"未知人工判据：{flag}")
    data = record["layers"][lid]
    flags = [item for item in data[1].split("+") if item != "ok"]
    if flag == "auto":
        flags = [item for item in flags if item not in hosts.MANUAL]
    elif flag not in flags:
        flags.append(flag)
    data[1] = "+".join(flags) or "ok"


def parse_args(ap: argparse.ArgumentParser, argv: list[str] | None) -> argparse.Namespace:
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--scan", action="store_true", help="从已选成图和对应 PSD 重建逐层记录")
    mode.add_argument("--project", action="store_true", help="仅按已有逐层记录和成图指纹刷新映射列")
    ap.add_argument("--img", action="append", default=[], help="成图文件名，可重复")
    ap.add_argument("--all", action="store_true", help="显式选择全库")
    ap.add_argument("--book-dir", action="append", type=Path, default=[], help="追加预发布独立卷目录")
    ap.add_argument("--products", action="append", default=[], type=Path, help="已确认的 PSD/JPG 同名终稿目录，可重复")
    ap.add_argument("--psd-root", type=Path, help="外部工程根")
    ap.add_argument("--confirm-source", action="store_true", help="仅单图，已人工比对该工程与成图")
    ap.add_argument("--require", action="append", default=[], metavar="LID=FLAG",
                    help=f"单图复核，值取 {'/'.join(hosts.MANUAL)}；auto 只清除人工判据")
    ap.add_argument("--only", choices=(*hosts.REASONS, "ok", "?"), help="按判据筛选，? 表示待核")
    ap.add_argument("--apply", action="store_true", help="将重建结果写回逐层索引和 TSV，默认只读")
    args = ap.parse_args(argv)
    if args.all and args.img:
        ap.error("--all 与 --img 互斥")
    if args.apply and not ((args.scan or args.project) and (args.img or args.all)):
        ap.error("--apply 需 --scan 或 --project，并显式指定 --all 或 --img")
    if (args.require or args.confirm_source) and (not args.scan or len(args.img) != 1):
        ap.error("--require 和 --confirm-source 只用于 --scan --img 单张核验")
    if (args.products or args.psd_root) and not args.scan:
        ap.error("指定工程或终稿需 --scan")
    return args


def resolve_record(
    args: argparse.Namespace, name: str, image: Path | None, rows: list[dict],
    catalog: dict, sources: Counter,
) -> tuple[dict | None, str]:
    """None skips projection and preserves history. An empty record projects as pending."""
    previous = catalog.get(name, {})
    if image is None:
        if name in hosts.NO_IMAGE:
            return {}, ""
        sources["无成图，未重核"] += 1
        return None, f"{name} 待核，当前未选到成图，预发布卷请传 --book-dir" if args.img else ""
    if not args.scan:
        if previous and previous["jpg"] != hosts.fingerprint(image):
            return {}, ""
        return previous, ""

    try:
        record, source = scan_image(image, rows, previous, args.products, args.psd_root,
                                    confirmed=args.confirm_source)
    except (OSError, ValueError) as err:
        raise ValueError(f"{name} 读取失败：{err}") from err
    sources[source] += 1
    if record:
        for option in args.require:
            lid, _, flag = option.partition("=")
            annotate(record, lid, flag)
        catalog[name] = record
        return record, ""
    if args.require or (args.apply and previous and args.img):
        raise ValueError(f"{name} {source}，不覆盖已有证据")
    if previous and previous["jpg"] == hosts.fingerprint(image):
        return None, f"{name} {source}，保留原记录，未重核"
    return {}, ""


def report_image(args: argparse.Namespace, name: str, record: dict, rows: list[dict], counts: Counter) -> int:
    if args.img and record and not record["layers"]:
        print(f"{name} 未检出可见文字层，图上如有文字需人工核对")
    if not record and (args.img or args.only == "?") and name not in hosts.NO_IMAGE:
        print(f"{name} 待核，未取得对应版本的工程证据")
    for lid, (idx, flags) in record.get("layers", {}).items():
        reason = hosts.describe(flags)
        counts[reason] += 1
        if args.only and args.only not in flags.split("+"):
            continue
        if args.img or args.only:
            print(f"{name} {lid} #{idx} {reason}")

    changed = 0
    for row in rows:
        summary = hosts.project(row, {name: record})
        if summary != row.get(hosts.COLUMN):
            changed += 1
            row[hosts.COLUMN] = summary
        if args.img:
            ids = record.get("links", {}).get(hosts.row_key(row), [])
            print(f"  映射第 {row['_doc_line']} 行 {'/'.join(ids)} {summary}")
    return changed


def persist(args: argparse.Namespace, catalog: dict, rows: list[dict], changed: int) -> None:
    if not args.apply:
        return
    if args.scan:
        write_catalog(catalog, hosts.CATALOG)
    if changed:
        cim.write_tsv_rows(MAPPING_TSV, rows)


def run(args: argparse.Namespace) -> None:
    catalog = hosts.load_catalog()
    if args.apply and hosts.CATALOG.exists() and not catalog:
        raise ValueError("已有索引为空、损坏或版本不兼容，未覆盖")
    rows, errors = cim.read_tsv_rows(MAPPING_TSV)
    if errors:
        raise ValueError("\n".join(errors))
    by_image = defaultdict(list)
    for row in rows:
        by_image[row["中文图片"]].append(row)

    images = inventory(args.book_dir)
    selected = set(args.img) or (set(images) if args.scan else set(catalog) | set(by_image))
    if args.scan and (missing := selected - images.keys()):
        raise ValueError("未找到成图：" + "、".join(sorted(missing)))
    counts, sources = Counter(), Counter()
    changed = 0
    for name in sorted(selected):
        record, notice = resolve_record(args, name, images.get(name), by_image[name], catalog, sources)
        if notice:
            print(notice)
        if record is not None:
            changed += report_image(args, name, record, by_image[name], counts)
    persist(args, catalog, rows, changed)
    print(f"索引 {len(catalog)} 张，本次 {sum(counts.values())} 个可见文字层，"
          f"映射列{'已更新' if args.apply else '差异'} {changed} 行")
    print(dict(counts), dict(sources))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    args = parse_args(ap, argv)
    try:
        run(args)
    except ValueError as err:
        ap.error(str(err))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
