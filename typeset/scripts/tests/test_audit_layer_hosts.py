"""Command-level regression tests with isolated inventories, indexes and mapping files."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_layer_hosts as audit


class AuditLayerHostsCommandTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.catalog = root / "layer_hosts.json"
        self.tsv = root / "mapping.tsv"
        self.image = root / "EPUB/【S1_01】示例/OEBPS/Images/S1_01-Contents.jpg"
        self.image.parent.mkdir(parents=True)
        self.image.write_bytes(b"edition")
        self.name = self.image.name
        self.row = {
            "卷号": "S1_01", "中文图片": self.name, "中文图片文字": "一句话",
            "中文行号": "—", "日文行号": "—", "嵌字状态": "无需重嵌",
            "备注": "保留", audit.hosts.COLUMN: "待核",
        }
        self.record = {
            "jpg": audit.hosts.fingerprint(self.image), "psd": "source",
            "layers": {"L1": [2, "ok"], "L3": [4, "tcy+tsume"]},
            "links": {audit.hosts.row_key(self.row): ["L1"]},
        }
        audit.write_catalog({self.name: self.record}, self.catalog)
        audit.cim.write_tsv_rows(self.tsv, [self.row])
        load = audit.hosts.load_catalog
        self.enterContext(patch.object(audit, "EPUB_DIR", root / "EPUB"))
        self.enterContext(patch.object(audit, "MAPPING_TSV", self.tsv))
        self.enterContext(patch.object(audit.hosts, "CATALOG", self.catalog))
        self.enterContext(patch.object(audit.hosts, "load_catalog", side_effect=lambda: load(self.catalog)))
        self.scan = self.enterContext(patch.object(audit, "scan_image"))

    def invoke(self, *args, error=False):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            if error:
                with self.assertRaises(SystemExit) as ex:
                    audit.main(list(args))
                self.assertEqual(ex.exception.code, 2)
            else:
                self.assertEqual(audit.main(list(args)), 0)
        return buf.getvalue()

    def snapshot(self):
        return self.catalog.read_bytes(), self.tsv.read_bytes()

    def test_default_and_filter_only_report_without_writes(self):
        original = self.snapshot()
        self.assertIn("2 个可见文字层", self.invoke())
        view = self.invoke("--img", self.name, "--only", "tcy")
        self.assertIn("L3 #4", view)
        self.assertNotIn("L1 #2", view)
        self.assertIn("映射第 2 行 L1 已核无需", view)
        self.assertIn("差异 1 行", view)
        self.scan.assert_not_called()
        self.assertEqual(self.snapshot(), original)

    def test_project_applies_only_to_mapping_and_invalidates_changed_image(self):
        before = self.catalog.read_bytes()
        self.assertIn("已更新 1 行", self.invoke("--project", "--all", "--apply"))
        row = audit.cim.read_tsv_rows(self.tsv)[0][0]
        self.assertEqual((row["备注"], row[audit.hosts.COLUMN]), ("保留", "已核无需"))
        self.assertIn("已更新 0 行", self.invoke("--project", "--all", "--apply"))
        self.image.write_bytes(b"new edition")
        self.assertIn("待核", self.invoke("--project", "--img", self.name, "--apply"))
        self.assertEqual(audit.cim.read_tsv_rows(self.tsv)[0][0][audit.hosts.COLUMN], "待核")
        self.assertEqual(self.catalog.read_bytes(), before)
        self.scan.assert_not_called()

    def test_inconclusive_rescan_keeps_prior_evidence_and_skips_projection(self):
        original = self.snapshot()
        self.scan.return_value = ({}, "缺工程")
        view = self.invoke("--scan", "--all", "--apply")
        self.assertIn("保留原记录，未重核", view)
        self.assertIn("已更新 0 行", view)
        self.assertIn("不覆盖已有证据", self.invoke("--scan", "--img", self.name, "--apply", error=True))
        self.assertEqual(self.snapshot(), original)

    def test_scanner_success_annotation_and_failure_before_batch_write(self):
        original = self.snapshot()
        self.scan.return_value = (self.record, "终稿")
        self.invoke("--scan", "--img", self.name, "--require", "L1=frame")
        self.assertEqual(self.snapshot(), original)
        self.invoke("--scan", "--img", self.name, "--require", "L1=frame", "--apply")
        data = audit.hosts.load_catalog()[self.name]
        self.assertEqual(data["layers"], {"L1": [2, "frame"], "L3": [4, "tcy+tsume"]})
        self.assertEqual(audit.cim.read_tsv_rows(self.tsv)[0][0][audit.hosts.COLUMN], "联动矢量框")
        before = self.snapshot()
        self.image.with_name("S1_01-Illustrations1.jpg").write_bytes(b"second")
        self.scan.side_effect = [({**self.record, "psd": "new"}, "终稿"), OSError("unreadable")]
        self.assertIn("读取失败", self.invoke("--scan", "--all", "--apply", error=True))
        self.assertEqual(self.snapshot(), before)

    def test_invalid_options_and_missing_requested_image_do_not_scan(self):
        original = self.snapshot()
        for args in [
            ["--apply"], ["--scan", "--apply"], ["--scan", "--project"],
            ["--all", "--img", self.name], ["--project", "--products", "staged"],
            ["--scan", "--all", "--confirm-source"], ["--require", "L1=frame"],
            ["--scan", "--img", "missing.jpg"], ["--only", "invalid"],
        ]:
            with self.subTest(args=args):
                self.invoke(*args, error=True)
        self.scan.assert_not_called()
        self.assertEqual(self.snapshot(), original)

    def test_invalid_index_or_layer_annotation_cannot_overwrite_files(self):
        original = self.snapshot()
        self.scan.return_value = (self.record, "终稿")
        for option in ["L1=typo", "L404=render"]:
            self.invoke("--scan", "--img", self.name, "--require", option, "--apply", error=True)
        self.assertEqual(self.snapshot(), original)
        self.catalog.write_bytes(b"broken")
        self.assertIn("未覆盖", self.invoke("--project", "--all", "--apply", error=True))
        self.assertEqual(self.snapshot(), (b"broken", original[1]))
