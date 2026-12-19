from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from change_tier import (  # noqa: E402
    assess_git_changes,
    classify_changes,
    extract_ruby_skeleton,
    extract_structural_skeleton,
    format_assessment,
)

BOOK_1 = "【S1_01】某魔法的禁书目录 01"
BOOK_2 = "【S1_02】某魔法的禁书目录 02"


def make_diff(
    rel_path: str,
    old_start: int,
    old_lines: list[str],
    new_start: int,
    new_lines: list[str],
) -> str:
    body = [
        f"diff --git a/{rel_path} b/{rel_path}",
        f"--- a/{rel_path}",
        f"+++ b/{rel_path}",
        f"@@ -{old_start},{len(old_lines)} +{new_start},{len(new_lines)} @@",
    ]
    body.extend(f"-{line}" for line in old_lines)
    body.extend(f"+{line}" for line in new_lines)
    return "\n".join(body) + "\n"


class ChangeTierUnitTests(unittest.TestCase):
    def test_g0_classifies_tools_docs_and_typeset(self):
        tools_only = classify_changes([(" M", "tools/publish_preflight.py")], "")
        self.assertEqual(tools_only.tier, "G0")
        self.assertTrue(tools_only.touched_tools)
        self.assertTrue(any("run_tests.py" in item for item in tools_only.extra_checks))

        docs_only = classify_changes(
            [(" M", "docs/translation-name-rulings.md")],
            "",
        )
        self.assertEqual(docs_only.tier, "G0")
        self.assertTrue(docs_only.touched_docs)
        self.assertTrue(docs_only.touched_rulings_or_habits)
        self.assertTrue(any("check_speech_habits.py" in item for item in docs_only.extra_checks))

        mapping_tsv = classify_changes([(" M", "docs/illustration-text-mapping.tsv")], "")
        self.assertEqual(mapping_tsv.tier, "G0")
        self.assertTrue(mapping_tsv.touched_mapping_doc)
        self.assertTrue(any("check_illustration_mapping.py" in item for item in mapping_tsv.extra_checks))

        typeset_only = classify_changes([(" M", "typeset/data/rules_config.json")], "")
        self.assertEqual(typeset_only.tier, "G0")
        self.assertTrue(typeset_only.touched_typeset)
        self.assertTrue(any("workflow.py build" in item for item in typeset_only.extra_checks))

    def test_g1_for_small_single_book_inline_typo_and_emits_soft_hint(self):
        rel = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-01_Prologue.xhtml"
        diff = make_diff(rel, 12, ["<p>今天天气真好啊。</p>"], 12, ["<p>今天天气<b>真好</b>啊。</p>"])
        res = classify_changes([(" M", rel)], diff)
        self.assertEqual(res.tier, "G1")
        self.assertEqual(res.epub_books, (f"chinese-text/{BOOK_1}",))
        self.assertEqual(res.work_ids, ("S1_01",))
        self.assertEqual(res.changed_lines, 1)
        self.assertIn("[G1 软升级自检]", res.soft_escalation_hint)
        self.assertIn("S1_01", res.soft_escalation_hint)
        self.assertEqual(res.extra_checks, ())

    def test_plural_person_change_needs_review_even_in_a_single_line(self):
        rel = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-01_Prologue.xhtml"
        for before, after, tier in [
            ("我们", "<b>少女</b>们", "G2"),
            ("咱们", "同学们", "G2"),
            ("我们", "咱们", "G1"),
            ("我们", "这边", "G1"),
            ("我们", "我<ruby>们<rt>少女们</rt></ruby>", "G2"),
        ]:
            with self.subTest(after=after):
                template = "<p>「他们走了，{}依旧在这个地方等着大家。」</p>"
                diff = make_diff(rel, 12, [template.format(before)], 12, [template.format(after)])
                res = classify_changes([(" M", rel)], diff)
                self.assertEqual(res.tier, tier)
                self.assertEqual(any("第一人称复数" in item for item in res.reasons),
                                 after in ("<b>少女</b>们", "同学们"))

    def test_plural_review_keeps_location_when_another_change_requires_g3(self):
        rel = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-01_Prologue.xhtml"
        diff = make_diff(rel, 12, ["<p>我们和你们都去。</p>"], 12, ["<p>少女们和你都去。</p>"])
        diff += make_diff(rel, 17, [], 17, ["<p>另一行。</p>"])
        res = classify_changes([(" M", rel)], diff)
        self.assertEqual(res.tier, "G3")
        self.assertTrue(any("第一人称复数" in line and "Prologue.xhtml:12" in line
                            for line in format_assessment(res)))

    def test_g2_escalation_triggers(self):
        rel1 = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-01_Prologue.xhtml"
        rel2 = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-02_Chapter1.xhtml"
        rel3 = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-03_Chapter2.xhtml"
        rel_other = f"EPUB/{BOOK_2}/OEBPS/Text/S1_02-01_Prologue.xhtml"

        # 1. 跨卷
        d_cross = make_diff(rel1, 10, ["<p>甲</p>"], 10, ["<p>乙</p>"]) + make_diff(
            rel_other, 10, ["<p>丙</p>"], 10, ["<p>丁</p>"]
        )
        self.assertEqual(classify_changes([(" M", rel1), (" M", rel_other)], d_cross).tier, "G2")

        # 2. 单本超过 5 行
        d_6 = make_diff(
            rel1,
            20,
            [f"<p>句子{i}</p>" for i in range(6)],
            20,
            [f"<p>句子{i}改</p>" for i in range(6)],
        )
        self.assertEqual(classify_changes([(" M", rel1)], d_6).tier, "G2")

        # 3. ≥ 3 个文件
        d_3files = (
            make_diff(rel1, 10, ["<p>甲</p>"], 10, ["<p>乙</p>"])
            + make_diff(rel2, 10, ["<p>甲</p>"], 10, ["<p>乙</p>"])
            + make_diff(rel3, 10, ["<p>甲</p>"], 10, ["<p>乙</p>"])
        )
        self.assertEqual(
            classify_changes([(" M", rel1), (" M", rel2), (" M", rel3)], d_3files).tier,
            "G2",
        )

        # 4. <ruby> 注音变动
        d_ruby = make_diff(
            rel1,
            15,
            ["<p>使用<ruby>超能力<rt>能力</rt></ruby>。</p>"],
            15,
            ["<p>使用超能力。</p>"],
        )
        self.assertEqual(classify_changes([(" M", rel1)], d_ruby).tier, "G2")

        # 5. 纯文本大幅改写／删减
        d_rewrite = make_diff(
            rel1,
            15,
            ["<p>这是一句很长很长用来测试明显删减或者整句改写的正文内容。</p>"],
            15,
            ["<p>这是极短的句。</p>"],
        )
        self.assertEqual(classify_changes([(" M", rel1)], d_rewrite).tier, "G2")

        # 6. 含嵌套引述符『』
        d_nested = make_diff(rel1, 15, ["<p>听说他喊了『住手』。</p>"], 15, ["<p>听说他喊了『停手』。</p>"])
        self.assertEqual(classify_changes([(" M", rel1)], d_nested).tier, "G2")

        # 7. ≥ 2 行对话引号行
        d_two_quotes = make_diff(
            rel1,
            15,
            ["<p>「甲」</p>", "<p>「丙」</p>"],
            15,
            ["<p>「乙」</p>", "<p>「丁」</p>"],
        )
        self.assertEqual(classify_changes([(" M", rel1)], d_two_quotes).tier, "G2")

        # 8. 涉及 Note / Introduction 页
        rel_note = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-Note.xhtml"
        d_note = make_diff(rel_note, 10, ['<li epub:type="footnote" id="note1">原注</li>'], 10, ['<li epub:type="footnote" id="note1">新注</li>'])
        self.assertEqual(classify_changes([(" M", rel_note)], d_note).tier, "G2")

        rel_intro = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-Introduction.xhtml"
        d_intro = make_diff(rel_intro, 10, ["<p>原简介</p>"], 10, ["<p>新简介</p>"])
        intro_res = classify_changes([(" M", rel_intro)], d_intro)
        self.assertEqual(intro_res.tier, "G2")
        self.assertTrue(any("content.opf" in item for item in intro_res.extra_checks))

        # 9. 同批修改裁定表
        d_g1 = make_diff(rel1, 12, ["<p>今天天气真好啊。</p>"], 12, ["<p>今天天气真棒啊。</p>"])
        ruling_res = classify_changes(
            [(" M", rel1), (" M", "docs/translation-name-rulings.md")],
            d_g1,
        )
        self.assertEqual(ruling_res.tier, "G2")
        self.assertTrue(ruling_res.touched_rulings_or_habits)

    def test_g3_escalation_triggers(self):
        rel = f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-01_Prologue.xhtml"

        # 1. 新增／删除／未追踪文件
        for xy in ("A ", " D", "??", "R "):
            res = classify_changes([(xy, rel)], "")
            self.assertEqual(res.tier, "G3", xy)

        # 2. 容器 / OPF / 图片 / 图片包装页
        for non_body in (
            f"EPUB/{BOOK_1}/OEBPS/content.opf",
            f"EPUB/{BOOK_1}/nav.xhtml",
            f"EPUB/{BOOK_1}/OEBPS/Styles/style.css",
            f"EPUB/{BOOK_1}/OEBPS/Images/S1_01-cover.jpg",
            f"EPUB/{BOOK_1}/OEBPS/Text/S1_01-Cover.xhtml",
        ):
            res = classify_changes([(" M", non_body)], "")
            self.assertEqual(res.tier, "G3", non_body)

        # 3. 物理行数增删
        d_line_add = make_diff(rel, 12, ["<p>甲</p>"], 12, ["<p>甲</p>", "<p>乙</p>"])
        self.assertEqual(classify_changes([(" M", rel)], d_line_add).tier, "G3")

        # 4. 固定行模板 L1–L5 槽位改动
        d_l4 = make_diff(rel, 4, ["<h1>旧章名</h1>"], 4, ["<h1>新章名</h1>"])
        self.assertEqual(classify_changes([(" M", rel)], d_l4).tier, "G3")

        # 5. 正文内 <h2> 标题改动
        d_h2 = make_diff(rel, 30, ["<h2>旧节名</h2>"], 30, ["<h2>新节名</h2>"])
        self.assertEqual(classify_changes([(" M", rel)], d_h2).tier, "G3")

        # 6. 结构标签／属性骨架变化
        d_skel = make_diff(
            rel,
            30,
            ['<p class="normal">甲</p>'],
            30,
            ['<p class="pb">甲</p>'],
        )
        self.assertEqual(classify_changes([(" M", rel)], d_skel).tier, "G3")

    def test_skeleton_extractors_ignore_bold_and_inline_text(self):
        self.assertEqual(
            extract_structural_skeleton('<p class="a">原<b>文</b></p>'),
            extract_structural_skeleton('<p class="a">改文</p>'),
        )
        self.assertNotEqual(
            extract_structural_skeleton('<p class="a">文</p>'),
            extract_structural_skeleton('<p class="b">文</p>'),
        )
        self.assertNotEqual(
            extract_ruby_skeleton("<p><ruby>A<rt>a</rt></ruby></p>"),
            extract_ruby_skeleton("<p>A</p>"),
        )

    def test_real_git_repo_and_book_filter_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=repo, check=True)

            f1 = repo / "EPUB" / BOOK_1 / "OEBPS" / "Text" / "S1_01-01_Prologue.xhtml"
            f2 = repo / "EPUB" / BOOK_2 / "OEBPS" / "Text" / "S1_02-01_Prologue.xhtml"
            for f, text in ((f1, "今天天气真好啊，大家一起出门吧。"), (f2, "第二卷测试正文内容。")):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(
                    "\n".join([
                        "<?xml version='1.0' encoding='utf-8'?>",
                        "<!DOCTYPE html>",
                        "<html><head/><body>",
                        "",
                        "",
                        f"<p>{text}</p>",
                        "</body></html>",
                        "",
                    ]),
                    encoding="utf-8",
                )
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

            # 第 1 本只改 1 行普通字，第 2 本改物理行数（G3）
            f1.write_text(
                f1.read_text(encoding="utf-8").replace("今天天气真好啊", "今天天气真棒啊"),
                encoding="utf-8",
            )
            f2.write_text(
                f2.read_text(encoding="utf-8").replace("<p>第二卷测试正文内容。</p>", "<p>第二卷测试正文内容。</p>\n<p>新增行</p>"),
                encoding="utf-8",
            )

            full = assess_git_changes(repo)
            self.assertEqual(full.tier, "G3")
            self.assertEqual(len(full.epub_books), 2)

            scoped = assess_git_changes(repo, book_filter={f"chinese-text/{BOOK_1}"})
            self.assertEqual(scoped.tier, "G1")
            self.assertEqual(scoped.epub_books, (f"chinese-text/{BOOK_1}",))
            formatted = "\n".join(format_assessment(scoped))
            self.assertIn("G1", formatted)
            self.assertIn("[G1 软升级自检]", formatted)

            # 新书首次导入时没有任何已跟踪文件，也必须识别真实书目和路径。
            third = "【S3_12】预发布"
            new_file = repo / "EPUB" / third / "OEBPS" / "Text" / "S3_12-01_Prologue.xhtml"
            new_file.parent.mkdir(parents=True)
            new_file.write_bytes(f1.read_bytes())
            added = assess_git_changes(repo, book_filter={f"chinese-text/{third}"})
            self.assertEqual(added.tier, "G3")
            self.assertEqual(added.epub_books, (f"chinese-text/{third}",))
            self.assertEqual(added.epub_files, (new_file.relative_to(repo).as_posix(),))


if __name__ == "__main__":
    unittest.main()
