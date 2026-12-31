"""Check draft planning separately from the Lead-approved frozen plan."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_proofread_packets import Fixture
import proofread_packets as packets
import proofread_results as results
from proofread_planning import suggest_plan


class PlanningTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.f = Fixture(self.base, [
            Fixture.row(diff_lines="2"), Fixture.row(line="4", new="新乙", diff_lines="2"),
            Fixture.row(file="S1_01-02_Title.xhtml", diff_lines="2"),
        ])
        self.f.init()
        self.root = self.f.root
        self.bases = dict(jp_base=self.f.jp, cn_base=self.f.cn)

    def test_plan_is_editable_and_published_views_use_final_assignment(self):
        first = suggest_plan(self.root, **self.bases, max_files=1)
        self.assertFalse((self.root / "plan.json").exists())
        self.assertEqual([len(p["item_ids"]) for p in first["slices"]], [2, 1])
        self.assertEqual(first["workload"]["files"][0]["intervals"], [[3, 4]])
        self.assertEqual(first["workload"]["patterns"][0]["count"], 2)
        plan = suggest_plan(self.root, **self.bases, apply=True)
        self.assertEqual(len(plan["slices"]), 1)
        self.assertFalse((self.root / "session.json").exists())
        first["slices"][0].update(reason="完整对话", agent="A")
        approved = self.f.plan(first["slices"])
        session = packets.prepare_session(self.root, **self.bases, plan_path=approved,
                                          write_plan=True, apply=True)
        self.assertEqual(len(session["slices"]), 2)
        self.assertIn("完整对话", (self.root / "slices/plan.md").read_text(encoding="utf-8"))
        for part in session["slices"]:
            path = self.root / "slices/ids" / (part["slice_id"] + ".txt")
            self.assertEqual(path.read_text(encoding="utf-8").splitlines(), part["item_ids"])
        with self.assertRaisesRegex(ValueError, "冻结"):
            suggest_plan(self.root, **self.bases)

    def test_budget_and_collision_block_without_partial_freeze(self):
        for option in ("max_input_chars", "max_packet_chars"):
            with self.subTest(option=option), self.assertRaisesRegex(ValueError, "预算"):
                suggest_plan(self.root, **self.bases, **{option: 1})
        plan = suggest_plan(self.root, **self.bases, apply=True)
        old = self.root / "slices/plan.md"
        old.parent.mkdir()
        old.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "禁止覆盖"):
            packets.prepare_session(self.root, **self.bases, plan_path=plan["output"],
                                    write_plan=True, apply=True)
        self.assertFalse((self.root / "session.json").exists())
        self.assertEqual(old.read_bytes(), b"keep")

    def test_measured_diff_is_never_guessed_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp))
            f.init()
            plan = suggest_plan(f.root, jp_base=f.jp, cn_base=f.cn)
            self.assertIsNone(plan["slices"][0]["diff_lines"])

    def test_missing_size_does_not_erase_known_diff_when_planning(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp), [Fixture.row(diff_lines=x) for x in ("200", "", "250")])
            f.init()
            plan = suggest_plan(f.root, jp_base=f.jp, cn_base=f.cn)
            self.assertEqual([p["diff_lines"] for p in plan["slices"]], [None, 250])

    def test_summary_counts_failed_slices_and_retains_only_valid_evidence(self):
        self.f.rows[0]["flags"] = "ruling_regress,echo_change,speech_regress"
        self.f.rows[1]["flags"] = "speech_regress"
        self.f.rows[2]["flags"] = "echo_change,speech_regress"
        self.f.write_changes()
        plan = suggest_plan(self.root, **self.bases, max_files=1, apply=True)
        packets.prepare_session(self.root, **self.bases, plan_path=plan["output"], apply=True)
        sid = plan["slices"][0]["slice_id"]
        decision = dict(decision="确认误改", proposed_cn="修正译文", reason="日文 | 对照", original_fix=None)
        draft = self.root / "draft.json"
        draft.write_text(json.dumps({"items": [dict(decision, item_id="C000001"),
                                               dict(decision, item_id="C000002")],
                                     "discoveries": []}), encoding="utf-8")
        results.assemble_result(self.root, sid, draft, apply=True)
        selection = self.root / "selection.json"
        selection.write_text(json.dumps({sid: f"slices/{sid}.a1.json"}), encoding="utf-8")
        document = []
        with mock.patch.object(results, "load_review", wraps=results.load_review) as load:
            report = results.coverage_summary(self.root, selection, report_draft=document)
        self.assertEqual(load.call_count, 1)
        self.assertEqual(report["counts"]["U"], 1)
        self.assertEqual(report["counts"]["R"], 2)
        self.assertIn("日文 &#124; 对照", document[0])
        self.assertIn("[ruling_regress] 确认误改（1）　C000001", document[0])
        self.assertIn("[echo_change] 确认误改（1）　C000001", document[0])
        self.assertIn("[echo_change] 未覆盖（1）　C000003", document[0])
        self.assertIn("[speech_regress] 确认误改（2）　C000001、C000002", document[0])
        self.assertIn("[speech_regress] 未覆盖（1）　C000003", document[0])
        self.assertIn("C000003", document[0])
        self.assertIn("未完成", document[0])
        self.assertNotIn("已提交", document[0])

    def test_many_slices_are_verified_once_and_drift_is_rechecked_next_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp), [Fixture.row(file=f"S1_01-{i:02d}_Title.xhtml") for i in range(1, 9)])
            f.init()
            plan = suggest_plan(f.root, jp_base=f.jp, cn_base=f.cn, max_files=1, apply=True)
            packets.prepare_session(f.root, jp_base=f.jp, cn_base=f.cn, plan_path=plan["output"], apply=True)
            selected = {}
            for slice_ in plan["slices"]:
                sid = slice_["slice_id"]
                draft = {"items": [dict(item_id=slice_["item_ids"][0], decision="保留新译",
                                        proposed_cn=None, original_fix=None, reason="原文不幸对应新译")],
                         "discoveries": []}
                path = f.root / f"{sid}.json"
                path.write_text(json.dumps(draft), encoding="utf-8")
                results.assemble_result(f.root, sid, path, apply=True)
                selected[sid] = f"slices/{sid}.a1.json"
            selection = f.root / "selection.json"
            selection.write_text(json.dumps(selected), encoding="utf-8")
            with mock.patch.object(packets, "_read_json", wraps=packets._read_json) as reads:
                report = results.coverage_summary(f.root, selection)
            self.assertEqual(len(selected), 8)
            self.assertEqual(report["counts"]["K"], 8)
            self.assertEqual(sum(c.args[0].parent.name == "packets" for c in reads.call_args_list), 8)
            next(f.jp.iterdir()).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "变化"):
                results.coverage_summary(f.root, selection)

    def test_risk_pool_splits_flagged_items_before_regular_slices(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Fixture(Path(tmp), [
                Fixture.row(line="3", new="新甲", flags=""),
                Fixture.row(line="4", new="新乙", flags="ruling_regress"),
            ])
            f.init()
            plain = suggest_plan(f.root, jp_base=f.jp, cn_base=f.cn)
            self.assertEqual([s["slice_id"] for s in plain["slices"]], ["S1_01-s0001"])
            self.assertEqual(plain["slices"][0]["risk_count"], 1)
            self.assertEqual(plain["slices"][0]["flags"], {"ruling_regress": 1})

            pooled = suggest_plan(f.root, jp_base=f.jp, cn_base=f.cn, risk_pool=True)
            self.assertEqual([s["slice_id"] for s in pooled["slices"]], ["risk-S1_01-s0001", "S1_01-s0002"])
            self.assertEqual(pooled["slices"][0]["item_ids"], ["C000002"])
            self.assertEqual(pooled["slices"][0]["risk_count"], 1)
            self.assertEqual(pooled["slices"][1]["item_ids"], ["C000001"])
            self.assertEqual(pooled["slices"][1]["risk_count"], 0)


if __name__ == "__main__":
    unittest.main()
