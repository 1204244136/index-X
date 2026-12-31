from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from check_term_anchors import (  # noqa: E402
    audit_coverage,
    audit_roots,
    load_rules,
    machine_anchors,
    main,
    match_line,
)

RULINGS = """# 测试裁定表

| 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |
| --- | --- | --- | --- | --- | --- |
| `魔術`／`魔術師` | 魔法／魔法师 | 魔术／魔术师 | 术语层须与手技层分开 |  | 是 |
| `魔術師` | 魔术师 | 牌名例外 | 塔罗牌名是固定牌名，不随术语层改 |  |  |
| `チキンレース` | 试胆竞速 | 胆小鬼博弈／斗鸡博弈 | 测试用 |  | 是 |
| `元女教皇` | 前任女教皇 | 前女教皇／原女教皇 | 测试用 |  | 是 |
| `低周波振動治療器` | 低频振动治疗器 | 低频震动治疗器 | 测试用 |  | 是 |
| `神の子` | 神子 | 神之子 | 测试用 |  | 是 |
| `天国` | 天堂 | 天国 | 测试用 |  | 是 |
| `パラダイス` | 乐园 | 天堂 | 测试用 |  | 是 |
| `海の家` | 海之家 | 海边民宿／海滨小店／海边小屋／海边旅馆 | 测试用 |  | 是 |
| `TPO` | TPO | 时间地点场合 | 测试全半角折叠 |  | 是 |
| `手品` | 魔术 | 戏法 | 未标记机检的对照行 |  |  |
"""


class TempBook:
    """最小中日配对书：同样的物理行数，便于逐行判定。"""

    def __init__(self, root: Path):
        self.root = root
        self.cn_root = root / "EPUB"
        self.jp_root = root / "jp"
        self.rulings = root / "rulings.md"
        self.rulings.write_text(RULINGS, encoding="utf-8")

    def write(self, cn_lines: list[str], jp_lines: list[str], *, header: str = "S1_01-01") -> None:
        work = header.partition("-")[0]
        cn_dir = self.cn_root / f"【{work}】测试书" / "OEBPS" / "Text"
        jp_dir = self.jp_root / f"【{work}】テスト" / "item" / "xhtml"
        cn_dir.mkdir(parents=True, exist_ok=True)
        jp_dir.mkdir(parents=True, exist_ok=True)
        (cn_dir / f"{header}_Chapter1.xhtml").write_text("\n".join(cn_lines) + "\n", encoding="utf-8")
        (jp_dir / f"{header}.xhtml").write_text("\n".join(jp_lines) + "\n", encoding="utf-8")


