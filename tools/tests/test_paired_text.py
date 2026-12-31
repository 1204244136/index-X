from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from check_paired_text import (  # noqa: E402
    RUBY_COVERAGE_FLOOR,
    audit_coverage,
    main,
    scan_pair,
)

TRUNCATED_JP = (
    '<p>「……まだ、『<ruby>必要悪の教会<rt>ネセサリウス</rt></ruby>』への道が残っているとでも？」</p>'
)
TRUNCATED_CN = "<p>『必要之恶教会』</p>"


class ScanPairTests(unittest.TestCase):
    def test_truncation_detected(self):
        """中文只剩术语、日文是完整长句时命中。"""
        hits, _, _ = scan_pair([TRUNCATED_JP], [TRUNCATED_CN])
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], 1)
        self.assertIn("必要之恶教会", hits[0][2])

    def test_complete_dialogue_not_flagged(self):
        """中文有句末标点的完整台词不判截断。"""
        cn = "<p>「……你是说，还有通往『必要之恶教会』的路？」</p>"
        hits, _, _ = scan_pair([TRUNCATED_JP], [cn])
        self.assertEqual(hits, [])

    def test_short_japanese_not_flagged(self):
        """日文本身是短句时不判截断。"""
        hits, _, _ = scan_pair(["<p>『はあ』</p>"], ["<p>『唉』</p>"])
        self.assertEqual(hits, [])

    def test_trailing_tone_not_flagged(self):
        """中文引号内含拖长音时视为语气效果，不判截断。"""
        jp = ["<p>「おおおおおおおおおおおおおおおおおおおおおおおおおおおおおお!!」</p>"]
        cn = ["<p>「哦————」</p>"]
        hits, _, _ = scan_pair(jp, cn)
        self.assertEqual(hits, [])

    def test_narration_truncation_not_flagged(self):
        """判据只覆盖对话行；叙述行不在本条范围。"""
        jp = ["<p>何者かが、図書館の中へと足を踏み入れてきたのだ。</p>"]
        cn = ["<p>有人踏进了图书馆。</p>"]
        hits, _, _ = scan_pair(jp, cn)
        self.assertEqual(hits, [])

    def test_unclosed_outer_quote_with_inner_quote_not_flagged(self):
        """外层「未闭合、末尾落于内层『』的戛然而止句不误判为闭合短语截断。"""
        jp = ["<p>「なら、『プレデターオクトパス』を奪って</p>"]
        cn = ["<p>「那就是抢走『嗜血章鱼』</p>"]
        hits, _, _ = scan_pair(jp, cn)
        self.assertEqual(hits, [])

    def test_unclosed_outer_double_quote_with_inner_single_quote_not_flagged(self):
        """外层『未闭合、末尾落于内层「」的戛然而止句不误判为闭合短语截断。"""
        jp = ["<p>『なら、「プレデターオクトパス」を奪って</p>"]
        cn = ["<p>『那就是抢走「嗜血章鱼」</p>"]
        hits, _, _ = scan_pair(jp, cn)
        self.assertEqual(hits, [])

    def test_ruby_counts_separate_term_readings(self):
        """片假名读音计入日文术语行；平假名读音不计。"""
        jp = [
            '<p>「<ruby>必要悪の教会<rt>ネセサリウス</rt></ruby>」</p>',
            "<p><ruby>五和<rt>いつわ</rt></ruby>は言った。</p>",
        ]
        cn = [
            '<p>「<ruby>必要之恶教会<rt>Necessarius</rt></ruby>」</p>',
            "<p>五和说道。</p>",
        ]
        _, jp_term, cn_ruby = scan_pair(jp, cn)
        self.assertEqual(jp_term, 1)
        self.assertEqual(cn_ruby, 1)


