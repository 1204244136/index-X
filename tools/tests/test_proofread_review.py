from __future__ import annotations

import sys
import csv
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from proofread_review import (  # noqa: E402
    COLUMNS,
    clip,
    collect,
    core_of,
    enrich_rows,
    grade,
    main as proofread_main,
    minimal_diff,
    parse_diff_file,
    parse_diff_rows,
    review_git_changes,
    spec_kind,
    to_text,
    unquote_git_path,
    write_tsv,
    summarize,
)
from audit_risk import audit_risk_flags  # noqa: E402
from check_illustration_mapping import load_cn_anchors  # noqa: E402

# 两个文件交错的 diff：用于验证片段不会串到别的文件上
DIFF = '''diff --git "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml" "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
index 0000000..1111111 100644
--- "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
+++ "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
@@ -16 +16 @@
-<p>不补课的话</p>
+<p>要是不开门的话</p>
@@ -54 +54 @@
-<p>氢氦锂～铍～硼～</p>
+<p>氢氦锂～铍～</p>
diff --git "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-11_Epilogue.xhtml" "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-11_Epilogue.xhtml"
index 2222222..3333333 100644
--- "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-11_Epilogue.xhtml"
+++ "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-11_Epilogue.xhtml"
@@ -101 +101 @@
-<p>阴沉幼女的全裸装扮</p>
+<p>阴沉幼女的装扮</p>
@@ -222 +222 @@
-<p>而这一切的元凶就站在那里。</p>
-<p>多余的整段。</p>
+<p>而这一切的元凶。</p>
'''


# 一个 hunk 含多行改动：`-`/`+` 行各占一行，行号必须逐行递增，
# 不能整个 hunk 都沿用 `@@ -a,n` 的起始行号。
MULTILINE_HUNK_DIFF = '''diff --git "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml" "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
index 0000000..1111111 100644
--- "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
+++ "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
@@ -13,2 +13,2 @@
-<p>旧甲。</p>
-<p>旧乙。</p>
+<p>新甲。</p>
+<p>新乙。</p>
@@ -20,2 +20,2 @@
-<p>旧丙。</p>
+<p>新丙。</p>
-<p>旧丁。</p>
+<p>新丁。</p>
'''

# 纯删除行：新侧没有对应行，行号退回旧侧。
PURE_DELETION_DIFF = '''diff --git "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml" "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
index 0000000..1111111 100644
--- "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
+++ "b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03_Chapter1.xhtml"
@@ -30 +30 @@
-<p>整段删掉。</p>
'''


def g(old, new):
    """按 grade 接口取级别（row 只需 old/new）。"""
    return grade({"old": old, "new": new})


