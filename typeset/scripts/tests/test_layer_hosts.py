"""Layer attribution and evidence invalidation independent of external PSDs and editors."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audit_layer_hosts as audit
import patch_text
from lib import layer_hosts as layers
from lib.layer_hosts import hosts


def layer(lid, text, **style):
    run = {"from": 0, "to": len(text), "font": "Example", "font_size": 32,
           "tsume": 0, "baseline_dir": 2, **style}
    return {"idx": lid + 1, "layer_id": lid, "text": text, "raw_orientation": "V",
            "is_text": True, "runs": [run]}


class LayerHostTests(unittest.TestCase):
    def test_native_glyph_attributes_are_local_to_the_linked_layers(self):
        image = "S2_19-Contents.jpg"
        rows = [{"中文图片": image, "中文图片文字": t} for t in ("普通", "「原句！！」", "标题", "「原句！！」标题")]
        parsed = {"layers": [layer(2, "普通"), layer(4, "「原句！！」", baseline_dir=3),
                             layer(7, "标题", tsume=0.5)]}
        rec = layers.layer_record(parsed, rows)
        results = [hosts.project(r, {image: rec}) for r in rows]
        self.assertEqual(results, ["已核无需", "纵中横", "标点压缩（Tsume）", "纵中横、标点压缩（Tsume）"])
        self.assertEqual(hosts.project(dict(rows[0], 中文正文原句="新译"), {image: rec}), "待核")
        audit.annotate(rec, "L2", "font")
        self.assertIn("原字体", hosts.project(rows[0], {image: rec}))
        self.assertEqual(hosts.project(rows[1], {image: rec}), "纵中横")
        audit.annotate(rec, "L2", "auto")
        self.assertEqual(hosts.project(rows[0], {image: rec}), "已核无需")

    def test_incomplete_and_hidden_layers_are_not_assumed_safe(self):
        hidden = [{"lsct": 3}, layer(3, "隐藏"), {"lsct": 1, "visible": False}]
        rec = layers.layer_record({"layers": hidden + [layer(4, "甲乙", to=1),
                                   layer(5, "乙", font_size=None), layer(6, "丙"), layer(6, "丁", tsume=1)]}, [])
        self.assertNotIn("L3", rec["layers"])
        self.assertEqual(rec["layers"]["L4"][1], "?")
        self.assertEqual(rec["layers"]["L5"][1], "?")
        self.assertNotIn("L6", rec["layers"])

    def test_locate_and_catalog_share_unreliable_layer_ids(self):
        parsed = {"layers": [
            dict(layer(7, "甲"), idx=1), dict(layer(7, "乙", tsume=.5), idx=2),
            dict(layer(0, "丙"), idx=3), layer(9, "丁", baseline_dir=3),
            dict(layer(11, "戊"), idx=4), dict(layer(11, "隐藏"), visible=False),
            dict(layer(12, "己"), idx=5), dict(layer(12, "背景"), is_text=False),
        ]}
        with patch.object(patch_text, "parse_psd_detailed", return_value=parsed):
            shown = patch_text._extract_layers_from_psd(Path("example.psd"))
        expected = {f"?{i}": [i, "?"] for i in range(1, 6)}
        expected["L9"] = [10, "tcy"]
        self.assertEqual({ly["lid"]: [ly["index"], ly["flags"]] for ly in shown}, expected)
        self.assertEqual(layers.layer_record(parsed, [])["layers"], expected)

    def test_exact_partitions_and_ruby_reject_competing_matches(self):
        match = layers.match_layers
        self.assertEqual(match("「甲」", {"A": "「甲」", "B": "「甲」\r「乙」"}), [])
        self.assertEqual(match("「甲」", {"A": "「甲」", "B": "「", "C": "甲」"}), [])
        self.assertEqual(match("「甲」", {"A": "「甲」", "B": "「甲」"}), [])
        self.assertEqual(match("「甲」", {"A": "「甲乙」"}), [])
        self.assertEqual(match("甲（乙）", {"A": "甲"}), [])
        self.assertEqual(match("甲（乙）", {"A": "甲", "B": "乙"}), ["A", "B"])
        self.assertEqual(match("！！？？", {"A": "！！\u200b？？"}), ["A"])
        self.assertEqual(match("第二段", {"A": "第一段\r第二\r　段"}), ["A"])

    def test_new_text_or_frame_needs_review_independent_of_old_flags(self):
        for a, b in [("甲", "甲！！"), ("甲!", "甲?"), ("甲", "甲……"), ("甲", "甲·乙")]:
            self.assertIn("先核", layers.target_advice(a, b))
        self.assertIn("Photoshop", layers.target_advice("甲", "乙", fit_frame=True))

    def test_scan_requires_a_verified_pair_and_preserves_only_current_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = root / "S1_12-Illustrations1.jpg"
            image.write_bytes(b"release")
            original = root / "S1_12-Illustrations2.psd"
            original.write_bytes(b"old")
            products = root / "products"
            products.mkdir()
            candidate = products / image.with_suffix(".psd").name
            candidate.write_bytes(b"current")
            peer = products / image.name
            peer.write_bytes(b"stale")
            with patch.object(layers, "OUT_ROOT", root / "cache"), \
                    patch.object(layers, "parse_psd_detailed", return_value={"layers": [layer(6, "甲")]}):
                source = layers.select_source(image.name, image, {}, products=[products], psd_root=root)
                self.assertEqual(source.path, original)
                self.assertFalse(source.rendered)
                self.assertEqual(layers.scan_image(image, [], {}, [products], root)[0], {})
                peer.write_bytes(b"release")
                rec, _ = layers.scan_image(image, [], {}, [products], root)
                self.assertEqual(rec["psd"], hosts.fingerprint(candidate))
                audit.annotate(rec, "L6", "render")
                fresh, _ = layers.scan_image(image, [], rec, [products], root)
                self.assertEqual(fresh, rec)
                candidate.write_bytes(b"new")
                peer.write_bytes(b"release")
                updated, _ = layers.scan_image(image, [], rec, [products], root)
                self.assertEqual(updated["layers"]["L6"][1], "ok")

    def test_product_conflicts_and_implicit_cache_cannot_replace_a_verified_pair(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = root / "S1_12-Illustrations1.jpg"
            image.write_bytes(b"published")
            products = [root / "a", root / "b"]
            for base in products:
                base.mkdir()
                (base / image.with_suffix(".psd").name).write_bytes(base.name.encode())
                (base / image.name).write_bytes(image.read_bytes())

            def select(record, roots):
                return layers.select_source(image.name, image, record, products=roots, psd_root=root / "source")

            with patch.object(layers, "OUT_ROOT", products[1]):
                with self.assertRaisesRegex(ValueError, "多个不同"):
                    select({}, products)
                first = select({}, products[:1])
                record = {"jpg": first.jpg, "psd": first.psd}
                self.assertEqual(select(record, products[::-1]), first)
                original = root / "source/S1_12-Illustrations2.psd"
                original.parent.mkdir()
                original.write_bytes(b"a")
                (original.parent / first.path.name).write_bytes(b"wrong numbering")
                self.assertEqual(select(record, []).path, original)
                original.unlink()
                self.assertIsNone(select(record, []))
                # The same-numbered original is a different image in this book.
                with patch.object(layers, "resolve_psd", return_value=original.parent / first.path.name):
                    self.assertIsNone(select(record, []))

    def test_projection_without_source_does_not_guess_or_overwrite_history(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "book.tsv"
            image = "S1_01-Contents.jpg"
            row = {"中文图片": image, "中文图片文字": "示例", "必须PS原因": "已核无需"}
            cat = {image: layers.layer_record({"layers": [layer(4, "示例")]}, [row])}
            with patch.object(audit, "inventory", return_value={}), patch.object(audit, "MAPPING_TSV", path), \
                    patch.object(audit.cim, "read_tsv_rows", return_value=([row], [])), \
                    patch.object(hosts, "load_catalog", return_value=cat):
                self.assertEqual(audit.main(["--project", "--img", image, "--apply"]), 0)
                self.assertFalse(path.exists())
