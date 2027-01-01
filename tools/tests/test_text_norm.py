from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from text_norm import (  # noqa: E402
    process_file,
    split_bold_punct,
    transform_line,
)
import reorder_notes  # noqa: E402
import text_norm  # noqa: E402
from reorder_notes import process_book  # noqa: E402


class TextNormOutputTests(unittest.TestCase):
    def test_refused_file_reports_incomplete_check_and_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            book = root / "book"
            book.mkdir()
            page = book / "S1_01-01.xhtml"
            page.write_text("<html><body><![CDATA[！？]]></body></html>", encoding="utf-8")
            report = root / "report.md"
            output, errors = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", ["text_norm.py", "--root", str(root),
                                           "--dry-run", "--report", str(report)]), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(text_norm.main(), 1)
            self.assertIn("检查不完整", output.getvalue())
            self.assertNotIn("  无命中。", output.getvalue())
            self.assertIn("拒绝处理", errors.getvalue())
            markdown = report.read_text(encoding="utf-8")
            self.assertIn("检查不完整", markdown)
            self.assertNotIn("无命中，未修改任何文件。", markdown)
            self.assertIn("CDATA", page.read_text(encoding="utf-8"))

    def test_complete_zero_hit_check_remains_successful(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "book").mkdir()
            (root / "book/S1_01-01.xhtml").write_text("<html><body>正文。</body></html>", encoding="utf-8")
            output, errors = io.StringIO(), io.StringIO()
            with patch.object(sys, "argv", ["text_norm.py", "--root", str(root), "--dry-run"]), \
                    contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
                self.assertEqual(text_norm.main(), 0)
            self.assertIn("无命中", output.getvalue())
            self.assertNotIn("检查不完整", output.getvalue())
            self.assertEqual(errors.getvalue(), "")