class ParseWordDiffTests(unittest.TestCase):
    def test_diff_lines_count_raw_additions_and_deletions(self):
        self.assertEqual([r["diff_lines"] for r in parse_diff_rows(MULTILINE_HUNK_DIFF, "x")],
                         ["2", "2", "2", "2"])
        for body, expected in (
            ("@@ -2,3 +2 @@\n-甲\n-乙\n-丙\n+丁", "4"),
            ("@@ -2 +2,2 @@\n-甲\n+乙\n+丙", "3"),
            ("@@ -1,0 +2 @@\n+甲", "1"),
            ("@@ -2 +1,0 @@\n-甲", "1"),
            ("@@ -2 +2 @@\n---旧\n+++新", "2"),
            ("@@ -2,2 +2,2 @@\n-<p/>\n-甲\n+<hr/>\n+乙", ""),
            ("@@ invalid @@\n-甲\n+乙", ""),
        ):
            with self.subTest(body=body):
                rows = parse_diff_rows("diff --git a/x b/x\n" + body, "test")
                self.assertEqual([r["diff_lines"] for r in rows], [expected])

    def test_extraction_preserves_readings_but_excludes_script_and_style(self):
        self.assertEqual(to_text(
            '<style>ignored</style><p>魔術<rt>まじゅつ</rt> &amp; 光</p>'
            '<script>ignored</script>'
        ), "魔術 まじゅつ & 光")

    def test_each_change_keeps_its_own_file(self):
        rows = parse_diff_rows(DIFF, "abcdef12")
        by_line = {r["line"]: r for r in rows}
        self.assertEqual({r["work"] for r in rows}, {"S3_01"})
        self.assertEqual(by_line["16"]["file"], "S3_01-03_Chapter1.xhtml")
        self.assertEqual(by_line["101"]["file"], "S3_01-11_Epilogue.xhtml")
        self.assertEqual(by_line["222"]["file"], "S3_01-11_Epilogue.xhtml")

    def test_tags_are_stripped(self):
        rows = {r["line"]: r for r in parse_diff_rows(DIFF, "abcdef12")}
        self.assertEqual(rows["101"]["old"], "阴沉幼女的全裸装扮")
        self.assertEqual(rows["101"]["new"], "阴沉幼女的装扮")

    def test_unbalanced_hunk_merges_into_one_row(self):
        rows = [r for r in parse_diff_rows(DIFF, "abcdef12") if r["line"] == "222"]
        self.assertEqual(len(rows), 1)
        self.assertIn("多余的整段。", rows[0]["old"])
        self.assertEqual(rows[0]["new"], "而这一切的元凶。")

    def test_commit_label_and_line_numbers(self):
        rows = parse_diff_rows(DIFF, "abcdef12")
        self.assertTrue(all(r["commit"] == "abcdef12" for r in rows))
        self.assertEqual([r["line"] for r in rows], ["16", "54", "101", "222"])


class MultilineHunkLineNumberTests(unittest.TestCase):
    """hunk 含多行改动时，每个片段必须拿到自己在当前文件里的行号。

    旧版只取 hunk 头 `@@ -a,n` 的起始行号，hunk 内后续改动行全部沿用该值，
    实测让 33% 的片段行号偏小 1~6 行，`line` 与随之填充的 `jp` 列都不可用。
    """

    def test_each_row_in_multiline_hunk_gets_its_own_line_number(self):
        rows = parse_diff_rows(MULTILINE_HUNK_DIFF, "abcdef12")
        self.assertEqual([r["line"] for r in rows], ["13", "14", "20", "21"])
        self.assertEqual([r["old"] for r in rows], ["旧甲。", "旧乙。", "旧丙。", "旧丁。"])
        self.assertEqual([r["new"] for r in rows], ["新甲。", "新乙。", "新丙。", "新丁。"])

    def test_pairing_stays_aligned_across_multiline_hunk(self):
        # 同一 hunk 内 2 删 2 增：配对顺序必须与行序一致，不能错位
        rows = parse_diff_rows(MULTILINE_HUNK_DIFF, "abcdef12")
        self.assertEqual(rows[0]["new"], "新甲。")
        self.assertEqual(rows[1]["new"], "新乙。")

    def test_pure_deletion_falls_back_to_old_line_number(self):
        rows = parse_diff_rows(PURE_DELETION_DIFF, "abcdef12")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["line"], "30")
        self.assertEqual(rows[0]["old"], "整段删掉。")
        self.assertEqual(rows[0]["new"], "")


class PathTests(unittest.TestCase):
    def test_quoted_path_with_spaces(self):
        line = ('diff --git "a/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03.xhtml" '
                '"b/EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03.xhtml"')
        self.assertEqual(parse_diff_file(line),
                         "EPUB/【S3_01】x 01X/OEBPS/Text/S3_01-03.xhtml")

    def test_unquoted_path(self):
        self.assertEqual(parse_diff_file("diff --git a/EPUB/x.xhtml b/EPUB/x.xhtml"),
                         "EPUB/x.xhtml")

    def test_octal_escapes_are_restored(self):
        # 创 -> \\345\\210\\233
        self.assertEqual(unquote_git_path("\\345\\210\\233"), "创")


