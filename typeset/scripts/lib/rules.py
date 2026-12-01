"""Single source of truth loader & compiler for typography rules and JSX BOM checks."""
from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from config import DATA_DIR, TYPESET_ROOT  # noqa: E402

RULES_CONFIG_PATH = DATA_DIR / "rules_config.json"
DEFAULT_RULES_JSX_PATH = TYPESET_ROOT / "jsx" / "rules_config.jsx"
UTF8_BOM = b"\xef\xbb\xbf"


def load_rules_config(path: Path = RULES_CONFIG_PATH) -> dict[str, Any]:
    """Load and return parsed rules_config.json."""
    return json.loads(path.read_text(encoding="utf-8"))


_CFG = load_rules_config()

MISSING_PS_FONTS: set[str] = set(_CFG["missing_ps_fonts"])
PROTECTED_FONTS: set[str] = set(_CFG["protected_fonts"])
SKIP_GROUPS: tuple[str, ...] = tuple(_CFG["skip_groups"])

VERT_PUNCT_CHARS_STR: str = _CFG["vert_punct_chars"]
VERT_PUNCT_CHARS: set[str] = set(VERT_PUNCT_CHARS_STR)
VERT_PUNCT_TSUME: dict[str, float] = dict(_CFG["vert_punct_tsume"])
VERT_PUNCT_TSUME_DEFAULT: float = float(_CFG["vert_punct_tsume_default"])
VERT_MARK_NUDGE: dict[str, dict[str, int]] = dict(_CFG["vert_mark_nudge"])
VERT_MARK_NUDGE_BY_FONT: dict[str, dict[str, dict[str, int]]] = dict(_CFG.get("vert_mark_nudge_by_font", {}))
VERT_MARK_HSHIFT_EM: dict[str, float] = dict(_CFG["vert_mark_hshift_em"])
VERT_MARK_HSHIFT_EM_BY_FONT: dict[str, dict[str, float]] = dict(_CFG.get("vert_mark_hshift_em_by_font", {}))


def vert_mark_nudge_for(font_ps: str, ch: str, prev_ch: str = "", next_ch: str = "") -> dict[str, int]:
    """Return vertical mark tracking adjustments for the glyph and its neighbors."""
    f = str(font_ps or "")
    if f in VERT_MARK_NUDGE_BY_FONT and ch in VERT_MARK_NUDGE_BY_FONT[f]:
        spec = VERT_MARK_NUDGE_BY_FONT[f][ch]
        if "between_fullwidth_letters" in spec and re.fullmatch(
            r"[\u3007\u3400-\u4dbf\u4e00-\u9fff\uff21-\uff3a\uff41-\uff5a]{2}", prev_ch + next_ch
        ):
            delta = spec["between_fullwidth_letters"]
            return {"prev": delta, "self": -delta}
        return spec
    return VERT_MARK_NUDGE.get(ch, {"prev": 0, "self": 0})


def vert_mark_hshift_em_for(font_ps: str, ch: str) -> float:
    """Return vertical horizontal-centering baselineShift (em) for single ？/！ by font."""
    f = str(font_ps or "")
    if f in VERT_MARK_HSHIFT_EM_BY_FONT and ch in VERT_MARK_HSHIFT_EM_BY_FONT[f]:
        return float(VERT_MARK_HSHIFT_EM_BY_FONT[f][ch])
    return float(VERT_MARK_HSHIFT_EM.get(ch, 0.0))


VERT_TCY_SPECS: dict[str, dict[str, dict[str, float]]] = dict(_CFG["vert_tcy_specs"])


def vert_tcy_spec_for(font_ps: str, pair: str) -> dict[str, float]:
    """Return vertical TCY (cross) spec for the given font and 2-char mark pair."""
    f = str(font_ps or "")
    if f.startswith("SourceHan"):
        tbl = VERT_TCY_SPECS.get("SourceHan*", VERT_TCY_SPECS["default"])
    elif f in VERT_TCY_SPECS:
        tbl = VERT_TCY_SPECS[f]
    else:
        tbl = VERT_TCY_SPECS["default"]
    return tbl.get(pair, tbl.get("default", VERT_TCY_SPECS["default"]["default"]))


