"""Unit & conditional integration tests for open-source JPEG export pipeline."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent
TYPESET_ROOT = SCRIPTS_DIR.parent

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import config  # noqa: E402
from lib import jpg_compress as jc  # noqa: E402
from lib.rules import JPG_EXPORT_DEFAULTS, load_rules_config  # noqa: E402
import patch_text  # noqa: E402
import plan_runner  # noqa: E402

try:
    import imagecodecs  # type: ignore  # noqa: F401
    from PIL import Image  # noqa: F401
    _HAS_CODECS = bool(getattr(imagecodecs.JPEGLI, "available", False))
except Exception:
    _HAS_CODECS = False


class JpgCompressPureStdlibTests(unittest.TestCase):
    def test_rules_config_has_valid_jpg_export_defaults(self) -> None:
        cfg = load_rules_config()
        je = cfg.get("jpg_export")
        self.assertIsInstance(je, dict)
        self.assertEqual(je["encoder"], "jpegli")
        self.assertEqual(je["mode"], "ssimulacra2")
        self.assertEqual(je["subsampling"], "444")
        self.assertTrue(je["progressive"])
        self.assertTrue(je["preserve_icc"])
        self.assertGreaterEqual(je["target_ssimulacra2"], 80.0)
        self.assertEqual(je["max_distance"], 5.0)
        self.assertEqual(JPG_EXPORT_DEFAULTS["encoder"], "jpegli")

    def test_resolve_tool_bin_priority_env_over_local_json_over_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            local_cfg = td_p / "local.json"
            local_cfg.write_text(json.dumps({"ssimulacra2_bin": "/from_cfg/ssimulacra2.exe"}), encoding="utf-8")
            default_p = td_p / "default.exe"

            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("INDEX_X_SSIMULACRA2_BIN", None)
                self.assertEqual(config.get_ssimulacra2_bin(local_cfg_path=local_cfg), Path("/from_cfg/ssimulacra2.exe"))
                self.assertEqual(config.get_ssimulacra2_bin(local_cfg_path=td_p / "missing.json"), default_p if False else config.BIN_DIR / ("ssimulacra2.exe" if os.name == "nt" else "ssimulacra2"))

            with mock.patch.dict(os.environ, {"INDEX_X_SSIMULACRA2_BIN": "/from_env/ssim2.exe"}):
                self.assertEqual(config.get_ssimulacra2_bin(local_cfg_path=local_cfg), Path("/from_env/ssim2.exe"))

    def test_missing_imagecodecs_raises_explicit_error_without_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "sample.png"
            src.write_bytes(b"fake")
            out = td_p / "out.jpg"
            spec = jc.ExportSpec(mode="distance", distance=1.0)
            with mock.patch.object(jc, "_import_optional", return_value=(None, "ModuleNotFoundError: No module named 'imagecodecs'")):
                with self.assertRaises(jc.CompressorUnavailableError) as ctx:
                    jc.encode_image(src, out, spec)
                self.assertIn("imagecodecs", str(ctx.exception))
                self.assertFalse(out.exists())

    def test_missing_ssimulacra2_binary_raises_explicit_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "sample.png"
            src.write_bytes(b"fake")
            out = td_p / "out.jpg"
            spec = jc.ExportSpec(mode="ssimulacra2", target_ssimulacra2=85.0)
            with mock.patch.object(jc, "get_ssimulacra2_bin", return_value=td_p / "missing_ssim2.exe"), \
                 mock.patch("shutil.which", return_value=None):
                with self.assertRaises(jc.CompressorUnavailableError) as ctx:
                    jc.encode_image(src, out, spec)
                self.assertIn("ssimulacra2", str(ctx.exception))
                self.assertFalse(out.exists())

    def test_ssimulacra2_binary_search_converges_to_smallest_passing_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "sample.png"
            src.write_bytes(b"fake_png")
            out = td_p / "out.jpg"
            fake_bin = td_p / "ssimulacra2.exe"
            fake_bin.write_bytes(b"exe")

            fake_ic = mock.MagicMock()
            fake_ic.JPEGLI.available = True

            # Monotonic synthetic score: score = 96 - 8 * distance; size = int(10000 / distance)
            def fake_encode(arr, color_mode, icc, src_path, spec, *, distance, quality, cjpegli_bin=None):
                sz = max(200, int(10000 / max(0.1, float(distance))))
                tag = f"D={distance:.4f}|".encode("ascii")
                return tag + b"x" * sz

            def fake_score(ref_for_metric, encoded_bytes, tmp_dir, step_idx, *, ssim2_bin=None):
                head = encoded_bytes.split(b"|", 1)[0].decode("ascii")
                d = float(head.split("=", 1)[1])
                return 96.0 - 8.0 * d

            spec = jc.ExportSpec(
                encoder="jpegli",
                mode="ssimulacra2",
                target_ssimulacra2=85.0,
                distance=1.0,
                min_distance=0.25,
                max_distance=3.0,
                search_steps=7,
                ssim2_tolerance=0.25,
            )
            with mock.patch.object(jc, "_require_imagecodecs", return_value=fake_ic), \
                 mock.patch.object(jc, "load_lossless_image", return_value=(object(), "RGB", None)), \
                 mock.patch.object(jc, "_ensure_rgb_ref_png", return_value=src), \
                 mock.patch.object(jc, "_encode_once", side_effect=fake_encode), \
                 mock.patch.object(jc, "_score_encoded_bytes", side_effect=fake_score):
                res = jc.encode_image(src, out, spec, ssim2_bin=fake_bin)

            self.assertTrue(out.is_file())
            self.assertIsNotNone(res.ssimulacra2)
            assert res.ssimulacra2 is not None
            self.assertGreaterEqual(res.ssimulacra2, 85.0)
            self.assertLessEqual(res.ssimulacra2, 85.5)
            # True cutoff is distance = (96 - 85)/8 = 1.375
            self.assertGreater(res.param_value, 1.30)
            self.assertLessEqual(res.param_value, 1.375)

    def test_find_stale_source_for_jpg_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            staging = td_p / "staging_lossless"
            out_dir = td_p / "batch_out" / "S1"
            (staging / "S1").mkdir(parents=True)
            out_dir.mkdir(parents=True)

            psd_p = out_dir / "S1_01-Illustrations1.psd"
            jpg_p = out_dir / "S1_01-Illustrations1.jpg"
            psd_p.write_bytes(b"psd")

            # Missing JPG when batch_out PSD exists -> stale
            self.assertEqual(
                jc.find_stale_source_for_jpg("S1_01-Illustrations1.jpg", jpg_p, out_root=td_p / "batch_out", staging_root=staging),
                psd_p,
            )

            # Older JPG -> stale
            jpg_p.write_bytes(b"jpg")
            now = time.time()
            os.utime(jpg_p, (now - 10, now - 10))
            os.utime(psd_p, (now, now))
            self.assertEqual(
                jc.find_stale_source_for_jpg("S1_01-Illustrations1.jpg", jpg_p, out_root=td_p / "batch_out", staging_root=staging),
                psd_p,
            )

            # Newer JPG -> clear
            os.utime(jpg_p, (now + 5, now + 5))
            self.assertIsNone(
                jc.find_stale_source_for_jpg("S1_01-Illustrations1.jpg", jpg_p, out_root=td_p / "batch_out", staging_root=staging)
            )

            # Newer staging TIFF overrides older JPG
            tif_p = staging / "S1" / "S1_01-Illustrations1.tif"
            tif_p.write_bytes(b"tif")
            os.utime(tif_p, (now + 10, now + 10))
            self.assertEqual(
                jc.find_stale_staging_lossless("S1_01-Illustrations1.jpg", jpg_p, out_root=td_p / "batch_out", staging_root=staging),
                tif_p,
            )

    def test_patch_prepare_defaults_to_psd_composite_and_supports_legacy_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            fake_psd = td_p / "S1_01-Illustrations1.psd"
            fake_psd.write_bytes(b"8BPS")
            fake_active_patch = td_p / "active_patch.jsx"
            layers = [{"index": 0, "name": "L1", "group": "", "orient": "vertical", "bounds": [], "size": 24, "fonts": [], "text": "旧句子"}]

            with mock.patch.object(patch_text, "ACTIVE_PATCH_JSX", fake_active_patch), \
                 mock.patch.object(patch_text.hosts, "load_catalog", return_value={}), \
                 mock.patch.object(patch_text, "_extract_layers_from_psd", return_value=layers):
                args_default = patch_text.build_parser().parse_args(
                    ["prepare", "--img", "S1_01-Illustrations1.jpg", "--psd", str(fake_psd), "--replace", "旧句子", "新句子"]
                )
                rc = patch_text.cmd_prepare(args_default)
                self.assertEqual(rc, 0)
                txt_default = fake_active_patch.read_text(encoding="utf-8-sig")
                self.assertIn('export_mode: "psd_composite"', txt_default)

                args_legacy = patch_text.build_parser().parse_args(
                    ["prepare", "--img", "S1_01-Illustrations1.jpg", "--psd", str(fake_psd), "--replace", "旧句子", "新句子", "--legacy-ps-jpg", "--ps-quality", "9"]
                )
                rc2 = patch_text.cmd_prepare(args_legacy)
                self.assertEqual(rc2, 0)
                txt_legacy = fake_active_patch.read_text(encoding="utf-8-sig")
                self.assertIn('export_mode: "ps_jpg"', txt_legacy)
                self.assertIn("jpg_quality: 9", txt_legacy)

    def test_plan_normalize_defaults_to_psd_composite_and_target_size_uses_lossless_tiff(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            base_png = td_p / "base.png"
            base_png.write_bytes(b"png")
            plan_json = td_p / "demo.plan.json"
            plan_json.write_text(
                json.dumps({
                    "img_name": "S3_16-Cover.jpg",
                    "series": "S3",
                    "base_image": str(base_png),
                }),
                encoding="utf-8",
            )
            p_def = plan_runner.load_and_normalize_plan(plan_json, auto_scale=False, legacy_ps_jpg=False)
            self.assertEqual(p_def["export_mode"], "psd_composite")

            plan_scaled_json = td_p / "scaled.plan.json"
            plan_scaled_json.write_text(
                json.dumps({
                    "img_name": "S3_16-Cover.jpg",
                    "series": "S3",
                    "base_image": str(base_png),
                    "target_w": 800,
                    "target_h": 1200,
                }),
                encoding="utf-8",
            )
            p_scaled = plan_runner.load_and_normalize_plan(plan_scaled_json, auto_scale=False, legacy_ps_jpg=False)
            self.assertEqual(p_scaled["export_mode"], "lossless_tiff")

            p_leg = plan_runner.load_and_normalize_plan(plan_json, auto_scale=False, legacy_ps_jpg=True)
            self.assertEqual(p_leg["export_mode"], "ps_jpg")


@unittest.skipUnless(_HAS_CODECS, "Optional imagecodecs JPEGLI not installed in current Python")
class JpgCompressIntegrationTests(unittest.TestCase):
    def test_jpegli_preserves_rgb_444_icc_and_grayscale_mode(self) -> None:
        from PIL import Image, ImageCms

        srgb_icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)

            # RGB gradient + sharp text-like bar
            rgb_png = td_p / "rgb.png"
            rgb_im = Image.new("RGB", (128, 128), (40, 90, 180))
            for y in range(128):
                for x in range(128):
                    rgb_im.putpixel((x, y), ((x * 2) % 256, (y * 2) % 256, 160))
            rgb_im.save(rgb_png, format="PNG", icc_profile=srgb_icc)

            rgb_jpg = td_p / "rgb_out.jpg"
            res_rgb = jc.encode_image(
                rgb_png,
                rgb_jpg,
                jc.ExportSpec(encoder="jpegli", mode="distance", distance=1.0, subsampling="444", progressive=True),
            )
            self.assertEqual(res_rgb.color_mode, "RGB")
            self.assertEqual(res_rgb.subsampling, "444")
            self.assertGreater(res_rgb.icc_bytes, 0)
            with Image.open(rgb_jpg) as out_rgb:
                self.assertEqual(out_rgb.mode, "RGB")
                self.assertEqual(out_rgb.size, (128, 128))
                self.assertTrue(out_rgb.info.get("icc_profile"))
            raw_rgb = rgb_jpg.read_bytes()
            self.assertNotIn(b"adobe:ns:meta", raw_rgb)

            # Grayscale TIFF with ICC must stay single-channel L and preserve ICC
            gray_tif = td_p / "gray.tif"
            gray_im = Image.new("L", (128, 128), 240)
            for i in range(20, 100):
                gray_im.putpixel((i, i), 10)
            fake_gray_icc = b"\x00" * 64 + b"GRAYICC"
            gray_im.save(gray_tif, format="TIFF", compression="tiff_adobe_deflate", icc_profile=fake_gray_icc)

            gray_jpg = td_p / "gray_out.jpg"
            res_gray = jc.encode_image(
                gray_tif,
                gray_jpg,
                jc.ExportSpec(encoder="jpegli", mode="distance", distance=1.0, subsampling="444", progressive=True),
            )
            self.assertEqual(res_gray.color_mode, "L")
            self.assertEqual(res_gray.subsampling, "GRAY")
            self.assertEqual(res_gray.icc_bytes, len(fake_gray_icc))
            with Image.open(gray_jpg) as out_gray:
                self.assertEqual(out_gray.mode, "L")
                self.assertEqual(out_gray.size, (128, 128))
                self.assertEqual(out_gray.info.get("icc_profile"), fake_gray_icc)

    def test_load_psd_composite_rgba_slices_without_recompositing_and_tags_srgb(self) -> None:
        import struct

        # Construct a minimal 2x2 8-bit 4-channel RGB PSD (Section 5 pre-flattened RGB + alpha=128)
        w, h, ch = 2, 2, 4
        hdr = struct.pack(">4sH6sHIIHH", b"8BPS", 1, b"\x00" * 6, ch, h, w, 8, 3)
        sec2_3_4 = struct.pack(">III", 0, 0, 0)
        comp = struct.pack(">H", 0)
        r_plane = bytes([40, 40, 40, 40])
        g_plane = bytes([80, 80, 80, 80])
        b_plane = bytes([120, 120, 120, 120])
        a_plane = bytes([128, 128, 128, 128])
        psd_bytes = hdr + sec2_3_4 + comp + r_plane + g_plane + b_plane + a_plane

        with tempfile.TemporaryDirectory() as td:
            psd_p = Path(td) / "sample_4ch.psd"
            psd_p.write_bytes(psd_bytes)
            arr, color_mode, icc = jc.load_psd_composite(psd_p, preserve_icc=True)
            self.assertEqual(color_mode, "RGB")
            self.assertEqual(arr.shape, (2, 2, 3))
            # Must preserve exact RGB values [40, 80, 120] without alpha-blending with white
            self.assertEqual(tuple(int(x) for x in arr[0, 0]), (40, 80, 120))
            # Untagged RGB PSD receives default sRGB ICC profile
            self.assertIsNotNone(icc)
            assert icc is not None
            self.assertTrue(b"sRGB" in icc or "sRGB".encode("utf-16-be") in icc)


if __name__ == "__main__":
    unittest.main()