class WorktreeCollectionTests(unittest.TestCase):
    def test_collects_net_head_diff_for_staged_and_unstaged_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                result = subprocess.run(["git", *args], cwd=root, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
                return result

            git("init", "-q")
            text_dir = root / "EPUB"
            text_dir.mkdir()
            names = ("S1_01-01.xhtml", "S1_01-02.xhtml", "S1_01-03.xhtml")
            for name in names:
                (text_dir / name).write_text("<p>旧译。</p>\n", encoding="utf-8")
            git("add", "EPUB")
            git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "commit", "-qm", "baseline")

            for name in names[:2]:
                (text_dir / name).write_text("<p>已暂存的新译。</p>\n", encoding="utf-8")
            added = text_dir / "S1_01-04.xhtml"
            added.write_text("<p>新加的正文。</p>\n", encoding="utf-8")
            git("add", "EPUB")
            (text_dir / names[1]).write_text("<p>最终新译。</p>\n", encoding="utf-8")
            (text_dir / names[2]).write_text("<p>未暂存的新译。</p>\n", encoding="utf-8")
            outside = root / "outside.xhtml"
            outside.write_text("<p>范围外。</p>\n", encoding="utf-8")
            git("add", "outside.xhtml")

            rows = collect(str(root), [], "EPUB", True)
            by_file = {row["file"]: row for row in rows}
            self.assertEqual(len(rows), 4)
            self.assertEqual(set(by_file), {*names, added.name})
            for name, expected in zip(names, ("已暂存的新译。", "最终新译。", "未暂存的新译。")):
                self.assertEqual(by_file[name]["old"], "旧译。")
                self.assertEqual(by_file[name]["new"], expected)
                self.assertEqual(by_file[name]["line"], "1")
            self.assertEqual(by_file[added.name]["old"], "")
            self.assertEqual(by_file[added.name]["new"], "新加的正文。")
            report = root / "report"
            with redirect_stdout(io.StringIO()):
                result = proofread_main(["--repo", str(root), "--worktree", "--out", str(report),
                                         "--no-jp", "--no-audit"])
            self.assertEqual(result, 0)
            with (report / "changes.tsv").open(encoding="utf-8", newline="") as stream:
                exported = list(csv.DictReader(stream, delimiter="\t"))
                self.assertCountEqual([r["diff_lines"] for r in exported], ["2", "2", "2", "1"])


class SpecKindTests(unittest.TestCase):
    """规范确定性改动：产出物遵循 docs/translation-spec.md，这类改动不需要回原文。"""

    def test_punctuation_only(self):
        self.assertEqual(spec_kind("但是。", "但是——"), "punct")

    def test_halfwidth_to_fullwidth_punctuation(self):
        # 半角标点必须被规范改写；旧口径只剥全角标点，会把它误判成 local
        self.assertEqual(spec_kind("他说,你好.", "他说，你好。"), "punct")

    def test_quote_style_change(self):
        self.assertEqual(spec_kind("「喵？！」", "『喵？！』"), "quote")

    def test_curly_quote_to_corner_quote(self):
        self.assertEqual(spec_kind("“你好”", "「你好」"), "quote")

    def test_fullwidth_digits_are_glyph(self):
        self.assertEqual(spec_kind("第３位", "第3位"), "glyph")

    def test_erhua_removal_requires_semantic_review(self):
        for old, new in (("不加把劲儿", "不加把劲"), ("他是孤儿", "他是孤"),
                         ("这是她的女儿", "这是她的女")):
            with self.subTest(old=old):
                self.assertEqual(spec_kind(old, new), "")
                self.assertNotEqual(g(old, new)[0], "spec")

    def test_spec_particle(self):
        self.assertEqual(spec_kind("切！", "啧！"), "particle")
        self.assertEqual(spec_kind("「啊啦。」", "「。」"), "particle")

    def test_particle_inside_a_word_or_sentence_is_not_spec(self):
        for old, new in (("切开木板", "啧开木板"), ("啊啦，你来了。", "你来了。"),
                         ("他说切！", "他说啧！")):
            with self.subTest(old=old):
                self.assertEqual(spec_kind(old, new), "")
                self.assertNotEqual(g(old, new)[0], "spec")

    def test_erhua_with_other_change_is_not_spec(self):
        # 「块儿」->「起」不是去掉儿化音，是改词，必须留给人工
        self.assertEqual(spec_kind("一块儿", "一起"), "")

    def test_semantic_change_is_not_spec(self):
        self.assertEqual(spec_kind("念动力", "念动能力"), "")
        self.assertEqual(spec_kind("一把椅子", "两把椅子"), "")

    def test_digit_change_is_not_punctuation(self):
        # 数字不是标点：删掉/改掉数字必须留下来复核，不能被 punct 静默放行
        self.assertNotEqual(spec_kind("第10位", "第位"), "punct")
        # 也不能降级成虚词微调（数字不在虚词白名单里）
        self.assertEqual(g("第10位", "第位")[0], "local")


