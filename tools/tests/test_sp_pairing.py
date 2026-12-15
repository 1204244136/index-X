"""SP 的四篇正文与后记均以稳定篇名和物理行号配对。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from alignment_rules import JP_H1_BY_HEADER  # noqa: E402
from check_echo import load_pairs  # noqa: E402
from check_term_anchors import audit_coverage  # noqa: E402
from japanese_lookup import JapaneseSourceLookup  # noqa: E402


TITLES = {
    "Stiyl_Magnus": "ステイル＝マグヌス",
    "Mark_Space": "マーク＝スペース",
    "Kamijou_Touma": "上条当麻",
    "Uiharu_Kazari": "初春飾利",
    "Afterwords": "あとがき",
}


def chapter(title: str, text: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
        f"<html><head></head><body>\n<h1>{title}</h1>\n\n"
        f"<p>{text}</p>\n</body></html>\n"
    )


class SpPairingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cn = root / "EPUB"
        self.jp = root / "jp"
        cn_dir = self.cn / "【S1_25】测试书" / "OEBPS" / "Text"
        self.jp_dir = self.jp / "【S1_25】テスト" / "item" / "xhtml"
        cn_dir.mkdir(parents=True)
        self.jp_dir.mkdir(parents=True)
        for name, title in TITLES.items():
            filename = f"S1_25-{name}.xhtml"
            (cn_dir / filename).write_text(chapter(name, "魔法"), encoding="utf-8", newline="\n")
            (self.jp_dir / filename).write_text(
                chapter(title, f"{title}の魔術"), encoding="utf-8", newline="\n")
        self.rulings = root / "rulings.md"
        self.rulings.write_text(
            "| 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| `魔術` | 魔法 | 魔术 | 测试 |  | 是 |\n",
            encoding="utf-8", newline="\n",
        )

    def test_all_named_units_are_paired_and_queryable_by_chinese_line(self):
        audit = audit_coverage(self.cn, self.jp, {"S1_25"}, rulings_path=self.rulings)
        self.assertEqual((audit.checked, audit.skipped, audit.exempt_units), (5, 0, 0))
        self.assertEqual(audit.incomplete, [])
        self.assertEqual(audit.rows, [])
        rows, notes = load_pairs("S1_25", self.cn, self.jp)
        self.assertEqual(notes, [])
        by_file = {row["file"]: row["jp"] for row in rows if row["line"] == 6}
        lookup = JapaneseSourceLookup(jp_base_dir=str(self.jp))
        for name, title in TITLES.items():
            with self.subTest(name=name):
                filename = f"S1_25-{name}.xhtml"
                self.assertEqual(JP_H1_BY_HEADER[f"S1_25-{name.upper()}"], title)
                self.assertEqual(by_file[filename], f"{title}の魔術")
                self.assertEqual(lookup.get_line("S1_25", filename, 6), by_file[filename])

    def test_numeric_combined_file_cannot_cover_a_missing_stiyl_chapter(self):
        filename = "S1_25-Stiyl_Magnus.xhtml"
        (self.jp_dir / filename).rename(self.jp_dir / "S1_25-01.xhtml")
        audit = audit_coverage(self.cn, self.jp, {"S1_25"}, rulings_path=self.rulings)
        self.assertEqual((audit.checked, audit.skipped, audit.exempt_units), (4, 1, 0))
        self.assertIn("S1_25-STIYL_MAGNUS: 缺日文表头", "\n".join(audit.incomplete))
        rows, notes = load_pairs("S1_25", self.cn, self.jp)
        self.assertIn("缺日文对照 S1_25-STIYL_MAGNUS", "\n".join(notes))
        self.assertFalse(any(row["file"] == filename for row in rows))
        lookup = JapaneseSourceLookup(jp_base_dir=str(self.jp))
        self.assertIsNone(lookup.get_line("S1_25", filename, 6))


if __name__ == "__main__":
    unittest.main()
