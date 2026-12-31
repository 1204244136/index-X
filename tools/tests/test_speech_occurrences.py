"""已登记口癖的逐枚比较、覆盖失效和真实的复核入口。"""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from check_echo import review_baseline
from check_speech_habits import main as check_habits
from proofread_review import enrich_rows
from speech_occurrences import (
    COLUMNS, HABITS, LEDGER, Occurrence, locate, read_ledger, regression_hints, verified_positions,
)


def positions(jp, anchor="力", ordinals=None):
    return [Occurrence(anchor, n, jp, match.start())
            for n, match in enumerate(HABITS[anchor].source.finditer(jp), 1)
            if ordinals is None or n in ordinals]


class MarkerTests(unittest.TestCase):
    def test_unrelated_words_cannot_replace_a_suffix(self):
        cases = [
            ("心底力", "心底力", "心底力不妙", "实力不妙"),
            ("地域力", "地域力", "聚集地域力", "聚集地域力量"),
            ("普通力", "普通力", "普通力对话", "用普通能力对话"),
            ("力業力", "蛮力力", "用蛮力力", "用蛮力"),
            ("貧乳力", "贫乳力", "这是助力。贫乳力。", "这是推动力。贫乳。"),
            ("気軽力", "随便力", "随便力地救。能力开发。", "随便地救。能力开发。"),
        ]
        for jp, cn, old, new in cases:
            with self.subTest(jp=jp):
                o = positions(jp)[-1]
                self.assertEqual(len(regression_hints(old, new, [o])), 1)
                self.assertEqual(regression_hints(new, old, [o]), [])

    def test_two_positions_do_not_cancel_each_other(self):
        group = positions("必要力、自由力")
        for old, new, lost in [
            ("必要力、自由力", "必要、自由力", "必要力"),
            ("必要力、自由力", "必要力、自由", "自由力"),
            ("必要力、自由", "必要、自由力", "必要力"),
            ("必要、自由力", "必要力、自由", "自由力"),
        ]:
            hint, = regression_hints(old, new, group)
            self.assertIn("第 1 枚" if lost == "必要力" else "第 2 枚", hint["desc"])
        self.assertEqual(len(regression_hints("必要力、自由力", "必要、自由", group)), 2)
        self.assertFalse(regression_hints("必要力、自由力", "自由力、必要力", group))

        missing = positions("役目力。外部力。")
        hint, = regression_hints("我的角色力呢？从外部操纵。", "我的角色呢？从外部力操纵。", missing)
        self.assertIn("第 1 枚", hint["desc"])
        self.assertNotIn("第 2 枚", hint["desc"])

    def test_unretained_baseline_does_not_prejudge_other_versions(self):
        missing, = positions("余裕力")
        self.assertFalse(regression_hints("还有余力吗", "还能顾得上吗", [missing]))
        self.assertFalse(regression_hints("还有余力吗", "还有宽裕力吗", [missing]))
        self.assertTrue(regression_hints("还有宽裕力吗", "还有余力吗", [missing]))
        self.assertFalse(regression_hints("进度力怎么样", "进行到哪一步力了", [missing]))
        for form in ("严重力", "整体力", "自动力", "贵重力", "腹肌力", "特权力"):
            self.assertTrue(regression_hints("「这是" + form + "」", "没有了", [missing]))

    def test_shifted_and_punctuated_forms(self):
        for t in ("气味力", "很、认、真、力", "游刃有余力"):
            entry, = positions("必要力")
            self.assertFalse(regression_hints(t + "啊", t + "哦", [entry]))
            self.assertTrue(regression_hints(t + "啊", t[:-1] + "哦", [entry]))
        self.assertFalse(regression_hints("演技力", "演技", []))

    def test_suffix_and_following_word_are_not_one_ordinary_word(self):
        entry, = positions("関係力")
        marked = "人就会无关力气喘吁吁。"
        missing = "人就会不由自主地气喘吁吁。"
        self.assertTrue(regression_hints(marked, missing, [entry]))
        self.assertFalse(regression_hints(missing, marked, [entry]))
        self.assertFalse(regression_hints("人就会用尽力气。", missing, [entry]))
        self.assertFalse(regression_hints("人就会耗尽体力气喘吁吁。", missing, [entry]))
        self.assertFalse(regression_hints("人就会全力气喘吁吁。", missing, [entry]))


