"""Lazy source PSD locator (supports PSD_OVERRIDE, S2_23 alias, and S6 dot/underscore)."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from config import OUT_ROOT, PSD_ROOT  # noqa: E402

# Verified explicit PSD overrides where source PSD numbering differs from EPUB final JPG
PSD_OVERRIDE = {
    "s1_12-illustrations1.jpg": "S1_12-Illustrations2.psd",
    "s1_12-illustrations2.jpg": "S1_12-Illustrations1.psd",
    "s1_17-illustrations2.jpg": "S1_17-Illustrations4.psd",
    "s1_17-illustrations3.jpg": "S1_17-Illustrations2.psd",
    "s1_17-illustrations4.jpg": "S1_17-Illustrations3.psd",
    "s1_18-deputy_cover.jpg": "S1_18-Deputy_cover.psd",
    "s1_18-illustrations1.jpg": "S1_18-Illustrations2.psd",
    "s1_18-illustrations2.jpg": "S1_18-Illustrations3.psd",
    "s1_18-illustrations3.jpg": "S1_18-Illustrations4.psd",
    "s1_18-illustrations4.jpg": "S1_18-Illustrations5.psd",
}


@lru_cache(maxsize=8)
def _index_psd_tree(root_str: str) -> tuple[dict[str, Path], dict[str, Path]]:
    root_dir = Path(root_str)
    if not root_dir.is_dir():
        return {}, {}
    psds = sorted(p for p in root_dir.rglob("*.psd") if "_typeset_assets" not in p.parts)
    return (
        {p.name.lower(): p for p in psds},
        {p.stem.lower(): p for p in psds},
    )


def clear_psd_index_cache() -> None:
    """Reset lazy PSD directory cache."""
    _index_psd_tree.cache_clear()


def _lookup_in_index(
    img_name: str,
    by_name: dict[str, Path],
    by_stem: dict[str, Path],
) -> Path | None:
    nl = img_name.lower()
    if nl in PSD_OVERRIDE:
        hit = by_name.get(PSD_OVERRIDE[nl].lower())
        if hit is not None:
            return hit
    stem = Path(img_name).stem.lower()
    return (
        by_stem.get(stem)
        or by_stem.get(stem.replace("s2_23-", "s2_23-nt22r_"))
        or by_stem.get(stem.replace("s6_", "s6."))
    )


def resolve_psd(
    img_name: str,
    psd_root: Path | None = None,
    *,
    prefer_rendered: bool = False,
) -> Path | None:
    """Resolve PSD path from local rendered cache (optional) or external PSD_ROOT."""
    if prefer_rendered and OUT_ROOT.is_dir():
        by_n, by_s = _index_psd_tree(str(OUT_ROOT.resolve()))
        hit = _lookup_in_index(img_name, by_n, by_s)
        if hit is not None:
            return hit
    target_root = psd_root or PSD_ROOT
    if not target_root.is_dir():
        return None
    by_name, by_stem = _index_psd_tree(str(target_root.resolve()))
    return _lookup_in_index(img_name, by_name, by_stem)


def resolve_onedrive_psd(img_name: str) -> Path | None:
    """Resolve canonical source PSD inside external PSD_ROOT."""
    return resolve_psd(img_name, prefer_rendered=False)
