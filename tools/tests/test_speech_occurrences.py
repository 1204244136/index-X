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


if __name__ == "__main__":
    unittest.main()