class TextNormTransformTests(unittest.TestCase):
    def test_foreign_code_period_does_not_exempt_other_punctuation(self):
        heading = ('<h1 class="heading-lines"><span class="heading-main">开端…….</span>'
                   '<span class="font06 heading-code">End_of_Time…….</span></h1>')
        changed, hits, _ = transform_line(heading, None)
        self.assertEqual(changed, heading.replace("开端…….", "开端……"))
        self.assertEqual([r[0] for r in hits], ["ellipsis-ascii-dot"])
        self.assertEqual(text_norm.audit_xhtml_text(changed), ([], None))
        for plain in ("<p>End_of_Time…….</p>", "<h2>终章…….</h2>",
                      changed.replace("End_of_Time", "中文题名"),
                      changed.replace("heading-code", "heading-subtitle")):
            with self.subTest(plain=plain):
                self.assertIn("ellipsis-ascii-dot", [h[0] for h in transform_line(plain, None)[1]])

    def test_foreign_code_period_ignores_nonvisible_dots(self):
        heading = ('<h1 class="heading-lines"><span class="heading-main">开端…….</span>'
                   '<span class="heading-code">First….End…….</span></h1>')
        for line in (heading + "<!-- …. -->", heading + "<!-- a > …. -->",
                     heading.replace("End…….", 'End…….<i title="a > …."></i>'),
                     heading.replace("End…….", "<ruby>End…….<rt>….</rt></ruby>"),
                     heading.replace("End…….", "<ruby>End…….<rp>(</rp><rt>….</rt><rp>)</rp></ruby>")):
            with self.subTest(line=line):
                changed, hits, _ = transform_line(line, None)
                self.assertEqual(changed, line.replace("开端…….", "开端……").replace("First….", "First…"))
                self.assertEqual([r[0] for r in hits], ["ellipsis-ascii-dot"] * 2)
                self.assertEqual(text_norm.audit_xhtml_text(changed), ([], None))

    def test_nav_period_needs_matching_code_layer_in_target(self):
        heading = ('<h1 class="heading-lines" id="chapter"><span class="heading-main">开端</span>'
                   '<span class="heading-code font06">End_of_Time…….</span></h1>')
        href = "OEBPS/Text/chapter.xhtml"
        link = f'<a href="{href}#chapter">开端 End_of_Time…….</a>'
        lookup = {href: ET.fromstring(heading)}.get
        self.assertEqual(text_norm.audit_xhtml_text(link, nav_target=lookup), ([], None))
        for bad in (link.replace("开端", "终点"), link.replace("#chapter", "#unknown"),
                    link.replace("</a>", "<em>不匹配</em></a>"),
                    link.replace(href, "missing.xhtml"), link.replace(href, "../chapter.xhtml")):
            with self.subTest(link=bad):
                self.assertTrue(text_norm.audit_xhtml_text(bad, nav_target=lookup)[0])
        self.assertTrue(text_norm.audit_xhtml_text(link)[0])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nav.xhtml"
            path.write_text("<nav>" + link + "</nav>", encoding="utf-8")
            target = Path(tmp) / href
            target.parent.mkdir(parents=True)
            target.write_text(heading, encoding="utf-8")
            self.assertEqual(process_file(path, True), ([], False, None))
            target.write_text(heading.replace("heading-code", "heading-subtitle"), encoding="utf-8")
            self.assertTrue(process_file(path, False)[0])

    def test_fullwidth_ampersand(self):
        line, hits, _ = transform_line("<p>魔法＆科学</p>", None)
        self.assertEqual(line, "<p>魔法&amp;科学</p>")
        self.assertEqual([h[0] for h in hits], ["fullwidth-ampersand"])

    def test_interrobang_and_variants(self):
        line, hits, _ = transform_line("<p>真的吗！？真的吗！?</p>", None)
        self.assertEqual(line, "<p>真的吗？！真的吗？！</p>")
        self.assertEqual(len(hits), 2)

    def test_interrobang_long_run_is_reordered_and_idempotent(self):
        """长连段整段重排为「？在前、！在后」，且反复运行结果稳定。

        旧实现 `！[？?]` → `？！` 只换相邻一对：`！！！？？？` 替换一次得
        `！！？！？？`，再跑又变，永远不收敛；交错形态也不满足
        「问号始终在感叹号左边」（translation-spec 1.4）。
        """
        line, hits, _ = transform_line("<p>骗人的！！！？？？</p>", None)
        self.assertEqual(line, "<p>骗人的？？？！！！</p>")
        self.assertEqual([h[0] for h in hits], ["interrobang"])
        again, hits_again, _ = transform_line(line, None)
        self.assertEqual(again, line)
        self.assertEqual(hits_again, [])

        # 已经「？在前」的连段不改动、也不计入命中
        for kept in ("？？？！！！", "？！", "？？！", "？！！"):
            text = f"<p>{kept}</p>"
            unchanged, kept_hits, _ = transform_line(text, None)
            self.assertEqual(unchanged, text)
            self.assertEqual(kept_hits, [])

    def test_ellipsis_period(self):
        # 删省略号后的单句号
        line, hits, _ = transform_line("<p>走吧……。</p>", None)
        self.assertEqual(line, "<p>走吧……</p>")
        self.assertEqual([h[0] for h in hits], ["ellipsis-period"])

        # 保护双重独立停顿
        line_keep, hits_keep, _ = transform_line("<p>「……。……」</p>", None)
        self.assertEqual(line_keep, "<p>「……。……」</p>")
        self.assertEqual(hits_keep, [])

    def test_consecutive_periods(self):
        line, hits, _ = transform_line("<p>停下。。别过来。。。</p>", None)
        self.assertEqual(line, "<p>停下……别过来……</p>")
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(h[0] == "consecutive-periods" for h in hits))

    def test_dash_codepoint(self):
        line, hits, _ = transform_line("<p>前方──危险</p>", None)
        self.assertEqual(line, "<p>前方——危险</p>")
        self.assertEqual(len(hits), 2)

    def test_halfwidth_comma(self):
        line, hits, _ = transform_line("<p>你好, 世界</p>", None)
        self.assertEqual(line, "<p>你好，世界</p>")
        self.assertEqual([h[0] for h in hits], ["halfwidth-comma"])

        # 数字千分位不改
        num_line, num_hits, _ = transform_line("<p>共计 1,000 人</p>", None)
        self.assertEqual(num_line, "<p>共计 1,000 人</p>")
        self.assertEqual(num_hits, [])

    def test_halfwidth_colon_and_tilde(self):
        line, hits, _ = transform_line("<p>注意:开始~结束</p>", None)
        self.assertEqual(line, "<p>注意：开始～结束</p>")
        self.assertEqual(set(h[0] for h in hits), {"halfwidth-colon", "halfwidth-tilde"})

        # URL 与时间不改
        url_line, url_hits, _ = transform_line('<p><a href="http://example.com">12:30</a></p>', None)
        self.assertEqual(url_line, '<p><a href="http://example.com">12:30</a></p>')
        self.assertEqual(url_hits, [])