class GradeTests(unittest.TestCase):
    def test_punctuation_only_change(self):
        self.assertEqual(g("但是。", "但是——"), ("spec", "punct"))

    def test_tiny_uses_minimal_diff_not_fragment_length(self):
        # 整片段是长句、差异只有一个虚词，属于虚词级微调（旧口径用整片段长度，恒不触发）
        old = "「我说御坂小姐，这里可是学园都市。」他笑着说的。"
        new = "「我说御坂小姐，这里可是学园都市。」他笑着说。"
        self.assertEqual(g(old, new), ("tiny", ""))

    def test_term_change_of_two_chars_is_not_tiny(self):
        # 术语改动只差 2 字也不能算虚词微调，否则复核者会直接跳过
        old = "「这里可是科学阵营的大本营学园都市。」"
        new = "「这里可是科学侧的大本营学园都市。」"
        self.assertEqual(g(old, new), ("local", ""))

    def test_local_substitution(self):
        self.assertEqual(g("念动力", "念动能力"), ("local", ""))

    def test_rewrite(self):
        old = "所有人都在期待平安夜的到来。" * 3
        new = "大家都盼着平安夜。" * 3
        self.assertEqual(g(old, new)[0], "rewrite")


class ClipTests(unittest.TestCase):
    def test_only_diff_context_is_kept(self):
        old = "甲" * 40 + "儿" + "乙" * 40
        out = clip(old, "儿")
        self.assertLess(len(out), 40)
        self.assertIn("儿", out)
        self.assertTrue(out.startswith("…"))
        self.assertTrue(out.endswith("…"))

    def test_short_text_is_untouched(self):
        self.assertEqual(clip("不加把劲", ""), "不加把劲")


class CoreOfTests(unittest.TestCase):
    def test_digits_are_not_punctuation(self):
        self.assertIn("5", core_of("等级5"))
        self.assertNotIn("，", core_of("你好，世界"))


class MinimalDiffTests(unittest.TestCase):
    def test_common_prefix_and_suffix_are_trimmed(self):
        self.assertEqual(minimal_diff("阴沉幼女的全裸装扮", "阴沉幼女的装扮"),
                         ("全裸", ""))

    def test_identical(self):
        self.assertEqual(minimal_diff("相同", "相同"), ("", ""))


