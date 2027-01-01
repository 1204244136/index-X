"""Identify visible PSD type layers, their original layout requirements and exact quote links."""
from __future__ import annotations

import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from config import INDEX_X_TOOLS, OUT_ROOT
from lib.psd_binary import parse_psd_detailed
from lib.psd_locate import PSD_OVERRIDE, resolve_psd

if str(INDEX_X_TOOLS) not in sys.path:
    sys.path.insert(0, str(INDEX_X_TOOLS))
import illustration_hosts as hosts  # noqa: E402


def visible_text_layers(parsed: dict) -> list[dict]:
    """Group visibility is inherited. The binary layer list is bottom first."""
    visible = []
    stack = [True]
    for layer in reversed(parsed.get("layers", [])):
        tag = layer.get("lsct")
        if tag == 3:
            if len(stack) > 1:
                stack.pop()
            continue
        if tag in (1, 2):
            stack.append(stack[-1] and layer.get("visible", True))
        elif stack[-1] and layer.get("visible", True) and layer.get("is_text"):
            visible.append(layer)
    return list(reversed(visible))


def native_flags(layer: dict) -> str:
    """Inspect actual EngineData runs, never a font/name/filename heuristic."""
    text = layer.get("text", "")
    runs = [r for r in layer.get("runs", []) if r.get("to", 0) > r.get("from", 0)]
    flags = []
    if any(r.get("baseline_dir") == 3 for r in runs):
        flags.append("tcy")
    if any(r.get("tsume") for r in runs):
        flags.append("tsume")
    end = 0
    complete = bool(text.strip() and layer.get("raw_orientation") and runs)
    for r in runs:
        if r["from"] != end or not r.get("font") or not r.get("font_size"):
            complete = False
        end = r["to"]
    if not complete or end != len(text):
        flags.append("?")
    return "+".join(flags) or "ok"


def target_advice(old: str, new: str, *, fit_frame: bool = False) -> str:
    """Re-evaluate the planned text, not just the source runs."""
    if fit_frame:
        return "联动矢量框，使用 Photoshop"

    def marks(s: str) -> list[str]:
        return re.findall(r"[！？!?]{2,}|\S", "".join(
            ch if unicodedata.category(ch).startswith("P") else " " for ch in s
        ))

    if marks(old) != marks(new):
        return "标点有变，先核纵中横和标点压缩要求"
    return "按原层判据试排并回读"


def _compact(text: str) -> str:
    return "".join(text.replace("\u200b", "").split())


def match_layers(quote: str, texts: dict[str, str]) -> list[str]:
    """Require a unique full text, line span or partition. Never guess by fuzzy similarity."""
    quote = _compact(quote)
    if not quote or quote in hosts.NO_IMAGE:
        return []
    pieces = {key: _compact(text) for key, text in texts.items() if _compact(text)}
    # Multiple table rows may each quote consecutive whole lines of one caption.
    spans = set()
    for key, text in texts.items():
        lines = [_compact(line) for line in text.splitlines() if _compact(line)]
        for start in range(len(lines)):
            part = ""
            for line in lines[start:]:
                part += line
                if not quote.startswith(part):
                    break
                if part == quote:
                    spans.add(key)
                    break
    def covers(s: str) -> set[tuple[str, ...]]:
        # Text order and layer order may differ. Stop on ambiguous sets or excessive branching.
        todo = [(s, ())]
        solutions = set()
        for _ in range(256):
            if not todo or len(solutions) > 1:
                return solutions
            rest, used = todo.pop()
            if not rest:
                solutions.add(tuple(sorted(used)))
            else:
                todo.extend((rest[len(text):], used + (key,)) for key, text in pieces.items()
                            if key not in used and rest.startswith(text))
        raise ValueError("ambiguous layer decomposition")

    candidates = {(key,) for key in spans}
    # Separate ruby layers are usable only when both the base and every reading are present.
    try:
        candidates.update(covers(quote))
        glosses = re.findall(r"（([^（）]+)）", quote)
        if glosses:
            parts = [re.sub(r"（[^（）]+）", "", quote), *glosses]
            parts_ids = [covers(part) for part in parts]
            if all(parts_ids):
                if any(len(ids) != 1 for ids in parts_ids):
                    return []
                layers = [key for ids in parts_ids for key in next(iter(ids))]
                if len(set(layers)) == len(layers):
                    candidates.add(tuple(sorted(layers)))
    except ValueError:
        return []
    return list(next(iter(candidates))) if len(candidates) == 1 else []