class BoldRulesTests(unittest.TestCase):
    def test_bold_punctuation_split(self):
        line, hits = split_bold_punct("<p><b>重点，内容！</b></p>")
        self.assertEqual(line, "<p><b>重点</b>，<b>内容</b>！</p>")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0][0], "bold-punct")

    def test_bold_empty_removal(self):
        # 纯空 <b> 移除
        line1, hits1 = split_bold_punct("<p>前文<b></b>后文</p>")
        self.assertEqual(line1, "<p>前文后文</p>")
        self.assertEqual([h[0] for h in hits1], ["bold-empty"])

        # 包含空白的 <b> 标签移除并保留空白
        line2, hits2 = split_bold_punct("<p>前文<b> </b>后文</p>")
        self.assertEqual(line2, "<p>前文 后文</p>")
        self.assertEqual([h[0] for h in hits2], ["bold-empty"])

    def test_bold_protection(self):
        # 保护实体、作品号、缩写
        line, hits = split_bold_punct("<p><b>&amp;</b><b>【S1_01】</b><b>Mr.</b></p>")
        self.assertEqual(line, "<p><b>&amp;</b><b>【S1_01】</b><b>Mr.</b></p>")
        self.assertEqual(hits, [])

    def test_bold_split_never_crosses_nested_inline_tags(self):
        import xml.etree.ElementTree as ET
        line, _hits = split_bold_punct('<p><b><span class="x">词，词</span></b></p>')
        ET.fromstring(line.encode("utf-8"))
        self.assertEqual(line, '<p><b><span class="x">词，词</span></b></p>')

    def test_tortoise_bracket_aside_id_is_unique_and_pattern_escapes_brackets(self):
        ids = [rid for rid, *_rest in text_norm.RULES]
        self.assertEqual(ids.count("tortoise-bracket-aside"), 1)
        line, _hits, _ = transform_line("<p>〔注〕</p>", None)
        self.assertEqual(line, "<p>（注）</p>")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "【S1_01】书[测试]"
            target.mkdir()
            (target / "a.xhtml").write_text("<p/>", encoding="utf-8")
            matched = list(text_norm.collect_targets(root, "*[测试]*"))
            self.assertEqual(len(matched), 1)

    def test_main_rolls_back_all_files_on_mid_batch_write_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = []
            for idx in (1, 2):
                book = root / f"【S1_0{idx}】书"
                book.mkdir()
                page = book / f"S1_0{idx}-01.xhtml"
                page.write_text("<html><body><p>甲！？</p></body></html>\n", encoding="utf-8")
                files.append((page, page.read_bytes()))
            calls = 0
            real_write = text_norm.atomic_write_bytes

            def fail_second(p, payload):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("磁盘写入失败")
                return real_write(p, payload)

            with patch.object(text_norm, "atomic_write_bytes", side_effect=fail_second), \
                    patch.object(sys, "argv", ["text_norm.py", "--root", str(root), "--apply", "--staging"]), \
                    contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(OSError):
                    text_norm.main()
            for page, original in files:
                self.assertEqual(page.read_bytes(), original)


