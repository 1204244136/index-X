#!/usr/bin/env python3
"""Shared Note parsing and reading-order rules for Note maintenance CLIs."""
from __future__ import annotations

import os
import posixpath
import re
import xml.etree.ElementTree as ET
from collections import OrderedDict
from pathlib import Path
from urllib.parse import unquote

from epub_ids import content_sequence
from epub_structure import opf_relations


NOTEFILE_RE = re.compile(r"^(.*)-Note\.xhtml$")
LI_FULL_RE = re.compile(r"<li\b[^>]*>.*?</li>", re.S)
LI_ID_RE = re.compile(r"(<li\b[^>]*?\bid\s*=\s*['\"])([Nn]ote[^'\"]+)(['\"])")
ANCHOR_RE = re.compile(r"<a\b[^>]*>", re.I)
NOTEREF_RE = re.compile(r"\bepub:type\s*=\s*(['\"])noteref\1", re.I)
HREF_NOTE_RE = re.compile(
    r"\bhref\s*=\s*(['\"])([^'\"]*#([Nn]ote[^'\"]+))\1", re.I
)


def read_text(path: str | os.PathLike[str]) -> str:
    return Path(path).read_text(encoding="utf-8-sig")


def parse_note_entries(content: str) -> list[tuple[str, str]]:
    """Return ``(id, full_li_html)`` entries in their current file order."""
    entries: list[tuple[str, str]] = []
    for match in LI_FULL_RE.finditer(content):
        li = match.group(0)
        id_match = LI_ID_RE.search(li)
        if id_match:
            entries.append((id_match.group(2), li))
    return entries


def parse_note_ids(content: str) -> list[str]:
    return [note_id for note_id, _ in parse_note_entries(content)]


def book_order_key(filename: str, note_basename: str) -> tuple[int, int, str]:
    """Sort by the stable header sequence, never by a semantic ChapterN suffix."""
    if filename == note_basename:
        return (2, 0, filename)
    sequence = content_sequence(filename)
    if sequence is not None:
        return (0, sequence, filename)
    return (1, 0, filename)


def _spine_order(text_dir: Path, *, opf_root: ET.Element | None = None) -> dict[str, int]:
    """Return reading-order indices for XHTML files in ``text_dir`` from ``content.opf`` spine."""
    opf_path = text_dir.parent / "content.opf"
    if opf_root is None:
        if not opf_path.is_file():
            return {}
        try:
            opf_root = ET.fromstring(read_text(opf_path))
        except (OSError, UnicodeError, ET.ParseError):
            return {}
    relations = opf_relations(opf_root, scope="direct", tag_case="exact")
    text_dir_norm = os.path.normcase(os.path.normpath(os.path.abspath(text_dir)))
    opf_dir_abs = os.path.normpath(os.path.abspath(opf_path.parent))
    manifest_by_id: dict[str, str] = {}
    for item in relations.items:
        if not item.id or not item.href:
            continue
        raw_href = item.href.split("#", 1)[0].split("?", 1)[0]
        if not raw_href or not raw_href.lower().endswith(".xhtml"):
            continue
        decoded = unquote(raw_href)
        target_abs = os.path.normpath(os.path.join(opf_dir_abs, decoded))
        if os.path.normcase(os.path.dirname(target_abs)) == text_dir_norm:
            manifest_by_id.setdefault(item.id, os.path.basename(target_abs))
    order: dict[str, int] = {}
    for itemref in relations.itemrefs:
        name = manifest_by_id.get(itemref.idref)
        if name and name not in order:
            order[name] = len(order)
    return order


def gather_refs(
    text_dir: str | os.PathLike[str],
    note_basename: str,
    *,
    opf_root: ET.Element | None = None,
    text_by_name: dict[str, str] | None = None,
) -> tuple[OrderedDict, OrderedDict]:
    """Collect every note reference and first occurrence (OPF spine order, else ``book_order_key``)."""
    root = Path(text_dir)
    spine_pos = _spine_order(root, opf_root=opf_root)
    if text_by_name is not None:
        names = [name for name in text_by_name if name.casefold().endswith(".xhtml")]
        names.sort(
            key=lambda name: (
                (0, spine_pos[name], 0, name)
                if name in spine_pos
                else (1, *book_order_key(name, note_basename))
            )
        )
        file_items: list[tuple[str, Path | None]] = [(name, None) for name in names]
    else:
        files = sorted(
            (path for path in root.iterdir() if path.suffix.casefold() == ".xhtml"),
            key=lambda path: (
                (0, spine_pos[path.name], 0, path.name)
                if path.name in spine_pos
                else (1, *book_order_key(path.name, note_basename))
            ),
        )
        file_items = [(path.name, path) for path in files]
    appearance: OrderedDict[str, tuple[str, int, int]] = OrderedDict()
    all_refs: OrderedDict[str, list[tuple[str, int]]] = OrderedDict()
    for order_index, (fname, path) in enumerate(file_items):
        if fname == note_basename:
            continue
        if text_by_name is not None:
            raw_text = text_by_name[fname]
        else:
            try:
                assert path is not None
                raw_text = read_text(path)
            except (OSError, UnicodeError):
                continue
        if not NOTEREF_RE.search(raw_text):
            continue
        for line_number, line in enumerate(raw_text.splitlines(), 1):
            if "<a" not in line and "<A" not in line:
                continue
            for anchor_match in ANCHOR_RE.finditer(line):
                tag = anchor_match.group(0)
                if not NOTEREF_RE.search(tag):
                    continue
                href_match = HREF_NOTE_RE.search(tag)
                if not href_match:
                    continue
                target_path = href_match.group(2).split("#", 1)[0].split("?", 1)[0]
                if target_path and posixpath.basename(unquote(target_path)) != note_basename:
                    continue
                note_id = href_match.group(3)
                all_refs.setdefault(note_id, []).append((fname, line_number))
                appearance.setdefault(note_id, (fname, line_number, order_index))
    return appearance, all_refs
