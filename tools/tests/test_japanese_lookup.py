from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from japanese_lookup import (
    JapaneseSourceLookup,
    source_index,
    strip_rt_and_tags,
    to_ruby_markup,
    strip_ruby_markup,
)


def _skill_lookup():
    path = TOOLS.parent / ".agents" / "skills" / "proofread-review" / "references" / "lookup_source.py"
    spec = importlib.util.spec_from_file_location("proofread_lookup_source", path)
    lookup = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lookup)
    return lookup


class JapaneseLookupTests(unittest.TestCase):
    def test_keyword_lookup_lists_matching_headers_but_freezing_requires_unique(self):
        skill = _skill_lookup()
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            book = base / "【S5_01_03】外典"
            (book / "chapter").mkdir(parents=True)
            first = book / "chapter" / "S5_01_03-02_Suffix.xhtml"
            first.write_text("<p>本文</p>\n", encoding="utf-8")
            (book / "S5_01_03-020.xhtml").touch()
            (book / "S5_01_04-02.xhtml").touch()
            self.assertEqual(skill.find_book(base, "S5_01_03"), book)
            self.assertEqual(skill.jp_targets(book, "S5_01_03", "2"), [first])
            self.assertEqual(source_index(base, {"S5_01_03-02"}), {"S5_01_03-02": first})
            self.assertEqual(JapaneseSourceLookup(jp_base_dir=directory).get_line(
                "S5_01_03", "02", 1), "本文")
            second = book / "S5_01_03-02.xhtml"
            second.touch()
            self.assertCountEqual(skill.jp_targets(book, "S5_01_03", "02"), [first, second])
            with self.assertRaisesRegex(ValueError, "同侧重复表头"):
                source_index(base, {"S5_01_03-02"})

    def test_keyword_lookup_preserves_physical_lines_and_compact_base_text(self):
        skill = _skill_lookup()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "S1_25-Uiharu_Kazari.xhtml"
            path.write_text("<p><ruby>魔<rt>ま</rt></ruby><ruby>術<rt>じゅつ</rt></ruby></p>\n"
                            "<p><ruby>水<rt>み\nず</rt></ruby></p>\n<p>末尾&amp;。</p>\n",
                            encoding="utf-8-sig")
            self.assertEqual(skill.jp_targets(path.parent, "S1_25", "Uiharu_Kazari"), [path])
            self.assertEqual(skill.line_texts(path), ["魔術", "水", "", "末尾&。"])

    def test_duplicate_work_directories_do_not_choose_first(self):
        with tempfile.TemporaryDirectory() as directory:
            for name in ("【S3_03】甲", "[S3_03]乙"):
                (Path(directory) / name).mkdir()
            self.assertIsNone(JapaneseSourceLookup(jp_base_dir=directory).find_work_dir("S3_03"))

    def test_cli_missing_reference_has_setup_diagnostic(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing"
            result = subprocess.run(
                [sys.executable, str(TOOLS / "japanese_lookup.py"), "S1_01", "01", "6",
                 "--jp-base", str(missing)],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertIn("日文参考目录", result.stderr)
            self.assertIn("--jp-base", result.stderr)

    def test_cli_missing_work_and_file_are_setup_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            book = root / "【S1_01】日本語" / "item" / "xhtml"
            book.mkdir(parents=True)
            (book / "S1_01-01.xhtml").write_text("<p>本文。</p>", encoding="utf-8")
            for work, sequence, expected in (("S1_99", "01", "作品"), ("S1_01", "02", "文件")):
                with self.subTest(work=work, sequence=sequence):
                    result = subprocess.run(
                        [sys.executable, str(TOOLS / "japanese_lookup.py"), work, sequence, "1",
                         "--jp-base", str(root)],
                        capture_output=True, text=True, encoding="utf-8", check=False,
                    )
                    self.assertEqual(result.returncode, 2)
                    self.assertEqual(result.stdout, "")
                    self.assertIn(expected, result.stderr)

    def test_strip_rt_and_tags(self):
        html = '<p>彼女の<ruby>横槍<rt>よこやり</rt></ruby>がなければ<ruby>浜面<rt>はまづら</rt></ruby>達は助からなかった。</p>'
        cleaned = strip_rt_and_tags(html)
        self.assertEqual(cleaned, "彼女の横槍がなければ浜面達は助からなかった。")

    def test_to_ruby_markup(self):
        # 汉化组标准标记 |基文[注音] 测试
        html = '<p>彼女の<ruby>横槍<rt>よこやり</rt></ruby>がなければ<ruby>浜面<rt>はまづら</rt></ruby>達は助からなかった。</p>'
        markup = to_ruby_markup(html)
        self.assertEqual(markup, "彼女の|横槍[よこやり]がなければ|浜面[はまづら]達は助からなかった。")

        # 快速还原基文
        self.assertEqual(strip_ruby_markup(markup), "彼女の横槍がなければ浜面達は助からなかった。")

    def test_multi_segment_ruby_markup(self):
        # 多段注音合并
        html = '<p>学園都市の<ruby>超<rt>レ</rt>能<rt>ベ</rt>力<rt>ル</rt>者<rt>５</rt></ruby>なのよ</p>'
        markup = to_ruby_markup(html)
        self.assertEqual(markup, "学園都市の|超能力者[レベル５]なのよ")
        self.assertEqual(strip_ruby_markup(markup), "学園都市の超能力者なのよ")

    def test_strip_rp_and_entities(self):
        html = '<p>『Ｒ&amp;Ｃオカルティクス』<ruby>魔術<rp>(</rp><rt>まじゅつ</rt><rp>)</rp></ruby></p>'
        cleaned = strip_rt_and_tags(html)
        self.assertEqual(cleaned, "『Ｒ&Ｃオカルティクス』魔術")
        markup = to_ruby_markup(html)
        self.assertEqual(markup, "『Ｒ&Ｃオカルティクス』|魔術[まじゅつ]")

    def test_resolve_jp_filename(self):
        lookup = JapaneseSourceLookup()
        self.assertEqual(lookup.resolve_jp_filename("S3_03", "S3_03-04_Chapter2.xhtml"), "S3_03-04.xhtml")
        self.assertEqual(lookup.resolve_jp_filename("S3_03", "04"), "S3_03-04.xhtml")
        self.assertEqual(lookup.resolve_jp_filename("S3_03", "4"), "S3_03-04.xhtml")
        self.assertEqual(lookup.resolve_jp_filename("S5_01_03", "S5_01_03-02_Chapter2.xhtml"), "S5_01_03-02.xhtml")

    def test_resolve_date_headers_and_preserve_stable_named_files(self):
        lookup = JapaneseSourceLookup()
        for work, supplied, expected in (
            ("S6_24.06.07", "S6_24.06.07-01_Prologue.xhtml", "S6_24.06.07-01.xhtml"),
            ("S6_24.06.07", "S6_24.06.07-12", "S6_24.06.07-12.xhtml"),
            ("S6_24.06.07", "01", "S6_24.06.07-01.xhtml"),
            ("S6_24.12.10", "S6_24.12.10-Main.xhtml", "S6_24.12.10-Main.xhtml"),
            ("S1_25", "S1_25-Uiharu_Kazari.xhtml", "S1_25-Uiharu_Kazari.xhtml"),
            ("S3_03", "p-toc-001.xhtml", "p-toc-001.xhtml"),
        ):
            with self.subTest(supplied=supplied):
                self.assertEqual(lookup.resolve_jp_filename(work, supplied), expected)

    def test_cli_date_filename_reads_existing_japanese_source(self):
        with tempfile.TemporaryDirectory() as directory:
            book = Path(directory) / "【S6_24.06.07】日本語" / "item" / "xhtml"
            book.mkdir(parents=True)
            (book / "S6_24.06.07-01.xhtml").write_text("<p>日文本文。</p>\n", encoding="utf-8")
            lookup = JapaneseSourceLookup(jp_base_dir=directory)
            self.assertEqual(lookup.get_line("S6_24.06.07", "S6_24.06.07-01_Prologue.xhtml", 1),
                             "日文本文。")
            result = subprocess.run(
                [sys.executable, str(TOOLS / "japanese_lookup.py"), "S6_24.06.07",
                 "S6_24.06.07-01_Prologue.xhtml", "1", "--jp-base", directory],
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "日文本文。")

    def test_work_dir_exact_match_and_bom_stripped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrong = root / "【S1_010】十" / "item" / "xhtml"
            right = root / "【S1_01】一" / "item" / "xhtml"
            wrong.mkdir(parents=True)
            right.mkdir(parents=True)
            (wrong / "S1_010-01.xhtml").write_text("<p>十卷</p>\n", encoding="utf-8")
            (right / "S1_01-01.xhtml").write_bytes("\ufeff<p>一卷</p>\n".encode("utf-8"))
            lookup = JapaneseSourceLookup(jp_base_dir=str(root))
            self.assertEqual(lookup.find_work_dir("S1_01"), right)
            line = lookup.get_line("S1_01", "01", 1)
            self.assertEqual(line, "一卷")
            self.assertFalse(line.startswith("\ufeff"))


if __name__ == "__main__":
    unittest.main()
