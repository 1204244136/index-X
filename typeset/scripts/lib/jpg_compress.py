"""Open-source JPEG compression & perceptual quality search for index-X/typeset.

Design principles:
- Lossless staging input (PNG/TIFF) -> single-step lossy encode (jpegli / mozjpeg / cjpegli)
  to avoid generational loss from Photoshop JPG re-compression.
- Explicit failure (CompressorUnavailableError), never silent fallback to low-quality Pillow.
- Optional runtime dependencies (imagecodecs, numpy, Pillow, ssimulacra2 binary) are imported
  lazily so pure-stdlib unit tests and regular EPUB checks stay isolated.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import importlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from config import (  # noqa: E402
    BIN_DIR,
    OUT_ROOT,
    STAGING_LOSSLESS_DIR,
    get_cjpegli_bin,
    get_ssimulacra2_bin,
)
from lib.rules import JPG_EXPORT_DEFAULTS  # noqa: E402

_SCORE_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")
_VALID_ENCODERS = ("jpegli", "mozjpeg", "cjpegli")
_VALID_MODES = ("ssimulacra2", "distance", "quality")
_VALID_SUBSAMPLING = ("444", "422", "420")


class CompressorUnavailableError(RuntimeError):
    """Raised when a required open-source JPEG encoder or metric binary is missing."""


@dataclass(frozen=True)
class ExportSpec:
    """Normalized JPEG compression parameters resolved from rules_config + CLI overrides."""

    encoder: str = str(JPG_EXPORT_DEFAULTS.get("encoder", "jpegli"))
    mode: str = str(JPG_EXPORT_DEFAULTS.get("mode", "ssimulacra2"))
    target_ssimulacra2: float = float(JPG_EXPORT_DEFAULTS.get("target_ssimulacra2", 80.0))
    distance: float = float(JPG_EXPORT_DEFAULTS.get("distance", 1.8))
    min_distance: float = float(JPG_EXPORT_DEFAULTS.get("min_distance", 0.25))
    max_distance: float = float(JPG_EXPORT_DEFAULTS.get("max_distance", 5.0))
    search_steps: int = int(JPG_EXPORT_DEFAULTS.get("search_steps", 7))
    ssim2_tolerance: float = float(JPG_EXPORT_DEFAULTS.get("ssim2_tolerance", 0.35))
    quality: int = int(JPG_EXPORT_DEFAULTS.get("mozjpeg_quality", 88))
    min_quality: int = int(JPG_EXPORT_DEFAULTS.get("min_quality", 60))
    max_quality: int = int(JPG_EXPORT_DEFAULTS.get("max_quality", 98))
    subsampling: str = str(JPG_EXPORT_DEFAULTS.get("subsampling", "444"))
    progressive: bool = bool(JPG_EXPORT_DEFAULTS.get("progressive", True))
    optimize: bool = bool(JPG_EXPORT_DEFAULTS.get("optimize", True))
    adaptive: bool = bool(JPG_EXPORT_DEFAULTS.get("adaptive", True))
    preserve_icc: bool = bool(JPG_EXPORT_DEFAULTS.get("preserve_icc", True))

    def validate(self) -> None:
        if self.encoder not in _VALID_ENCODERS:
            raise ValueError(f"Unsupported encoder {self.encoder!r}; expected one of {_VALID_ENCODERS}")
        if self.mode not in _VALID_MODES:
            raise ValueError(f"Unsupported mode {self.mode!r}; expected one of {_VALID_MODES}")
        if self.subsampling not in _VALID_SUBSAMPLING:
            raise ValueError(f"Unsupported subsampling {self.subsampling!r}; expected one of {_VALID_SUBSAMPLING}")
        if self.encoder == "mozjpeg" and self.mode == "distance":
            raise ValueError("mozjpeg does not support --mode distance; use ssimulacra2 or quality")
        if self.min_distance <= 0 or self.max_distance < self.min_distance:
            raise ValueError(f"Invalid distance bounds: [{self.min_distance}, {self.max_distance}]")
        if self.min_quality < 1 or self.max_quality > 100 or self.max_quality < self.min_quality:
            raise ValueError(f"Invalid quality bounds: [{self.min_quality}, {self.max_quality}]")
        if self.search_steps < 1:
            raise ValueError("search_steps must be >= 1")


@dataclass
class EncodeResult:
    """Result record for a single lossless-to-JPEG compression run."""

    src_path: str
    out_path: str
    encoder: str
    mode: str
    param_value: float
    subsampling: str
    progressive: bool
    color_mode: str
    icc_bytes: int
    src_bytes: int
    out_bytes: int
    ssimulacra2: float | None
    iterations: int
    elapsed_ms: int
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def infer_series_from_img(img_name: str) -> str:
    """Extract canonical series folder name (`S1`..`S6`) from image filename."""
    stem = Path(img_name).name
    if stem.lower().startswith("s6."):
        return "S6"
    return stem.split("_")[0].upper()


def staging_lossless_path_for(img_name: str, *, staging_root: Path | None = None, ext: str = ".tif") -> Path:
    """Return expected lossless staging file path (`.tif` default, `.png` fallback) for an image."""
    root = staging_root or STAGING_LOSSLESS_DIR
    p = Path(img_name)
    series = infer_series_from_img(p.name)
    cand_ext = root / series / f"{p.stem}{ext}"
    if cand_ext.is_file():
        return cand_ext
    for alt in (".tif", ".tiff", ".png"):
        alt_p = root / series / f"{p.stem}{alt}"
        if alt_p.is_file():
            return alt_p
    return cand_ext


def staging_png_path_for(img_name: str, *, staging_root: Path | None = None) -> Path:
    """Backward-compatible alias resolving lossless staging path."""
    return staging_lossless_path_for(img_name, staging_root=staging_root)


def batch_jpg_path_for(img_name: str, *, out_root: Path | None = None) -> Path:
    """Return expected rendered JPG path in batch_out/ for an image filename."""
    root = out_root or OUT_ROOT
    p = Path(img_name)
    name = p.name if p.suffix.lower() in (".jpg", ".jpeg") else f"{p.stem}.jpg"
    series = infer_series_from_img(name)
    return root / series / name


def find_stale_source_for_jpg(
    img_name: str,
    rendered_jpg: Path | None,
    *,
    out_root: Path | None = None,
    staging_root: Path | None = None,
) -> Path | None:
    """Return newest lossless source (batch_out/*.psd or staging_lossless/*) newer than rendered_jpg."""
    p = Path(img_name)
    series = infer_series_from_img(p.name)
    candidates: list[Path] = []
    lossless_p = staging_lossless_path_for(img_name, staging_root=staging_root)
    if lossless_p.is_file():
        candidates.append(lossless_p)
    psd_p = (out_root or OUT_ROOT) / series / f"{p.stem}.psd"
    if psd_p.is_file():
        candidates.append(psd_p)
    if not candidates:
        return None
    newest = max(candidates, key=lambda c: c.stat().st_mtime)
    if rendered_jpg is None or not rendered_jpg.is_file():
        return newest
    if rendered_jpg.stat().st_mtime + 0.01 < newest.stat().st_mtime:
        return newest
    return None


def find_stale_staging_lossless(
    img_name: str,
    rendered_jpg: Path | None,
    *,
    out_root: Path | None = None,
    staging_root: Path | None = None,
) -> Path | None:
    """Backward-compatible alias for find_stale_source_for_jpg."""
    return find_stale_source_for_jpg(img_name, rendered_jpg, out_root=out_root, staging_root=staging_root)


def find_stale_staging_png(
    img_name: str,
    rendered_jpg: Path | None,
    *,
    out_root: Path | None = None,
    staging_root: Path | None = None,
) -> Path | None:
    """Backward-compatible alias for find_stale_source_for_jpg."""
    return find_stale_source_for_jpg(img_name, rendered_jpg, out_root=out_root, staging_root=staging_root)


def _resolve_existing_binary(explicit: Path | None, getter: Any, cmd_name: str) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_file() else None
    cand = getter()
    if cand and cand.is_file():
        return cand
    found = shutil.which(cmd_name)
    return Path(found) if found else None


def _import_optional(mod_name: str) -> tuple[Any | None, str | None]:
    try:
        return importlib.import_module(mod_name), None
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def probe_compression_env(
    *,
    ssim2_bin: Path | None = None,
    cjpegli_bin: Path | None = None,
) -> dict[str, Any]:
    """Read-only probe of Python codecs and external metric binaries (never downloads)."""
    pil_mod, pil_err = _import_optional("PIL")
    np_mod, np_err = _import_optional("numpy")
    ic_mod, ic_err = _import_optional("imagecodecs")

    jpegli_ok = False
    jpegli_ver = None
    mozjpeg_ok = False
    mozjpeg_ver = None
    if ic_mod is not None:
        try:
            jpegli_ok = bool(ic_mod.JPEGLI.available)
            if jpegli_ok:
                jpegli_ver = str(ic_mod.jpegli_version())
        except Exception:
            jpegli_ok = False
        try:
            mozjpeg_ok = bool(ic_mod.MOZJPEG.available)
            if mozjpeg_ok:
                mozjpeg_ver = str(ic_mod.mozjpeg_version())
        except Exception:
            mozjpeg_ok = False

    resolved_ssim2 = _resolve_existing_binary(ssim2_bin, get_ssimulacra2_bin, "ssimulacra2")
    resolved_cjpegli = _resolve_existing_binary(cjpegli_bin, get_cjpegli_bin, "cjpegli")

    missing: list[str] = []
    if pil_mod is None:
        missing.append(f"Pillow ({pil_err})")
    if np_mod is None:
        missing.append(f"numpy ({np_err})")
    if ic_mod is None:
        missing.append(f"imagecodecs ({ic_err})")
    elif not jpegli_ok and not mozjpeg_ok:
        missing.append("imagecodecs built without JPEGLI/MOZJPEG")
    if resolved_ssim2 is None:
        missing.append(f"ssimulacra2 binary (expected under {BIN_DIR} or INDEX_X_SSIMULACRA2_BIN)")

    ok_distance_mode = bool(pil_mod is not None and np_mod is not None and (jpegli_ok or resolved_cjpegli is not None))
    ok_quality_mode = bool(pil_mod is not None and np_mod is not None and (jpegli_ok or mozjpeg_ok or resolved_cjpegli is not None))
    ok_ssim2_mode = bool(ok_quality_mode and resolved_ssim2 is not None)

    return {
        "python": sys.executable,
        "pillow": {"available": pil_mod is not None, "version": getattr(pil_mod, "__version__", None), "error": pil_err},
        "numpy": {"available": np_mod is not None, "version": getattr(np_mod, "__version__", None), "error": np_err},
        "imagecodecs": {
            "available": ic_mod is not None,
            "version": getattr(ic_mod, "__version__", None),
            "error": ic_err,
            "jpegli": {"available": jpegli_ok, "version": jpegli_ver},
            "mozjpeg": {"available": mozjpeg_ok, "version": mozjpeg_ver},
        },
        "binaries": {
            "ssimulacra2": str(resolved_ssim2) if resolved_ssim2 else None,
            "cjpegli": str(resolved_cjpegli) if resolved_cjpegli else None,
        },
        "ok_distance_mode": ok_distance_mode,
        "ok_quality_mode": ok_quality_mode,
        "ok_ssim2_mode": ok_ssim2_mode,
        "missing": missing,
    }


def _require_imagecodecs() -> Any:
    ic_mod, err = _import_optional("imagecodecs")
    if ic_mod is None:
        raise CompressorUnavailableError(
            "缺少开源 JPEG 编码依赖 `imagecodecs`（原因："
            f"{err}）。\n"
            "请先安装至 `.venv-typeset/`：\n"
            "  ./.venv-typeset/Scripts/python.exe -m pip install -r typeset/requirements.txt\n"
            "（若仅需旧版 Photoshop 直出 JPG，可在 prepare 时显式传入 `--legacy-ps-jpg`；本工具不静默降级。）"
        )
    return ic_mod


def _require_pil_and_numpy() -> tuple[Any, Any, Any]:
    pil_img, pil_err = _import_optional("PIL.Image")
    np_mod, np_err = _import_optional("numpy")
    if pil_img is None or np_mod is None:
        raise CompressorUnavailableError(
            f"缺少图像处理依赖 Pillow/numpy（PIL={pil_err}, numpy={np_err}）。\n"
            "请使用 `.venv-typeset/Scripts/python.exe` 运行或先执行 pip install -r typeset/requirements.txt。"
        )
    pil_mod = importlib.import_module("PIL")
    return pil_img, pil_mod, np_mod


def _require_ssimulacra2_bin(ssim2_bin: Path | None = None) -> Path:
    resolved = _resolve_existing_binary(ssim2_bin, get_ssimulacra2_bin, "ssimulacra2")
    if resolved is None:
        raise CompressorUnavailableError(
            "缺少感知质量评估工具 `ssimulacra2` 可执行文件。\n"
            f"请从 libjxl 官方 Release 下载并放置到 `{BIN_DIR / 'ssimulacra2.exe'}`，"
            "或通过环境变量 `INDEX_X_SSIMULACRA2_BIN` / `.cache/typeset/local.json` 的 `ssimulacra2_bin` 指定路径；\n"
            "若仅按固定 Butteraugli distance 编码，可显式传 `--mode distance --distance 1.0`（本工具不静默降级）。"
        )
    return resolved


_SRGB_ICC_CACHE: bytes | None = None


def _default_srgb_icc() -> bytes:
    global _SRGB_ICC_CACHE
    if _SRGB_ICC_CACHE is None:
        ImageCms = importlib.import_module("PIL.ImageCms")
        _SRGB_ICC_CACHE = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    return _SRGB_ICC_CACHE


def load_psd_composite(
    psd_path: Path,
    *,
    preserve_icc: bool = True,
    default_srgb_for_untagged_rgb: bool = True,
) -> tuple[Any, str, bytes | None]:
    """Read PSD Section 5 pre-flattened composite image + ICC profile without invoking Photoshop."""
    Image, _, np = _require_pil_and_numpy()
    with open(psd_path, "rb") as f:
        hdr = f.read(26)
    if len(hdr) < 26:
        raise ValueError(f"Truncated PSD header: {psd_path}")
    sig, ver, _res, _ch, h, w, depth, _cm = struct.unpack(">4sH6sHIIHH", hdr)
    if sig != b"8BPS":
        raise ValueError(f"Not a PSD file (signature={sig!r}): {psd_path}")
    if ver != 1:
        raise ValueError(f"Unsupported PSD version {ver} (PSB not supported): {psd_path}")
    if depth != 8:
        raise ValueError(f"Unsupported PSD bit depth {depth}-bit (expected 8-bit): {psd_path}")

    with Image.open(psd_path) as im:
        if im.size != (w, h):
            raise ValueError(f"PSD composite size {im.size} != header {(w, h)}: {psd_path}")
        icc_raw = im.info.get("icc_profile") if preserve_icc else None
        icc = bytes(icc_raw) if isinstance(icc_raw, (bytes, bytearray)) and len(icc_raw) > 0 else None
        mode = im.mode
        # PSD Section 5 RGB/L channels are already pre-flattened on white; slice directly to avoid double-compositing.
        if mode == "RGB":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
            color_mode = "RGB"
        elif mode == "RGBA":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8)[:, :, :3])
            color_mode = "RGB"
        elif mode == "L":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
            color_mode = "L"
        elif mode == "LA":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8)[:, :, 0])
            color_mode = "L"
        elif mode == "CMYK":
            arr = np.ascontiguousarray(np.asarray(im.convert("RGB"), dtype=np.uint8))
            color_mode = "RGB"
        else:
            target_mode = "L" if mode in ("1", "I;16", "I") else "RGB"
            arr = np.ascontiguousarray(np.asarray(im.convert(target_mode), dtype=np.uint8))
            color_mode = target_mode

    if preserve_icc and color_mode == "RGB" and icc is None and default_srgb_for_untagged_rgb:
        icc = _default_srgb_icc()
    return arr, color_mode, icc


def load_lossless_image(src_path: Path, preserve_icc: bool = True) -> tuple[Any, str, bytes | None]:
    """Load lossless PSD composite, TIFF, or PNG into uint8 array (`RGB` or `L`) plus optional ICC profile."""
    if src_path.suffix.lower() == ".psd":
        return load_psd_composite(src_path, preserve_icc=preserve_icc)
    Image, _, np = _require_pil_and_numpy()
    with Image.open(src_path) as im:
        icc_raw = im.info.get("icc_profile") if preserve_icc else None
        icc = bytes(icc_raw) if isinstance(icc_raw, (bytes, bytearray)) and len(icc_raw) > 0 else None
        mode = im.mode
        if mode == "L":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
            return arr, "L", icc
        if mode == "LA":
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            comp = Image.alpha_composite(bg, rgba).convert("L")
            arr = np.ascontiguousarray(np.asarray(comp, dtype=np.uint8))
            return arr, "L", icc
        if mode == "RGBA":
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            comp = Image.alpha_composite(bg, im).convert("RGB")
            arr = np.ascontiguousarray(np.asarray(comp, dtype=np.uint8))
            return arr, "RGB", icc
        if mode == "RGB":
            arr = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))
            return arr, "RGB", icc
        # Handle palette/1-bit/16-bit/CMYK deterministically
        target_mode = "L" if mode in ("1", "I;16", "I") else "RGB"
        conv = im.convert(target_mode)
        arr = np.ascontiguousarray(np.asarray(conv, dtype=np.uint8))
        return arr, target_mode, icc


def _encode_jpegli(
    arr: Any,
    color_mode: str,
    *,
    distance: float | None,
    quality: int | None,
    subsampling: str,
    progressive: bool,
    optimize: bool,
    adaptive: bool,
    icc_profile: bytes | None,
) -> bytes:
    ic = _require_imagecodecs()
    if not getattr(ic.JPEGLI, "available", False):
        raise CompressorUnavailableError(
            "当前安装的 `imagecodecs` 未包含 `JPEGLI` 编解码器。请升级到官方包含 jpegli 的版本或改用 `--encoder mozjpeg` / `--encoder cjpegli`。"
        )
    kwargs: dict[str, Any] = {
        "optimize": bool(optimize),
        "progressive": bool(progressive),
        "adaptive": bool(adaptive),
        "iccprofile": icc_profile,
    }
    if color_mode == "L":
        kwargs["colorspace"] = ic.JPEGLI.CS.GRAYSCALE
        kwargs["outcolorspace"] = ic.JPEGLI.CS.GRAYSCALE
    else:
        kwargs["colorspace"] = ic.JPEGLI.CS.RGB
        kwargs["outcolorspace"] = ic.JPEGLI.CS.YCbCr
        kwargs["subsampling"] = subsampling

    if distance is not None:
        return bytes(ic.jpegli_encode(arr, distance=float(distance), **kwargs))
    return bytes(ic.jpegli_encode(arr, int(quality if quality is not None else 90), **kwargs))


def _encode_mozjpeg(
    arr: Any,
    color_mode: str,
    *,
    quality: int,
    subsampling: str,
    progressive: bool,
    optimize: bool,
    icc_profile: bytes | None,
) -> bytes:
    ic = _require_imagecodecs()
    if not getattr(ic.MOZJPEG, "available", False):
        raise CompressorUnavailableError(
            "当前安装的 `imagecodecs` 未包含 `MOZJPEG` 编解码器。请升级 `imagecodecs` 或改用 `--encoder jpegli`。"
        )
    kwargs: dict[str, Any] = {
        "optimize": bool(optimize),
        "notrellis": False,
        "progressive": bool(progressive),
        "iccprofile": icc_profile,
    }
    if color_mode == "L":
        kwargs["colorspace"] = ic.MOZJPEG.CS.GRAYSCALE
        kwargs["outcolorspace"] = ic.MOZJPEG.CS.GRAYSCALE
    else:
        kwargs["colorspace"] = ic.MOZJPEG.CS.RGB
        kwargs["outcolorspace"] = ic.MOZJPEG.CS.YCbCr
        kwargs["subsampling"] = subsampling
    return bytes(ic.mozjpeg_encode(arr, int(quality), **kwargs))


def _encode_cjpegli_bin(
    src_path: Path,
    *,
    distance: float | None,
    quality: int | None,
    subsampling: str,
    progressive: bool,
    cjpegli_bin: Path | None = None,
) -> bytes:
    exe = _resolve_existing_binary(cjpegli_bin, get_cjpegli_bin, "cjpegli")
    if exe is None:
        raise CompressorUnavailableError(
            f"缺少外置 `cjpegli` 可执行文件（预期位于 `{BIN_DIR / 'cjpegli.exe'}` 或 `INDEX_X_CJPEGLI_BIN`）。"
        )
    with tempfile.TemporaryDirectory(prefix="cjpegli_") as td:
        td_p = Path(td)
        in_p = src_path
        if src_path.suffix.lower() in (".psd", ".tif", ".tiff"):
            in_p = td_p / "input.png"
            arr, c_mode, icc = load_lossless_image(src_path, preserve_icc=True)
            _write_array_as_png(arr, c_mode, icc, in_p)
        tmp_jpg = td_p / "out.jpg"
        cmd = [str(exe), str(in_p), str(tmp_jpg)]
        if distance is not None:
            cmd.extend(["--distance", f"{float(distance):.4f}"])
        else:
            cmd.extend(["-q", str(int(quality if quality is not None else 90))])
        cmd.extend(["--chroma_subsampling", subsampling])
        cmd.extend(["--progressive_level", "2" if progressive else "0"])
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        if res.returncode != 0 or not tmp_jpg.is_file():
            raise RuntimeError(f"cjpegli failed (rc={res.returncode}): {res.stderr.strip()}")
        return tmp_jpg.read_bytes()


def _parse_ssimulacra2_stdout(stdout: str) -> float:
    for ln in reversed(stdout.strip().splitlines()):
        m = _SCORE_RE.search(ln)
        if m:
            return float(m.group(0))
    raise RuntimeError(f"Unable to parse SSIMULACRA2 score from output: {stdout!r}")


def _write_array_as_png(arr: Any, color_mode: str, icc: bytes | None, out_png: Path) -> None:
    Image, _, _ = _require_pil_and_numpy()
    im = Image.fromarray(arr, mode=color_mode)
    save_kw: dict[str, Any] = {"compress_level": 1}
    if icc:
        save_kw["icc_profile"] = icc
    im.save(out_png, format="PNG", **save_kw)


def _write_png_preserving_icc(img_path: Path, out_png: Path, *, force_rgb: bool = False) -> None:
    if img_path.suffix.lower() == ".psd":
        arr, color_mode, icc = load_psd_composite(img_path, preserve_icc=True)
        if force_rgb and color_mode == "L":
            Image, _, _ = _require_pil_and_numpy()
            im = Image.fromarray(arr, mode="L").convert("RGB")
            save_kw: dict[str, Any] = {"compress_level": 1}
            if icc:
                save_kw["icc_profile"] = icc
            im.save(out_png, format="PNG", **save_kw)
            return
        _write_array_as_png(arr, color_mode, icc, out_png)
        return
    Image, _, _ = _require_pil_and_numpy()
    with Image.open(img_path) as im:
        icc = im.info.get("icc_profile")
        if force_rgb:
            if im.mode == "RGBA":
                bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
                out_im = Image.alpha_composite(bg, im).convert("RGB")
            else:
                out_im = im.convert("RGB")
        else:
            if im.mode in ("RGB", "L"):
                out_im = im
            elif im.mode == "LA":
                rgba = im.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                out_im = Image.alpha_composite(bg, rgba).convert("L")
            elif im.mode == "RGBA":
                bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
                out_im = Image.alpha_composite(bg, im).convert("RGB")
            else:
                out_im = im.convert("RGB")
        save_kw = {"compress_level": 1}
        if icc:
            save_kw["icc_profile"] = icc
        out_im.save(out_png, format="PNG", **save_kw)


def measure_ssimulacra2(
    ref_path: Path,
    dist_path: Path,
    *,
    ssim2_bin: Path | None = None,
) -> float:
    """Compute SSIMULACRA2 score of dist_path against lossless ref_path via external binary."""
    exe = _require_ssimulacra2_bin(ssim2_bin)
    # ssimulacra2 binary cannot decode PSD or TIFF directly; export a temporary PNG with ICC preserved.
    if ref_path.suffix.lower() in (".psd", ".tif", ".tiff"):
        with tempfile.TemporaryDirectory(prefix="ssim2_ref_") as td:
            ref_png = Path(td) / "ref.png"
            arr, c_mode, icc = load_lossless_image(ref_path, preserve_icc=True)
            _write_array_as_png(arr, c_mode, icc, ref_png)
            return measure_ssimulacra2(ref_png, dist_path, ssim2_bin=exe)

    res = subprocess.run(
        [str(exe), str(ref_path), str(dist_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if res.returncode == 0:
        return _parse_ssimulacra2_stdout(res.stdout)

    # Some ssimulacra2 inputs without ICC grayscale profiles reject single-channel L; fall back to RGB PNG copies.
    with tempfile.TemporaryDirectory(prefix="ssim2_rgb_") as td:
        td_p = Path(td)
        ref_rgb = td_p / "ref.png"
        dist_rgb = td_p / "dist.png"
        _write_png_preserving_icc(ref_path, ref_rgb, force_rgb=True)
        _write_png_preserving_icc(dist_path, dist_rgb, force_rgb=True)
        res2 = subprocess.run(
            [str(exe), str(ref_rgb), str(dist_rgb)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res2.returncode != 0:
            raise RuntimeError(
                f"ssimulacra2 failed (rc={res2.returncode}): {res2.stderr.strip() or res.stderr.strip()}"
            )
        return _parse_ssimulacra2_stdout(res2.stdout)


def _atomic_write_bytes(out_path: Path, data: bytes) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb",
        dir=out_path.parent,
        prefix=f".{out_path.stem}_",
        suffix=".tmp",
        delete=False,
    ) as tf:
        tf.write(data)
        tmp_path = Path(tf.name)
    os.replace(tmp_path, out_path)


def _encode_once(
    arr: Any,
    color_mode: str,
    icc: bytes | None,
    src_path: Path,
    spec: ExportSpec,
    *,
    distance: float | None,
    quality: int | None,
    cjpegli_bin: Path | None = None,
) -> bytes:
    if spec.encoder == "jpegli":
        return _encode_jpegli(
            arr,
            color_mode,
            distance=distance,
            quality=quality,
            subsampling=spec.subsampling,
            progressive=spec.progressive,
            optimize=spec.optimize,
            adaptive=spec.adaptive,
            icc_profile=icc,
        )
    if spec.encoder == "mozjpeg":
        return _encode_mozjpeg(
            arr,
            color_mode,
            quality=int(quality if quality is not None else spec.quality),
            subsampling=spec.subsampling,
            progressive=spec.progressive,
            optimize=spec.optimize,
            icc_profile=icc,
        )
    return _encode_cjpegli_bin(
        src_path,
        distance=distance,
        quality=quality,
        subsampling=spec.subsampling,
        progressive=spec.progressive,
        cjpegli_bin=cjpegli_bin,
    )


def _ensure_rgb_ref_png(
    src_path: Path,
    color_mode: str,
    tmp_dir: Path,
    *,
    arr: Any = None,
    icc: bytes | None = None,
) -> Path:
    """Prepare a PNG reference file (preserving ICC & mode) from decoded memory or PNG source."""
    if src_path.suffix.lower() == ".png":
        Image, _, _ = _require_pil_and_numpy()
        with Image.open(src_path) as im:
            if im.mode in ("RGB", "L"):
                return src_path
    ref_png = tmp_dir / "ref_metric.png"
    if arr is not None:
        _write_array_as_png(arr, color_mode, icc, ref_png)
    else:
        _write_png_preserving_icc(src_path, ref_png, force_rgb=False)
    return ref_png


def _score_encoded_bytes(
    ref_for_metric: Path,
    encoded_bytes: bytes,
    tmp_dir: Path,
    step_idx: int,
    *,
    ssim2_bin: Path | None = None,
) -> float:
    cand_jpg = tmp_dir / f"cand_{step_idx}.jpg"
    cand_jpg.write_bytes(encoded_bytes)
    return measure_ssimulacra2(ref_for_metric, cand_jpg, ssim2_bin=ssim2_bin)


def encode_image(
    src_path: Path,
    out_path: Path,
    spec: ExportSpec | None = None,
    *,
    ssim2_bin: Path | None = None,
    cjpegli_bin: Path | None = None,
    measure_final_score: bool = False,
) -> EncodeResult:
    """Encode a lossless PNG/TIFF into final optimized JPEG without generational loss."""
    cfg = spec or ExportSpec()
    cfg.validate()
    if not src_path.is_file():
        raise FileNotFoundError(f"Lossless source image not found: {src_path}")

    t0 = time.perf_counter()
    # Pre-flight availability checks before doing heavy work
    if cfg.mode == "ssimulacra2":
        _require_ssimulacra2_bin(ssim2_bin)
    if cfg.encoder in ("jpegli", "mozjpeg"):
        ic = _require_imagecodecs()
        if cfg.encoder == "jpegli" and not getattr(ic.JPEGLI, "available", False):
            raise CompressorUnavailableError("`imagecodecs.JPEGLI` 不可用，拒绝静默降级。")
        if cfg.encoder == "mozjpeg" and not getattr(ic.MOZJPEG, "available", False):
            raise CompressorUnavailableError("`imagecodecs.MOZJPEG` 不可用，拒绝静默降级。")
    elif cfg.encoder == "cjpegli":
        if _resolve_existing_binary(cjpegli_bin, get_cjpegli_bin, "cjpegli") is None:
            raise CompressorUnavailableError(f"未找到 `cjpegli` 二进制（预期在 `{BIN_DIR}`）。")

    arr, color_mode, icc = load_lossless_image(src_path, preserve_icc=cfg.preserve_icc)
    src_bytes = src_path.stat().st_size
    warnings: list[str] = []
    iterations = 0
    final_score: float | None = None
    chosen_param: float
    chosen_bytes: bytes

    if cfg.mode == "distance":
        chosen_param = float(cfg.distance)
        chosen_bytes = _encode_once(
            arr, color_mode, icc, src_path, cfg, distance=chosen_param, quality=None, cjpegli_bin=cjpegli_bin
        )
        iterations = 1
        if measure_final_score:
            with tempfile.TemporaryDirectory(prefix="enc_m_") as td:
                td_p = Path(td)
                ref_p = _ensure_rgb_ref_png(src_path, color_mode, td_p, arr=arr, icc=icc)
                final_score = _score_encoded_bytes(ref_p, chosen_bytes, td_p, 0, ssim2_bin=ssim2_bin)
    elif cfg.mode == "quality":
        chosen_param = float(cfg.quality)
        chosen_bytes = _encode_once(
            arr, color_mode, icc, src_path, cfg, distance=None, quality=int(cfg.quality), cjpegli_bin=cjpegli_bin
        )
        iterations = 1
        if measure_final_score:
            with tempfile.TemporaryDirectory(prefix="enc_m_") as td:
                td_p = Path(td)
                ref_p = _ensure_rgb_ref_png(src_path, color_mode, td_p, arr=arr, icc=icc)
                final_score = _score_encoded_bytes(ref_p, chosen_bytes, td_p, 0, ssim2_bin=ssim2_bin)
    else:
        # Perceptual binary search targeting SSIMULACRA2 >= target_ssimulacra2
        with tempfile.TemporaryDirectory(prefix="ssim2_search_") as td:
            td_p = Path(td)
            ref_p = _ensure_rgb_ref_png(src_path, color_mode, td_p, arr=arr, icc=icc)
            if cfg.encoder in ("jpegli", "cjpegli"):
                lo = float(cfg.min_distance)
                hi = float(cfg.max_distance)
                best_ok: tuple[float, bytes, float] | None = None
                best_fallback: tuple[float, bytes, float] | None = None
                tested_lo = False

                for step in range(cfg.search_steps):
                    if step == 0 and cfg.min_distance <= cfg.distance <= cfg.max_distance:
                        mid = float(cfg.distance)
                    else:
                        mid = 0.5 * (lo + hi)
                    if abs(mid - cfg.min_distance) < 1e-4:
                        tested_lo = True
                    enc_b = _encode_once(
                        arr, color_mode, icc, src_path, cfg, distance=mid, quality=None, cjpegli_bin=cjpegli_bin
                    )
                    sc = _score_encoded_bytes(ref_p, enc_b, td_p, step, ssim2_bin=ssim2_bin)
                    iterations += 1
                    if best_fallback is None or sc > best_fallback[2]:
                        best_fallback = (mid, enc_b, sc)
                    if sc >= cfg.target_ssimulacra2:
                        if best_ok is None or len(enc_b) < len(best_ok[1]):
                            best_ok = (mid, enc_b, sc)
                        lo = mid
                        if sc <= cfg.target_ssimulacra2 + cfg.ssim2_tolerance:
                            break
                    else:
                        hi = mid
                    if hi - lo <= 0.02:
                        break

                if best_ok is None and not tested_lo:
                    enc_lo = _encode_once(
                        arr,
                        color_mode,
                        icc,
                        src_path,
                        cfg,
                        distance=cfg.min_distance,
                        quality=None,
                        cjpegli_bin=cjpegli_bin,
                    )
                    sc_lo = _score_encoded_bytes(ref_p, enc_lo, td_p, iterations, ssim2_bin=ssim2_bin)
                    iterations += 1
                    if sc_lo >= cfg.target_ssimulacra2:
                        best_ok = (cfg.min_distance, enc_lo, sc_lo)
                    elif best_fallback is None or sc_lo > best_fallback[2]:
                        best_fallback = (cfg.min_distance, enc_lo, sc_lo)

                if best_ok is not None:
                    chosen_param, chosen_bytes, final_score = best_ok
                else:
                    assert best_fallback is not None
                    chosen_param, chosen_bytes, final_score = best_fallback
                    warnings.append(
                        f"SSIMULACRA2 {final_score:.2f} < target {cfg.target_ssimulacra2:.2f} at min_distance={cfg.min_distance}"
                    )
            else:
                # mozjpeg integer quality binary search: higher quality => higher score & larger size
                lo_q = int(cfg.min_quality)
                hi_q = int(cfg.max_quality)
                best_ok_q: tuple[int, bytes, float] | None = None
                best_fb_q: tuple[int, bytes, float] | None = None
                tested_qs: set[int] = set()

                for step in range(cfg.search_steps):
                    if lo_q > hi_q:
                        break
                    if step == 0 and lo_q <= cfg.quality <= hi_q:
                        mid_q = int(cfg.quality)
                    else:
                        mid_q = (lo_q + hi_q) // 2
                    if mid_q in tested_qs:
                        break
                    tested_qs.add(mid_q)
                    enc_b = _encode_once(
                        arr, color_mode, icc, src_path, cfg, distance=None, quality=mid_q, cjpegli_bin=cjpegli_bin
                    )
                    sc = _score_encoded_bytes(ref_p, enc_b, td_p, step, ssim2_bin=ssim2_bin)
                    iterations += 1
                    if best_fb_q is None or sc > best_fb_q[2]:
                        best_fb_q = (mid_q, enc_b, sc)
                    if sc >= cfg.target_ssimulacra2:
                        if best_ok_q is None or len(enc_b) < len(best_ok_q[1]):
                            best_ok_q = (mid_q, enc_b, sc)
                        hi_q = mid_q - 1
                        if sc <= cfg.target_ssimulacra2 + cfg.ssim2_tolerance:
                            break
                    else:
                        lo_q = mid_q + 1

                if best_ok_q is None and cfg.max_quality not in tested_qs:
                    enc_hi = _encode_once(
                        arr, color_mode, icc, src_path, cfg, distance=None, quality=cfg.max_quality, cjpegli_bin=cjpegli_bin
                    )
                    sc_hi = _score_encoded_bytes(ref_p, enc_hi, td_p, iterations, ssim2_bin=ssim2_bin)
                    iterations += 1
                    if sc_hi >= cfg.target_ssimulacra2:
                        best_ok_q = (cfg.max_quality, enc_hi, sc_hi)
                    elif best_fb_q is None or sc_hi > best_fb_q[2]:
                        best_fb_q = (cfg.max_quality, enc_hi, sc_hi)

                if best_ok_q is not None:
                    q_val, chosen_bytes, final_score = best_ok_q
                    chosen_param = float(q_val)
                else:
                    assert best_fb_q is not None
                    q_val, chosen_bytes, final_score = best_fb_q
                    chosen_param = float(q_val)
                    warnings.append(
                        f"SSIMULACRA2 {final_score:.2f} < target {cfg.target_ssimulacra2:.2f} at max_quality={cfg.max_quality}"
                    )

    _atomic_write_bytes(out_path, chosen_bytes)
    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    return EncodeResult(
        src_path=str(src_path),
        out_path=str(out_path),
        encoder=cfg.encoder,
        mode=cfg.mode,
        param_value=round(float(chosen_param), 4),
        subsampling=("GRAY" if color_mode == "L" else cfg.subsampling),
        progressive=cfg.progressive,
        color_mode=color_mode,
        icc_bytes=len(icc) if icc else 0,
        src_bytes=src_bytes,
        out_bytes=len(chosen_bytes),
        ssimulacra2=round(float(final_score), 3) if final_score is not None else None,
        iterations=iterations,
        elapsed_ms=elapsed_ms,
        warnings=warnings,
    )
