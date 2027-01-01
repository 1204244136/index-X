"""Shared, dependency-free view of the optional illustration layer evidence."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "typeset/data/layer_hosts.json"
COLUMN = "必须PS原因"
PENDING = "待核"
CLEAR = "已核无需"
SKIP = "不适用"
REASONS = {
    "tcy": "纵中横",
    "tsume": "标点压缩（Tsume）",
    "frame": "联动矢量框",
    "vector": "复合矢量",
    "render": "试排失真",
    "leading": "试排行距丢失",
    "calt": "试排上下文替换及边界变化",
    "font": "本机 PhotoCraft 无法调用原字体",
    "ruby": "试排符号转向、注音错位",
    "weight": "试排字重失真",
}
MANUAL = tuple(k for k in REASONS if k not in ("tcy", "tsume"))
NO_IMAGE = {"", "-", "—", "–"}


def fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()[:20]


def row_key(row: dict[str, str]) -> str:
    """Recheck when the quote or its counterpart changes, not when rows move."""
    text = "\t".join(row.get(key, "") for key in ("中文图片文字", "中文正文原句"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def load_catalog(path: Path = CATALOG) -> dict:
    """An absent or unreadable sidecar never prevents ordinary EPUB maintenance."""
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(obj, dict) and obj.get("schema") == 1 and isinstance(obj.get("images"), dict):
        return obj["images"]
    return {}


def describe(codes: str) -> str:
    flags = set(codes.split("+"))
    if flags == {"ok"}:
        return CLEAR
    labels = [label for key, label in REASONS.items() if key in flags]
    if flags - REASONS.keys() - {"ok"}:
        labels.append(PENDING)
    return "、".join(labels) or PENDING


def project(row: dict[str, str], catalog: dict) -> str:
    """Only the linked layers contribute. Missing or invalid links are unknown."""
    image = row.get("中文图片", "")
    if image in NO_IMAGE:
        return SKIP
    try:
        record = catalog[image]
        ids = record["links"][row_key(row)]
        if not isinstance(ids, list) or not ids:
            return PENDING
        return describe("+".join(record["layers"][lid][1] for lid in ids))
    except (TypeError, KeyError, IndexError):
        return PENDING
