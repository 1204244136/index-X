from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import diff_paired_lines
from tools.diff_paired_lines import (
    align_lines,
    compute_similarity,
    has_body,
    parse_line,
    structural_conflicts,
)

class TestDiffPairedLines(unittest.TestCase):
    def test_exact_match(self):
        jp = [parse_line("<h1>第一章</h1>"), parse_line("<p>上条当麻は走った。</p>")]
        cn = [parse_line("<h1>第一章</h1>"), parse_line("<p>上条当麻奔跑着。</p>")]
        pairs = align_lines(jp, cn)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0].status, "MATCH")
        self.assertEqual(pairs[1].status, "MATCH")

    def test_missing_scene_break(self):
        jp = [
            parse_line("<p>前一段</p>"),
            parse_line("<br/>"),
            parse_line("<p>后一段</p>"),
        ]
        cn = [
            parse_line("<p>前一段</p>"),
            parse_line("<p>后一段</p>"),
        ]
        pairs = align_lines(jp, cn)
        self.assertEqual(len(pairs), 3)
        self.assertEqual(pairs[1].status, "EXTRA_JP")
        self.assertTrue(pairs[1].jp.is_br)

    def test_image_anchor_match(self):
        jp = [parse_line('<p class="fit"><img src="../Images/i-001.jpg"/></p>')]
        cn = [parse_line('<p class="fit"><img src="../Images/S1_01-i-001.jpg"/></p>')]
        pairs = align_lines(jp, cn)
        self.assertEqual(pairs[0].status, "MATCH")

    def test_inline_glyph_is_not_an_image_line(self):
        """gaiji / height-2em 是行内字形，不计入图片行（同 check_alignment 口径）。

        日文用 <img class="gaiji"> 还原特殊字形、中文直接写字符，是两侧常见的
        表达差异；若把字形当成图片行，会大面积误报图片槽位错位。
        """
        jp = parse_line('<p><img class="gaiji" src="../image/x-gaiji-0001.png" alt=""/>予測</p>')
        cn = parse_line("<p>←预测</p>")
        self.assertFalse(jp.is_img)
        self.assertFalse(cn.is_img)

    def test_gaiji_inside_heading_is_not_an_image_line(self):
        """标题行内的 gaiji 不应让 L4 被判成图片行（否则 h1 槽位恒报冲突）。"""
        jp = parse_line('<h1>第三章　N<img class="gaiji" src="../image/x-gaiji-0001.png" alt=""/>L</h1>')
        cn = parse_line('<h1 class="heading-lines"><span class="heading-main">第三章</span></h1>')
        self.assertFalse(jp.is_img)
        self.assertTrue(jp.is_h1)
        self.assertTrue(cn.is_h1)

    def test_equal_line_counts_never_produce_gaps(self):
        """行数相等时按行号 1:1 对齐，不产生任何 EXTRA_JP/EXTRA_CN。

        仓库契约保证配对文件两侧行数一致。序列比对在行数相等时仍可能用
        「一个 gap + 一处错位匹配」换到更高总分，凭空造出成对 gap（实测 747 个
        配对文件中 59 个出现，共 105 对），那是对比算法自身的产物。
        """
        jp = [parse_line(f"<p>日文第{i}段</p>") for i in range(30)]
        cn = [parse_line(f"<p>中文第{i}段</p>") for i in range(30)]
        pairs = align_lines(jp, cn)
        self.assertEqual(len(pairs), 30)
        self.assertEqual([p.status for p in pairs if p.status.startswith("EXTRA")], [])
        for i, p in enumerate(pairs, 1):
            self.assertEqual(p.jp_idx, i)
            self.assertEqual(p.cn_idx, i)

    def test_unequal_line_counts_still_report_gaps(self):
        """行数确实不等时仍要回退序列比对，gap 才是真信号。"""
        jp = [parse_line("<p>前一段</p>"), parse_line("<p>后一段</p>")]
        cn = [parse_line("<p>前一段</p>")]
        pairs = align_lines(jp, cn)
        self.assertEqual(sum(1 for p in pairs if p.status == "EXTRA_JP"), 1)

    def test_structural_conflict_detected_at_same_line_count(self):
        """行数相同但图片槽位错位，必须检出（check_alignment 的集合比较看不到）。"""
        jp = [
            parse_line("<h1>第一章</h1>"),
            parse_line("<p>正文一</p>"),
            parse_line('<p class="fit"><img src="../Images/i-001.jpg"/></p>'),
        ]
        cn = [
            parse_line("<h1>第一章</h1>"),
            parse_line('<p class="fit"><img src="../Images/S1_01-i-001.jpg"/></p>'),
            parse_line("<p>正文一</p>"),
        ]
        self.assertEqual(len(jp), len(cn))
        pairs = align_lines(jp, cn)
        conflicts = structural_conflicts(pairs)
        self.assertEqual([idx for idx, _ in conflicts], [2, 3])

    def test_no_false_conflict_on_plain_translation_differences(self):
        """译文长短/用词不同不是结构冲突：只有结构锚点参与判定。"""
        jp = [parse_line("<p>短い。</p>")]
        cn = [parse_line("<p>这是一句长得多、用词也完全不同的译文。</p>")]
        pairs = align_lines(jp, cn)
        self.assertEqual(structural_conflicts(pairs), [])

    def test_has_body_excludes_pure_image_page(self):
        """纯图片页/无正文页不适用固定行模板，两侧行数天然可不同。"""
        cover = [
            parse_line("<?xml version='1.0' encoding='utf-8'?>"),
            parse_line("<!DOCTYPE html>"),
            parse_line("<html><head><title>t</title></head><body>"),
            parse_line('<p class="cover"><img class="fit" src="Cover.jpg"/></p>'),
            parse_line("</body></html>"),
        ]
        self.assertFalse(has_body(cover))
        self.assertTrue(has_body(cover + [parse_line("<p>正文</p>")]))

    # --- 假阳性回归：以下四类曾在本库全量跑出上万条噪声，必须不再报 DRIFT ---

    def test_ruby_annotation_is_stripped_before_compare(self):
        """`<rt>` 注音必须先剥离再比较。

        日文把读音放进 `<rt>`（`水瓶座` 写作 `<ruby>水<rt>みず</rt></ruby>…`），
        中文放拼音或英文，两侧注音内容本就不同源。不剥离会把注音算进可见文本，
        让长度比与字符重合率同时失真，把正常译文判成漂移。
        """
        jp = parse_line("<p><ruby>水<rt>みず</rt></ruby><ruby>瓶<rt>がめ</rt></ruby>座</p>")
        cn = parse_line("<p>水瓶座</p>")
        # 剥离注音后两侧可见文本应完全相同（注音字数不参与长度）
        self.assertEqual(jp.text, "水瓶座")
        self.assertEqual(cn.text, "水瓶座")
        self.assertGreaterEqual(compute_similarity(jp, cn), 0.15)

    def test_template_header_lines_are_equivalent(self):
        """固定行模板 L1-L3 不是正文：两侧 `<title>` 内容不同源，不算漂移。

        日文头部行填书名、中文留空，不排除会让**每个**文件的 L3 恒判漂移。
        """
        jp = parse_line('<html xmlns="x" xml:lang="ja"><head><title>とある魔術の禁書目録</title></head><body class="p-text">')
        cn = parse_line('<html xmlns="x"><head><link href="../Styles/style.css"/><title></title></head><body>')
        self.assertTrue(jp.is_template and cn.is_template)
        self.assertEqual(compute_similarity(jp, cn), 1.0)

    def test_template_line_does_not_mask_missing_image(self):
        """模板捷径不得吞掉真结构冲突：篇首插图并在头部行的 body 开头。"""
        jp = parse_line('<html xmlns="x"><head><title>t</title></head><body><img class="fit" src="i-001.jpg"/>')
        cn = parse_line('<html xmlns="x"><head><title></title></head><body>')
        self.assertLess(compute_similarity(jp, cn), 0.15)

    def test_short_line_ratio_noise_is_not_drift(self):
        """短行按**绝对字数差**判定，不用纯比例。

        `と、`(2 字) → `接着……`(4 字) 比例 2.0，但只差 2 字，属正常译法；
        旧口径把它判成越界，实测占命中数的 51.6%。
        """
        jp = parse_line("<p>と、</p>")
        cn = parse_line("<p>接着……</p>")
        self.assertGreaterEqual(compute_similarity(jp, cn), 0.15)

    def test_long_line_large_mismatch_is_drift(self):
        """长行差 100+ 字仍要报出来（真合并/拆分信号不能被放宽口径吞掉）。"""
        jp = parse_line("<p>" + "あ" * 30 + "</p>")
        cn = parse_line("<p>" + "字" * 200 + "</p>")
        self.assertLess(compute_similarity(jp, cn), 0.15)

    def test_pure_punctuation_lines_are_equivalent(self):
        """两侧均无实义字符（省略号/符号行）按等价处理，不报漂移。"""
        jp = parse_line("<p>「……………………………………………………………」</p>")
        cn = parse_line("<p>「……………………………………」</p>")
        self.assertFalse(jp.char_set or cn.char_set)
        self.assertEqual(compute_similarity(jp, cn), 1.0)

    def test_translation_difference_still_reported(self):
        """放宽口径不能把「一侧有正文、另一侧空」这类真问题一起放过。"""
        jp = parse_line("<p>彼は走った。</p>")
        cn = parse_line("<p></p>")
        self.assertLess(compute_similarity(jp, cn), 0.15)


