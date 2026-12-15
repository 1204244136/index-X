from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path


TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "tests"))

import bw_preprocess as bw  # noqa: E402
from alignment_rules import JP_H1_BY_HEADER  # noqa: E402
from test_bw_preprocess import merged_page, raw_page, write_epub  # noqa: E402


class SpPreprocessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_sp_map_uses_the_five_toc_boundaries_and_keeps_wrappers(self):
        book = bw.infer_book_id("とある魔術の禁書目録SP")
        self.assertEqual(book, "S1_25")
        pages = {f"p-{i:03d}.xhtml": None for i in range(1, 37)}
        ranges = [(2, 26), (27, 28), (29, 30), (31, 32), (33, 33)]
        for seq, (start, end) in enumerate(ranges, 1):
            for n in range(start, end + 1):
                pages[f"p-{n:03d}.xhtml"] = seq
        self.assertEqual(bw.load_header_map(book, None), pages)

        raw = self.root / "SP.epub"
        out = self.root / "pages.epub"
        write_epub(raw, {f"item/xhtml/{name}": raw_page([f"<p>{name}</p>"])
                         for name in pages})
        rules = bw.load_rules(None)
        self.assertEqual(bw.check_epub(raw, rules, book, merge_pages=False)["issues"], [])
        stats = bw.process_epub(raw, rules, out, False, book, merge_pages=False)
        self.assertEqual(stats["issues"], [])
        self.assertEqual(stats["renamed_xhtml"], 32)
        with zipfile.ZipFile(out) as z:
            entries = {name: z.read(name) for name in z.namelist()}
        self.assertEqual(bw.page_map_contract_issues(entries, book, pages), [])

    def test_sp_does_not_guess_a_single_chapter_when_the_source_changes(self):
        for inputs in (["p-001.xhtml", "p-002.xhtml"], ["S1_25-01.xhtml"]):
            with self.subTest(inputs=inputs), self.assertRaisesRegex(ValueError, "分页表头映射"):
                bw.pairing_header_renames({name: b"" for name in inputs}, "S1_25")

    def test_cli_check_reports_missing_pages_for_an_inferred_sp(self):
        raw = self.root / "とある魔術の禁書目録SP.epub"
        write_epub(raw, {"item/xhtml/p-001.xhtml": raw_page(["<p>不完整</p>"])})
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            self.assertEqual(bw.main([str(raw), "--check"]), 1)
        self.assertIn("分页表头映射", errors.getvalue())
        self.assertIn("p-033.xhtml", errors.getvalue())

    def write_chapters(self):
        for name in bw.SP_CHAPTER_FILES:
            title = JP_H1_BY_HEADER[Path(name).stem.upper()]
            body = [f"<h1>{title}</h1>"]
            if name == "S1_25-Stiyl_Magnus.xhtml":
                for i in range(1, 7):
                    body.extend([f"<h2>{i}</h2>", "<p>本文</p>"])
            else:
                body.extend(["", "<p>本文</p>"])
            (self.root / name).write_bytes(merged_page(body).encode())

    def test_sp_merged_requires_the_five_named_chapters_together(self):
        self.write_chapters()
        (self.root / "p-035.xhtml").write_text(raw_page(["<p>著者略歴</p>"]), encoding="utf-8")
        rules = bw.load_rules(None)
        self.assertEqual(bw.check_dir(self.root, rules, merged=True)["issues"], [])
        old = self.root / "S1_25-01.xhtml"
        old.write_bytes((self.root / "S1_25-Afterwords.xhtml").read_bytes())
        self.assertIn(old.name, str(bw.check_dir(self.root, rules, merged=True)["issues"]))
        old.unlink()
        missing = self.root / "S1_25-Afterwords.xhtml"
        missing.unlink()
        self.assertIn(missing.name, str(bw.check_dir(self.root, rules, merged=True)["issues"]))
        stats = bw.process_dir(self.root, rules, dry_run=False, merged=True)
        self.assertTrue(stats["blocked"])
        self.assertIn(missing.name, str(stats["issues"]))

    def test_merged_sp_validates_the_actual_chapter_without_splitting_leading_images(self):
        self.write_chapters()
        stiyl = self.root / "S1_25-Stiyl_Magnus.xhtml"
        page = stiyl.read_text(encoding="utf-8")
        images = '<p id="toc-001"><img src="a.jpg"/></p><p><img src="b.jpg"/></p>'
        chapter = page.replace('<body class="p-text">', '<body class="p-text">' + images)
        stiyl.write_bytes(chapter.encode())
        rules = bw.load_rules(None)
        self.assertEqual(bw.check_dir(self.root, rules, merged=True)["issues"], [])
        stats = bw.process_dir(self.root, rules, dry_run=False, merged=True)
        self.assertEqual(stats["issues"], [])
        self.assertEqual(stats["changed"], 0)
        self.assertEqual(stiyl.read_bytes(), chapter.encode())
        stiyl.write_bytes(chapter.replace("<h2>1</h2>", "<p>1</p>").encode())
        self.assertIn("L5", str(bw.check_dir(self.root, rules, merged=True)["issues"]))

    def test_cannot_swap_titles_or_drop_a_section(self):
        self.write_chapters()
        mark = self.root / "S1_25-Mark_Space.xhtml"
        mark.write_bytes((self.root / "S1_25-Uiharu_Kazari.xhtml").read_bytes())
        stiyl = self.root / "S1_25-Stiyl_Magnus.xhtml"
        stiyl.write_bytes(stiyl.read_bytes().replace(b"<h2>6</h2>", b""))
        issues = bw.check_dir(self.root, bw.load_rules(None), merged=True)["issues"]
        self.assertEqual({name for name, _ in issues}, {mark.name, stiyl.name})


if __name__ == "__main__":
    unittest.main()