class RuleLoadingTests(unittest.TestCase):
    def test_rules_read_accepted_and_rejected_forms(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = TempBook(Path(tmp)).rulings
            rules = load_rules(path, machine_anchors(path))
        by_anchor = {rule["anchor"]: rule for rule in rules}
        self.assertEqual(by_anchor["魔術"]["accepted"], ["魔法", "魔法师"])
        self.assertEqual(by_anchor["魔術"]["rejected"], ["魔术", "魔术师"])
        # 借词与宗教词分轨：天国→天堂，パラダイス→乐园，两者互不当对方的误形
        self.assertEqual(by_anchor["天国"]["accepted"], ["天堂"])
        self.assertEqual(by_anchor["天国"]["rejected"], ["天国"])
        self.assertEqual(by_anchor["パラダイス"]["accepted"], ["乐园"])
        self.assertEqual(by_anchor["パラダイス"]["rejected"], ["天堂"])
        # 长锚点排前，避免 `魔術` 把 `魔術師` 拆开重复计数
        anchors = [rule["anchor"] for rule in rules]
        self.assertLess(anchors.index("魔術師"), anchors.index("魔術"))

    def test_machine_column_selects_anchors_in_table_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = TempBook(Path(tmp)).rulings
            anchors = machine_anchors(path)
        self.assertEqual(
            anchors,
            ("魔術", "魔術師", "チキンレース", "元女教皇", "低周波振動治療器",
             "神の子", "天国", "パラダイス", "海の家", "TPO"),
        )
        self.assertNotIn("手品", anchors)

    def test_missing_anchor_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            with self.assertRaises(ValueError):
                load_rules(book.rulings, ("存在しない",))


class MatchLineTests(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = TempBook(Path(tmp)).rulings
            self.rules = load_rules(path, machine_anchors(path))

    def test_bare_majutsu_with_majutsu_is_hit(self):
        hits = match_line("魔術を使う。", "使用魔术。", self.rules)
        self.assertEqual([hit["anchor"] for hit in hits], ["魔術"])
        self.assertEqual(hits[0]["found"], "魔术")

    def test_ruling_form_passes(self):
        self.assertEqual(match_line("魔術を使う。", "使用魔法。", self.rules), [])

    def test_majutsushi_is_not_double_counted(self):
        hits = match_line("魔術師だ。", "魔术师。", self.rules)
        self.assertEqual([hit["anchor"] for hit in hits], ["魔術師"])

    def test_majutsushi_exception_row_does_not_whitelist_rejected_form(self):
        """牌名例外行只说明语境豁免，不能把「魔术师」并成该锚点的合规写法。"""
        by_anchor = {rule["anchor"]: rule for rule in self.rules}
        self.assertEqual(by_anchor["魔術師"]["accepted"], ["魔法", "魔法师"])
        self.assertIn("魔术师", by_anchor["魔術師"]["rejected"])

    def test_tarot_name_is_exception(self):
        self.assertEqual(match_line("タロットの『魔術師』。", "塔罗的『魔术师』。", self.rules), [])

    def test_hand_trick_is_not_an_anchor(self):
        self.assertEqual(match_line("手品だ。", "魔术。", self.rules), [])

    def test_no_rejected_form_is_not_a_hit(self):
        # 缺裁定写法但也没有登记误形：可能是省略或改写，不阻断
        self.assertEqual(match_line("魔術を使う。", "施展术式。", self.rules), [])

    def test_sea_house_rejects_seaside_inn(self):
        hits = match_line("海の家に行く。", "去海边民宿。", self.rules)
        self.assertEqual([hit["anchor"] for hit in hits], ["海の家"])
        self.assertEqual(hits[0]["found"], "海边民宿")
        self.assertEqual(match_line("海の家に行く。", "去海之家。", self.rules), [])

    def test_fullwidth_ascii_in_japanese_matches_halfwidth_anchor(self):
        hits = match_line("ＴＰＯを弁える。", "顾及时间地点场合。", self.rules)
        self.assertEqual([hit["anchor"] for hit in hits], ["TPO"])
        self.assertEqual(hits[0]["found"], "时间地点场合")
        self.assertEqual(match_line("ＴＰＯを弁える。", "顾及TPO。", self.rules), [])


class AuditTests(unittest.TestCase):
    def run_strict(self, book: TempBook, *extra: str):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--epub", str(book.cn_root), "--jp-dir", str(book.jp_root),
                         "--rulings", str(book.rulings), "--out", str(book.root / "out.tsv"),
                         "--strict", *extra])
        return code, out.getvalue(), err.getvalue()

    def test_strict_empty_japanese_library_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            (book.jp_root / "【S1_01】テスト" / "item" / "xhtml" / "S1_01-01.xhtml").unlink()
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("已核对文件 0", out)
        self.assertIn("未完成", err)

    def test_strict_missing_japanese_book_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            (book.jp_root / "【S1_01】テスト").rename(book.jp_root / "unidentified")
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("缺日文参考", out)

    def test_strict_partial_coverage_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            cn = book.cn_root / "【S1_01】测试书" / "OEBPS" / "Text"
            (cn / "S1_01-02_Chapter2.xhtml").write_text("<p>正文。</p>", encoding="utf-8")
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("S1_01-02", out)

    def test_strict_line_mismatch_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>正文。</p>", "<p>另一行。</p>"], ["<p>本文。</p>"])
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("行数不等", out)

    def test_strict_same_line_count_with_shifted_structure_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<h2>章节</h2>", "<p>正文。</p>"], ["<p>本文。</p>", "<h2>章</h2>"])
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("行类型错位", out)

    def test_strict_unknown_book_is_setup_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            code, out, err = self.run_strict(book, "--book", "S1_99")
        self.assertEqual(code, 2)

    def test_strict_duplicate_header_is_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            cn = book.cn_root / "【S1_01】测试书" / "OEBPS" / "Text"
            (cn / "S1_01-01_Copy.xhtml").write_text("<p>正文。</p>", encoding="utf-8")
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("同侧重复表头", out)

    def test_strict_reviewed_structure_exception_is_not_missing_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>正文。</p>"], ["<p>本文。</p>"])
            with patch("check_term_anchors.MANUAL_ALIGNMENT_HEADERS", frozenset({"S1_01-01"})):
                code, out, err = self.run_strict(book)
        self.assertEqual(code, 0)
        self.assertIn("无适用配对单元", out)
        self.assertIn("豁免作品 0／单元 1", out)

    def test_report_restores_wrapper_and_reordered_chapter_without_extending_strict(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(['<div class="right"><p class="in0">魔术</p></div>'],
                       ['<p class="align-end">魔術</p>'], header="S4_01-06")
            book.write(["<p>魔术。</p>"], ["<p>魔術。</p>"], header="S5_01_02-09")
            for cache in (None, {}):
                result = audit_coverage(book.cn_root, book.jp_root, rulings_path=book.rulings,
                                        pair_struct_cache=cache)
                self.assertEqual((result.checked, result.skipped), (2, 0))
                self.assertEqual([(r["book"], r["anchor"]) for r in result.rows],
                                 [("S4_01", "魔術"), ("S5_01_02", "魔術")])
            code, out, _ = self.run_strict(book)
        self.assertEqual(code, 0)
        self.assertIn("豁免作品 0／单元 2", out)

    def test_registered_wrapper_needs_matching_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(['<div class="left"><p class="in0">魔术</p></div>'],
                       ['<p class="align-end">魔術</p>'], header="S4_01-06")
            result = audit_coverage(book.cn_root, book.jp_root, rulings_path=book.rulings)
        self.assertEqual((result.checked, result.skipped, result.exempt_units), (0, 1, 0))
        self.assertEqual(result.rows, [])

    def test_packaging_only_book_is_not_missing_a_japanese_chapter(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>制作信息。</p>"], ["<p>本文。</p>"])
            cn = book.cn_root / "【S1_01】测试书" / "OEBPS" / "Text" / "S1_01-01_Chapter1.xhtml"
            cn.rename(cn.with_name("S1_01-Information.xhtml"))
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 0)
        self.assertIn("仅有包装页", out)

    def test_strict_empty_pair_files_are_not_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write([], [])
            for path in [*book.cn_root.rglob("*.xhtml"), *book.jp_root.rglob("*.xhtml")]:
                path.write_text("", encoding="utf-8")
            code, out, err = self.run_strict(book)
        self.assertEqual(code, 2)
        self.assertIn("已核对文件 0", out)

    def test_whitespace_and_head_only_pairs_are_not_reference_coverage(self):
        for content in (["  ", ""], ['<html><head><title>魔術</title><style>魔術師</style></head><body></body></html>']):
            with self.subTest(content=content), tempfile.TemporaryDirectory() as tmp:
                book = TempBook(Path(tmp))
                book.write(content, content)
                code, out, _ = self.run_strict(book)
                self.assertEqual(code, 2)
                self.assertIn("已核对文件 0", out)

    def test_pure_image_pairs_are_exempt_from_textual_term_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(['<p><img src="a.jpg"/></p>'], ['<p><img src="b.jpg"/></p>'])
            code, out, _ = self.run_strict(book)
        self.assertEqual(code, 0)
        self.assertIn("已核对文件 0", out)
        self.assertIn("非文字配对", out)

    def test_html_head_terms_do_not_create_findings_in_real_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(['<html><head><title>魔术</title></head><body><p>正文。</p></body></html>'],
                       ['<html><head><title>魔術</title></head><body><p>本文。</p></body></html>'])
            rows, checked, _, _ = audit_roots(book.cn_root, book.jp_root, rulings_path=book.rulings)
        self.assertEqual(checked, 1)
        self.assertEqual(rows, [])

    def test_hit_reported_with_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(
                ["<p>开场。</p>", "<p>使用魔术。</p>"],
                ["<p>導入。</p>", "<p>魔術を使う。</p>"],
            )
            rows, checked, skipped, notes = audit_roots(
                book.cn_root, book.jp_root, rulings_path=book.rulings,
            )
        self.assertEqual((checked, skipped), (1, 0))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["book"], rows[0]["file"], rows[0]["line"]), ("S1_01", "S1_01-01_Chapter1.xhtml", 2))
        self.assertEqual(rows[0]["found"], "魔术")

    def test_per_character_ruby_anchor_is_detected(self):
        """按字注音（`<ruby>魔</ruby><ruby>術</ruby>`）不得让锚点漏检。"""
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(
                ["<p>使用魔术。</p>"],
                ["<p>星座を利用した<ruby>魔<rt>ま</rt></ruby><ruby>術<rt>じゆつ</rt></ruby>だ。</p>"],
            )
            rows, checked, _, _ = audit_roots(book.cn_root, book.jp_root, rulings_path=book.rulings)
        self.assertEqual(checked, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["found"], "魔术")

    def test_per_character_ruby_majutsushi_is_detected(self):
        """逐字注音的 `魔術師` 同样要命中；牌名例外行不得把它挡掉。"""
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(
                ["<p>假设一名魔术师拥有一百的力量。</p>"],
                ["<p><ruby>魔<rt>ま</rt></ruby><ruby>術<rt>じゆつ</rt></ruby><ruby>師<rt>し</rt></ruby>に一〇〇の力があったとする。</p>"],
            )
            rows, checked, _, _ = audit_roots(book.cn_root, book.jp_root, rulings_path=book.rulings)
        self.assertEqual(checked, 1)
        self.assertEqual([row["anchor"] for row in rows], ["魔術師"])
        self.assertIn("魔术师", rows[0]["found"])

    def test_per_character_ruby_tarot_name_is_still_exception(self):
        """塔罗牌名逐字注音时仍按牌名例外跳过。"""
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(
                ["<p>塔罗的『魔术师』。</p>"],
                ["<p>タロットの『<ruby>魔<rt>ま</rt></ruby><ruby>術<rt>じゆつ</rt></ruby><ruby>師<rt>し</rt></ruby>』。</p>"],
            )
            rows, checked, _, _ = audit_roots(book.cn_root, book.jp_root, rulings_path=book.rulings)
        self.assertEqual(checked, 1)
        self.assertEqual(rows, [])

    def test_line_count_mismatch_is_skipped_not_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(
                ["<p>一。</p>", "<p>二。</p>", "<p>三。</p>"],
                ["<p>一。</p>"],
            )
            rows, checked, skipped, notes = audit_roots(
                book.cn_root, book.jp_root, rulings_path=book.rulings,
            )
        self.assertEqual((checked, skipped, len(rows)), (0, 1, 0))
        self.assertTrue(any("行数不等" in note for note in notes))

    def test_strict_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>使用魔术。</p>"], ["<p>魔術。</p>"])
            argv = ["--epub", str(book.cn_root), "--jp-dir", str(book.jp_root),
                    "--rulings", str(book.rulings), "--out", str(Path(tmp) / "out.tsv"), "--strict"]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(argv), 1)
            book.write(["<p>使用魔法。</p>"], ["<p>魔術。</p>"])
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(argv), 0)

    def test_audit_roots_matches_fullwidth_japanese_with_halfwidth_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = TempBook(Path(tmp))
            book.write(["<p>顾及时间地点场合。</p>"], ["<p>ＴＰＯを弁える。</p>"])
            rows, checked, skipped, _ = audit_roots(
                book.cn_root, book.jp_root, rulings_path=book.rulings,
            )
        self.assertEqual((checked, skipped), (1, 0))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["anchor"], "TPO")
        self.assertEqual(rows[0]["found"], "时间地点场合")


if __name__ == "__main__":
    unittest.main()