HORIZ_PUNCT_CHARS_STR: str = _CFG["horiz_punct_chars"]
HORIZ_PUNCT_CHARS: set[str] = set(HORIZ_PUNCT_CHARS_STR)
HORIZ_PUNCT_TSUME: dict[str, float] = dict(_CFG["horiz_punct_tsume"])
HORIZ_QE_TSUME: dict[str, float] = dict(_CFG.get("horiz_qe_tsume", {}))
HORIZ_CLOSE_QUOTE_TRK: int = int(_CFG["horiz_close_quote_trk"])
HORIZ_CLOSE_QUOTE_TRK_BY_FONT: dict[str, int] = dict(_CFG.get("horiz_close_quote_trk_by_font", {}))
VERT_HANG_SPACE_TRK: dict[str, int] = dict(_CFG.get("vert_hang_space_trk", {}))
HORIZ_HANG_SPACE_TRK: dict[str, int] = dict(_CFG.get("horiz_hang_space_trk", {}))


def horiz_punct_tsume_for(font_ps: str) -> float:
    return float(HORIZ_PUNCT_TSUME.get(str(font_ps or ""), 0.0))


def horiz_qe_tsume_for(font_ps: str) -> float:
    f = str(font_ps or "")
    if f in HORIZ_QE_TSUME:
        return float(HORIZ_QE_TSUME[f])
    return horiz_punct_tsume_for(f)


def horiz_close_quote_trk_for(font_ps: str) -> int:
    f = str(font_ps or "")
    if f in HORIZ_CLOSE_QUOTE_TRK_BY_FONT:
        return int(HORIZ_CLOSE_QUOTE_TRK_BY_FONT[f])
    return HORIZ_CLOSE_QUOTE_TRK


def _hang_space_trk_lookup(tbl: dict[str, int], font_ps: str) -> int:
    f = str(font_ps or "")
    if not tbl:
        return 0
    if f.startswith("SourceHan") and "SourceHan*" in tbl:
        return int(tbl["SourceHan*"])
    if f in tbl:
        return int(tbl[f])
    return int(tbl.get("default", 0))


def vert_hang_space_trk_for(font_ps: str) -> int:
    """Return tracking adjustment (thousandths of an em) for vertical hanging U+3000."""
    return _hang_space_trk_lookup(VERT_HANG_SPACE_TRK, font_ps)


def horiz_hang_space_trk_for(font_ps: str) -> int:
    """Return tracking adjustment (thousandths of an em) for horizontal hanging U+3000."""
    return _hang_space_trk_lookup(HORIZ_HANG_SPACE_TRK, font_ps)


S1_AUTHOR_BAR_EXCLUDE: set[str] = set(_CFG["s1_author_bar_exclude"])
S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO: float = float(_CFG.get("s3_deputy_author_line2_lead_ratio", 1.38))
S3_INLINE_NAME_GLOSS: dict[str, Any] = dict(_CFG["s3_inline_name_gloss"])

MIDDLE_DOT_CHAR: str = _CFG["middle_dot_char"]
MIDDLE_DOT_TSUME_VERT: dict[str, float] = dict(_CFG["middle_dot_tsume_vert"])
MIDDLE_DOT_TSUME_HORIZ: dict[str, float] = dict(_CFG["middle_dot_tsume_horiz"])
MIDDLE_DOT_TSUME_DEFAULT: float = float(_CFG["middle_dot_tsume_default"])
ZWSP_CHAR: str = _CFG["zwsp_char"]

FONT_GLYPH_FALLBACKS: list[dict[str, Any]] = list(_CFG["font_glyph_fallbacks"])
TTMING_MISSING_CHARS: set[str] = set(
    "".join(
        entry["chars"]
        for entry in FONT_GLYPH_FALLBACKS
        if entry.get("fontPS") == "TTMingSongJ-W9-SemiBlack"
    )
)

STANDALONE_HIDE_MAP: dict[str, str] = dict(_CFG["standalone_hide_map"])
FONT_SIZE_STANDARDS: dict[str, Any] = dict(_CFG.get("font_size_standards", {}))
JPG_EXPORT_DEFAULTS: dict[str, Any] = dict(_CFG.get("jpg_export", {}))