class AuditCoverageTests(unittest.TestCase):
    def _book(self, root: Path, cn_lines: list[str], jp_lines: list[str],
              *, header: str = "S1_01-01") -> tuple[Path, Path]:
        work = header.partition("-")[0]
        cn_dir = root / "EPUB" / f"【{work}】测试书" / "OEBPS" / "Text"
        jp_dir = root / "jp" / f"【{work}】テスト" / "item" / "xhtml"
        cn_dir.mkdir(parents=True)
        jp_dir.mkdir(parents=True)
        (cn_dir / f"{header}_Chapter1.xhtml").write_text("\n".join(cn_lines) + "\n", encoding="utf-8")
        (jp_dir / f"{header}.xhtml").write_text("\n".join(jp_lines) + "\n", encoding="utf-8")
        return root / "EPUB", root / "jp"

    def test_verified_wrapper_restores_read_only_truncation_check(self):
        cn = ["<html><body>", TRUNCATED_CN,
              '<div class="right"><p class="in0">结束</p>', "</div></body></html>"]
        jp = ["<html><body>", TRUNCATED_JP, '<p class="align-end">終了</p>', "</body></html>"]
        with tempfile.TemporaryDirectory() as tmp:
            cn_root, jp_root = self._book(Path(tmp), cn, jp, header="S1_05-03")
            for cache in (None, {}):
                result = audit_coverage(cn_root, jp_root, pair_struct_cache=cache)
                self.assertEqual((result.checked, result.skipped), (1, 0))
                self.assertEqual([r["line"] for r in result.rows], [2])
            code = main(["--epub", str(cn_root), "--jp-dir", str(jp_root),
                         "--out", str(Path(tmp) / "strict.tsv"), "--strict"])
            self.assertEqual(code, 0)

    def test_restored_header_does_not_allow_unrelated_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = self._book(Path(tmp), ["<h2>正文</h2>"], ["<p>本文</p>"], header="S1_05-03")
            result = audit_coverage(*roots)
        self.assertEqual((result.checked, result.skipped, result.exempt_units), (0, 1, 0))

    def test_low_ruby_coverage_listed_for_review(self):
        """术语型 ruby 达阈值、中文零注音时列入报告。"""
        with tempfile.TemporaryDirectory() as tmp:
            jp_lines = [
                f"<p><ruby>英国女王<rt>クイーンレグナント</rt></ruby>第{i}行</p>"
                for i in range(12)
            ]
            cn_lines = [f"<p>英国女王第{i}行</p>" for i in range(12)]
            cn_root, jp_root = self._book(Path(tmp), cn_lines, jp_lines)
            result = audit_coverage(cn_root, jp_root)
        self.assertEqual(len(result.coverage), 1)
        self.assertLess(result.coverage[0]["ratio"], RUBY_COVERAGE_FLOOR)
        self.assertEqual(result.coverage[0]["jp_term_lines"], 12)

    def test_covered_ruby_not_listed(self):
        """中文注音充足时不列入报告。"""
        with tempfile.TemporaryDirectory() as tmp:
            jp_lines = [
                f"<p><ruby>英国女王<rt>クイーンレグナント</rt></ruby>第{i}行</p>"
                for i in range(12)
            ]
            cn_lines = [
                f"<p><ruby>英国女王<rt>Queen Regnant</rt></ruby>第{i}行</p>"
                for i in range(12)
            ]
            cn_root, jp_root = self._book(Path(tmp), cn_lines, jp_lines)
            result = audit_coverage(cn_root, jp_root)
        self.assertEqual(result.coverage, [])

    def test_truncation_row_recorded(self):
        """截断命中写入 rows，带文件与行号。"""
        with tempfile.TemporaryDirectory() as tmp:
            cn_root, jp_root = self._book(Path(tmp), [TRUNCATED_CN], [TRUNCATED_JP])
            result = audit_coverage(cn_root, jp_root)
        self.assertEqual(len(result.rows), 1)
        self.assertEqual(result.rows[0]["line"], 1)
        self.assertEqual(result.rows[0]["kind"], "truncation")


class MainExitCodeTests(unittest.TestCase):
    def test_strict_truncation_returns_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cn_dir = root / "EPUB" / "【S1_01】测试书" / "OEBPS" / "Text"
            jp_dir = root / "jp" / "【S1_01】テスト" / "item" / "xhtml"
            cn_dir.mkdir(parents=True)
            jp_dir.mkdir(parents=True)
            (cn_dir / "S1_01-01_Chapter1.xhtml").write_text(TRUNCATED_CN + "\n", encoding="utf-8")
            (jp_dir / "S1_01-01.xhtml").write_text(TRUNCATED_JP + "\n", encoding="utf-8")
            out = root / "report.tsv"
            code = main(["--epub", str(root / "EPUB"), "--jp-dir", str(root / "jp"),
                         "--out", str(out), "--strict"])
            self.assertEqual(code, 1)
            self.assertTrue(out.exists())

    def test_missing_japanese_book_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cn_dir = root / "EPUB" / "【S1_01】测试书" / "OEBPS" / "Text"
            cn_dir.mkdir(parents=True)
            (cn_dir / "S1_01-01_Chapter1.xhtml").write_text("<p>正文</p>\n", encoding="utf-8")
            (root / "jp").mkdir()
            out = root / "report.tsv"
            code = main(["--epub", str(root / "EPUB"), "--jp-dir", str(root / "jp"),
                         "--out", str(out), "--strict"])
            self.assertEqual(code, 2)

    def test_unknown_book_is_setup_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "EPUB").mkdir()
            (root / "jp").mkdir()
            code = main(["--epub", str(root / "EPUB"), "--jp-dir", str(root / "jp"),
                         "--book", "S9_99", "--out", str(root / "report.tsv")])
            self.assertEqual(code, 2)

    def test_missing_jp_dir_returns_setup_error_message(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "EPUB").mkdir()
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err):
                code = main(["--epub", str(root / "EPUB"), "--jp-dir", str(root / "missing-jp"),
                             "--out", str(root / "report.tsv")])
            self.assertEqual(code, 2)
            self.assertIn("日文参考目录不存在", err.getvalue())

    def test_zero_coverage_and_no_applicable_units_status(self):
        from check_paired_text import PairedTextAudit
        zero = PairedTextAudit()
        zero.miss("missing")
        self.assertEqual(zero.status, "零覆盖")
        none_applicable = PairedTextAudit(exempt_books=1)
        self.assertEqual(none_applicable.status, "无适用配对单元")


if __name__ == "__main__":
    unittest.main()
