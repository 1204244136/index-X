"""Exercise echo detection through the shared frozen review and result path."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "tests"))

from check_echo import main as echo_main
from proofread_echo import KINDS, candidate_rows, initialize_echo_manifest
from proofread_packets import (
    load_manifest, load_session, prepare_session, read_packet, render_packet, source_context,
)
from proofread_results import assemble_result, coverage_summary, validate_data, validate_result
from test_check_echo import build_fixture


class EchoReviewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.cn, self.jp = build_fixture(self.base)
        self.root, self.out = self.base / "review", self.base / "detect"
        self.candidates = self.out / "candidates.json"
        self.first_jp = next(self.jp.rglob("*.xhtml"))
        self.first_cn = next(self.cn.rglob("*.xhtml"))

    @staticmethod
    def save(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def detect(self, *extra, work="S1_01", status=0):
        args = ["--book", work, "--root", str(self.cn), "--jp-root", str(self.jp),
                "--out", str(self.out), "--candidates", str(self.candidates), *extra]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(echo_main(args), status)
        if self.candidates.exists():
            return json.loads(self.candidates.read_text(encoding="utf-8"))

    def freeze(self, **kwargs):
        result = initialize_echo_manifest(self.root, self.candidates, apply=True)
        ids = [row["item_id"] for row in load_manifest(self.root)]
        self.assertEqual(result["stats"]["total"], len(ids))
        plan = self.root / "plan.json"
        self.save(plan, {"slices": [{"slice_id": "echo-01", "item_ids": ids}] if ids else []})
        return prepare_session(self.root, jp_base=self.jp, cn_base=self.cn,
                               plan_path=plan, apply=True, **kwargs)

    def assemble(self, decision="保留新译"):
        path = self.root / "draft.json"
        self.save(path, {"items": [
            dict(item_id=row["item_id"], decision=decision, proposed_cn=None,
                 reason="缺少引述的出处" if decision == "待人工" else "核对各端后确认是同一引述",
                 original_fix=None) for row in load_manifest(self.root)], "discoveries": []})
        return assemble_result(self.root, "echo-01", path, apply=True)

    def test_right_wrapped_chapter_supplies_unchanged_evidence_lines(self):
        self.cn, self.jp = build_fixture(self.base, "S1_05")
        for directory, name, tail in (
            (self.cn, "S1_05-03_Chapter2.xhtml",
             '<div class="right"><p class="in0">结束</p>\n</div></body></html>'),
            (self.jp, "S1_05-03.xhtml", '<p class="align-end">終了</p>\n</body></html>'),
        ):
            original = next(directory.rglob("S1_05-01*.xhtml"))
            path = original.rename(original.with_name(name))
            path.write_text(path.read_text(encoding="utf-8") + tail, encoding="utf-8")
        self.detect(work="S1_05")
        self.freeze()
        evidence = read_packet(self.root, "echo-01")["items"][0]["evidence"]
        self.assertEqual([r["line"] for r in evidence], [1, 3, 5])

    def test_group_evidence_and_independent_counts(self):
        data = self.detect()
        self.assertIn("片段多译", (self.out / "summary.md").read_text(encoding="utf-8"))
        self.assertTrue((self.out / "S1_01-呼应候选.md").exists())
        preview = initialize_echo_manifest(self.root, self.candidates)
        self.assertFalse(self.root.exists())
        self.assertEqual(preview["coverage"]["paired_rows"], 5)
        session = self.freeze()
        self.assertEqual(session["kind"], "E")
        self.assertTrue(initialize_echo_manifest(self.root, self.candidates, apply=True)["reused"])
        self.assertFalse((self.root / "changes.tsv").exists())
        packet = read_packet(self.root, "echo-01")
        group = packet["items"][0]
        self.assertEqual(group["item_id"], "E000001")
        self.assertEqual(group["flags"], ["frag"])
        self.assertEqual([r["line"] for r in group["evidence"]], [1, 3, 5])
        self.assertEqual([r["line"] for r in group["context"]], [2, 4])
        self.assertIn("片段多译", render_packet(packet))
        result = self.assemble()
        first = result["items"][0]
        self.assertEqual(len(first["jp_location"].split(";")), 3)
        self.assertEqual(validate_result(self.root, self.root / "slices/echo-01.a1.json"), [])
        selection = self.root / "selection.json"
        self.save(selection, {"echo-01": "slices/echo-01.a1.json"})
        summary = coverage_summary(self.root, selection)
        self.assertEqual(summary["counts"]["K"], len(data["candidates"]))
        self.assertEqual(summary["counts"]["S"], 0)
        first["jp_location"] = first["jp_location"].split(";")[0]
        first["jp_quote"] = first["jp_quote"].splitlines()[0]
        self.assertTrue(any("全部端点" in x["message"] for x in validate_data(self.root, result)))

    def cross_book(self):
        build_fixture(self.base, "S1_02")
        cn = next(self.cn.rglob("S1_02-*.xhtml"))
        jp = next(self.jp.rglob("S1_02-*.xhtml"))
        cn.write_text("<p>『报上魔法名之前我想先救下她。』</p>\n", encoding="utf-8")
        jp.write_text("<p>『魔法名を名乗る前に彼女を保護したいのですが』</p>\n", encoding="utf-8")
        self.first_cn.write_text("<p>前行</p>\n<p>「在报上魔法名之前，我想保护她。」</p>\n", encoding="utf-8")
        self.first_jp.write_text("<p>前行</p>\n<p>「魔法名を名乗る前に彼女を保護したいのですが」</p>\n",
                                 encoding="utf-8")
        return self.detect("--cross-books", "S1_01,S1_99", work="S1_02")

    def test_cross_book_keeps_both_sources_and_context(self):
        data = self.cross_book()
        self.assertEqual(data["coverage"]["prior_works"]["S1_99"]["paired_rows"], 0)
        self.assertIn("跨卷", data["candidates"][0]["basis"])
        with self.assertRaisesRegex(ValueError, "2 文件"):
            self.freeze(max_files=1)
        session = self.freeze()
        self.assertEqual(len(session["source_files"]), 4)
        self.assertEqual(session["slices"][0]["diff_lines"], 2)
        item = read_packet(self.root, "echo-01")["items"][0]
        self.assertEqual([(r["seq"], r["line"]) for r in item["evidence"]],
                         [("S1_02-01", 1), ("S1_01-01", 2)])
        self.assertIn("保护她", item["evidence"][1]["cn"])
        window = source_context(self.root, "echo-01", item["item_id"], endpoint=2)
        self.assertEqual(window["context"][0]["plain"], "前行")
        self.assertEqual(validate_data(self.root, self.assemble()), [])
        self.first_cn.write_text("<p>来源变化。</p>\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "源文件已变化"):
            read_packet(self.root, "echo-01")

    def unresolved_quote(self):
        self.first_cn.write_text(
            "<p>「连一道伤痕都不会有。」</p>\n<p>「我说啊，还说什么『不会留下伤痕』，哪有这种笨蛋。」</p>\n",
            encoding="utf-8")
        self.first_jp.write_text(
            "<p>「疵一つ残りはしない。」</p>\n<p>「あのな。傷なんてつかないんだよって、馬鹿いるか」</p>\n",
            encoding="utf-8")
        return self.detect("--include-marker-quotes")

    def test_unlocated_quote_cannot_be_claimed_as_checked(self):
        self.unresolved_quote()
        self.assertEqual(initialize_echo_manifest(self.root, self.candidates)["unresolved"], ["E000001"])
        self.freeze()
        with self.assertRaisesRegex(ValueError, "出处未定位"):
            self.assemble()
        self.assertEqual(validate_data(self.root, self.assemble("待人工")), [])

    def test_lead_can_add_an_explicit_endpoint_before_initialization(self):
        data = self.unresolved_quote()
        data["candidates"][0]["additional_endpoints"] = [{"file": self.first_cn.name, "line": 1}]
        self.save(self.candidates, data)
        self.freeze()
        item = read_packet(self.root, "echo-01")["items"][0]
        self.assertFalse(item["unresolved"])
        self.assertEqual(len(item["evidence"]), 2)
        self.assertIn("疵一つ", item["evidence"][1]["plain"])
        self.assertEqual(validate_data(self.root, self.assemble()), [])

    def test_rejects_duplicate_endpoints_and_reference_drift(self):
        data = self.cross_book()
        ends = data["candidates"][0]["endpoints"]
        ends.append(ends[0])
        self.save(self.candidates, data)
        with self.assertRaisesRegex(ValueError, "端点重复"):
            initialize_echo_manifest(self.root, self.candidates, apply=True)
        ends.pop()
        self.save(self.candidates, data)
        self.first_jp.write_text(self.first_jp.read_text(encoding="utf-8").replace("前行", "別行"),
                                 encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "检出后源文件已变化"):
            self.freeze()
        self.assertFalse((self.root / "session.json").exists())

    def test_independent_root_immutable_input_and_non_overwriting_export(self):
        self.detect()
        self.detect(status=2)
        initialize_echo_manifest(self.root, self.candidates, apply=True)
        (self.root / "candidates.json").write_text("{}", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "候选输入已变化"):
            load_manifest(self.root)
        (self.root / "changes.tsv").touch()
        with self.assertRaisesRegex(ValueError, "独立报告目录"):
            initialize_echo_manifest(self.root, self.candidates)

    def test_zero_pairing_is_distinct_from_zero_candidates(self):
        data = self.detect(work="S1_99", status=2)
        self.assertEqual(data["coverage"]["skipped_works"], ["S1_99"])
        with self.assertRaisesRegex(ValueError, "零覆盖"):
            initialize_echo_manifest(self.root, self.candidates)
        self.candidates = self.root / "candidates.json"
        self.first_cn.write_text("<p>只有一行。</p>\n", encoding="utf-8")
        self.first_jp.write_text("<p>一行だけ。</p>\n", encoding="utf-8")
        self.detect("--book", "S1_99")
        session = self.freeze()
        self.assertEqual(session["slices"], [])
        self.assertEqual(session["echo_coverage"]["skipped_works"], ["S1_99"])
        self.assertEqual(len(session["source_files"]), 2)
        self.first_cn.write_text("<p>新内容。</p>\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "源文件已变化"):
            load_session(self.root)

    def test_prior_without_a_hit_is_still_part_of_the_search_snapshot(self):
        build_fixture(self.base, "S1_02")
        self.first_cn.write_text("<p>不含候选。</p>\n", encoding="utf-8")
        self.first_jp.write_text("<p>違う内容。</p>\n", encoding="utf-8")
        self.detect("--cross-books", "S1_01", work="S1_02")
        self.first_cn.write_text("<p>检索后发生了变化。</p>\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "检出后源文件已变化"):
            self.freeze()

    def test_candidate_export_does_not_write_into_sources_or_mix_with_convention(self):
        self.candidates = self.jp / "new" / "candidates.json"
        self.detect(status=2)
        self.assertFalse(self.candidates.exists())
        self.candidates = self.out / "candidates.json"
        self.detect("--convention", "原文", status=2)
        self.assertFalse(self.candidates.exists())

    def test_all_detectors_keep_markdown_group_granularity(self):
        rows = [dict(file=self.first_cn.name, line=i, jp=f"原{i}", cn=f"译{i}") for i in range(1, 11)]
        pair = dict(left=rows[0], right=rows[1])
        report = {
            "frag": [("片段", rows, "语体")], "pairs": [(rows[0], rows[1], 0.9)],
            "quotes": [dict(src=rows[0], kind="引述助词", quote="原1", hits=[])],
            "short": [dict(pair, kind="量词", ratio=0.8)],
            "term": [dict(term="术语", lines=set(range(10)), variants=[dict(cn="甲"), dict(cn="乙")])],
            "pattern": [dict(pair, span="原", relation="同形", evidence="对应")],
            "clause": [dict(pair, display="子句")],
        }
        result = candidate_rows(rows, report)
        self.assertEqual(tuple(item["kind"] for item in result), KINDS)
        self.assertEqual([len(item["endpoints"]) for item in result], [10, 2, 1, 2, 10, 2, 2])


if __name__ == "__main__":
    unittest.main()