class DiffCliInputTests(unittest.TestCase):
    def paired_cache(self, root: Path) -> Path:
        cache = root / "cache"
        for side, title in (("chinese-text", "中"), ("japanese-text", "日")):
            book = cache / side / f"【S1_01】{title}"
            book.mkdir(parents=True)
            (book / "S1_01-01.xhtml").write_text("<p>正文。</p>\n", encoding="utf-8")
        return cache

    def invoke(self, argv: list[str]) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["diff_paired_lines.py", *argv]):
            with redirect_stdout(output), redirect_stderr(errors):
                code = diff_paired_lines.main()
        return code, output.getvalue(), errors.getvalue()

    def test_empty_batch_does_not_pass_or_write_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            (cache / "chinese-text").mkdir(parents=True)
            (cache / "japanese-text").mkdir()
            report = root / "report.tsv"
            code, _, errors = self.invoke(["--cache", str(cache), "--tsv", str(report), "--no-progress"])
            self.assertEqual(code, 2)
            self.assertIn("配对单元", errors)
            self.assertFalse(report.exists())

    def test_partial_coverage_is_reported_and_strict_does_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            cn_book = cache / "chinese-text" / "【S1_01】中"
            (cn_book / "S1_01-02.xhtml").write_text("<p>未核对。</p>\n", encoding="utf-8")
            report = root / "report.tsv"
            argv = ["--cache", str(cache), "--tsv", str(report), "--no-progress"]
            code, output, _ = self.invoke(argv)
            self.assertEqual(code, 0)
            self.assertIn("未覆盖", output)
            self.assertIn("S1_01-02", report.read_text(encoding="utf-8-sig"))
            self.assertEqual(self.invoke([*argv, "--strict"])[0], 1)

    def test_s5_residual_afterword_is_a_line_count_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            for side in ("chinese-text", "japanese-text"):
                book = cache / side / "【S5_01_03】外典"
                book.mkdir(parents=True)
                body = "<html><body>\n<p>正文</p>\n"
                if side == "japanese-text":
                    body += "<p>あとがき</p>\n" + "<p>後書。</p>\n" * 10
                (book / "S5_01_03-06.xhtml").write_text(body + "</body></html>\n", encoding="utf-8")
            code, out, _ = self.invoke(["--cache", str(cache), "--no-progress", "--strict"])
            self.assertEqual(code, 1)
            self.assertIn("行数不等 JP14 vs CN3", out)

    def test_unknown_selected_work_is_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            code, _, errors = self.invoke(["--cache", str(cache), "--work", "S1_99", "--no-progress"])
            self.assertEqual(code, 2)
            self.assertIn("S1_99", errors)

    def test_missing_work_and_duplicate_headers_remain_visible_in_partial_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            cn_book = cache / "chinese-text" / "【S1_01】中"
            jp_book = cache / "japanese-text" / "【S1_01】日"
            for directory in (cn_book, jp_book):
                (directory / "S1_01-02.xhtml").write_text("<p>重复。</p>\n", encoding="utf-8")
            (cn_book / "S1_01-02_duplicate.xhtml").write_text("<p>重复。</p>\n", encoding="utf-8")
            (cache / "chinese-text" / "【S1_02】缺日文").mkdir()
            report = root / "report.tsv"
            code, output, _ = self.invoke(["--cache", str(cache), "--tsv", str(report), "--no-progress", "--strict"])
            self.assertEqual(code, 1)
            for rendered in (output, report.read_text(encoding="utf-8-sig")):
                self.assertIn("重复表头", rendered)
                self.assertIn("缺日文对应作品", rendered)

    def test_empty_files_are_not_treated_as_valid_image_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            for path in cache.rglob("*.xhtml"):
                path.write_text("", encoding="utf-8")
            report = root / "report.tsv"
            code, output, _ = self.invoke(["--cache", str(cache), "--tsv", str(report), "--no-progress"])
            self.assertNotEqual(code, 0)
            self.assertIn("空文件", output)

    def test_whitespace_only_files_are_not_valid_pairs_in_either_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            for path in cache.rglob("*.xhtml"):
                path.write_text(" \n\t\n", encoding="utf-8")
            for target in ([], ["S1_01-01"]):
                with self.subTest(target=target):
                    code, output, errors = self.invoke([*target, "--cache", str(cache),
                                                        "--tsv", str(root / "report.tsv"), "--no-progress"])
                    self.assertNotEqual(code, 0)
                    self.assertIn("空文件", output + errors)

    def test_a_valid_pair_cannot_hide_a_paired_empty_book(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            for side in ("chinese-text", "japanese-text"):
                (cache / side / "【S1_02】空书").mkdir()
            report = root / "report.tsv"
            code, output, errors = self.invoke(["--cache", str(cache), "--strict",
                                                "--tsv", str(report), "--no-progress"])
            self.assertNotEqual(code, 0)
            self.assertIn("S1_02", output + errors)
            self.assertIn("正文", report.read_text(encoding="utf-8-sig"))

    def test_packaging_only_work_does_not_require_japanese_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            book = cache / "chinese-text" / "【S0_00】说明"
            book.mkdir()
            (book / "S0_00-Information.xhtml").write_text("<p>阅读说明。</p>\n", encoding="utf-8")
            code, output, _ = self.invoke(["--cache", str(cache), "--tsv", str(root / "report.tsv"),
                                           "--no-progress", "--strict"])
            self.assertEqual(code, 0)
            self.assertIn("没有适用的普通正文", output)

    def test_independent_archive_and_reference_roots_are_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            report = root / "report.tsv"
            code, output, _ = self.invoke(["--root", str(cache / "chinese-text"),
                                           "--jp-root", str(cache / "japanese-text"),
                                           "--tsv", str(report), "--no-progress", "--strict"])
            self.assertEqual(code, 0)
            self.assertIn("已检查配对单元：1", output)

    def test_missing_cache_is_a_setup_error_for_batch_and_header_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "missing"
            report = Path(tmp) / "report.tsv"
            for target in ([], ["S1_01-01"]):
                with self.subTest(target=target):
                    output, errors = io.StringIO(), io.StringIO()
                    argv = ["diff_paired_lines.py", *target, "--cache", str(cache),
                            "--tsv", str(report), "--no-progress"]
                    with patch.object(sys, "argv", argv):
                        with redirect_stdout(output), redirect_stderr(errors):
                            self.assertEqual(diff_paired_lines.main(), 2)
                    self.assertEqual(output.getvalue(), "")
                    self.assertIn(str(cache), errors.getvalue())
                    self.assertFalse(report.exists())

    def test_missing_explicit_file_is_a_setup_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            jp = Path(tmp) / "missing-jp.xhtml"
            cn = Path(tmp) / "missing-cn.xhtml"
            output, errors = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", ["diff_paired_lines.py", str(jp), str(cn)]):
                with redirect_stdout(output), redirect_stderr(errors):
                    self.assertEqual(diff_paired_lines.main(), 2)
            self.assertEqual(output.getvalue(), "")
            self.assertIn(str(jp), errors.getvalue())

    def test_invalid_utf8_fails_and_tsv_rows_always_have_nine_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = self.paired_cache(root)
            jp_book = next((cache / "japanese-text").iterdir())
            cn_book = next((cache / "chinese-text").iterdir())
            # 纯图片页
            (jp_book / "S1_01-Cover.xhtml").write_text(
                '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body><p><img src="a.jpg"/></p></body></html>',
                encoding="utf-8",
            )
            (cn_book / "S1_01-Cover.xhtml").write_text(
                '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body><p><img src="S1_01-a.jpg"/></p></body></html>',
                encoding="utf-8",
            )
            tsv = root / "report.tsv"
            code, _out, _err = self.invoke(["--cache", str(cache), "--tsv", str(tsv), "--no-progress"])
            self.assertEqual(code, 0)
            lines = tsv.read_text(encoding="utf-8-sig").splitlines()
            self.assertTrue(all(len(line.split("\t")) == 9 for line in lines))

            next(cn_book.rglob("S1_01-01*")).write_bytes(b"\xff\xfe")
            code_bad, _o, err = self.invoke(["--cache", str(cache), "--tsv", str(tsv), "--no-progress"])
            self.assertEqual(code_bad, 2)
            self.assertTrue(err)


if __name__ == "__main__":
    unittest.main()
