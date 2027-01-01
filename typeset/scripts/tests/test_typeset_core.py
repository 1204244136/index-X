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
            TYPESET_ROOT / "data" / "layer_hosts.json",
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

    def test_scale_plan_camel_case_effects_and_compose_schema_fields(self) -> None:
        import math

        sample = {
            "ref_canvas": [1000, 2000],
            "target_w": 1120,
            "target_h": 1600,
            "target_dpi": 72,
            "jpg_quality": 10,
            "tcy_first_tsume": 0.85,
            "text_layers": [
                {
                    "name": "段落",
                    "area_w": 300,
                    "area_h": 400,
                    "size": 20,
                    "leading": 0,
                    "spans": [
                        {"from": 0, "to": 2, "size": 18, "leading": 24, "tracking": 45, "mojiZume": 0.5},
                        {"from": 2, "to": 4, "size": 16, "leading": 0},
                    ],
                    "effects": {
                        "stroke": {"size": 3, "opacity": 80},
                        "outerGlow": {"blur": 10, "choke": 2, "opacity": 75, "range": 50},
                        "dropShadow": {"distance": 4, "choke": 1, "blur": 6, "angle": 120, "opacity": 90},
                        "gradientOverlay": {"angle": 90, "scale": 100, "offsetY": -10, "stops": [{"position": 0, "color": [0, 0, 0]}]},
                    },
                },
                {
                    "name": "作者",
                    "flush_author": True,
                    "size": 56,
                    "line2_prefix_size": 29,
                    "line2_name_size": 34,
                    "line2_leading": 40,
                    "line2_tracking": 400,
                },
            ],
            "vector_frames": [
                {
                    "min_w": 90,
                    "min_h": 150,
                    "stroke_width": 3,
                    "stroke_opacity": 100,
                    "opacity": 85,
                    "dropShadow": {"distance": 2, "choke": 3, "blur": 11, "opacity": 96},
                }
            ],
            "vector_shapes": [
                {
                    "name": "圆环",
                    "ellipse": {"cx": 300, "cy": 400, "rx": 100, "ry": 200, "rotation": 30, "width": 6},
                    "effects": {"outerGlow": {"blur": 8, "choke": 1, "opacity": 70}},
                },
                {
                    "name": "历史椭圆",
                    "ellipse": {"x": 10, "y": 20, "width": 100, "height": 50},
                },
            ],
            "donor_clones": [
                {"x": 100, "y": 200, "scale": 0.5},
                {
                    "x": 100,
                    "y": 200,
                    "target_h": 500,
                    "scale": 0.5,
                    "group_gradient": {"angle": -90, "scale": 32, "offsetY": -31, "stops": [{"position": 48, "color": [1, 0, 5]}]},
                },
            ],
        }
        # 非等比缩放：sx=2.0, sy=0.5, s=1.25
        scaled = scale_plan_to_canvas(sample, 2000, 1000)
        # 顶层输出尺寸与参数不缩放
        self.assertEqual(scaled["target_w"], 1120)
        self.assertEqual(scaled["target_h"], 1600)
        self.assertEqual(scaled["target_dpi"], 72)
        self.assertEqual(scaled["jpg_quality"], 10)
        self.assertEqual(scaled["tcy_first_tsume"], 0.85)
        # text_layers
        ly0 = scaled["text_layers"][0]
        self.assertEqual(ly0["area_w"], 600.0)
        self.assertEqual(ly0["area_h"], 200.0)
        self.assertEqual(ly0["leading"], 0)
        self.assertEqual(ly0["spans"][0]["size"], 22.5)
        self.assertEqual(ly0["spans"][0]["leading"], 30.0)
        self.assertEqual(ly0["spans"][0]["tracking"], 45)
        self.assertEqual(ly0["spans"][0]["mojiZume"], 0.5)
        self.assertEqual(ly0["spans"][1]["leading"], 0)
        self.assertEqual(ly0["effects"]["stroke"], {"size": 3.75, "opacity": 80})
        self.assertEqual(ly0["effects"]["outerGlow"], {"blur": 12.5, "choke": 2.5, "opacity": 75, "range": 50})
        self.assertEqual(ly0["effects"]["dropShadow"], {"distance": 5.0, "choke": 1.25, "blur": 7.5, "angle": 120, "opacity": 90})
        self.assertEqual(ly0["effects"]["gradientOverlay"], sample["text_layers"][0]["effects"]["gradientOverlay"])
        ly1 = scaled["text_layers"][1]
        self.assertEqual(ly1["line2_prefix_size"], 36.25)
        self.assertEqual(ly1["line2_name_size"], 42.5)
        self.assertEqual(ly1["line2_leading"], 50.0)
        self.assertEqual(ly1["line2_tracking"], 400)
        # vector_frames
        vf0 = scaled["vector_frames"][0]
        self.assertEqual(vf0["min_w"], 180.0)
        self.assertEqual(vf0["min_h"], 75.0)
        self.assertEqual(vf0["stroke_width"], 3.75)
        self.assertEqual(vf0["stroke_opacity"], 100)
        self.assertEqual(vf0["opacity"], 85)
        self.assertEqual(vf0["dropShadow"], {"distance": 2.5, "choke": 3.75, "blur": 13.75, "opacity": 96})
        # vector_shapes: 旋转椭圆与历史椭圆
        el0 = scaled["vector_shapes"][0]["ellipse"]
        theta = math.radians(30)
        self.assertEqual(el0["cx"], 600.0)
        self.assertEqual(el0["cy"], 200.0)
        self.assertEqual(el0["rx"], round(100 * math.hypot(2.0 * math.cos(theta), 0.5 * math.sin(theta)), 3))
        self.assertEqual(el0["ry"], round(200 * math.hypot(2.0 * math.sin(theta), 0.5 * math.cos(theta)), 3))
        self.assertEqual(el0["rotation"], 30)
        self.assertEqual(el0["width"], 7.5)
        self.assertEqual(scaled["vector_shapes"][0]["effects"]["outerGlow"], {"blur": 10.0, "choke": 1.25, "opacity": 70})
        el1 = scaled["vector_shapes"][1]["ellipse"]
        self.assertEqual(el1, {"x": 20.0, "y": 10.0, "width": 200.0, "height": 25.0})
        # donor_clones
        self.assertEqual(scaled["donor_clones"][0]["scale"], 0.625)
        self.assertEqual(scaled["donor_clones"][1]["target_h"], 250.0)
        self.assertEqual(scaled["donor_clones"][1]["scale"], 0.5)
        self.assertEqual(scaled["donor_clones"][1]["group_gradient"], sample["donor_clones"][1]["group_gradient"])

    def test_scale_real_plans_s3_16_and_s4_07(self) -> None:
        s3_raw = json.loads((TYPESET_ROOT / "plans" / "S3_16-Illustrations1.plan.json").read_text(encoding="utf-8"))
        s3_orig = json.dumps(s3_raw, sort_keys=True)
        rw, rh = s3_raw["ref_canvas"]
        s3_scaled = scale_plan_to_canvas(s3_raw, rw * 2, rh * 2)
        self.assertEqual(json.dumps(s3_raw, sort_keys=True), s3_orig)
        self.assertEqual(s3_scaled["vector_frames"][1]["min_w"], s3_raw["vector_frames"][1]["min_w"] * 2)
        self.assertEqual(s3_scaled["vector_frames"][1]["stroke_width"], s3_raw["vector_frames"][1]["stroke_width"] * 2)
        self.assertEqual(s3_scaled["vector_frames"][1]["dropShadow"]["blur"], s3_raw["vector_frames"][1]["dropShadow"]["blur"] * 2)
        self.assertEqual(s3_scaled["vector_frames"][1]["dropShadow"]["choke"], s3_raw["vector_frames"][1]["dropShadow"]["choke"] * 2)

        s4_raw = json.loads((TYPESET_ROOT / "plans" / "S4_07-Cover.plan.json").read_text(encoding="utf-8"))
        s4_orig = json.dumps(s4_raw, sort_keys=True)
        rw4, rh4 = s4_raw["ref_canvas"]
        s4_scaled = scale_plan_to_canvas(s4_raw, rw4 * 2, rh4 * 2, align_transform={"scale": 1.5, "tx": 10, "ty": -20})
        self.assertEqual(json.dumps(s4_raw, sort_keys=True), s4_orig)
        orig_el = s4_raw["vector_shapes"][0]["ellipse"]
        new_el = s4_scaled["vector_shapes"][0]["ellipse"]
        self.assertEqual(new_el["cx"], round(orig_el["cx"] * 1.5 + 10, 2))
        self.assertEqual(new_el["cy"], round(orig_el["cy"] * 1.5 - 20, 2))
        self.assertEqual(new_el["rx"], round(orig_el["rx"] * 1.5, 3))
        self.assertEqual(new_el["ry"], round(orig_el["ry"] * 1.5, 3))
        self.assertEqual(new_el["width"], round(orig_el["width"] * 1.5, 3))
        self.assertEqual(new_el["rotation"], orig_el["rotation"])
        orig_pt = s4_raw["vector_shapes"][1]["points"][0]
        self.assertEqual(
            s4_scaled["vector_shapes"][1]["points"][0],
            [round(orig_pt[0] * 1.5 + 10, 2), round(orig_pt[1] * 1.5 - 20, 2)],
        )
        self.assertEqual(s4_scaled["donor_clones"][0]["group_gradient"], s4_raw["donor_clones"][0]["group_gradient"])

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

    def test_update_mapping_doc_with_tsv_companion(self) -> None:
        import deploy

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            doc = root / "illustration-text-mapping.md"
            tsv = root / "illustration-text-mapping.tsv"
            doc.write_text(
                "\n".join([
                    "# 映射",
                    "",
                    "经核查后**需要重新嵌字的图片清单**（共 **2 张**）。",
                    "",
                    "## 4. 映射表",
                    "",
                    "数据见 TSV。",
                    "",
                    "## 5. 需要重新嵌字的图片清单",
                    "",
                    "现行中文彩图有 **2 张**待重新嵌字（**高 1 张**、**中 1 张**）。",
                    "",
                    "| 卷号 | 中文图片 | 优先级 | 类别 | 当前图上问题 | 建议修改／参考文本 | 映射表行位 |",
                    "| --- | --- | --- | --- | --- | --- | --- |",
                    "| S4_06 | S4_06-Illustrations1.jpg | 中 | 对话气泡 | 旧 | 新 | S4_06-03.xhtml:1 |",
                    "| S5_01_03 | S5_01_03-Contents.jpg | 高 | 图文说明 | 旧 | 新 | S5_01_03-04.xhtml:1 |",
                    "",
                    "## 6. 覆盖统计",
                    "",
                    "- 嵌字状态分布：`无需重嵌` 0 条、`待重新嵌字` 2 条、`同图它处待重嵌` 0 条、`已无中文图` 0 条、`无中文对照` 0 条。",
                    "- 中文全库（含预发布卷）共 **303 张**彩插：已纳入 2 张；第五节列出待重新嵌字图片 **2 张**。",
                    "",
                    "| 卷号 | 映射记录 | 中文彩图总数 | 已入映射中文图 | 待重嵌图片数 |",
                    "| --- | --- | --- | --- | --- |",
                    "| S4_06 | 1 | 3 | 1 | 1 |",
                    "| S5_01_03 | 1 | 2 | 1 | 1 |",
                    "",
                    "## 7. 维护与门禁",
                ]) + "\n",
                encoding="utf-8",
            )
            deploy.cim.write_tsv_rows(tsv, [
                {
                    "卷号": "S4_06", "日文图片": "—", "日文图片文字": "—", "日文正文文件": "—", "日文行号": "—",
                    "日文正文原句": "—", "中文图片": "S4_06-Illustrations1.jpg", "中文图片文字": "旧",
                    "中文正文文件": "S4_06-03.xhtml", "中文行号": "1", "中文正文原句": "新", "嵌字状态": "待重新嵌字", "备注": "",
                    "必须PS原因": "纵中横",
                },
                {
                    "卷号": "S5_01_03", "日文图片": "—", "日文图片文字": "—", "日文正文文件": "—", "日文行号": "—",
                    "日文正文原句": "—", "中文图片": "S5_01_03-Contents.jpg", "中文图片文字": "旧",
                    "中文正文文件": "S5_01_03-04.xhtml", "中文行号": "1", "中文正文原句": "新", "嵌字状态": "待重新嵌字", "备注": "",
                    "必须PS原因": "已核无需",
                },
            ])

            orig_md = doc.read_text(encoding="utf-8")
            orig_tsv = tsv.read_text(encoding="utf-8")
            ok_dry, notes_dry = deploy._update_mapping_doc(
                [("S4_06", "S4_06-Illustrations1.jpg")], False, mapping_doc=doc, mapping_tsv=tsv
            )
            self.assertTrue(ok_dry)
            self.assertTrue(any("S4_06-Illustrations1.jpg" in n for n in notes_dry))
            self.assertEqual(doc.read_text(encoding="utf-8"), orig_md)
            self.assertEqual(tsv.read_text(encoding="utf-8"), orig_tsv)

            ok_apply, _notes = deploy._update_mapping_doc(
                [("S4_06", "S4_06-Illustrations1.jpg")], True, mapping_doc=doc, mapping_tsv=tsv,
                changed_images={"S4_06-Illustrations1.jpg"},
            )
            self.assertTrue(ok_apply)
            updated_rows, errs = deploy.cim.read_tsv_rows(tsv)
            self.assertEqual(errs, [])
            by_img = {r["中文图片"]: r["嵌字状态"] for r in updated_rows}
            self.assertEqual(by_img["S4_06-Illustrations1.jpg"], "无需重嵌")
            self.assertEqual(by_img["S5_01_03-Contents.jpg"], "待重新嵌字")
            self.assertEqual([r["必须PS原因"] for r in updated_rows], ["待核", "已核无需"])
            updated_md = doc.read_text(encoding="utf-8")
            self.assertIn("**需要重新嵌字的图片清单**（共 **1 张**）", updated_md)
            self.assertIn("现行中文彩图有 **1 张**待重新嵌字（**高 1 张**）。", updated_md)
            self.assertIn("`无需重嵌` 1 条、`待重新嵌字` 1 条", updated_md)
            self.assertIn("第五节列出待重新嵌字图片 **1 张**", updated_md)
            self.assertIn("| S4_06 | 1 | 3 | 1 | 0 |", updated_md)
            self.assertIn("| S5_01_03 | 1 | 2 | 1 | 1 |", updated_md)

    def test_plan_runner_import_and_normalize_without_cv_deps(self) -> None:
        import plan_runner

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            base_png = td_p / "base.png"
            base_png.write_bytes(b"png")
            plan_json = td_p / "sample.plan.json"
            plan_json.write_text(
                json.dumps({"img_name": "S1_01-Cover.jpg", "series": "S1", "base_image": str(base_png)}),
                encoding="utf-8",
            )
            plan = plan_runner.load_and_normalize_plan(plan_json, auto_scale=False)
            self.assertEqual(plan["export_mode"], "psd_composite")

    def test_make_compare_sheets_loads_tsv_without_creating_dir(self) -> None:
        import make_compare_sheets as mcs

        jp_map = mcs.load_doc_jp_map()
        self.assertGreater(len(jp_map), 100)

    def test_psd_binary_populates_eff_size_from_matrix(self) -> None:
        import struct
        from lib import psd_binary

        txt_utf16 = "甲".encode("utf-16-be")
        engine = (
            b"/FontSet [ << /Name (TestFont) >> ] "
            b"/EngineDict << /StyleRun << /RunLengthArray [ 1 ] "
            b"/RunArray [ << /StyleSheet << /StyleSheetData << /Font 0 /FontSize 20.0 >> >> >> ] >> >>"
        )
        tysh_payload = (
            struct.pack(">H6d", 1, 1.5, 0.0, 0.0, 1.5, 0.0, 0.0)
            + b"Txt TEXT"
            + struct.pack(">I", 1)
            + txt_utf16
            + engine
        )
        if len(tysh_payload) % 2:
            tysh_payload += b"\x00"
        name_b = b"L1"
        name_padded = bytes([len(name_b)]) + name_b
        while len(name_padded) % 4 != 0:
            name_padded += b"\x00"
        extra = (
            struct.pack(">II", 0, 0)
            + name_padded
            + b"8BIMlyid" + struct.pack(">II", 4, 137)
            + b"8BIMTySh"
            + struct.pack(">I", len(tysh_payload))
            + tysh_payload
        )
        layer_rec = (
            struct.pack(">iiiiH", 0, 0, 10, 10, 0)
            + b"8BIMnorm"
            + bytes([255, 0, 0, 0])
            + struct.pack(">I", len(extra))
            + extra
        )
        lmi = struct.pack(">h", 1) + layer_rec
        if len(lmi) % 2:
            lmi += b"\x00"
        layer_info = struct.pack(">I", len(lmi)) + lmi
        lmi_section = struct.pack(">I", len(layer_info) + 4) + layer_info + struct.pack(">I", 0)
        psd = (
            struct.pack(">4sH6sHIIHH", b"8BPS", 1, b"\x00" * 6, 3, 10, 10, 8, 3)
            + struct.pack(">II", 0, 0)
            + lmi_section
            + struct.pack(">H", 0)
        )
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "demo.psd"
            p.write_bytes(psd)
            info = psd_binary.parse_psd_detailed(p, use_cache=False)
        self.assertEqual(len(info["layers"]), 1)
        self.assertEqual(info["layers"][0]["layer_id"], 137)
        rn = info["layers"][0]["runs"][0]
        self.assertEqual(rn["font_size"], 20.0)
        self.assertEqual(rn["eff_size"], 30.0)


if __name__ == "__main__":
    unittest.main()