class PrefixAndPhraseTests(unittest.TestCase):
    def test_topic_stays_in_the_question_in_both_word_orders(self):
        o, = positions("超ここって", "超")
        old = "这里超就是直播间吧？她很出名。"
        moved = "这里就是直播间吧？她超有名。"
        for restored in (old, "超这里就是直播间吧？她很出名。"):
            hint, = regression_hints(restored, moved, [o])
            self.assertIn("语义落点", hint["desc"])
            self.assertFalse(regression_hints(moved, restored, [o]))
        self.assertFalse(regression_hints(moved, "这里就是直播间吧？她很有名。", [o]))
        self.assertFalse(regression_hints(old, "超这里就是直播间吧？她很出名。", [o]))

    def test_moved_marker_with_unregistered_wording_and_stable_subjects(self):
        o, = positions("超あれ", "超")
        for boundary in ("？", "，"):
            old = f"那边超就是剧场{boundary}演员很受欢迎。"
            new = f"那边就是剧场{boundary}演员超受欢迎。"
            self.assertTrue(regression_hints(old, new, [o]))
        self.assertFalse(regression_hints("超那个地方是剧场。演员很受欢迎。",
                                          "演员很受欢迎。那个地方超是剧场啊。", [o]))
        self.assertFalse(regression_hints("白天都这样，晚上超会怎样？",
                                          "白天都这样？晚上又会超夸张成什么样？", [o]))

    def test_wrong_modifier_is_local_to_the_registered_expression(self):
        lost, = positions("超大した遮蔽物になりませんよ", "超")
        for size in ("超大掩体", "超大的掩体", "超大型的掩体"):
            wrong = "这也算不上什么" + size
            hint, = regression_hints("当不了什么超有用的掩体", wrong, [lost])
            self.assertIn("语义落点", hint["desc"])
            self.assertFalse(regression_hints(wrong, "拿来当掩体超不顶用", [lost]))
            self.assertFalse(regression_hints(wrong, "掩体不顶用", [lost]))
        real_size, = positions("超巨大", "超")
        self.assertFalse(regression_hints("超大的掩体", "超大掩体", [real_size]))

    def test_ordinary_word_in_same_line_does_not_replace_a_prefix(self):
        group = positions("超驚く、超巨大なインド象、超最高。", "超", {1, 3})
        old = "超吃惊，超巨大的印度象，超棒。"
        hint, = regression_hints(old, "吃惊，超巨大印度象，超棒。", group)
        self.assertIn("第 1 枚", hint["desc"])
        self.assertFalse(regression_hints(old, "超吃惊，巨大的印度象，超棒。", group))

    def test_discourse_markers_allow_commas_but_not_unrelated_sentences(self):
        for anchor, marker in (("結局", "说到底"), ("大体", "说起来")):
            o, = positions(anchor, anchor)
            self.assertFalse(regression_hints(f"好啦，{marker}我没收到。", f"好啦{marker}，我没收到。", [o]))
            self.assertTrue(regression_hints(f"{marker}先买票。明天出发。",
                                              f"先买票。{marker}明天出发。", [o]))

    def test_multi_marker_shift_and_unused_prefix_do_not_cancel_losses(self):
        group = positions("結局一つ質問。楽しい。でも結局困る。", "結局")
        hint, = regression_hints("说到底问个问题。很好玩。但说到底很为难。",
                                 "问个问题。说到底很好玩。但说到底很为难。", group)
        self.assertIn("第 1 枚", hint["desc"])
        group = positions("私が一から組み始めた超ホームシアターが！", "超")
        self.assertTrue(regression_hints("我超从头组装的超家庭影院啊！",
                                         "我超从头组装的家庭影院呀！", group))
        self.assertFalse(regression_hints("我超从头组装的超家庭影院啊！",
                                          "我从头组装的超家庭影院啊！", group))

    def test_inverted_translation_preserves_original_ordinals(self):
        group = positions("彼女の人生に自分の趣味を超押し付ける事だけを考えていて、"
                          "あの実用性抜群なジャージを超取っ払い、全ての情熱を超捧げる", "超")
        old = "你超付出全部的热情，想着要如何把自己的兴趣超强加进她的人生，要怎么超脱掉她那实用性超群的运动服"
        matched = locate(old, group)
        self.assertEqual([o.ordinal for o in sorted(matched, key=matched.get)], [3, 1, 2])
        hint, = regression_hints(old, old.replace("超付出", "付出"), group)
        self.assertIn("第 3 枚", hint["desc"])

    def test_ordinary_words_cannot_replace_the_prefix(self):
        o, = positions("超あれ", "超")
        for other in ("超能力者", "超人", "超过三次", "超不出范围", "华野超美", "超级的",
                      "『超』又怎么了", "超群"):
            with self.subTest(other=other):
                self.assertTrue(regression_hints("超那个", other, [o]))
                self.assertFalse(regression_hints(other, "以前的事", [o]))
        self.assertFalse(regression_hints("超那个", "超——这边", [o]))
        self.assertFalse(regression_hints("超那个", "我觉得超有趣", [o]))
        self.assertFalse(regression_hints("说得超有趣", "说得超有意思", [o]))
        self.assertTrue(regression_hints("超被人发现", "暴露得超彻底", [o]))
        self.assertTrue(regression_hints("有超那个，超能力者", "有那个，超能力者", [o]))

    def test_quoted_target_and_degree_modifier(self):
        o, = positions("超『店』", "超")
        self.assertTrue(regression_hints("超能从『店』看出", "从『店』超准确地看出", [o]))
        self.assertFalse(regression_hints("超能从『店』看出", "从超『店』看出", [o]))

    def test_two_markers_and_variants(self):
        first, second = positions("結局、今。けっきょく明日", "結局")
        self.assertEqual(second.ordinal, 2)
        hint, = regression_hints("说到底今天。说到底明天。", "说到底今天。结果明天。", [first, second])
        self.assertIn("第 2 枚", hint["desc"])
        self.assertFalse(regression_hints("说、说到底今天。", "说到底今天。", [first]))
        other, = positions("「だーいーたーいー」", "大体")
        self.assertTrue(regression_hints("说起来，怎么办", "基本上没办法", [other]))
        self.assertFalse(regression_hints("基——本——上", "大概", [other]))

    def test_fremea_drawl_and_plain_form_are_one_occurrence(self):
        for jp in ("「だーいーたーいー」", "「ダーイーターイー」", "大体、何？"):
            group = positions(jp, "大体")
            for word in ("说起来", "说起来——", "说——起——来——", "说————起——来"):
                with self.subTest(jp=jp, word=word):
                    self.assertEqual(locate(f"「{word}」", group), {group[0]: 1})
                    self.assertFalse(regression_hints("说起来——", word, group))
                    self.assertFalse(regression_hints(word, "说起来", group))
                    self.assertFalse(regression_hints("基——本——上——", word, group))
                    hint, = regression_hints(word, "基——本——上——", group)
                    self.assertIn("说起来", hint["desc"])

    def test_fremea_does_not_join_interrupted_or_incomplete_words(self):
        group = positions("だーいーたーいー", "大体")
        for broken in ("说——来——", "说——来——起", "说——起——了", "说——起。来",
                       "说——起——，来——", "他说——起来吧", "说……起……来", "说起」『来"):
            with self.subTest(broken=broken):
                self.assertFalse(locate(broken, group))
                self.assertEqual(len(regression_hints("说——起——来——", broken, group)), 1)
        self.assertTrue(regression_hints("说起来", "说起。来", group))
        self.assertFalse(locate("说——到——底", positions("結局", "結局")))

    def test_fremea_drawl_preserves_ordinals_and_cannot_cover_another_loss(self):
        group = positions("だーいーたーいー、朝。大体、夜。", "大体")
        first, second = group
        text = "说——起——来，早晨。说起来，晚上。"
        self.assertEqual(locate(text, group), {first: 0, second: text.index("说起来")})
        for i, new in [(1, "早晨。说起来，晚上。"), (2, "说起来，早晨。晚上。")]:
            hint, = regression_hints(text, new, group)
            self.assertIn(f"第 {i} 枚", hint["desc"])
        self.assertTrue(regression_hints("说——起——来，今天真好，说起来话长。",
                                         "今天真好，说起来话长。", [first]))
        self.assertTrue(regression_hints("说——起——来先买票。明天出发。",
                                         "先买票。说起来明天出发。", [first]))


