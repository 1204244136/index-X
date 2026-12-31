from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from audit_risk import (
    JP_SHINJITAI,
    audit_risk_details,
    audit_risk_flags,
    large_change_delta,
    load_ruling_anchor_rules,
    matching_rulings,
)


class AuditRiskTests(unittest.TestCase):
    def test_shared_large_change_threshold_is_symmetric(self):
        for n in (4, 5, 6, 7, 8):
            with self.subTest(delta=n):
                old, new = "甲", "甲" + "乙" * n
                self.assertEqual(large_change_delta(old, new), n if n >= 5 else 0)
                self.assertEqual(large_change_delta(new, old), -n if n >= 5 else 0)
                self.assertEqual("add_large" in audit_risk_flags(old, new), n >= 5)
                self.assertEqual("del_large" in audit_risk_flags(new, old), n >= 5)

    def test_separate_markup_only_affects_layout(self):
        # 纯文本可能含已解码的尖括号，不能重新按 HTML 提取一次。
        flags = audit_risk_flags("甲", "甲<乙丙丁>", new_markup="<b>浜面1。</b>")
        self.assertCountEqual(flags, ["add_large", "bold_punct"])
        self.assertNotIn("add_large", audit_risk_flags("甲", "<p>甲<rt>乙丙丁戊己</rt></p>"))

    def test_negation_change(self):
        flags = audit_risk_flags("没有问题", "有问题", "問題はない")
        self.assertIn("negation", flags)

    def test_number_change(self):
        flags = audit_risk_flags("共12人", "共2人", "一二人")
        self.assertIn("number", flags)

    def test_question_change(self):
        flags = audit_risk_flags("是真的吗？", "是真的。", "本当だろうか？")
        self.assertIn("question", flags)

    def test_kanji_residual(self):
        flags = audit_risk_flags("滨面仕上", "浜面仕上", "浜面仕上")
        self.assertIn("kanji", flags)

    def test_bold_punct(self):
        flags = audit_risk_flags("<b>说到底</b>", "<b>说到底，这件事</b>")
        self.assertIn("bold_punct", flags)

    def test_quote_nesting(self):
        flags = audit_risk_flags("「好。」", "「收集到「变动」挺好。」")
        self.assertIn("quote_nest", flags)

    def test_controlled_term(self):
        flags = audit_risk_flags("她穿着袴", "她穿着和服裤裙")
        self.assertIn("controlled_term", flags)

    def test_extra_terms_reach_flags(self):
        """复核入口把裁定表规则传进 audit_risk_flags 时应产生受控术语标记。"""
        flags = audit_risk_flags("使用魔法", "使用魔术", "魔術を使う",
                                 extra_terms=[(r"魔术", "魔法", "裁定表：魔術→魔法")])
        self.assertIn("controlled_term", flags)

    def test_ruling_terms_from_table(self):
        """裁定表候选列标「成品旧译」的条目才生成受控术语规则。"""
        from audit_risk import load_ruling_terms
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rulings.md"
            path.write_text(
                "| 日文锚点 | 裁定 | 被否决或并存的候选 | 理由 | 判定 |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| `ホテルエアリアル` | 空中饭店 | 空中酒店（成品旧译 7 处，S2_08） | 按指示取表内写法 | |\n"
                "| `リンクス` | 山猫 | 猞猁（`Lynx` 的动物学名式写法） | 语域一致 | |\n",
                encoding="utf-8")
            terms = load_ruling_terms(str(path))
            self.assertEqual(len(terms), 1, "只有标「成品旧译」的条目才生成规则")
            self.assertIn("空中酒店", terms[0][0])
            self.assertEqual(terms[0][1], "空中饭店")

    def test_ruling_terms_with_note_column_and_role_table(self):
        """备注列标记「成品旧译／成品旧写法」且含多候选、散文说明与角色列时能正确解析并过滤。"""
        from audit_risk import load_ruling_terms
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rulings.md"
            path.write_text(
                "## 5. 术语\n\n"
                "| 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| `セイズ魔術` | **赛尔魔法** | 塞德尔魔法／赛德魔法·塞德／塞兹·赛兹 | 赛德魔法·塞德：成品旧译 | 人读 |  |\n"
                "| `イシス` | 伊西斯 | 伊西丝 | 伊西丝：成品旧写法 |  |  |\n"
                "| `エニーリャ` | 艾妮莉亚；**同作品另有其他角色** | 艾妮莉娅 | 艾妮莉娅：成品旧写法 | 人读 |  |\n"
                "| `〜班` | `〜小队` | 照搬日文「班」；「小组／组／队／人马」等并存写法 | 成品旧译 | 人读 |  |\n\n"
                "## 6. 角色\n\n"
                "| 角色 | 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| 甲 | `テスト` | 测试正译 | 测试旧译 | 成品旧译 |  |  |\n",
                encoding="utf-8",
            )
            terms = load_ruling_terms(str(path))
        by_form = {pat: std for pat, std, _ in terms}
        self.assertEqual(by_form.get("塞德尔魔法"), "赛尔魔法")
        self.assertEqual(by_form.get("赛德魔法"), "赛尔魔法")
        self.assertEqual(by_form.get("伊西丝"), "伊西斯")
        self.assertEqual(by_form.get("艾妮莉娅"), "艾妮莉亚")
        self.assertEqual(by_form.get("测试旧译"), "测试正译")
        self.assertNotIn("赛德", by_form)
        self.assertNotIn("小组", by_form)

    def test_repo_rulings_yields_non_empty_clean_terms(self):
        from audit_risk import load_ruling_terms
        rulings_path = TOOLS.parent / "docs" / "translation-name-rulings.md"
        terms = load_ruling_terms(str(rulings_path))
        self.assertGreater(len(terms), 0)
        forms = {pat for pat, _, _ in terms}
        self.assertIn("巫毒咒术师", forms)
        self.assertIn("伊西丝", forms)
        self.assertIn("艾妮莉娅", forms)
        self.assertIn("赛德魔法", forms)
        self.assertNotIn("赛德", forms)

    def test_large_deletion_and_addition(self):
        del_flags = audit_risk_flags("这是一段非常非常长的文字内容，包含了很多重要的实义成分", "文字")
        self.assertIn("del_large", del_flags)

        add_flags = audit_risk_flags("文字", "这是一段新增加的非常非常长的解释性说明文字")
        self.assertIn("add_large", add_flags)

    def test_bold_attributes_entity_protection_and_plain_term_matching(self):
        # 带属性 bold 含标点应命中，XML 实体内部 ; 不误报
        self.assertIn("bold_punct", audit_risk_flags("<b>词</b>", '<b class="em">重点，词</b>'))
        self.assertNotIn("bold_punct", audit_risk_flags("<b>&amp;</b>", "<b>&amp;</b>"))
        # 属性里的旧词不触发 controlled_term
        self.assertNotIn("controlled_term", audit_risk_flags(
            "正文", '<p><span data-old="和服裤裙">袴之少女</span></p>',
        ))

    def test_shinjitai_has_no_self_mapping_and_detects_traditional_ci(self):
        self.assertTrue(all(src != dst for src, dst in JP_SHINJITAI.items()))
        self.assertNotIn("kanji", audit_risk_flags("言辞", "措辞", "言葉"))
        self.assertIn("kanji", audit_risk_flags("言辞", "言辭", "言葉"))

    def test_ruling_regress_detects_disappearance_and_introduced_rejected_with_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rulings.md"
            path.write_text(
                "## 5. 术语\n\n"
                "| 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| `魔術師` | 魔法师 | 魔术师 | — |  | 是 |\n"
                "| `人読語` | 正解 | 旧误 | — | 人读 |  |\n"
                "| `力` | 能力 | 力量 | — |  |  |\n\n"
                "## 6. 角色\n\n"
                "| 角色 | 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
                "| --- | --- | --- | --- | --- | --- | --- |\n"
                "| 芙蕾梅亚·塞维伦 | `大体` | 说起来 | 大概／基本上 | 句首发语词 |  |  |\n",
                encoding="utf-8",
            )
            rules = load_ruling_anchor_rules(str(path))
        # 分支 A：旧译含裁定写法，新译消失
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("「说起来，这是啥？」", "「总而言之，这是啥？」", "「大体、何？」",
                             ruling_anchors=rules),
        )
        # 分支 B：旧译无裁定写法，新译引入长度>=2否决写法
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("「原来如此，这是啥？」", "「大概，这是啥？」", "「大体、何？」",
                             ruling_anchors=rules),
        )
        # 人读锚点仅新译引入否决写法时不报；但旧译裁定写法消失仍报
        self.assertNotIn(
            "ruling_regress",
            audit_risk_flags("别的说法", "旧误说法", "人読語を使う", ruling_anchors=rules),
        )
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("正解说法", "旧误说法", "人読語を使う", ruling_anchors=rules),
        )
        # 塔罗牌语境例外跳过
        self.assertNotIn(
            "ruling_regress",
            audit_risk_flags("タロット", "抽到魔术师牌", "タロットの魔術師", ruling_anchors=rules),
        )
        # 单字锚点仅在对话行检测
        self.assertNotIn(
            "ruling_regress",
            audit_risk_flags("那是力。", "那是力量。", "それは力だ。", ruling_anchors=rules),
        )
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("「那是力。」", "「那是力量。」", "「それは力だ。」", ruling_anchors=rules),
        )

    def test_ruling_regress_uses_stripped_markup_base_and_flags_are_deduplicated(self):
        rules = [{
            "anchor": "大体", "accepted": ["说起来"], "rejected": ["大概"],
            "human_only": False, "single_char": False, "exception": None,
        }]
        # old 的注音若不剥离不会污染基文；new 紧缩去空白匹配受控词
        flags = audit_risk_flags(
            "「说 起 来」",
            "「大概」和服 裤裙 和服裤裙",
            "「大体」",
            old_markup="<p>「<ruby>说<rt>x</rt></ruby>起来」</p>",
            new_markup="<p>「大概」和服裤裙和服裤裙</p>",
            ruling_anchors=rules,
        )
        self.assertEqual(flags.count("controlled_term"), 1)
        self.assertEqual(flags.count("ruling_regress"), 1)

    def test_ruling_regress_matches_fullwidth_japanese_with_halfwidth_anchor(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rulings.md"
            path.write_text(
                "## 5. 术语\n\n"
                "| 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| `TPO` | TPO | 时间地点场合 | — |  | 是 |\n",
                encoding="utf-8",
            )
            rules = load_ruling_anchor_rules(str(path))
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("顾及TPO。", "顾及时间地点场合。", "ＴＰＯを弁える。",
                             ruling_anchors=rules),
        )
        self.assertIn(
            "ruling_regress",
            audit_risk_flags("顾及场合。", "顾及时间地点场合。", "ＴＰＯを弁える。",
                             ruling_anchors=rules),
        )


class RulingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_ruling_anchor_rules(str(TOOLS.parent / "docs" / "translation-name-rulings.md"))

    def regressions(self, jp, old, new):
        details = audit_risk_details(old, new, jp, ruling_anchors=self.rules)
        return [item["desc"] for item in details if item["flag"] == "ruling_regress"]

    def test_literal_anchor_accepts_both_widths(self):
        rule = dict(anchor="ＡＢ", accepted=["旧译"], single_char=False, exception=None)
        for anchor in ("ＡＢ", "AB"):
            with self.subTest(anchor=anchor):
                hit, = matching_rulings("ＡＢ和AB", "旧译旧译", "旧译", [dict(rule, anchor=anchor)])
                self.assertEqual(hit[1:], (2, 2, 1))

    def test_character_template_matches_slot_and_optional_pause(self):
        for jp, old, new in (
            ("「この私に、命令形はない」", "「我没有命令式。」", "「我没有命令形。」"),
            ("『この私に否定形はない』", "『我没有否定式。』", "『我没有命令式。』"),
            ("この私に疑問形はない。", "我没有疑问式。", "我可不接受疑问句。"),
        ):
            with self.subTest(jp=jp):
                hit, = self.regressions(jp, old, new)
                self.assertIn("前方之风", hit)
                self.assertIn("我没有××式", hit)
                self.assertRegex(hit, r"§6 L\d+")
        self.assertFalse(self.regressions("命令形はない", "我没有命令式。", "没有命令形。"))
        self.assertFalse(self.regressions("この私に否定形はない", "我没有否定式。", "「我没有否定式！」"))

    def test_fixed_line_suffix_is_not_a_punctuation_variant(self):
        jp = "「とうま、これからどうするの？」"
        old = "「当麻，接下来怎么办？」"
        hit, = self.regressions(jp, old, "「当麻，接下来怎么办啊？」")
        self.assertIn("茵蒂克丝", hit)
        self.assertIn("当麻，接下来怎么办？", hit)
        self.assertIn("§7", hit)
        self.assertTrue(self.regressions(jp, old, "「喂，当麻，接下来怎么办？」"))
        self.assertFalse(self.regressions(jp, old, "『当麻，接下来怎么办？？』"))
        self.assertFalse(self.regressions(
            "「まずは、その幻想をぶち殺す！」", "「那我就先杀了这个幻想！」", "「那我就先杀了这个幻想！！」"))
        self.assertFalse(self.regressions(
            "「オレンジには、お気をつけて」", "「要小心『橙子』」", "「要小心橙子。」"))

    def test_fixed_long_line_and_nested_anchors(self):
        jp = "『本当にすまねえ、急いでいたんだ。どこにも怪我とかないか。じゃあな！』"
        old = "『真的很抱歉，我在赶时间。应该没有哪里受伤吧。那我走啦！』"
        hit, = self.regressions(jp, old, old.replace("我在赶时间", "我现在有急事"))
        self.assertIn("上条当麻", hit)
        jp = "「己ハただ、周囲ヘ奉仕ヲするためニ☆」"
        old = "「我只是，为了奉献给周围的人☆」"
        hit, = self.regressions(jp, old, "「我只是，为了奉献于世间☆」")
        self.assertIn("己ハただ", hit)
        # 长句原本已有异译，内层已定措辞仍需保护。
        hit, = self.regressions(jp, "为了奉献给周围的人。", "为了奉献给周遭的人。")
        self.assertIn("周囲ヘ奉仕", hit)
        self.assertNotIn("己ハただ", hit)

    def test_one_of_two_catchphrases_dropped(self):
        old = "「可别啦。可别啦」"
        new = "「可别啦。别这么做」"
        hit, = self.regressions("「やめてよね。やめてよね」", old, new)
        self.assertIn("由 2 处减至 1 处", hit)
        self.assertFalse(self.regressions("「やめてよね」", old, new))
        self.assertFalse(self.regressions("「やめてよね。やめてよね」", new, old))

    def test_speech_symbols_endings_and_personal_pronouns(self):
        for jp, old, new, expected in (
            ("「やってい〼」", "「我在<ruby>〼<rt>做</rt></ruby>」", "「我在做」", "〼"),
            ("「やってい〼」", "「我在<ruby>〼<rt>做</rt></ruby>」", "「我在〼」", "注音"),
            ("「◎と△」", "「◎和△」", "「◎和◎」", "△"),
            ("「そうだにゃー」", "「没错喵」", "「没错呀」", "喵"),
            ("「わらわである」", "「是我」", "「是妾身」", "裁定：我"),
            ("「自分が」", "「在下」", "「我」", "在下"),
        ):
            with self.subTest(jp=jp):
                hit, = self.regressions(jp, old, new)
                self.assertIn(expected, hit)
        self.assertFalse(self.regressions("面積は二×三", "面积是二×三", "面积是二乘三"))
        self.assertFalse(self.regressions("「ですの」", "「是呀」", "「是啊」"))
        self.assertFalse(self.regressions("「少女達」", "「我们」", "「咱们」"))
        self.assertFalse(self.regressions("「上条さん」", "「上条同学」", "「上条同学我」"))

    def test_flags_can_retain_the_same_diagnostic_details(self):
        old, new, jp = "「可别啦，喵」", "「别呀，呀」", "「やめてよね、にゃー」"
        prior = {"flag": "prior", "desc": "already present"}
        details = [prior]
        flags = audit_risk_flags(old, new, jp, ruling_anchors=self.rules, details_out=details)
        self.assertEqual(flags.count("ruling_regress"), 1)
        self.assertEqual(details, [prior, *audit_risk_details(old, new, jp, ruling_anchors=self.rules)])
        self.assertEqual(sum(d["flag"] == "ruling_regress" for d in details), 2)


if __name__ == "__main__":
    unittest.main()