class EnrichRowsTests(unittest.TestCase):
    def test_git_review_defaults_to_local_echoes_and_allows_explicit_cross_book(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            cn, jp = repo / "EPUB", repo / "jp"
            old, new = "<p>我想先保护她。</p>", "<p>我想先救下她。</p>"
            source = "<p>まずは彼女を保護したいのですが。</p>\n"
            for work, lines in (("S1_01", [new, old]), ("S1_02", [old])):
                for base, text in ((cn, "\n".join(lines) + "\n"), (jp, source * len(lines))):
                    book = base / f"【{work}】Test"
                    book.mkdir(parents=True)
                    (book / f"{work}-01.xhtml").write_text(text, encoding="utf-8")
            name = "S1_01-01.xhtml"
            diff = f"diff --git a/{name} b/{name}\n@@ -1 +1 @@\n-{old}\n+{new}\n"
            for options in ({}, {"cross_book": True}):
                with (self.subTest(options=options), redirect_stdout(io.StringIO()) as output,
                      patch("proofread_review.collect", return_value=parse_diff_rows(diff, "worktree"))):
                    review_git_changes(repo, cn, jp, "HEAD", (name,), **options)
                    report = output.getvalue()
                    self.assertIn("S1_01-01:2", report)
                    if options:
                        self.assertIn("跨卷日文预筛 1 本", report)
                        self.assertIn("S1_02-01:1", report)
                    else:
                        self.assertIn("未做跨卷自动预筛", report)
                        self.assertNotIn("S1_02-01:1", report)

    def test_changed_echoes_include_unchanged_other_books_and_freeze_hints(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            cn, jp = repo / "EPUB", repo / "jp"
            (repo / "docs").mkdir()
            shutil.copyfile(TOOLS.parent / "docs/translation-name-rulings.md",
                            repo / "docs/translation-name-rulings.md")
            old = "<p>「当麻，接下来怎么办？」</p>"
            new = old.replace("办？", "办啊？")
            source = "<p>「とうま、これからどうするの？」</p>"
            for work, n in (("S5_01_03", 3), ("S3_01", 1), ("S6_24.06.07", 1)):
                for base, line in ((cn, new if n == 3 else old), (jp, source)):
                    book = base / f"【{work}】Test"
                    book.mkdir(parents=True)
                    (book / f"{work}-04.xhtml").write_text((line + "\n") * n, encoding="utf-8")
            name = "S5_01_03-04.xhtml"
            diff = (f"diff --git a/{name} b/{name}\n@@ -1,3 +1,3 @@\n"
                    + f"-{old}\n" * 3 + f"+{new}\n" * 3)
            rows = parse_diff_rows(diff, "worktree")
            for row in rows:
                row["work"] = "S5_01_03"
                row["grade"], row["kind"] = grade(row)
            with redirect_stdout(io.StringIO()) as output:
                enrich_rows(rows, str(repo), str(jp), cn_root=cn)
            self.assertIn("可靠配对 3/3", output.getvalue())
            self.assertIn("跨卷日文预筛 2 本", output.getvalue())
            write_tsv(str(repo / "changes.tsv"), rows)
            with (repo / "changes.tsv").open(encoding="utf-8", newline="") as stream:
                exported = list(csv.DictReader(stream, delimiter="\t"))
            self.assertEqual(len(exported), 3)
            for row in exported:
                self.assertEqual(row["grade"], "tiny")
                self.assertIn("echo_change", row["flags"])
                hints = json.loads(row["risk_hints"])
                self.assertEqual({h["flag"] for h in hints}, {"ruling_regress", "echo_change"})
                self.assertIn("S3_01-04:1", row["risk_hints"])
                self.assertIn("S6_24.06.07-04:1", row["risk_hints"])
            with redirect_stdout(io.StringIO()) as output:
                enrich_rows(rows, str(repo), str(jp), cn_root=cn, enable_audit=False)
            self.assertFalse(any(r.get("risk_hints") or r["flags"] for r in rows))
            self.assertEqual(output.getvalue(), "")

    def test_unbalanced_moved_or_filtered_out_lines_cannot_be_echo_evidence(self):
        diff = ("diff --git a/scope.xhtml b/scope.xhtml\n@@ -5,0 +6 @@\n+<p>新行</p>\n"
                "@@ -7 +8 @@\n-<p>旧译</p>\n+<p>新译</p>\n"
                "diff --git a/other.xhtml b/other.xhtml\n@@ -3 +3 @@\n-甲\n+乙\n")
        rows = parse_diff_rows(diff, "test", only_paths={"scope.xhtml"})
        self.assertEqual([r["line"] for r in rows], ["6", "8"])
        self.assertFalse(any(r["_aligned"] for r in rows))

    def test_one_audit_per_row_and_separate_summary_denominators(self):
        rows = parse_diff_rows("diff --git a/x b/x\n@@ -1,2 +1,2 @@\n"
                               "-甲\n-乙\n+甲乙丙丁戊己\n+乙！！！！！", "test")
        for row in rows:
            row["work"] = "S1_01"
            row["grade"], row["kind"] = grade(row)
        with patch("proofread_review.audit_risk_flags", wraps=audit_risk_flags) as audit:
            enrich_rows(rows, enable_jp=False)
        self.assertEqual(audit.call_count, 2)
        self.assertEqual([r["grade"] for r in rows], ["local", "spec"])
        self.assertTrue(all("add_large" in r["flags"].split(",") for r in rows))
        buf = io.StringIO()
        with redirect_stdout(buf):
            summarize(rows, "report")
        self.assertIn("明显增补(new-old>=5) 1（原始语义级）", buf.getvalue())
        self.assertRegex(buf.getvalue(), r"add_large\s+2")

    def test_date_filename_extracts_existing_japanese_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            book = Path(directory) / "【S6_24.06.07】日本語" / "item" / "xhtml"
            book.mkdir(parents=True)
            (book / "S6_24.06.07-01.xhtml").write_text("<p>日文本文。</p>\n", encoding="utf-8")
            rows = [{"work": "S6_24.06.07", "file": "S6_24.06.07-01_Prologue.xhtml",
                     "line": "1", "old": "旧译", "new": "新译"}]
            enrich_rows(rows, jp_base_dir=directory, enable_audit=False)
            self.assertEqual(rows[0]["jp"], "日文本文。")

    def test_markup_only_change_reports_bold_punctuation_without_changing_text_export(self):
        diff = ("diff --git a/EPUB/S1_01-01.xhtml b/EPUB/S1_01-01.xhtml\n"
                "@@ -6 +6 @@\n-<p>正文。</p>\n+<p><b>正文。</b></p>\n")
        rows = parse_diff_rows(diff, "test")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        row.update(work="S1_01")
        row["grade"], row["kind"] = grade(row)
        enrich_rows(rows, enable_jp=False)
        self.assertEqual((row["old"], row["new"]), ("正文。", "正文。"))
        self.assertEqual((row["grade"], row["kind"]), ("spec", "quote"))
        self.assertIn("bold_punct", row["flags"].split(","))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "changes.tsv"
            write_tsv(str(output), rows)
            with output.open(encoding="utf-8", newline="") as stream:
                reader = csv.DictReader(stream, delimiter="\t")
                exported = list(reader)
                self.assertEqual(reader.fieldnames, COLUMNS)
        self.assertEqual(exported, [{key: row[key] for key in COLUMNS}])

    def test_balanced_hunk_audits_only_the_matching_new_markup(self):
        diff = ("diff --git a/EPUB/S1_01-01.xhtml b/EPUB/S1_01-01.xhtml\n"
                "@@ -6,2 +6,2 @@\n-<p>旧甲。</p>\n-<p>旧乙。</p>\n"
                "+<p><b>新甲</b>。</p>\n+<p><b>新乙。</b></p>\n")
        rows = parse_diff_rows(diff, "test")
        enrich_rows(rows, enable_jp=False)
        self.assertNotIn("bold_punct", rows[0]["flags"].split(","))
        self.assertIn("bold_punct", rows[1]["flags"].split(","))

    def test_unbalanced_hunks_retain_new_markup_for_risk_audit(self):
        for hunk, expected in (
            ("@@ -6,2 +6 @@\n-<p>旧甲。</p>\n-<p>旧乙。</p>\n+<p><b>新译。</b></p>\n", True),
            ("@@ -6,0 +6 @@\n+<p><b>新增。</b></p>\n", True),
            ("@@ -6 +6,0 @@\n-<p><b>删去。</b></p>\n", False),
        ):
            with self.subTest(hunk=hunk):
                rows = parse_diff_rows(
                    "diff --git a/EPUB/S1_01-01.xhtml b/EPUB/S1_01-01.xhtml\n" + hunk, "test")
                self.assertEqual(len(rows), 1)
                enrich_rows(rows, enable_jp=False)
                self.assertEqual("bold_punct" in rows[0]["flags"].split(","), expected)

    def test_enrich_adds_jp_and_flags(self):
        # 受控术语规则须落在《译名裁定总表》上：此处用裁定表 §5 登记的
        # 「和服裤裙」回退写法（与 test_audit_risk.test_controlled_term 同源）。
        # 用例随裁定表规则同步，确保测试条目有可核对的来源。
        rows = [{
            "commit": "test",
            "work": "S3_03",
            "file": "S3_03-04_Chapter2.xhtml",
            "line": "55",
            "old": "她穿着袴",
            "new": "她穿着和服裤裙"
        }]
        enrich_rows(rows, enable_jp=False, enable_audit=True)
        self.assertIn("flags", rows[0])
        self.assertIn("controlled_term", rows[0]["flags"])
        self.assertEqual(rows[0]["jp"], "")

    def test_enrich_with_disabled_options(self):
        rows = [{"old": "a", "new": "b"}]
        enrich_rows(rows, enable_jp=False, enable_audit=False)
        self.assertEqual(rows[0]["jp"], "")
        self.assertEqual(rows[0]["flags"], "")

    def test_enrich_detects_ruling_regress_and_summarize_warns_on_spec_high_risk(self):
        with tempfile.TemporaryDirectory() as directory:
            jp_book = Path(directory) / "【S2_06】日本語" / "item" / "xhtml"
            jp_book.mkdir(parents=True)
            (jp_book / "S2_06-05.xhtml").write_text("<p>「大体、それは何？」</p>\n", encoding="utf-8")
            rows = [{
                "commit": "test",
                "work": "S2_06",
                "file": "S2_06-05_Chapter.xhtml",
                "line": "1",
                "grade": "local",
                "kind": "",
                "old": "「说起来，那是什么？」",
                "new": "「大概，那是什么？」",
                "_old_markup": "<p>「说起来，那是什么？」</p>",
                "_new_markup": "<p>「大概，那是什么？」</p>",
            }]
            enrich_rows(rows, jp_base_dir=directory, enable_jp=True, enable_audit=True)
            self.assertIn("ruling_regress", rows[0]["flags"].split(","))

        spec_rows = [
            {"work": "S1_01", "grade": "spec", "kind": "quote", "flags": "bold_punct",
             "old": "甲", "new": "甲", "jp": "甲"},
            {"work": "S1_01", "grade": "spec", "kind": "punct", "flags": "add_large",
             "old": "甲", "new": "甲！！！！！！", "jp": "甲"},
        ]
        buf = io.StringIO()
        with redirect_stdout(buf):
            summarize(spec_rows, "reports", enable_jp=False)
        self.assertIn("[R2 警示] spec 级含高危风险标记 1 条（bold_punct=1）", buf.getvalue())

        safe_buf = io.StringIO()
        with redirect_stdout(safe_buf):
            summarize(spec_rows[1:], "reports", enable_jp=False)
        self.assertNotIn("[R2 警示]", safe_buf.getvalue())


class TsvRoundTripTests(unittest.TestCase):
    def test_quotes_tabs_and_multiline_evidence_survive_export(self):
        row = dict(commit="worktree", work="S1_01", file="S1_01-01.xhtml", line="4",
                   grade="local", kind="", flags="", old='"旧译"',
                   new='"新译"\t附言', jp='「原句」\n次の行')
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "changes.tsv"
            write_tsv(str(output), [row])
            with output.open(encoding="utf-8", newline="") as stream:
                recovered = list(csv.DictReader(stream, delimiter="\t"))
        self.assertEqual(recovered, [dict(row, diff_lines="")])


class ReferenceCoverageTests(unittest.TestCase):
    def row(self, jp: str = "") -> dict:
        return dict(work="S1_01", grade="local", kind="", old="旧译", new="新译", jp=jp)

    def test_zero_japanese_coverage_is_always_shown(self):
        output = io.StringIO()
        with redirect_stdout(output):
            summarize([self.row()], "reports")
        self.assertIn("日文原文 0/1", output.getvalue())
        self.assertIn("未核验", output.getvalue())

    def test_explicit_no_jp_is_named_in_the_summary(self):
        output = io.StringIO()
        with redirect_stdout(output):
            summarize([self.row()], "reports", enable_jp=False)
        self.assertIn("--no-jp", output.getvalue())
        self.assertIn("未核验", output.getvalue())


class IllustrationTextAlertTests(unittest.TestCase):
    def test_enrich_and_summarize_flag_illustration_hits(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = Path(tmp) / "mapping.md"
            doc.write_text(
                "\n".join([
                    "| 卷号 | 日文图片 | 日文图片文字 | 日文正文文件 | 日文行号 | 日文正文原句 | 中文图片 | 中文图片文字 | 中文正文文件 | 中文行号 | 中文正文原句 | 嵌字状态 | 备注 |",
                    "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
                    "| S1_02 | S1_02-kuchie-004.jpg | 「アルス＝マグナ」 | S1_02-05.xhtml | 90 | 「アルス＝マグナ」 | S1_02-Illustrations3.jpg | 「大衍术？」 | S1_02-05_Chapter3.xhtml | 90 | 「难道……是……金色的……Ars Magna？」 | 无需重嵌 | |",
                ]),
                encoding="utf-8",
            )
            rows = [
                {
                    "commit": "abc",
                    "work": "S1_02",
                    "file": "S1_02-05_Chapter3.xhtml",
                    "line": "90",
                    "grade": "spec",
                    "kind": "punctuation",
                    "flags": "",
                    "old": "旧句",
                    "new": "新句",
                    "jp": "",
                },
                {
                    "commit": "abc",
                    "work": "S1_02",
                    "file": "S1_02-05_Chapter3.xhtml",
                    "line": "91",
                    "grade": "spec",
                    "kind": "punctuation",
                    "flags": "",
                    "old": "旧句2",
                    "new": "新句2",
                    "jp": "",
                },
            ]
            with patch("proofread_review.load_cn_anchors", wraps=load_cn_anchors) as load_index:
                enrich_rows(rows, repo_root=tmp, enable_jp=False, enable_audit=True, illustration_doc=str(doc))
                self.assertIn("illustration_text", rows[0]["flags"])
                self.assertEqual(rows[1]["flags"], "")
                buf = io.StringIO()
                with redirect_stdout(buf):
                    summarize(rows, tmp, enable_jp=False, repo_root=tmp, illustration_doc=str(doc))
                self.assertEqual(load_index.call_count, 1)
            out = buf.getvalue()
            self.assertIn("[插图文本联动提醒]", out)
            self.assertIn("S1_02-Illustrations3.jpg", out)

    def test_parse_diff_rows_flushes_at_context_lines_and_ignores_no_newline_marker(self):
        from proofread_review import parse_diff_rows
        diff = "\n".join([
            "diff --git a/EPUB/【S1_01】书/OEBPS/Text/S1_01-01.xhtml b/EPUB/【S1_01】书/OEBPS/Text/S1_01-01.xhtml",
            "--- a/EPUB/【S1_01】书/OEBPS/Text/S1_01-01.xhtml",
            "+++ b/EPUB/【S1_01】书/OEBPS/Text/S1_01-01.xhtml",
            "@@ -1,5 +1,5 @@",
            "-<p>第一句旧</p>",
            " <p>中间上下文行</p>",
            "+<p>第三句新</p>",
            "\\ No newline at end of file",
        ])
        rows = parse_diff_rows(diff, "HEAD")
        self.assertEqual(len(rows), 2)
        self.assertEqual((rows[0]["old"], rows[0]["new"], rows[0]["line"]), ("第一句旧", "", "1"))
        self.assertEqual((rows[1]["old"], rows[1]["new"], rows[1]["line"]), ("", "第三句新", "2"))


if __name__ == "__main__":
    unittest.main()
