from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from publish_preflight import main, validate_publication
from test_package_cache_epubs import make_book
from test_publish_auto import Fixture, BOOK_CN
import publish_auto


class PreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_no_books_and_missing_input_fail(self):
        source = self.root / "empty"
        source.mkdir()
        self.assertEqual(main(["--source", str(source)]), 1)
        self.assertEqual(main(["--source", str(source / "missing")]), 2)

    def test_mixed_present_and_missing_explicit_books_do_not_pass(self):
        cn = self.root / "EPUB"
        make_book(cn / "【S1_01】中文X", layout=True)
        keys = ["chinese-text/【S1_01】中文X", "chinese-text/【S1_99】不存在"]
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            self.assertFalse(validate_publication(cn, book_keys=keys))
        self.assertIn("【S1_99】不存在", errors.getvalue())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(validate_publication(cn, book_keys=keys, allow_removed=True))

    def test_explicit_empty_japanese_reference_does_not_pass(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        jp.mkdir()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--source", str(cn), "--jp-root", str(jp)])
        self.assertEqual(code, 1)
        self.assertIn("核对文件 0", out.getvalue())
        self.assertIn("未核对", err.getvalue())

    def test_optional_empty_reference_reports_single_side(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        jp.mkdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            passed = validate_publication(cn, jp)
        self.assertTrue(passed)
        self.assertIn("仅单侧", out.getvalue())
        self.assertNotIn("/中日模板与对齐", out.getvalue())

    def test_explicit_missing_japanese_directory_is_setup_error(self):
        cn = self.root / "EPUB"
        make_book(cn / "【S1_01】中文X", layout=True)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--source", str(cn), "--jp-root", str(self.root / "missing")])
        self.assertEqual(code, 2)

    def test_explicit_complete_reference_passes(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--source", str(cn), "--jp-root", str(jp)])
        self.assertEqual(code, 0)
        self.assertIn("完整覆盖", out.getvalue())

    def test_optional_partial_reference_is_reported_without_claiming_complete(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        second = make_book(cn / "【S1_02】中文X", layout=True)
        second.rename(second.with_name("S1_02-01_Chapter.xhtml"))
        opf = second.parents[1] / "content.opf"
        opf.write_text(opf.read_text(encoding="utf-8").replace("S1_01-01_Chapter.xhtml", "S1_02-01_Chapter.xhtml"), encoding="utf-8")
        make_book(jp / "【S1_01】日文")
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            passed = validate_publication(cn, jp)
        self.assertTrue(passed)
        self.assertIn("部分覆盖", out.getvalue())
        self.assertIn("S1_02: 缺日文参考，未核对", out.getvalue())
        self.assertNotIn("完整覆盖", out.getvalue())

    def test_explicit_partial_reference_does_not_pass(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        japanese = make_book(jp / "【S1_01】日文")
        japanese.rename(japanese.with_name("S1_01-02_Chapter.xhtml"))
        opf = japanese.parents[1] / "content.opf"
        opf.write_text(opf.read_text(encoding="utf-8").replace("S1_01-01_Chapter.xhtml", "S1_01-02_Chapter.xhtml"), encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--source", str(cn), "--jp-root", str(jp)])
        self.assertEqual(code, 1)

    def test_alignment_reads_archive_not_previous_cache(self):
        cn, jp = self.root / "EPUB", self.root / "japanese"
        chapter = make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        self.assertTrue(validate_publication(cn, jp))
        chapter.write_text(chapter.read_text(encoding="utf-8").replace("</body>", "<p>额外行</p>\n</body>"), encoding="utf-8")
        self.assertFalse(validate_publication(cn, jp))

    def test_duplicate_unique_identifier_blocks_publication(self):
        """跨书 uuid 重复必须阻断：逐本检查判不了，由 validate_publication 库级复核。"""
        cn = self.root / "EPUB"
        first = cn / "【S1_01】中文X"
        second = cn / "【S1_02】中文X"
        make_book(first, layout=True)
        make_book(second, layout=True)
        # 夹具的章节名固定为 S1_01-…：第二本改名并同步 manifest，否则会先撞上作品号表头规则
        (second / "OEBPS/Text/S1_01-01_Chapter.xhtml").rename(second / "OEBPS/Text/S1_02-01_Chapter.xhtml")
        opf = second / "OEBPS/content.opf"
        opf.write_text(opf.read_text(encoding="utf-8").replace(
            "Text/S1_01-01_Chapter.xhtml", "Text/S1_02-01_Chapter.xhtml"), encoding="utf-8")
        self.assertTrue(validate_publication(cn))
        shared = (first / "OEBPS/content.opf").read_text(encoding="utf-8").split('id="BookId">')[1].split("<")[0]
        for book in (first, second):
            path = book / "OEBPS/content.opf"
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(text.split('id="BookId">')[1].split("<")[0], shared),
                            encoding="utf-8")
        self.assertFalse(validate_publication(cn))
        errors = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors):
            self.assertFalse(validate_publication(cn, book_keys=[f"chinese-text/{second.name}"]))
        self.assertIn(f"chinese-text/{second.name}: identifier-unique", errors.getvalue())
        self.assertNotIn(f"chinese-text/{first.name}: identifier-unique", errors.getvalue())

    def test_unselected_identifier_collisions_do_not_block_selected_book(self):
        cn = self.root / "EPUB"
        books = []
        for wid in ("S1_01", "S1_02", "S1_03"):
            book = cn / f"【{wid}】中文X"
            chapter = make_book(book, layout=True)
            chapter.rename(chapter.with_name(f"{wid}-01_Chapter.xhtml"))
            opf = book / "OEBPS/content.opf"
            text = opf.read_text(encoding="utf-8").replace(
                "Text/S1_01-01_Chapter.xhtml", f"Text/{wid}-01_Chapter.xhtml")
            if wid == "S1_02":
                text = text.replace("uuid:test-S1_02", "uuid:test-S1_01")
            opf.write_text(text, encoding="utf-8")
            books.append(book)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(validate_publication(cn, book_keys=[f"chinese-text/{books[2].name}"]))

    def test_both_publication_directions_fail_before_mutation(self):
        for side in ("cache", "epub"):
            with self.subTest(side=side):
                fx = Fixture(self.root / side)
                source = fx.cache / "chinese-text" / BOOK_CN if side == "cache" else fx.epub / BOOK_CN
                target = source / "OEBPS/Text/S1_01-01_Chapter.xhtml"
                target.write_text("<html>", encoding="utf-8")
                manifest = (fx.cache / "manifest.json").read_bytes()
                mirror = fx.epub / BOOK_CN if side == "cache" else fx.cache / "chinese-text" / BOOK_CN
                mirror_file = mirror / "OEBPS/Text/S1_01-01_Chapter.xhtml"
                previous = mirror_file.read_bytes()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(publish_auto.main(fx.argv("--side", "chinese", "--no-upload")), 1)
                self.assertEqual(mirror_file.read_bytes(), previous)
                self.assertEqual((fx.cache / "manifest.json").read_bytes(), manifest)
                self.assertFalse((fx.cache / "packed-epubs").exists())

    def test_title_gate_blocks_both_publication_directions_before_mirror(self):
        for direction in ("cache", "epub"):
            for change in ("style", "catalog"):
                with self.subTest(direction=direction, change=change):
                    fx = Fixture(self.root / (direction + change))
                    source = fx.cache / "chinese-text" / BOOK_CN if direction == "cache" else fx.epub / BOOK_CN
                    mirror = fx.epub / BOOK_CN if direction == "cache" else fx.cache / "chinese-text" / BOOK_CN
                    if change == "style":
                        target = source / "OEBPS/Text/S1_01-01_Chapter.xhtml"
                        before = target.read_text(encoding="utf-8")
                        changed = before.replace("<body>\n\n", '<body>\n<h1 class="color1">章节</h1>\n', 1)
                        self.assertNotEqual(before, changed)
                        target.write_text(changed, encoding="utf-8")
                    else:
                        target = source / "nav.xhtml"
                        target.write_text(target.read_text(encoding="utf-8").replace(
                            "制作信息</a>", "错误标签</a>"), encoding="utf-8")
                    baseline = (fx.cache / "manifest.json").read_bytes()
                    previous = {p.relative_to(mirror): p.read_bytes() for p in mirror.rglob("*") if p.is_file()}
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        self.assertEqual(publish_auto.main(fx.argv("--side", "chinese", "--no-upload")), 1)
                    self.assertEqual((fx.cache / "manifest.json").read_bytes(), baseline)
                    self.assertEqual({p.relative_to(mirror): p.read_bytes() for p in mirror.rglob("*") if p.is_file()}, previous)
                    self.assertFalse((fx.cache / "packed-epubs").exists())

    def test_calibre_failure_is_propagated(self):
        make_book(self.root / "【S1_01】中文X", layout=True)
        with patch("publish_preflight.subprocess.run") as run:
            run.return_value.returncode = 2
            self.assertEqual(main(["--source", str(self.root), "--calibre"]), 2)
            self.assertIn("--strict", run.call_args.args[0])

    def test_parallel_jobs_matches_single_process_preflight(self):
        cn = self.root / "EPUB"
        for wid in ("S1_01", "S1_02"):
            book = cn / f"【{wid}】中文X"
            chapter = make_book(book, layout=True)
            if wid != "S1_01":
                chapter.rename(chapter.with_name(f"{wid}-01_Chapter.xhtml"))
                opf = book / "OEBPS/content.opf"
                opf.write_text(
                    opf.read_text(encoding="utf-8").replace(
                        "Text/S1_01-01_Chapter.xhtml", f"Text/{wid}-01_Chapter.xhtml"
                    ),
                    encoding="utf-8",
                )
        (cn / "【S1_02】中文X" / "OEBPS/Text/S1_02-01_Chapter.xhtml").write_text(
            "<html>", encoding="utf-8"
        )
        outputs = []
        for jobs in ("1", "2"):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = main(["--source", str(cn), "--jobs", jobs])
            outputs.append((code, out.getvalue(), err.getvalue()))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0][0], 1)


    def test_illustration_mapping_blocks_modified_cn_anchor(self):
        cn_root = self.root / "cn"
        book_dir = cn_root / "【S1_01】测试书"
        chap = make_book(book_dir, layout=True)
        img_name = "S1_01-Illustrations1.jpg"
        img_path = book_dir / "OEBPS" / "Images" / img_name
        img_path.parent.mkdir(parents=True, exist_ok=True)
        img_path.write_bytes(b"img")
        opf = book_dir / "OEBPS" / "content.opf"
        opf.write_text(
            opf.read_text(encoding="utf-8").replace(
                "</manifest>",
                f'  <item id="illu1" href="Images/{img_name}" media-type="image/jpeg"/>\n  </manifest>',
            ),
            encoding="utf-8",
        )
        lines = chap.read_text(encoding="utf-8").splitlines()
        body_idx = next(i for i, ln in enumerate(lines, 1) if "<p" in ln and ">" in ln)
        actual_txt = lines[body_idx - 1].split(">", 1)[1].rsplit("<", 1)[0]

        header = (
            "| 卷号 | 日文图片 | 日文图片文字 | 日文正文文件 | 日文行号 | 日文正文原句 "
            "| 中文图片 | 中文图片文字 | 中文正文文件 | 中文行号 | 中文正文原句 | 嵌字状态 | 备注 |"
        )
        sep = "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
        doc = self.root / "mapping.md"
        doc.write_text(
            f"{header}\n{sep}\n| S1_01 | — | — | — | — | — | {img_name} | 「图上」 | {chap.name} | {body_idx} | 「已改动的旧译」 | 无需重嵌 | |\n",
            encoding="utf-8",
        )
        import io
        from contextlib import redirect_stderr, redirect_stdout
        err_buf = io.StringIO()
        out_buf = io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            ok = validate_publication(cn_root, illustration_doc=doc)
        self.assertFalse(ok)
        self.assertIn("插图映射[S1_01]", err_buf.getvalue())
        if img_name != "—":
            self.assertIn("【插图文本联动提醒】", err_buf.getvalue())

        doc.write_text(
            f"{header}\n{sep}\n| S1_01 | — | — | — | — | — | {img_name} | 「图上」 | {chap.name} | {body_idx} | {actual_txt} | 无需重嵌 | |\n",
            encoding="utf-8",
        )
        err_buf2 = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err_buf2):
            ok2 = validate_publication(cn_root, illustration_doc=doc)
        self.assertTrue(ok2, err_buf2.getvalue())

    def test_only_books_invalid_format_exits_2_without_validating_books(self):
        cn = self.root / "EPUB"
        make_book(cn / "【S1_01】中文X", layout=True)
        for bad in ("【S1_01】中文X", "bad/【S1_01】中文X", "   ", " , "):
            with self.subTest(bad=bad):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = main(["--source", str(cn), "--only-books", bad])
                self.assertEqual(code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("--only-books", err.getvalue())

    def test_only_books_accepts_side_shorthand_and_strips_spaces(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main([
                "--source", str(cn),
                "--jp-root", str(jp),
                "--only-books", " chinese/【S1_01】中文X , ",
            ])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("发布预检：2 本", out.getvalue())

    def test_wrong_book_name_or_bare_name_with_same_work_id_does_not_validate_existing_book(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        for key in ("chinese-text/【S1_01】不存在的同名ID", "【S1_01】中文X"):
            with self.subTest(key=key):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    ok = validate_publication(cn, jp, book_keys=[key])
                self.assertFalse(ok)
                self.assertIn("发布预检：0 本", out.getvalue())
                self.assertIn(f"显式请求的书籍不存在，未执行发布验证：{key}", err.getvalue())

    def test_valid_selected_book_pulls_paired_opposite_side(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        for key in ("chinese-text/【S1_01】中文X", "japanese-text/【S1_01】日文"):
            with self.subTest(key=key):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    ok = validate_publication(cn, jp, book_keys=[key], require_reference=True)
                self.assertTrue(ok, err.getvalue())
                self.assertIn("发布预检：2 本", out.getvalue())
                self.assertIn("完整覆盖", out.getvalue())


if __name__ == "__main__":
    unittest.main()
