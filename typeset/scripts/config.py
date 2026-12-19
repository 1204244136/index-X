"""Configuration & path resolution for the index-X/typeset module."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

TYPESET_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = TYPESET_ROOT
INDEX_X_ROOT = TYPESET_ROOT.parent

SCRIPTS_DIR = TYPESET_ROOT / "scripts"
DATA_DIR = TYPESET_ROOT / "data"
LAYOUTS_DIR = DATA_DIR / "layouts"
ASSETS_DIR = DATA_DIR / "assets"
INBOX_DIR = TYPESET_ROOT / "inbox"
PLANS_DIR = TYPESET_ROOT / "plans"

EPUB_DIR = INDEX_X_ROOT / "EPUB"
JP_CACHE_DIR = INDEX_X_ROOT / ".cache" / "epub-work" / "japanese-text"
MAPPING_DOC = INDEX_X_ROOT / "docs" / "illustration-text-mapping.md"
MAPPING_TSV = INDEX_X_ROOT / "docs" / "illustration-text-mapping.tsv"
INDEX_X_TOOLS = INDEX_X_ROOT / "tools"
INDEX_X_RULINGS = INDEX_X_ROOT / "docs" / "translation-name-rulings.md"
INDEX_X_TRANSLATION_SPEC = INDEX_X_ROOT / "docs" / "translation-spec.md"
INDEX_X_CONTENT_MAINT = INDEX_X_ROOT / "docs" / "agents" / "content-maintenance.md"

# All runtime outputs & caches live under the main repo's gitignored .cache/typeset/
CACHE_ROOT = INDEX_X_ROOT / ".cache" / "typeset"
OUT_ROOT = CACHE_ROOT / "batch_out"
STAGING_LOSSLESS_DIR = CACHE_ROOT / "staging_lossless"
STAGING_PNG_DIR = STAGING_LOSSLESS_DIR
BIN_DIR = CACHE_ROOT / "bin"
CMP_DIR = CACHE_ROOT / "compare_sheets"
AUDIT_DIR = CACHE_ROOT / "audit"
SOURCE_PREVIEW_DIR = AUDIT_DIR / "source_previews"
ACTIVE_PLAN_JSX = CACHE_ROOT / "active_plan.jsx"
ACTIVE_PATCH_JSX = CACHE_ROOT / "active_patch.jsx"
RENDER_REPORTS_DIR = CACHE_ROOT / "render_reports"
LOCAL_CONFIG_PATH = CACHE_ROOT / "local.json"


def _load_local_config() -> dict[str, Any]:
    if not LOCAL_CONFIG_PATH.is_file():
        return {}
    try:
        raw = json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


_LOCAL_CFG = _load_local_config()


def _resolve_path(env_key: str, cfg_key: str, default: Path | None) -> Path | None:
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return Path(env_val).expanduser()
    cfg_val = str(_LOCAL_CFG.get(cfg_key) or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser()
    return default


# External workstation paths: env var > .cache/typeset/local.json > portable default
PSD_ROOT: Path = _resolve_path(
    "INDEX_X_PSD_ROOT",
    "psd_root",
    Path.home() / "OneDrive" / "某系列" / "X系列" / "工程文件",
)  # type: ignore[assignment]

ASSETS_EXT_DIR: Path = _resolve_path(
    "INDEX_X_TYPESET_ASSETS",
    "assets_dir",
    PSD_ROOT / "_typeset_assets",
)  # type: ignore[assignment]

NDLOCR_LITE_SRC: Path | None = _resolve_path(
    "INDEX_X_NDLOCR_SRC",
    "ndlocr_lite_src",
    None,
)

_EXE_SUFFIX = ".exe" if os.name == "nt" else ""


def resolve_tool_bin(
    env_key: str,
    cfg_key: str,
    default_path: Path,
    *,
    local_cfg_path: Path | None = None,
) -> Path:
    """Resolve an external binary path by env var > local.json > default."""
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return Path(env_val).expanduser()
    cfg = _LOCAL_CFG
    if local_cfg_path is not None:
        if local_cfg_path.is_file():
            try:
                raw = json.loads(local_cfg_path.read_text(encoding="utf-8"))
                cfg = raw if isinstance(raw, dict) else {}
            except Exception:
                cfg = {}
        else:
            cfg = {}
    cfg_val = str(cfg.get(cfg_key) or "").strip()
    if cfg_val:
        return Path(cfg_val).expanduser()
    return default_path


def get_ssimulacra2_bin(*, local_cfg_path: Path | None = None) -> Path:
    """Resolve the SSIMULACRA2 executable path dynamically."""
    return resolve_tool_bin(
        "INDEX_X_SSIMULACRA2_BIN",
        "ssimulacra2_bin",
        BIN_DIR / f"ssimulacra2{_EXE_SUFFIX}",
        local_cfg_path=local_cfg_path,
    )


def get_cjpegli_bin(*, local_cfg_path: Path | None = None) -> Path:
    """Resolve the optional cjpegli executable path dynamically."""
    return resolve_tool_bin(
        "INDEX_X_CJPEGLI_BIN",
        "cjpegli_bin",
        BIN_DIR / f"cjpegli{_EXE_SUFFIX}",
        local_cfg_path=local_cfg_path,
    )


SSIMULACRA2_BIN: Path = get_ssimulacra2_bin()
CJPEGLI_BIN: Path = get_cjpegli_bin()

SRC_PSD_DIR = CACHE_ROOT / "src_psds"

# Optional external Japanese print reference overrides configured locally via .cache/typeset/local.json
LOCAL_PRINT_JP: dict[str, Path] = {}
_print_jp_cfg = _LOCAL_CFG.get("local_print_jp")
if isinstance(_print_jp_cfg, dict):
    for _img_name, _jp_p in _print_jp_cfg.items():
        if _img_name and _jp_p:
            LOCAL_PRINT_JP[str(_img_name)] = Path(str(_jp_p)).expanduser()
for _cand_img, _cand_ref in (
    ("S5_01_03-Deputy_cover.jpg", AUDIT_DIR / "print_jp_reference" / "S5_01_03-JP-001.jpg"),
    ("S5_01_03-Contents.jpg", AUDIT_DIR / "print_jp_reference" / "S5_01_03-JP-002.jpg"),
):
    if _cand_img not in LOCAL_PRINT_JP and _cand_ref.is_file():
        LOCAL_PRINT_JP[_cand_img] = _cand_ref

# Filenames mapping pre-import CN image stems to JP kuchie stems (zero local paths)
SOURCE_ONLY_JP_IMAGES = {
    f"{vol}-{kind}.jpg": f"{vol}-kuchie-{number}.jpg"
    for vol in ("S3_12", "S3_13", "S3_14", "S3_15")
    for kind, number in (
        ("Contents", "002"),
        ("Deputy_cover", "001"),
        ("Illustrations1", "003-005"),
        ("Illustrations2", "006-008"),
    )
}
SOURCE_ONLY_JP_IMAGES.update({
    "S4_06-Contents.jpg": "S4_06-kuchie-002.jpg",
    "S4_06-Illustrations1.jpg": "S4_06-kuchie-003-005.jpg",
    "S4_06-Illustrations2.jpg": "S4_06-kuchie-006-008.jpg",
})