class ReorderNotesTests(unittest.TestCase):
    def make_book(self, definitions, refs, *, container="ul"):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        book_dir = Path(temporary.name) / "S1_01"
        text_dir = book_dir / "OEBPS" / "Text"
        text_dir.mkdir(parents=True)
        note = text_dir / "S1_01-Note.xhtml"
        note.write_text(
            '<html><body>\n<h1>注释</h1>\n' + f'<{container}>\n' +
            "\n".join(definitions) + f'\n</{container}>\n</body></html>\n',
            encoding="utf-8",
        )
        chapter = text_dir / "S1_01-01_Chapter.xhtml"
        chapter.write_text(
            '<html><body>\n' + "\n".join(
                f"<p>正文<a id='ref{index}' epub:type='noteref' "
                f"href='S1_01-Note.xhtml#{note_id}'><sup>㊟</sup></a></p>"
                for index, note_id in enumerate(refs, 1)
            ) + '\n</body></html>\n',
            encoding="utf-8",
        )
        return book_dir, note, chapter

    def test_reorder_notes_preserves_refs(self):
        with tempfile.TemporaryDirectory() as td:
            book_dir = Path(td) / "S1_01"
            text_dir = book_dir / "OEBPS" / "Text"
            text_dir.mkdir(parents=True)

            note_file = text_dir / "S1_01-Note.xhtml"
            note_file.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml">\n'
                "<head><title>Note</title></head>\n"
                "<body>\n"
                "<h1>注释</h1>\n\n"
                "<ul>\n"
                '<li epub:type="footnote" id="note2">注释二</li>\n'
                '<li epub:type="footnote" id="note1">注释一</li>\n'
                "</ul>\n"
                "</body>\n</html>\n",
                encoding="utf-8",
            )

            ch1 = text_dir / "S1_01-01_Chapter1.xhtml"
            ch1.write_text(
                '<?xml version="1.0" encoding="utf-8"?>\n'
                '<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml">\n'
                "<head><title>Ch1</title></head>\n"
                "<body>\n<h1>第1章</h1>\n\n"
                '<p>正文先引用注一<a epub:type="noteref" href="S1_01-Note.xhtml#note1"><sup>1</sup></a>，'
                '后引用注二<a epub:type="noteref" href="S1_01-Note.xhtml#note2"><sup>2</sup></a>。</p>\n'
                "</body>\n</html>\n",
                encoding="utf-8",
            )

            # 执行重排（不生成备份）
            res, msg = process_book("S1_01", str(text_dir), "S1_01-Note.xhtml", dry_run=False, backup_dir=None)
            self.assertIsNone(msg)
            self.assertIsNotNone(res)
            self.assertEqual(res["new_order"], ["note1", "note2"])
            self.assertEqual(res["old_order"], ["note2", "note1"])
            self.assertEqual(res["ref_rewrites"], 0)
            self.assertEqual(res["files_touched"], [note_file.name])

            # 验证重排后的 Note 文件顺序为 note1, note2
            new_note_content = note_file.read_text(encoding="utf-8")
            idx_1 = new_note_content.index('id="note1">注释一')
            idx_2 = new_note_content.index('id="note2">注释二')
            self.assertLess(idx_1, idx_2)

    def test_reorders_stable_ids_preserving_entries_and_body_bytes(self):
        first = "<li epub:type='footnote' id='note7'><span>新增注释</span>：甲。</li>"
        second = '<li class="note" id="note2" epub:type="footnote">原注释二 &amp; 补充。</li>'
        _, note, chapter = self.make_book([second, first], ["note7", "note2", "note7"])
        original_note = note.read_text(encoding="utf-8")
        original_body = chapter.read_bytes()

        result, message = process_book("S1_01", str(note.parent), note.name,
                                       dry_run=False, backup_dir=None)

        self.assertIsNone(message)
        self.assertEqual(result["old_order"], ["note2", "note7"])
        self.assertEqual(result["new_order"], ["note7", "note2"])
        self.assertEqual(result["mapping"], {"note7": "note7", "note2": "note2"})
        self.assertEqual(result["ref_rewrites"], 0)
        self.assertEqual(result["files_touched"], [note.name])
        self.assertEqual(note.read_text(encoding="utf-8"),
                         original_note.replace(second + "\n" + first, first + "\n" + second))
        self.assertEqual(chapter.read_bytes(), original_body)
        self.assertEqual(note.read_text(encoding="utf-8").count("<li "), 2)
        self.assertEqual(process_book("S1_01", str(note.parent), note.name,
                                      dry_run=False, backup_dir=None), (None, None))

    def test_inserting_note_only_moves_new_entry_without_renumbering(self):
        first = '<li id="note1">原注释一</li>'
        second = '<li id="note2">原注释二</li>'
        inserted = '<li id="note7">中途新增</li>'
        _, note, chapter = self.make_book([first, second, inserted], ["note1", "note7", "note2"])
        original_body = chapter.read_bytes()

        result, message = process_book("S1_01", str(note.parent), note.name,
                                       dry_run=False, backup_dir=None)

        self.assertIsNone(message)
        self.assertEqual(result["new_order"], ["note1", "note7", "note2"])
        self.assertEqual(result["ref_rewrites"], 0)
        self.assertIn(first + "\n" + inserted + "\n" + second, note.read_text(encoding="utf-8"))
        self.assertEqual(chapter.read_bytes(), original_body)

    def test_deleting_note_keeps_remaining_ids_and_files_unchanged(self):
        first = '<li id="note1">待删除</li>'
        inserted = '<li id="note7">新增注释</li>'
        second = '<li id="note2">原注释二</li>'
        _, note, chapter = self.make_book([first, inserted, second], ["note1", "note7", "note2"])
        note.write_text(note.read_text(encoding="utf-8").replace(first + "\n", ""), encoding="utf-8")
        chapter.write_text("\n".join(line for line in chapter.read_text(encoding="utf-8").splitlines()
                                     if "#note1'" not in line) + "\n", encoding="utf-8")
        originals = {path: path.read_bytes() for path in (note, chapter)}

        result, message = process_book("S1_01", str(note.parent), note.name,
                                       dry_run=False, backup_dir=None)

        self.assertEqual((result, message), (None, None))
        self.assertEqual({path: path.read_bytes() for path in (note, chapter)}, originals)

    def test_dry_run_leaves_files_and_backup_directory_untouched(self):
        book_dir, note, chapter = self.make_book(
            ['<li id="note2">二</li>', '<li id="note7">七</li>'], ["note7", "note2"])
        originals = {path: path.read_bytes() for path in (note, chapter)}
        backup_dir = book_dir.parent / "backup"

        result, message = process_book("S1_01", str(note.parent), note.name,
                                       dry_run=True, backup_dir=str(backup_dir))

        self.assertIsNone(message)
        self.assertEqual(result["files_touched"], [note.name])
        self.assertEqual({path: path.read_bytes() for path in (note, chapter)}, originals)
        self.assertFalse(backup_dir.exists())

    def test_backup_contains_original_note_only(self):
        book_dir, note, chapter = self.make_book(
            ['<li id="note2">二</li>', '<li id="note7">七</li>'], ["note7", "note2"])
        original_note = note.read_bytes()
        original_body = chapter.read_bytes()
        backup_dir = book_dir.parent / "backup"

        _, message = process_book("S1_01", str(note.parent), note.name,
                                  dry_run=False, backup_dir=str(backup_dir))

        self.assertIsNone(message)
        self.assertEqual((backup_dir / "S1_01" / note.name).read_bytes(), original_note)
        self.assertFalse((backup_dir / "S1_01" / chapter.name).exists())
        self.assertEqual(chapter.read_bytes(), original_body)

    def test_duplicate_definitions_are_rejected_without_data_loss(self):
        for definitions, refs in (
            (['<li id="note2">二甲</li>', '<li id="note2">二乙</li>'], ["note2"]),
            (['<li id="note2">二甲</li>', '<li id="note7">七</li>', '<li id="note2">二乙</li>'],
             ["note7", "note2"]),
        ):
            with self.subTest(definitions=definitions):
                _, note, chapter = self.make_book(definitions, refs)
                originals = {path: path.read_bytes() for path in (note, chapter)}

                result, message = process_book("S1_01", str(note.parent), note.name,
                                               dry_run=False, backup_dir=None)

                self.assertIsNone(result)
                self.assertIn("重复", message)
                self.assertEqual({path: path.read_bytes() for path in (note, chapter)}, originals)

    def test_invalid_definitions_and_containers_are_rejected_without_edits(self):
        cases = (
            (["<li id='note2'>二</li>"], ["note7"], "ul", "集合"),
            (["<li id='note2'>二</li>", "<li id='note7'>七</li>"], ["note2"], "ul", "集合"),
            (["<li id='note2'>二</li>", "<li>无标识</li>"], ["note2"], "ul", "非注释"),
            (["<li id='note2'>二</li>", "<li id='note7'>七</li>"], ["note7", "note2"], "ol", "容器"),
        )
        for definitions, refs, container, expected in cases:
            with self.subTest(expected=expected, container=container):
                _, note, chapter = self.make_book(definitions, refs, container=container)
                originals = {path: path.read_bytes() for path in (note, chapter)}

                result, message = process_book("S1_01", str(note.parent), note.name,
                                               dry_run=False, backup_dir=None)

                self.assertIsNone(result)
                self.assertIn(expected, message)
                self.assertEqual({path: path.read_bytes() for path in (note, chapter)}, originals)

    def test_write_failure_restores_note_and_references(self):
        with tempfile.TemporaryDirectory() as td:
            text_dir = Path(td) / "OEBPS" / "Text"
            text_dir.mkdir(parents=True)
            note = text_dir / "S1_01-Note.xhtml"
            note.write_text(
                '<html><body>\n<ul>\n'
                '<li epub:type="footnote" id="note1">一</li>\n'
                '<li epub:type="footnote" id="note2">二</li>\n'
                "</ul>\n</body></html>\n",
                encoding="utf-8",
            )
            chapter = text_dir / "S1_01-01_Chapter.xhtml"
            chapter.write_text(
                '<html><body><p>正文'
                '<a epub:type="noteref" href="S1_01-Note.xhtml#note2"><sup>1</sup></a>'
                '<a epub:type="noteref" href="S1_01-Note.xhtml#note1"><sup>2</sup></a>'
                "</p></body></html>\n",
                encoding="utf-8",
            )
            originals = {path: path.read_bytes() for path in (note, chapter)}
            real_write = reorder_notes.write
            def failing_write(path, content):
                real_write(path, content)
                raise OSError("模拟写入后失败")

            with patch.object(reorder_notes, "write", side_effect=failing_write):
                with self.assertRaises(OSError):
                    process_book("S1_01", str(text_dir), note.name,
                                 dry_run=False, backup_dir=None)
            self.assertEqual({path: path.read_bytes() for path in (note, chapter)}, originals)


if __name__ == "__main__":
    unittest.main()