_S3_ILLUSTRATION_DISPLAY_TEXT = {
    "S3_07-Illustrations1.jpg": {
        "茵蒂克丝", "上条当麻", "御坂妹", "御坂妹妹", "食蜂操祈", "御坂美琴",
        "「「(那个在大冬天还穿着变种比基尼的天神级暴露女是谁呀?)」」",
        "「「(那个在大冬天还穿着变种比基尼的星星暴露女是谁呀?!)」」",
    },
    "S3_07-Illustrations2.jpg": {"爱丽丝·异典", "博洛尼魅魔"},
    "S3_08-Illustrations1.jpg": {"安娜·施普伦格尔", "阿拉蒂娅", "上条当麻"},
    "S3_08-Illustrations2.jpg": {"安娜·金斯福德", "一方通行", "一方通行(Accelerator)"},
    "S3_09-Illustrations1.jpg": {"阿拉蒂娅", "博洛尼魅魔"},
    "S3_09-Illustrations2.jpg": {"御坂美琴", "食蜂操祈", "欧提努斯", "茵蒂克丝", "上条当麻"},
    "S3_10-Illustrations1.jpg": {
        "H·T·特利斯墨吉斯忒斯", "H.T.特利斯墨吉斯忒斯", "茵蒂克丝", "欧提努斯",
        "安娜·施普伦格尔", "上条当麻",
    },
    "S3_11-Illustrations1.jpg": {"上条当麻", "克里斯蒂安·罗森克鲁兹", "安娜·金斯福德"},
    "S3_11-Illustrations2.jpg": {"预料之外的三人前进着在道路的尽头究竟有什么在等待着他们——!"},
    "S3_12-Illustrations1.jpg": {"茵蒂克丝", "吹寄制理", "蓝发耳环"},
    "S3_12-Illustrations2.jpg": {"爱丽丝·异典", "一方通行", "一方通行(Accelerator)", "亚雷斯塔·克劳利", "木原脑干"},
    "S3_13-Illustrations1.jpg": {"神裂火织", "五和", "克隆尊"},
    "S3_13-Illustrations2.jpg": {"上条当麻", "茵蒂克丝", "御坂美琴", "食蜂操祈"},
    "S3_14-Illustrations1.jpg": {"茵蒂克丝", "上条当麻"},
    "S3_14-Illustrations2.jpg": {"最后之作", "最后之作(LastOrder)", "木原合计", "御坂美琴", "滨面仕上"},
    "S3_15-Illustrations1.jpg": {"上条当麻", "蕾薇妮雅·柏德蔚", "蕾莎", "花束之布洛代韦德", "滨面仕上"},
    "S3_15-Illustrations2.jpg": {"史提尔·马格努斯", "神裂火织"},
}


def is_s3_illustration_display_text(img_name: str, layer_name: str, text: str) -> bool:
    """Identify names, shouts and display copy with their own text sizes."""
    labels = _S3_ILLUSTRATION_DISPLAY_TEXT.get(img_name)
    if not labels:
        return False
    normalized_name = "".join(unicodedata.normalize("NFKC", layer_name).replace(ZWSP_CHAR, "").split())
    normalized_text = "".join(unicodedata.normalize("NFKC", text).replace(ZWSP_CHAR, "").split())
    return normalized_name in labels and normalized_text in labels


def is_s3_11_locked_ruby(img_name: str, text: str) -> bool:
    """Identify the precomposed Kingsford dialogue and its three placed notes."""
    return img_name == "S3_11-Illustrations1.jpg" and (text.strip() in {"死", "不", "点"} or "猪排盖饭" in text)


def is_s3_hidden_contents_template(img_name: str, group_path: Sequence[str]) -> bool:
    """Identify the unused S3_08 directory template under 嵌字/1."""
    return img_name == "S3_08-Contents.jpg" and tuple(group_path[:2]) == ("嵌字", "1")


def _js(val: Any) -> str:
    """Render Python value as ES3-safe ASCII JSON literal."""
    return json.dumps(val, ensure_ascii=True, indent=4)


