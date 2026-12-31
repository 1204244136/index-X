from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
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
import publish_preflight
from alignment_rules import READ_ONLY_PAIR_HEADERS


class PreflightTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_git_review_uses_selected_baseline_and_never_blocks(self):
        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        cn, jp = self.root / "EPUB", self.root / "jp"
        (self.root / "docs").mkdir()
        shutil.copyfile(Path(__file__).resolve().parents[2] / "docs/translation-name-rulings.md",
                        self.root / "docs/translation-name-rulings.md")
        line = "<p>「当麻，接下来怎么办？」</p>"
        source = "<p>「とうま、これからどうするの？」</p>"
        chapter = make_book(cn / "【S1_01】中文", text=f"{line}\n{line}", layout=True)
        make_book(jp / "【S1_01】日文", text=f"{source}\n{source}")
        git("init", "-q")
        git("add", ".")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
        chapter.write_text(chapter.read_text(encoding="utf-8").replace("办？", "办啊？", 1),
                           encoding="utf-8", newline="\n")
        args = ["--source", str(cn), "--jp-root", str(jp), "--from-git"]

        def run(*extra):
            output = io.StringIO()
            with (patch("publish_preflight.DEFAULT_ILLUSTRATION_DOC", self.root / "missing.md"),
                  contextlib.redirect_stdout(output), contextlib.redirect_stderr(output)):
                status = main([*args, *extra])
            self.assertEqual(status, 0, output.getvalue())
            return output.getvalue()

        output = run()
        self.assertIn("G1", output)
        self.assertIn("[ruling_regress]", output)
        self.assertIn("[echo_change]", output)
        self.assertIn("未做跨卷自动预筛", output)
        self.assertIn("跨卷日文预筛", run("--cross-book"))
        self.assertIn("S1_01-01:7", output)
        self.assertIn("当麻，接下来怎么办啊？", output)
        git("add", "EPUB")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "change")
        self.assertNotIn("[改动复核]", run())
        self.assertIn("[ruling_regress]", run("--diff", "HEAD~1"))
        with patch("proofread_review.review_git_changes", side_effect=RuntimeError("诊断中断")):
            self.assertIn("改动复核未完成", run("--diff", "HEAD~1"))

    def test_registered_suffix_is_advisory_including_g1_and_source_drift(self):
        from speech_occurrences import COLUMNS, LEDGER

        def git(*args):
            subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

        cn, jp, docs = self.root / "EPUB", self.root / "jp", self.root / "docs"
        docs.mkdir()
        shutil.copyfile(Path(__file__).resolve().parents[2] / "docs/translation-name-rulings.md",
                        docs / "translation-name-rulings.md")
        chapter = make_book(cn / "【S1_01】中文", text="<p>「这副模样力。」</p>", layout=True)
        source = make_book(jp / "【S1_01】日文", text="<p>「この格好力。」</p>")
        (docs / LEDGER).write_text("\t".join(COLUMNS) + "\n" +
            "#已核\t力\tS1_01\n力\tS1_01-01\t6\n",
            encoding="utf-8", newline="\n")
        git("init", "-q")
        git("add", "EPUB", "docs")
        git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "base")
        chapter.write_text(chapter.read_text(encoding="utf-8").replace("模样力", "模样"),
                           encoding="utf-8", newline="\n")

        def run():
            with (patch("publish_preflight.DEFAULT_ILLUSTRATION_DOC", self.root / "absent.md"),
                  contextlib.redirect_stdout(io.StringIO()) as output):
                self.assertEqual(main(["--source", str(cn), "--jp-root", str(jp), "--from-git"]), 0)
            return output.getvalue()

        report = run()
        self.assertIn("G1", report)
        self.assertIn("[speech_regress]", report)
        self.assertNotIn("[ruling_regress]", report)
        source.write_text(source.read_text(encoding="utf-8").replace("この格好力", "能力と格好力"),
                          encoding="utf-8", newline="\n")
        report = run()
        self.assertIn("定位失效", report)
        self.assertIn("[ruling_regress]", report)
        self.assertNotIn("[speech_regress]", report)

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

    def test_read_only_pairing_does_not_extend_publication_gates(self):
        cn, jp = self.root / "EPUB", self.root / "jp"
        make_book(cn / "【S1_01】中文X", layout=True)
        make_book(jp / "【S1_01】日文")
        with patch.object(publish_preflight, "audit_term_coverage",
                          wraps=publish_preflight.audit_term_coverage) as terms, \
                patch.object(publish_preflight, "audit_paired_text",
                             wraps=publish_preflight.audit_paired_text) as paired, \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(validate_publication(cn, jp, require_reference=True))
        for audit in (terms, paired):
            self.assertEqual(audit.call_args.kwargs["exclude_headers"], READ_ONLY_PAIR_HEADERS)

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

    def test_text_norm_violations_block_publication_and_clear_after_fix(self):
        cn = self.root / "EPUB"
        chap = make_book(cn / "【S1_01】中文X", text="<p>参见前文内容，以及全角＆测试。</p>", layout=True)
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            self.assertFalse(validate_publication(cn))
        self.assertIn("text-norm", err.getvalue())
        self.assertIn("xref-prev-text", err.getvalue())
        self.assertIn("fullwidth-ampersand", err.getvalue())

        chap.write_text(
            chap.read_text(encoding="utf-8").replace("参见前文内容，以及全角＆测试。", "参见上文内容，以及全角&amp;测试。"),
            encoding="utf-8",
        )
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertTrue(validate_publication(cn))

    def test_from_git_g0_g1_g2_and_diff_illustration_integration(self):
        import subprocess
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)

        cn = repo / "EPUB"
        chap1 = make_book(cn / "【S1_01】中文 01", text="<p>今天天气真好啊，我们一起去买东西吧。</p>", layout=True)
        chap2 = make_book(cn / "【S1_02】中文 02", text="<p>第二卷正文内容。</p>", layout=True)
        chap2_target = chap2.with_name("S1_02-01_Chapter.xhtml")
        chap2.rename(chap2_target)
        opf2 = chap2_target.parents[1] / "content.opf"
        opf2.write_text(opf2.read_text(encoding="utf-8").replace("S1_01-01_Chapter.xhtml", "S1_02-01_Chapter.xhtml"), encoding="utf-8")

        doc = repo / "docs" / "illustration-text-mapping.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        (repo / "docs" / "README.md").write_text("# 文档索引\n[映射](illustration-text-mapping.md)\n", encoding="utf-8", newline="\n")
        (repo / "README.md").write_text("# 项目\n[索引](docs/README.md)\n", encoding="utf-8", newline="\n")
        (repo / "AGENTS.md").write_text("# 规约\n[索引](docs/README.md)\n", encoding="utf-8", newline="\n")
        (repo / "tools").mkdir(exist_ok=True)
        (repo / "tools" / "README.md").write_text("# 工具\n[索引](../docs/README.md)\n", encoding="utf-8", newline="\n")
        header = (
            "| 卷号 | 日文图片 | 日文图片文字 | 日文正文文件 | 日文行号 | 日文正文原句 "
            "| 中文图片 | 中文图片文字 | 中文正文文件 | 中文行号 | 中文正文原句 | 嵌字状态 | 备注 |"
        )
        sep = "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
        lines1 = chap1.read_text(encoding="utf-8").splitlines()
        body_idx = next(i for i, ln in enumerate(lines1, 1) if "今天天气" in ln)
        img_name = "S1_01-Illustrations1.jpg"
        (cn / "【S1_01】中文 01" / "OEBPS" / "Images").mkdir(parents=True, exist_ok=True)
        (cn / "【S1_01】中文 01" / "OEBPS" / "Images" / img_name).write_bytes(b"img")
        opf1 = chap1.parents[1] / "content.opf"
        opf1.write_text(
            opf1.read_text(encoding="utf-8").replace(
                "</manifest>",
                f'  <item id="illu1" href="Images/{img_name}" media-type="image/jpeg"/>\n  </manifest>',
            ),
            encoding="utf-8",
        )
        doc.write_text(
            f"# 映射\n[文档索引](README.md)\n\n{header}\n{sep}\n"
            f"| S1_01 | — | — | — | — | — | {img_name} | 「天气」 | {chap1.name} | {body_idx} | 今天天气真好啊，我们一起去买东西吧。 | 无需重嵌 | |\n",
            encoding="utf-8",
            newline="\n",
        )
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

        # G0：干净工作区
        out0, err0 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out0), contextlib.redirect_stderr(err0):
            code0 = main(["--source", str(cn), "--from-git"])
        self.assertEqual(code0, 0, out0.getvalue() + err0.getvalue())
        self.assertIn("G0", out0.getvalue())

        # 主线已有共享映射，本工作树仅挂载日文参考；仍需单列未覆盖的中文稿。
        shared_jp = self.root / "shared-jp"
        shared_jp.mkdir()
        original_doc = doc.read_text(encoding="utf-8")
        doc.write_text(
            original_doc +
            "| S1_03 | — | — | — | — | — | S1_03-Illustrations1.jpg | 原句 | S1_03-01_Chapter.xhtml | 6 | 原句 | 无需重嵌 | |\n",
            encoding="utf-8",
            newline="\n",
        )
        with (patch("publish_preflight.japanese_reference", return_value=shared_jp) as reference,
              patch("check_illustration_mapping.preview_book_ids", return_value={"S1_03"}),
              patch("publish_preflight.audit_project_docs", return_value=[]),
              contextlib.redirect_stdout(io.StringIO()) as output):
            self.assertEqual(main(["--source", str(cn), "--from-git", "--require-jp"]), 0)
            reference.assert_called_once_with(repo.resolve())
            self.assertIn("预发布 S1_03 中文稿未覆盖", output.getvalue())
        doc.write_text(original_doc, encoding="utf-8", newline="\n")

        # G1：只改第二卷 1 行普通字，单入口自动识别单本并过检
        chap2_target.write_text(
            chap2_target.read_text(encoding="utf-8").replace("第二卷正文内容。", "第二卷正文修订。"),
            encoding="utf-8",
        )
        out1, err1 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out1), contextlib.redirect_stderr(err1):
            code1 = main(["--source", str(cn), "--from-git"])
        self.assertEqual(code1, 0, out1.getvalue() + err1.getvalue())
        self.assertIn("G1", out1.getvalue())
        self.assertIn("[G1 软升级自检]", out1.getvalue())
        self.assertIn("发布预检：1 本", out1.getvalue())

        # 命中第 1 卷插图映射行（且同时更新映射表），应判 G2 并输出插图联动提醒
        chap1.write_text(
            chap1.read_text(encoding="utf-8").replace("今天天气真好啊", "今天天气真棒啊"),
            encoding="utf-8",
        )
        doc.write_text(
            doc.read_text(encoding="utf-8").replace("今天天气真好啊", "今天天气真棒啊"),
            encoding="utf-8",
            newline="\n",
        )
        out2, err2 = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out2), contextlib.redirect_stderr(err2):
            code2 = main(["--source", str(cn), "--from-git"])
        self.assertEqual(code2, 0, out2.getvalue() + err2.getvalue())
        self.assertIn("G2", out2.getvalue())
        self.assertIn("【插图文本联动提醒】", out2.getvalue())
        self.assertIn(img_name, out2.getvalue())

    def test_from_git_refreshes_local_speech_habits_csv_on_rulings_change(self):
        from publish_preflight import _run_doc_gates_if_needed
        from change_tier import classify_changes

        repo = self.root / "habits_repo"
        (repo / "docs").mkdir(parents=True)
        (repo / "docs" / "README.md").write_text("# 文档索引\n", encoding="utf-8")
        rulings = repo / "docs" / "translation-name-rulings.md"
        rulings.write_text(
            "## 6. 角色口癖与自称\n\n"
            "| 角色 | 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n"
            "| 甲 | `あ` | **阿** | — | 说明 |  | 是 |\n",
            encoding="utf-8",
        )
        assessment = classify_changes([(" M", "docs/translation-name-rulings.md")], "")
        with patch("publish_preflight.audit_project_docs", return_value=[]):
            problems = _run_doc_gates_if_needed(assessment, repo, repo / "EPUB", None, None)
        self.assertEqual(problems, [])
        generated = repo / ".cache" / "character-speech-habits.csv"
        self.assertTrue(generated.is_file())
        content = generated.read_text(encoding="utf-8")
        self.assertIn("角色,日文锚点,裁定,被否决或并存的候选,备注,判定,机检", content)
        self.assertIn("甲,あ,阿,—,说明,,是", content)


if __name__ == "__main__":
    unittest.main()