class IndexedVoiceTests(unittest.TestCase):
    def test_full_name_and_paired_honorifics(self):
        jp = "その海原光貴さんがこの上条当麻さんに何の用なんだ？"
        self.assertFalse(positions(jp, "上条さん"))
        group = positions(jp, "上条当麻さん")
        kept = "海原光贵先生找我这位上条当麻先生，有何贵干啊？"
        for changed in ("海原光贵先生找上条先生，有何贵干啊？",
                        "海原光贵先生找我上条当麻，有何贵干啊？",
                        "海原光贵找我这位上条当麻先生，有何贵干啊？",
                        "海原光贵找我上条当麻有什么事吗？"):
            with self.subTest(changed=changed):
                hint, = regression_hints(kept, changed, group)
                self.assertIn("上条当麻さん", hint["desc"])
                self.assertFalse(regression_hints(changed, kept, group))
        self.assertFalse(regression_hints(kept, "我上条当麻先生被海原光贵先生找上了。", group))
        partial = "海原光贵先生找我上条当麻有什么事吗？"
        for changed in ("海原光贵找我上条当麻有什么事吗？", "海原光贵找我上条当麻先生有什么事吗？"):
            with self.subTest(changed=changed):
                hint, = regression_hints(partial, changed, group)
                self.assertIn("海原光贵先生", hint["desc"])
        self.assertFalse(regression_hints("海原光贵找我上条当麻有什么事吗？", partial, group))

    def test_specific_readings_and_false_friends(self):
        for anchor, jp, kept, lost in [
            ("上条さん", "かみじょうさん", "上条先生", "上条同学"),
            ("お姉さん", "お姉さんが", "大姐姐我", "姐姐我"),
            ("自分", "自分は", "在下", "我"),
            ("少女", "少女は", "少女", "我"),
            ("先生", "先生", "老师", "先生"),
            ("せんせい", "せん、せい", "老、师", "你"),
            ("せんせい", "せん……せい", "老……师", "他"),
            ("せんせい", "せんせーい", "老师", "你"),
            ("ちゃん", "はいはいちゃーん", "好啦酱", "好啦"),
            ("アナタ", "あらアナタ", "哎呀你啊", "哎呀你"),
            ("あらあら", "あらあら", "哎呀哎呀", "哎呀呀"),
            ("プライド", "プライドが", "自尊", "自尊心"),
        ]:
            with self.subTest(jp=jp):
                group = positions(jp, anchor)
                self.assertEqual(len(regression_hints(kept, lost, group)), 1)
                self.assertFalse(regression_hints(lost, kept, group))
                self.assertFalse(regression_hints(lost, lost + "。", group))

    def test_connectors_require_the_same_word_even_if_counts_match(self):
        group = positions("自然、当。然、現然、全然おかしい", "〜然", {1, 2, 3})
        self.assertEqual([o.marker for o in group], ["自然", "当然", "现然"])
        old = "自然，当然，现然，这样全然说不通。"
        hint, = regression_hints(old, old.replace("现然", "既然"), group)
        self.assertIn("第 3 枚", hint["desc"])
        self.assertIn("现然", hint["desc"])
        self.assertFalse(regression_hints(old, old.replace("全然", "完全"), group))
        self.assertEqual(len(locate("间然、宽然、怃然、严然", positions("間然寛然憮然厳然", "〜然"))), 4)

    def test_repeated_interjections_do_not_depend_on_punctuation(self):
        group = positions("あらあら。あらあらあらあら。", "あらあら")
        old = "哎呀哎呀，哎呀哎呀哎呀哎呀。"
        self.assertEqual(len(locate(old, group)), 3)
        self.assertFalse(regression_hints(old, old.replace("，", "。"), group))
        hint, = regression_hints(old, "哎呀哎呀，哎呀哎呀。", group)
        self.assertIn("减少 1 枚", hint["desc"])
        self.assertIn("序号无法区分", hint["desc"])

    def test_self_reference_and_other_people_in_the_same_line(self):
        group = positions("上条さん家で上条さんが", "上条さん", {2})
        hint, = regression_hints("上条家的上条先生", "上条家的我", group)
        self.assertIn("第 2 枚", hint["desc"])
        group = positions("せんせいは少女のせんせいですし!!", "せんせい")
        self.assertFalse(regression_hints("他是少女的老师啊！！", "他是少女的老师啊！！。", group))
        self.assertEqual([o.ordinal for o in locate("他是少女的老师啊！！", group)], [2])


class OccurrenceReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.docs, self.jp = self.root / "docs", self.root / "jp"
        self.docs.mkdir()
        self.rulings = self.docs / "translation-name-rulings.md"
        shutil.copyfile(TOOLS.parent / "docs" / self.rulings.name, self.rulings)
        self.work = "S6_24.01.10"
        self.seq = self.work + "-Main"
        self.source = self.jp / f"【{self.work}】日文" / f"{self.seq}.xhtml"
        self.source.parent.mkdir(parents=True)
        self.source.write_text(
            "<p>「能力と<ruby>格好<rt>かっこう</rt></ruby>力」</p>\n"
            "<p>「やめてよね、努力だ」</p>\n"
            "<p>「演技力を駆使して」</p>\n", encoding="utf-8", newline="\n")
        self.path = self.docs / LEDGER
        self.save(f"#已核\t力 超 結局 大体\t{self.work} S1_01\n力\t{self.seq}\t1#2\n")

    def save(self, data):
        self.path.write_text("\t".join(COLUMNS) + "\n" + data, encoding="utf-8", newline="\n")

    def test_fremea_drawl_is_scoped_to_registered_review_and_baseline(self):
        jp = "「だーいーたーいー」"
        self.source.write_text(f"<p>{jp}</p>\n<p>大体三人。</p>\n", encoding="utf-8")
        self.save(f"#已核\t大体\t{self.work}\n大体\t{self.seq}\t1\n")
        drawl = "「说——起——来——」"
        rows = [dict(work=self.work, file=self.source.name, line=str(n), old=a, new=b)
                for n, a, b in [(1, "「说起来——」", drawl), (1, drawl, "「大概」"),
                                (2, drawl, "大约三人。")]]
        with redirect_stdout(io.StringIO()):
            enrich_rows(rows, str(self.root), str(self.jp))
        self.assertEqual(["speech_regress" in r["flags"] for r in rows], [False, True, False])
        item = dict(work=self.work, seq=self.seq.upper(), line=1, jp=jp, cn=drawl)
        self.assertNotIn("未识别到对应口癖", review_baseline([item], self.rulings, self.jp))
        item["cn"] = "「基——本——上——」"
        self.assertIn("未识别到对应口癖", review_baseline([item], self.rulings, self.jp))

    def test_full_name_is_not_a_self_reference_in_a_memorial_address(self):
        self.source.write_text("<p>この上条当麻さんに</p>\n<p>故人である上条当麻さんは</p>\n"
                               "<p>プライドを傷つけられた</p>\n<p>プライドが高い</p>\n", encoding="utf-8")
        self.save(f"#已核\t上条当麻さん プライド\t{self.work}\n"
                  f"上条当麻さん\t{self.seq}\t1\nプライド\t{self.seq}\t3\n")
        rows = [dict(work=self.work, file=self.source.name, line=str(n), old=old, new=new)
                for n, (old, new) in enumerate([("上条当麻先生", "上条先生"), ("上条当麻先生", "上条当麻"),
                                                ("伤了我的自尊", "伤了我的自尊心"), ("自尊很强", "自尊心很强")], 1)]
        with redirect_stdout(io.StringIO()):
            enrich_rows(rows, str(self.root), str(self.jp))
        self.assertEqual([r["flags"] for r in rows], ["speech_regress", "", "speech_regress", ""])

    def review(self, **kwargs):
        rows = [dict(work=self.work, file=self.source.name, line=str(i), old=a, new=b)
                for i, (a, b) in enumerate([("能力与模样力", "能力与模样"),
                                            ("可别啦，努力", "别呀，用功"),
                                            ("用演技力", "用演技")], 1)]
        rows[0].update(_old_markup="<p>能力与<ruby>模样力<rt>旧</rt></ruby></p>",
                       _new_markup="<p>能力与<ruby>模样<rt>力</rt></ruby></p>")
        with redirect_stdout(io.StringIO()) as output:
            enrich_rows(rows, str(self.root), str(self.jp), **kwargs)
        return rows, output.getvalue()

    def test_review_replaces_only_the_registered_rule_and_keeps_other_habits(self):
        rows, output = self.review()
        self.assertIn("改动触及登记 1 处", output)
        self.assertEqual(rows[0]["flags"], "speech_regress")
        self.assertIn("第 2 枚", json.loads(rows[0]["risk_hints"])[0]["desc"])
        self.assertIn("格好力", rows[0]["risk_hints"])
        self.assertEqual(rows[1]["flags"], "ruling_regress")
        self.assertIn("やめてよね", rows[1]["risk_hints"])
        self.assertNotIn("食蜂", rows[1]["risk_hints"])
        self.assertFalse(rows[2]["flags"])
        for option in ("enable_jp", "enable_audit"):
            rows, _ = self.review(**{option: False})
            self.assertNotIn("speech_regress", rows[0]["flags"])

    def test_known_zero_is_different_from_unapproved_scope(self):
        path = self.jp / "【S1_01】旧约" / "S1_01-01.xhtml"
        path.parent.mkdir()
        path.write_text("<p>「努力」</p>", encoding="utf-8")
        notes = []
        result = verified_positions(self.docs, self.jp, {"S1_01", "S1_02"}, notes)
        self.assertEqual(result, {"S1_01": {k: {} for k in ("力", "超", "結局", "大体")}})
        self.assertIn("S1_02", notes[0])
        # 单有位置的日文卷可维护，但不替代未核卷的泛查。
        self.save(f"#已核\t力\tS1_01\n力\t{self.seq}\t1#2\n")
        self.assertFalse(verified_positions(self.docs, self.jp, {self.work}, []))
        self.assertIn(self.work, verified_positions(self.docs, self.jp, set(), [], audit=True))

    def test_audit_counts_unapproved_positions_without_enabling_them(self):
        self.save(f"#已核\t超\t{self.work}\n力\t{self.seq}\t1#2\n")
        index = read_ledger(self.docs)
        notes = []
        audit = verified_positions(self.docs, self.jp, {self.work}, notes, audit=True, index=index)
        self.assertEqual(len(audit[self.work]["力"]), 1)
        self.assertEqual(verified_positions(self.docs, self.jp, {self.work}, notes, index=index),
                         {self.work: {"超": {}}})
        self.assertFalse(notes)

    def test_continuation_rows_and_duplicate_scope(self):
        first = f"#已核\t力\t{self.work}\n力\t{self.seq}\t1#2\n力\t{self.seq}\t3\n"
        self.save(first)
        self.assertEqual(len(read_ledger(self.docs).locations[self.work]["力"]), 2)
        for extra in (f"#已核\t力\t{self.work}", f"力\t{self.seq}\t1#2"):
            self.save(first + extra)
            with self.assertRaises(ValueError):
                read_ledger(self.docs)

    def test_invalid_or_stale_entries_retain_heuristic(self):
        prefix = f"#已核\t力\t{self.work}\n力\t{self.seq}\t"
        for invalid in ("", "1#2 1#2", "1 1#2", "1#0", "0", "1", "1#3", "123", "1#2\n仮\tS1_01-01\t6"):
            with self.subTest(invalid=invalid):
                self.save(prefix + invalid + "\n")
                rows, output = self.review()
                self.assertIn("未核验", output)
                self.assertIn("ruling_regress", rows[0]["flags"])
                self.assertNotIn("speech_regress", rows[0]["flags"])
        self.path.unlink()
        rows, output = self.review()
        self.assertIn("未核验", output)
        self.assertIn("ruling_regress", rows[0]["flags"])

    def test_baseline_only_details_gaps(self):
        row = dict(work=self.work, seq=self.seq.upper(), line=1, jp="「能力と格好力」", cn="能力与模样力")
        text = review_baseline([row], self.rulings, self.jp)
        self.assertIn("疑似缺口 0 枚", text)
        self.assertNotIn("格好力", text)
        self.assertNotIn("力 → 力", text)
        for value in ("能力与模样", "能力与模样力量"):
            text = review_baseline([dict(row, cn=value)], self.rulings, self.jp)
            self.assertIn("第 2 枚", text)
            self.assertIn("疑似缺口 1 枚", text)

    def test_mixed_habits_verify_independently_within_a_book(self):
        with self.source.open("a", encoding="utf-8", newline="\n") as f:
            f.write("<p>「超誰？」「けっきょく誰？」「大体、誰？」</p>\n<p>結局、大体三人。</p>\n")
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            for anchor in ("超", "結局", "大体"):
                f.write(f"{anchor}\t{self.seq}\t4\n")
        with redirect_stdout(io.StringIO()) as preview:
            self.assertEqual(check_habits(["--coverage", "--rulings", str(self.rulings),
                                           "--jp-root", str(self.jp), "--book", self.work]), 0)
        self.assertEqual(preview.getvalue().splitlines()[-1].split("\t")[-1], "4")
        rows = [dict(work=self.work, file=self.source.name, line="4", old="超谁？说到底谁？说起来谁？",
                     new="谁？结果谁？基本上是谁？"),
                dict(work=self.work, file=self.source.name, line="5", old="最终三个人", new="结果大概三人")]
        with redirect_stdout(io.StringIO()):
            enrich_rows(rows, str(self.root), str(self.jp))
        self.assertEqual([h["flag"] for h in json.loads(rows[0]["risk_hints"])], ["speech_regress"] * 3)
        self.assertNotIn("risk_hints", rows[1])
        self.source.write_text(self.source.read_text(encoding="utf-8").replace("大体、誰", "誰"),
                               encoding="utf-8", newline="\n")
        with redirect_stdout(io.StringIO()) as output:
            enrich_rows(rows, str(self.root), str(self.jp))
        self.assertIn("「大体」日文定位失效", output.getvalue())
        self.assertEqual(rows[0]["flags"].count("speech_regress"), 1)
        self.assertEqual(sum(h["flag"] == "speech_regress" for h in json.loads(rows[0]["risk_hints"])), 2)
        self.assertIn("ruling_regress", rows[1]["flags"])
        self.assertNotIn("芙兰达", rows[1]["risk_hints"])

    def test_baseline_groups_unpaired_positions(self):
        self.save(f"#已核\t力\t{self.work}\n力\t{self.seq}\t1#2 3\n")
        row = dict(work=self.work, seq=self.seq.upper(), line=2, jp="「努力だ」", cn="「努力」")
        text = review_baseline([row], self.rulings, self.jp)
        self.assertEqual(text.count("当前译文未核验"), 1)
        self.assertIn("共 2 枚未配对", text)
        self.assertIn("疑似缺口 0 枚", text)


if __name__ == "__main__":
    unittest.main()