def layer_record(parsed: dict, rows: list[dict[str, str]]) -> dict:
    layers = visible_text_layers(parsed)
    counts = Counter(ly.get("layer_id") for ly in layers)
    records, texts = {}, {}
    for layer in layers:
        lid = layer.get("layer_id")
        known = lid and counts[lid] == 1
        # Never treat an ordinal as a persistent id in another revision.
        ref = f"L{lid}" if known else f"?{layer['idx']}"
        records[ref] = [layer["idx"], native_flags(layer) if known else "?"]
        texts[ref] = layer["text"]
    links = {}
    for row in rows:
        quote = row["中文图片文字"]
        ids = match_layers(quote, texts)
        # A caption can be transcribed with an explicit line-count abbreviation.
        summary = re.fullmatch(r"(.+)……(.+)（全(\d+)行）", quote)
        if not ids and summary:
            full = _compact(row.get("中文正文原句", ""))
            if full.startswith(_compact(summary[1])) and full.endswith(_compact(summary[2])):
                ids = match_layers(full, texts)
        if ids:
            links[hosts.row_key(row)] = ids
    # Some transcriptions quote the two halves of a single speech bubble separately.
    for first, second in zip(rows, rows[1:]):
        a, b = first["中文图片文字"], second["中文图片文字"]
        if (hosts.row_key(first) not in links and hosts.row_key(second) not in links
                and a.startswith("「") and a.endswith("」") and b.startswith("「") and b.endswith("」")):
            combined = _compact(a[:-1] + b[1:])
            ids = [key for key, t in texts.items() if _compact(t) == combined
                   and _compact(a[:-1]) in {_compact(line) for line in t.splitlines()}]
            if len(ids) == 1:
                links[hosts.row_key(first)] = links[hosts.row_key(second)] = ids
    return {"layers": records, "links": links}


def select_source(image: Path, products: list[Path], psd_root: Path | None = None) -> tuple[Path | None, bool]:
    """Only an exact rendered JPG paired with its PSD may outrank an external project."""
    for root in [*products, OUT_ROOT]:
        candidates = [root / image.with_suffix(".psd").name, root / image.name.split("_")[0] / image.with_suffix(".psd").name]
        for psd in candidates:
            jpg = psd.with_suffix(image.suffix)
            if (psd.is_file() and jpg.is_file() and psd.stat().st_mtime_ns <= jpg.stat().st_mtime_ns
                    and jpg.read_bytes() == image.read_bytes()):
                return psd, True
    source = resolve_psd(image.name, psd_root=psd_root)
    override = PSD_OVERRIDE.get(image.name.lower())
    if source and override and source.name.lower() != override.lower():
        return None, False
    return source, False


def scan_image(image: Path, rows: list[dict[str, str]], previous: dict,
               products: list[Path], psd_root: Path | None = None, *, confirmed: bool = False) -> tuple[dict, str]:
    source, rendered = select_source(image, products, psd_root)
    if source is None:
        return {}, "缺工程"
    jpg_hash, psd_hash = hosts.fingerprint(image), hosts.fingerprint(source)
    same_pair = previous.get("psd") == psd_hash and previous.get("jpg") == jpg_hash
    supplied = any(source.resolve().is_relative_to(root.resolve()) for root in products)
    if rendered and not (supplied or confirmed or same_pair):
        # A file left in batch_out is not by itself an approved revision.
        return {}, "本地候选未确认，请显式指定已核准的终稿目录"
    if not (rendered or confirmed or same_pair):
        return {}, "工程与成图版本未经核对"
    parsed = parse_psd_detailed(source, use_cache=False)
    if parsed.get("error"):
        return {}, "解析失败"
    result = layer_record(parsed, rows)
    result.update(jpg=jpg_hash, psd=psd_hash)
    if same_pair:
        for lid, data in result["layers"].items():
            old = previous.get("layers", {}).get(lid)
            if old:
                extra = [flag for flag in old[1].split("+") if flag in hosts.MANUAL]
                if extra:
                    data[1] = "+".join([flag for flag in data[1].split("+") if flag != "ok"] + extra)
    return result, "终稿" if rendered else "工程"