def compile_rules_jsx(
    out_path: Path = DEFAULT_RULES_JSX_PATH,
    cfg: dict[str, Any] | None = None,
) -> Path:
    """Compile data/rules_config.json into ES3-safe UTF-8 BOM jsx/rules_config.jsx."""
    data = cfg if cfg is not None else load_rules_config()
    missing_map = {font: True for font in data["missing_ps_fonts"]}
    protected_map = {font: True for font in data["protected_fonts"]}

    lines = [
        "// Auto-generated from data/rules_config.json by scripts/lib/rules.py — DO NOT HAND EDIT",
        "var ENGINE_RULE_VERSIONS = {};",
        "",
        f"var MISSING_PS_FONTS = {_js(missing_map)};",
        "",
        f"var PROTECTED_FONTS = {_js(protected_map)};",
        "",
        f"var VERT_PUNCT_TSUME = {_js(data['vert_punct_tsume'])};",
        f"var VERT_PUNCT_CHARS = {_js(data['vert_punct_chars'])};",
        f"var VERT_PUNCT_TSUME_DEFAULT = {_js(data['vert_punct_tsume_default'])};",
        f"var VERT_MARK_NUDGE = {_js(data['vert_mark_nudge'])};",
        f"var VERT_MARK_NUDGE_BY_FONT = {_js(data.get('vert_mark_nudge_by_font', {}))};",
        f"var VERT_MARK_HSHIFT_EM = {_js(data['vert_mark_hshift_em'])};",
        f"var VERT_MARK_HSHIFT_EM_BY_FONT = {_js(data.get('vert_mark_hshift_em_by_font', {}))};",
        f"var VERT_TCY_SPECS = {_js(data['vert_tcy_specs'])};",
        "",
        f"var HORIZ_PUNCT_CHARS = {_js(data['horiz_punct_chars'])};",
        f"var HORIZ_PUNCT_TSUME = {_js(data['horiz_punct_tsume'])};",
        f"var HORIZ_QE_TSUME = {_js(data.get('horiz_qe_tsume', {}))};",
        f"var HORIZ_CLOSE_QUOTE_TRK = {_js(data['horiz_close_quote_trk'])};",
        f"var HORIZ_CLOSE_QUOTE_TRK_BY_FONT = {_js(data.get('horiz_close_quote_trk_by_font', {}))};",
        f"var VERT_HANG_SPACE_TRK = {_js(data.get('vert_hang_space_trk', {}))};",
        f"var HORIZ_HANG_SPACE_TRK = {_js(data.get('horiz_hang_space_trk', {}))};",
        f"var S1_AUTHOR_BAR_EXCLUDE = {_js(data['s1_author_bar_exclude'])};",
        f"var S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO = {_js(data.get('s3_deputy_author_line2_lead_ratio', 1.38))};",
        f"var S3_INLINE_NAME_GLOSS = {_js(data['s3_inline_name_gloss'])};",
        "",
        f"var MIDDLE_DOT_CHAR = {_js(data['middle_dot_char'])};",
        f"var MIDDLE_DOT_TSUME_VERT = {_js(data['middle_dot_tsume_vert'])};",
        f"var MIDDLE_DOT_TSUME_HORIZ = {_js(data['middle_dot_tsume_horiz'])};",
        f"var MIDDLE_DOT_TSUME_DEFAULT = {_js(data['middle_dot_tsume_default'])};",
        f"var ZWSP_CHAR = {_js(data['zwsp_char'])};",
        "",
        f"var FONT_GLYPH_FALLBACKS = {_js(data['font_glyph_fallbacks'])};",
        "",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(UTF8_BOM + ("\n".join(lines)).encode("utf-8"))
    return out_path


def iter_repo_jsx_files(repo_root: Path = TYPESET_ROOT) -> list[Path]:
    """Enumerate managed .jsx files across typeset root, jsx/**, scripts/**, and plans/**."""
    files: list[Path] = []
    for name in ("patch_text.jsx",):
        p = repo_root / name
        if p.is_file():
            files.append(p)
    for sub in ("jsx", "scripts", "plans"):
        d = repo_root / sub
        if d.is_dir():
            files.extend(sorted(p for p in d.rglob("*.jsx") if p.is_file()))
    return files


def verify_jsx_boms(fix: bool = False, repo_root: Path = TYPESET_ROOT) -> list[Path]:
    """Return managed .jsx files missing UTF-8 BOM (optionally prepending BOM)."""
    missing: list[Path] = []
    for p in iter_repo_jsx_files(repo_root):
        raw = p.read_bytes()
        if not raw.startswith(UTF8_BOM):
            missing.append(p)
            if fix:
                text = raw.decode("utf-8")
                p.write_bytes(UTF8_BOM + text.encode("utf-8"))
    return missing
