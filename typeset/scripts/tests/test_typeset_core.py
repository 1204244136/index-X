"""Core pure-Python & desensitization unit tests for index-X/typeset."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent
TYPESET_ROOT = SCRIPTS_DIR.parent
INDEX_X_ROOT = TYPESET_ROOT.parent

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from lib.es3_literal import to_es3_literal  # noqa: E402
from lib.plan_scale import scale_plan_to_canvas  # noqa: E402
from lib.psd_locate import PSD_OVERRIDE, resolve_psd  # noqa: E402
from lib.rules import verify_jsx_boms  # noqa: E402
import workflow  # noqa: E402


_SENSITIVE_PATTERNS = re.compile(
    r"12042|C:\\Users|C:/Users|c:/Users|c:\\Users|Downloads|img2epub|Baka-Tsuki|baka-tsuki|alisaitteke|\.gemini|翻译与修嵌规范|杂项|index-X-typeset"
)


class TypesetCoreTests(unittest.TestCase):
    def test_plan_literal_preserves_special_characters_and_photoshop_returns(self) -> None:
        text = '甲\r\n乙\n丙\r丁\t"\\\x00\u2028\u2029\ud800'
        literal = to_es3_literal(text)
        self.assertEqual(literal, r'"甲\r乙\r丙\r丁\t\"\\\u0000\u2028\u2029\ud800"')
        self.assertEqual(json.loads(literal), text.replace("\r\n", "\r").replace("\n", "\r"))

    def test_plan_literal_preserves_nested_layout_and_quotes_non_identifier_keys(self) -> None:
        self.assertEqual(to_es3_literal({
            "layers": [{"text": ["甲", 12, 0.5, True, False]}, None],
            "key\n": {}, "日\u2028文": [],
        }), '{\n    layers: [\n        {\n'
            '            text: ["甲", 12, 0.5, true, false]\n        },\n        null\n    ],\n'
            '    "key\\r": {},\n    "日\\u2028文": []\n}')

    def test_plan_literal_quotes_es3_reserved_word_keys(self) -> None:
        literal = to_es3_literal({
            "old": "甲",
            "new": "乙",
            "default": 1,
            "class": "x",
            "null": None,
            "true": True,
        })
        self.assertEqual(
            literal,
            '{\n    old: "甲",\n    "new": "乙",\n    "default": 1,\n    "class": "x",\n    "null": null,\n    "true": true\n}',
        )

    def test_all_jsx_have_utf8_bom(self) -> None:
        missing = verify_jsx_boms(fix=False, repo_root=TYPESET_ROOT)
        self.assertEqual(missing, [], f"JSX files missing UTF-8 BOM: {missing}")

    def test_json_configs_valid_and_desensitized(self) -> None:
        json_files = [
            TYPESET_ROOT / "data" / "rules_config.json",
            *sorted((TYPESET_ROOT / "data" / "layouts").glob("*.json")),
            *sorted((TYPESET_ROOT / "plans").glob("*.plan.json")),
        ]
        self.assertGreaterEqual(len(json_files), 8)
        for jf in json_files:
            raw = jf.read_text(encoding="utf-8")
            parsed = json.loads(raw)
            self.assertIsInstance(parsed, dict, str(jf))
            m = _SENSITIVE_PATTERNS.search(raw)
            self.assertIsNone(m, f"Sensitive pattern {m.group(0) if m else ''} found in {jf}")

    def test_no_sensitive_strings_in_tracked_sources(self) -> None:
        scan_roots = [
            TYPESET_ROOT / "scripts",
            TYPESET_ROOT / "jsx",
            TYPESET_ROOT / "plans",
            TYPESET_ROOT / "README.md",
            TYPESET_ROOT / "patch_text.jsx",
            INDEX_X_ROOT / "docs" / "typeset-typography-spec.md",
            INDEX_X_ROOT / "docs" / "agents" / "typeset-maintenance.md",
            INDEX_X_ROOT / ".agents" / "skills" / "typeset-text-sync",
            INDEX_X_ROOT / ".agents" / "skills" / "typeset-from-clean",
        ]
        files: list[Path] = []
        for root in scan_roots:
            if root.is_file():
                files.append(root)
            elif root.is_dir():
                for ext in ("*.py", "*.jsx", "*.json", "*.md", "*.svg"):
                    files.extend(p for p in root.rglob(ext) if "__pycache__" not in p.parts)
        for fp in files:
            # Skip self (contains the regex definition)
            if fp.resolve() == Path(__file__).resolve():
                continue
            txt = fp.read_text(encoding="utf-8-sig")
            m = _SENSITIVE_PATTERNS.search(txt)
            self.assertIsNone(m, f"Sensitive match {m.group(0) if m else ''} in {fp}")

    def test_scale_plan_to_canvas_proportional_and_pure(self) -> None:
        sample = {
            "img_name": "S3_16-Illustrations1.jpg",
            "series": "S3",
            "ref_canvas": [2000, 1000],
            "text_layers": [
                {
                    "name": "台词",
                    "x": 1000,
                    "y": 500,
                    "size": 40,
                    "leading": 50,
                    "bounds": [900, 400, 1100, 600],
                    "effects": {"stroke": {"size": 4}, "outer_glow": {"size": 10, "spread": 2}},
                }
            ],
            "vector_frames": [{"x": 100, "y": 200, "w": 300, "h": 400, "pad_x": 10, "pad_y": 20, "radius": 8}],
            "donor_clones": [{"x": 200, "y": 100, "target_w": 500}],
        }
        scaled = scale_plan_to_canvas(sample, 4000, 2000)
        # Input must remain untouched
        self.assertEqual(sample["text_layers"][0]["x"], 1000)
        self.assertEqual(sample["ref_canvas"], [2000, 1000])
        # Scaled outputs
        self.assertEqual(scaled["ref_canvas"], [4000, 2000])
        self.assertEqual(scaled["text_layers"][0]["x"], 2000.0)
        self.assertEqual(scaled["text_layers"][0]["y"], 1000.0)
        self.assertEqual(scaled["text_layers"][0]["size"], 80.0)
        self.assertEqual(scaled["text_layers"][0]["bounds"], [1800.0, 800.0, 2200.0, 1200.0])
        self.assertEqual(scaled["text_layers"][0]["effects"]["stroke"]["size"], 8.0)
        self.assertEqual(scaled["vector_frames"][0]["w"], 600.0)
        self.assertEqual(scaled["donor_clones"][0]["target_w"], 1000.0)

    def test_scale_plan_with_align_transform(self) -> None:
        sample = {
            "ref_canvas": [1000, 1000],
            "text_layers": [{"x": 100, "y": 200, "size": 30}],
        }
        scaled = scale_plan_to_canvas(sample, 2000, 2000, align_transform={"scale": 1.5, "tx": 20, "ty": -10})
        self.assertEqual(scaled["text_layers"][0]["x"], 170.0)
        self.assertEqual(scaled["text_layers"][0]["y"], 290.0)
        self.assertEqual(scaled["text_layers"][0]["size"], 45.0)

    def test_psd_locate_missing_root_graceful(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing_dir = Path(td) / "nonexistent"
            self.assertIsNone(resolve_psd("S1_01-Contents.jpg", psd_root=missing_dir))
            self.assertIn("s1_12-illustrations1.jpg", PSD_OVERRIDE)

    def test_workflow_passthrough_forwards_leading_flags(self) -> None:
        cases = [
            (["locate", "--img", "S1_01-Illustrations1.jpg"], "patch_text.py", ["locate", "--img", "S1_01-Illustrations1.jpg"]),
            (["locate", "--help"], "patch_text.py", ["locate", "--help"]),
            (["patch", "--img", "S1_01-Illustrations1.jpg", "--replace", "a", "b"], "patch_text.py", ["prepare", "--img", "S1_01-Illustrations1.jpg", "--replace", "a", "b"]),
            (["sync-diff", "--diff", "HEAD"], "patch_text.py", ["sync-from-diff", "--diff", "HEAD"]),
            (["probe", "--clean", "x.jpg", "--vol", "S3_16"], "plan_runner.py", ["probe", "--clean", "x.jpg", "--vol", "S3_16"]),
            (["context", "--vol", "S3_16", "--json"], "deploy.py", ["context", "--vol", "S3_16", "--json"]),
            (["gate", "--diff", "HEAD"], "deploy.py", ["gate", "--diff", "HEAD"]),
            (["check-env", "--json"], "compress_jpg.py", ["check-env", "--json"]),
            (["encode", "S1_01-Illustrations1.jpg"], "compress_jpg.py", ["encode", "S1_01-Illustrations1.jpg"]),
            (["benchmark", "--vol", "S1_01"], "compress_jpg.py", ["benchmark", "--vol", "S1_01"]),
        ]
        for argv, expected_script, expected_args in cases:
            with self.subTest(argv=argv), mock.patch.object(workflow, "_delegate", return_value=0) as mocked:
                rc = workflow.main(argv)
                self.assertEqual(rc, 0)
                mocked.assert_called_once_with(expected_script, expected_args)

    def test_deploy_gate_invokes_unified_preflight_and_fixes_book_flag(self) -> None:
        import deploy

        with mock.patch.object(deploy.subprocess, "run") as mocked:
            mocked.return_value.returncode = 0
            rc = deploy.cmd_gate(deploy.build_parser().parse_args(["gate", "--diff", "HEAD"]))
            self.assertEqual(rc, 0)
            cmd = mocked.call_args.args[0]
            self.assertEqual(Path(cmd[1]).name, "publish_preflight.py")
            self.assertIn("--from-git", cmd)
            self.assertIn("--diff", cmd)

        with mock.patch.object(deploy.subprocess, "run") as mocked:
            mocked.return_value.returncode = 0
            rc = deploy.cmd_gate(deploy.build_parser().parse_args(["gate", "--book", "S9_99_MISSING", "--diff", "HEAD"]))
            self.assertEqual(rc, 0)
            cmd = mocked.call_args.args[0]
            self.assertEqual(Path(cmd[1]).name, "check_illustration_mapping.py")
            self.assertIn("--book", cmd)
            self.assertNotIn("--books", cmd)

    def test_deploy_sync_psd_overwrites_directly_without_bak(self) -> None:
        import deploy

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out_root = root / "batch_out"
            series_dir = out_root / "S3"
            series_dir.mkdir(parents=True)
            src_jpg = series_dir / "S3_12-Illustrations1.jpg"
            src_psd = series_dir / "S3_12-Illustrations1.psd"
            src_jpg.write_bytes(b"JPG")
            src_psd.write_bytes(b"NEW_PSD")

            epub_root = root / "EPUB"
            (epub_root / "【S3_12】测试" / "OEBPS" / "Images").mkdir(parents=True)

            psd_dir = root / "OneDrive工程" / "【S3_12】测试"
            psd_dir.mkdir(parents=True)
            target_psd = psd_dir / "S3_12-Illustrations1.psd"
            target_psd.write_bytes(b"OLD_PSD")

            with (
                mock.patch.object(deploy, "OUT_ROOT", out_root),
                mock.patch.object(deploy, "EPUB_DIR", epub_root),
                mock.patch.object(deploy, "resolve_onedrive_psd", return_value=target_psd),
                mock.patch.object(deploy, "find_stale_staging_png", return_value=None),
                mock.patch.object(deploy.Image, "open", return_value=SimpleNamespace(size=(100, 100))),
            ):
                args = deploy.build_parser().parse_args(
                    ["deploy", "S3_12-Illustrations1.jpg", "--sync-psd", "--apply", "--no-gate"]
                )
                rc = deploy.cmd_deploy(args)

            self.assertEqual(rc, 0)
            self.assertEqual(target_psd.read_bytes(), b"NEW_PSD")
            self.assertEqual(list(psd_dir.glob("*.bak.psd")), [])


if __name__ == "__main__":
    unittest.main()
