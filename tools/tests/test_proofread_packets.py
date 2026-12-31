from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

import proofread_packets as packets


class Fixture:
    def __init__(self, base: Path, rows: list[dict] | None = None):
        self.root = base / "review-run"
        self.cn = base / "cn-source"
        self.jp = base / "jp-source"
        self.root.mkdir(parents=True)
        self.cn.mkdir()
        self.jp.mkdir()
        self.rows = rows or [self.row()]
        for row in self.rows:
            header = packets.header_of(row["file"])
            cn = self.cn / row["file"]
            jp = self.jp / (header + ".xhtml")
            if not cn.exists():
                cn.write_text("<html>\n<body>\n<p>新甲</p>\n<p>新乙</p>\n</body>\n</html>\n", encoding="utf-8")
            if not jp.exists():
                jp.write_text("<html>\n<body>\n<p><ruby>不幸<rt>ふこう</rt></ruby>だ。</p>\n"
                              "<p>次の文。</p>\n</body>\n</html>\n", encoding="utf-8")
        self.write_changes()

    @staticmethod
    def row(**values) -> dict:
        return dict({"commit": "worktree", "work": "S1_01", "file": "S1_01-01_Chapter.xhtml",
                     "line": "3", "old": "旧甲", "new": "新甲", "grade": "local",
                     "flags": "ruby,risk"}, **values)

    def write_changes(self):
        with (self.root / "changes.tsv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.rows[0]), delimiter="\t", lineterminator="\n")
            writer.writeheader()
            writer.writerows(self.rows)

    def init(self):
        return packets.initialize_manifest(self.root, apply=True)

    def plan(self, slices: list[dict] | None = None) -> Path:
        self.plan_path = self.root / "plan.json"
        slices = slices if slices is not None else [{"slice_id": "s01",
            "item_ids": [f"C{i:06d}" for i, row in enumerate(self.rows, 1) if row["grade"] != "spec"],
            "diff_lines": len(self.rows) * 2}]
        self.plan_path.write_text(json.dumps({"slices": slices}), encoding="utf-8")
        return self.plan_path

    def prepare(self, **kwargs):
        return packets.prepare_session(self.root, jp_base=self.jp, cn_base=self.cn,
                                       plan_path=self.plan_path, **kwargs)

    def freeze(self):
        self.init()
        self.plan()
        self.prepare(apply=True)
        return self

    def reseal_session(self, session: dict):
        data = (json.dumps(session, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        (self.root / "session.json").write_bytes(data)
        (self.root / "session.sha256").write_text(hashlib.sha256(data).hexdigest() + "\n", encoding="ascii")


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="proofread-packets-")
        self.base = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def fixture(self, rows=None, name="case"):
        base = self.base / name
        base.mkdir()
        return Fixture(base, rows)

    def test_init_preview_and_stable_quoted_tsv(self):
        f = self.fixture([Fixture.row(old='旧文\t"引号"\n第二行')])
        result = packets.initialize_manifest(f.root)
        self.assertFalse(result["applied"])
        self.assertFalse((f.root / "manifest.tsv").exists())
        f.init()
        manifest = packets.load_manifest(f.root)
        self.assertEqual(manifest[0]["item_id"], "C000001")
        self.assertEqual(manifest[0]["old"], f.rows[0]["old"])
        before = (f.root / "manifest.tsv").read_bytes()
        self.assertTrue(f.init()["reused"])
        self.assertEqual((f.root / "manifest.tsv").read_bytes(), before)

    def test_manifest_preserves_explicit_reclassification(self):
        f = self.fixture()
        f.init()
        path = f.root / "manifest.tsv"
        text = path.read_text(encoding="utf-8").replace("local\tlocal", "local\tspec")
        path.write_text(text, encoding="utf-8")
        self.assertEqual(f.init()["stats"]["grades"], {"spec": 1})
        f.plan([])
        session = f.prepare(apply=True)
        self.assertEqual(session["spec_ids"], ["C000001"])
        self.assertEqual(packets.load_session(f.root)["slices"], [])

    def test_prepare_preview_has_no_outputs_then_freezes_minimal_two_tracks(self):
        f = self.fixture()
        f.init()
        f.plan()
        session = f.prepare()
        self.assertFalse(session["applied"])
        self.assertFalse((f.root / "session.json").exists())
        self.assertFalse((f.root / "slices/packets").exists())
        f.prepare(apply=True)
        item = packets.load_packet(f.root, "s01")["items"][0]
        self.assertEqual(item["evidence"][0]["plain"], "不幸だ。")
        self.assertEqual(item["evidence"][0]["markup"], "|不幸[ふこう]だ。")
        self.assertEqual([row["line"] for row in item["context"]], [2, 4])
        self.assertEqual(item["context"][1]["cn"], "新乙")
        self.assertTrue((f.root / "session.sha256").is_file())
        self.assertEqual(len(packets.load_session(f.root)["source_files"]), 2)

    def test_no_overwrite_and_no_partial_write(self):
        f = self.fixture().freeze()
        before = (f.root / "session.json").read_bytes()
        with self.assertRaisesRegex(ValueError, "禁止覆盖"):
            f.prepare(apply=True)
        self.assertEqual((f.root / "session.json").read_bytes(), before)

    def test_shared_lines_expand_only_in_the_owning_windows(self):
        f = self.fixture([Fixture.row(), Fixture.row(line="4", new="新乙")])
        f.init()
        f.plan()
        expanded = packets.build_review_items(f.root, cn_base=f.cn, jp_base=f.jp)
        info = f.prepare(apply=True)["slices"][0]
        path = f.root / info["packet"]
        compact = json.loads(path.read_bytes())
        self.assertEqual(compact["schema_version"], 2)
        self.assertEqual(len(compact["rows"]), 4)
        left, right = compact["items"]
        self.assertEqual(left["context"][1]["ref"], right["evidence"][0])
        review = packets.load_review(f.root)
        self.assertEqual(review.session["kind"], "C")
        self.assertEqual(review.manifest, expanded.manifest)
        self.assertEqual(review.packet("s01")["items"], list(expanded.items.values()))
        self.assertNotIn("rows", review.packet("s01"))
        single = packets.read_packet(f.root, "s01", item_ids=["C000001"])
        self.assertEqual([row["line"] for row in single["items"][0]["context"]], [2, 4])
        self.assertNotIn("rows", single)
        self.assertNotIn("cn", review.packet("s01")["items"][1]["evidence"][0])
        with self.assertRaisesRegex(ValueError, "未知 slice_id"):
            review.packet("no-such-slice")

    def test_resealed_invalid_pool_references_do_not_resolve(self):
        for i, ref in enumerate((-1, True, 100, {"ref": 0, "line": 99}, 0)):
            with self.subTest(ref=ref):
                f = self.fixture(name=f"invalid-ref-{i}").freeze()
                session = packets.load_session(f.root)
                part = session["slices"][0]
                path = f.root / part["packet"]
                raw = json.loads(path.read_bytes())
                raw["items"][0]["context"][0] = ref
                path.write_bytes(json.dumps(raw).encode())
                part["sha256"] = packets.sha256_file(path)
                f.reseal_session(session)
                with self.assertRaisesRegex(ValueError, "冻结 packet"):
                    packets.load_review(f.root)

    def test_legacy_expanded_packets_still_verify_before_use(self):
        f = self.fixture().freeze()
        review = packets.load_review(f.root)
        session, packet = review.session, review.packet("s01")
        session["schema_version"] = packet["schema_version"] = 1
        for key in ("kind", "max_packet_chars", "reading_page_size"):
            session.pop(key)
        part = session["slices"][0]
        path = f.root / part["packet"]
        data = json.dumps(packet, ensure_ascii=False, indent=2) + "\n"
        path.write_bytes(data.encode("utf-8"))
        part.pop("packet_chars")
        part.update(input_chars=len(data), sha256=packets.sha256_file(path))
        f.reseal_session(session)
        self.assertEqual(packets.load_packet(f.root, "s01"), packet)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "已变化"):
            packets.load_review(f.root)

    def test_each_command_loads_every_packet_once_and_checks_other_slices(self):
        f = self.fixture([Fixture.row(), Fixture.row(line="4", new="新乙")])
        f.init()
        f.plan([{"slice_id": "s01", "item_ids": ["C000001"]},
                {"slice_id": "s02", "item_ids": ["C000002"]}])
        f.prepare(apply=True)
        for run in (lambda: packets.read_packet(f.root, "s01"),
                    lambda: packets.source_context(f.root, "s01", "C000001")):
            with mock.patch.object(packets, "_read_json", wraps=packets._read_json) as read_json, \
                    mock.patch.object(packets, "_changes", wraps=packets._changes) as changes:
                run()
                self.assertCountEqual([call.args[0].name for call in read_json.call_args_list],
                                      ["session.json", "s01.json", "s02.json"])
                self.assertEqual(changes.call_count, 1)
        other = f.root / "slices/packets/s02.json"
        other.write_bytes(other.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "已变化"):
            packets.read_packet(f.root, "s01")

    def test_separate_render_and_packet_budgets_use_the_same_planning_inputs(self):
        f = self.fixture([Fixture.row() for _ in range(31)])
        f.init()
        f.plan()
        expanded = packets.build_review_items(f.root, jp_base=f.jp, cn_base=f.cn)
        items = list(expanded.items.values())
        chars = packets.reading_chars(f.root.name, "s01", items)
        stored = packets.packet_chars(f.root.name, "s01", items)
        self.assertNotEqual(stored, chars)
        with self.assertRaisesRegex(ValueError, "取证包.*超过预算"):
            f.prepare(max_packet_chars=stored - 1, apply=True)
        with self.assertRaisesRegex(ValueError, "输入.*超过预算"):
            f.prepare(max_input_chars=chars - 1, apply=True)
        with self.assertRaisesRegex(ValueError, "max_packet_chars"):
            f.prepare(max_packet_chars=True)
        self.assertFalse((f.root / "session.json").exists())
        part = f.prepare(max_input_chars=chars, max_packet_chars=stored, apply=True)["slices"][0]
        self.assertEqual(part["packet_chars"], len((f.root / part["packet"]).read_text(encoding="utf-8")))
        rendered = [packets.render_packet(packets.read_packet(f.root, "s01", page=p, page_size=30))
                    for p in (1, 2)]
        self.assertEqual(part["input_chars"], sum(map(len, rendered)))
        self.assertEqual(part["input_chars"], chars)

    def test_measured_diff_is_summed_and_cannot_be_overridden(self):
        f = self.fixture([Fixture.row(diff_lines="3"), Fixture.row(line="4", new="新乙", diff_lines="5")])
        f.init()
        f.plan([{"slice_id": "s01", "item_ids": ["C000001", "C000002"]}])
        preview = f.prepare()
        self.assertTrue(preview["diff_budget_verified"])
        self.assertEqual(preview["slices"][0]["diff_lines"], 8)
        self.assertEqual(preview["warnings"], [])
        f.plan()
        with self.assertRaisesRegex(ValueError, "与实测合计 8 不符"):
            f.prepare(apply=True)
        self.assertFalse((f.root / "session.json").exists())
        f.plan([{"slice_id": "s01", "item_ids": ["C000001", "C000002"], "diff_lines": 8}])
        self.assertTrue(f.prepare(apply=True)["diff_budget_verified"])
        for value, message in (("401", "硬边界"), ("0", "正整数"), ("bad", "正整数")):
            f = self.fixture([Fixture.row(diff_lines=value)], name=f"bad-lines-{value}")
            f.init()
            f.plan([{"slice_id": "s01", "item_ids": ["C000001"]}])
            with self.subTest(diff_lines=value), self.assertRaisesRegex(ValueError, message):
                f.prepare()

    def test_mixed_diff_measurements_preserve_lower_bound_and_estimate(self):
        f = self.fixture([Fixture.row(diff_lines=n) for n in ("200", "", "100")])
        f.init()
        part = {"slice_id": "s01", "item_ids": ["C000001", "C000002", "C000003"]}
        f.plan([part])
        result = f.prepare()
        frozen = result["slices"][0]
        self.assertIsNone(frozen["diff_lines"])
        self.assertEqual(frozen["diff_lines_min"], 301)
        self.assertEqual(frozen["diff_lines_estimate"], 302)
        self.assertFalse(result["diff_budget_verified"])
        f.plan([dict(part, diff_lines=300)])
        with self.assertRaisesRegex(ValueError, "下界 301"):
            f.prepare(apply=True)
        f.plan([dict(part, diff_lines=301)])
        self.assertTrue(f.prepare()["diff_budget_verified"])
        f.rows[2]["diff_lines"] = "250"
        f.write_changes()
        for plan in (part, dict(part, diff_lines=4)):
            f.plan([plan])
            with self.subTest(plan=plan), self.assertRaisesRegex(ValueError, "硬边界.*451"):
                f.prepare(apply=True)
        self.assertFalse((f.root / "session.json").exists())

    def test_read_filter_page_and_render_do_not_modify_packets(self):
        f = self.fixture([Fixture.row(), Fixture.row(line="4", new="新乙", flags="other")]).freeze()
        packet_path = f.root / "slices/packets/s01.json"
        before = packet_path.read_bytes()
        data = packets.read_packet(f.root, "s01", page=2, page_size=1, context=0)
        self.assertEqual(data["items"][0]["item_id"], "C000002")
        self.assertEqual(data["items"][0]["context"], [])
        self.assertEqual(data["pages"], 2)
        data = packets.read_packet(f.root, "s01", flag="ruby")
        self.assertEqual(data["total"], 1)
        rendered = packets.render_packet(data)
        self.assertIn("底字: 不幸だ。", rendered)
        self.assertIn("注音: |不幸[ふこう]だ。", rendered)
        self.assertIn("CN: 新乙", rendered)
        self.assertEqual(packet_path.read_bytes(), before)

    def test_read_rejects_foreign_id_and_invalid_pagination(self):
        f = self.fixture().freeze()
        for kwargs in ({"item_ids": ["C999999"]}, {"page": 0}, {"page_size": True}, {"context": 2}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                packets.read_packet(f.root, "s01", **kwargs)

    def test_item_context_supplement_is_read_only_and_bounded(self):
        f = self.fixture().freeze()
        packet_path = f.root / "slices/packets/s01.json"
        before = packet_path.read_bytes()
        data = packets.source_context(f.root, "s01", "C000001", radius=2)
        self.assertEqual(data["item_id"], "C000001")
        self.assertEqual([row["line"] for row in data["context"]], [1, 2, 4, 5])
        self.assertEqual(set(data["source_files"]), {"jp:S1_01-01", "cn:S1_01-01"})
        self.assertEqual(data["evidence"][0]["plain"], "不幸だ。")
        self.assertEqual(packet_path.read_bytes(), before)
        self.assertFalse((f.root / "slices/context").exists())
        for kwargs in ({"radius": 0}, {"radius": 11}, {"radius": True}):
            with self.assertRaises(ValueError):
                packets.source_context(f.root, "s01", "C000001", **kwargs)
        with self.assertRaisesRegex(ValueError, "不属于本片"):
            packets.source_context(f.root, "s01", "C999999")
        for endpoint in (0, 2, True):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(ValueError, "endpoint"):
                packets.source_context(f.root, "s01", "C000001", endpoint=endpoint)

    def test_plan_requires_exact_unique_ownership(self):
        cases = [[], [{"slice_id": "s01", "item_ids": ["C000001", "C000001"]}],
                 [{"slice_id": "s01", "item_ids": ["C000002"]}],
                 [{"slice_id": "s01", "item_ids": ["C000001"]},
                  {"slice_id": "s02", "item_ids": ["C000001"]}],
                 [{"slice_id": "../escape", "item_ids": ["C000001"]}]]
        for index, plan in enumerate(cases):
            f = self.fixture(name=str(index))
            f.init()
            f.plan(plan)
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                f.prepare(apply=True)
            self.assertFalse((f.root / "session.json").exists())

    def test_id_text_plan_is_supported(self):
        f = self.fixture()
        f.init()
        target = f.root / "slices/ids/s01.txt"
        target.parent.mkdir(parents=True)
        target.write_text("# owned\nC000001\n", encoding="utf-8")
        result = packets.prepare_session(f.root, jp_base=f.jp, cn_base=f.cn)
        self.assertEqual(result["slices"][0]["item_ids"], ["C000001"])
        self.assertFalse(result["diff_budget_verified"])
        self.assertTrue(result["warnings"])

    def test_slice_ids_cannot_alias_on_case_insensitive_filesystems(self):
        f = self.fixture([Fixture.row(), Fixture.row(line="4", new="新乙")])
        f.init()
        f.plan([{"slice_id": "s01", "item_ids": ["C000001"]},
                {"slice_id": "S01", "item_ids": ["C000002"]}])
        with self.assertRaisesRegex(ValueError, "slice_id 无效或重复"):
            f.prepare(apply=True)
        self.assertFalse((f.root / "session.json").exists())

    def test_cn_actual_line_must_match_frozen_new_translation(self):
        f = self.fixture([Fixture.row(new="历史版本")])
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "新译与中文源实际行不符"):
            f.prepare(apply=True)
        self.assertFalse((f.root / "session.json").exists())

    def test_pair_alignment_and_line_range_are_enforced(self):
        f = self.fixture()
        f.init()
        f.plan()
        jp = next(f.jp.glob("*.xhtml"))
        jp.write_text(jp.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, r"CN=6 JP=7.*-1"):
            f.prepare()
        f = self.fixture([Fixture.row(line="99")], name="range")
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "行号越界"):
            f.prepare()

    def test_multiline_ruby_blocks_without_changing_line_basis(self):
        f = self.fixture()
        f.init()
        f.plan()
        jp = next(f.jp.glob("*.xhtml"))
        jp.write_text(jp.read_text(encoding="utf-8").replace("<body>", "<body><ruby>"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "跨物理行 ruby"):
            f.prepare()

    def test_only_relevant_headers_must_be_unique(self):
        f = self.fixture()
        f.init()
        f.plan()
        for name in ("a", "b"):
            unrelated = f.jp / name
            unrelated.mkdir()
            (unrelated / "S9_99-01.xhtml").write_text("ignored", encoding="utf-8")
        self.assertEqual(len(f.prepare()["slices"]), 1)
        (f.jp / "a/S1_01-01_duplicate.xhtml").write_text("duplicate", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "同侧重复表头"):
            f.prepare()

    def test_budgets_block_before_any_packet_write(self):
        f = self.fixture()
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "超过预算"):
            f.prepare(max_input_chars=1, apply=True)
        self.assertFalse((f.root / "slices/packets").exists())
        f.plan([{"slice_id": "s01", "item_ids": ["C000001"], "diff_lines": 401}])
        with self.assertRaisesRegex(ValueError, "硬边界"):
            f.prepare()
        f.plan([{"slice_id": "s01", "item_ids": ["C000001"], "diff_lines": True}])
        with self.assertRaisesRegex(ValueError, "diff_lines 必须"):
            f.prepare()
        f = self.fixture([Fixture.row() for _ in range(151)], name="many")
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "硬边界"):
            f.prepare()
        f = self.fixture([Fixture.row(file=f"S1_01-{i:02d}_Chapter.xhtml") for i in range(1, 5)], name="files")
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "硬边界"):
            f.prepare()

    def test_every_frozen_input_is_checked_for_drift(self):
        for target in ("cn", "jp", "changes.tsv", "manifest.tsv", "slices/packets/s01.json", "session.json"):
            f = self.fixture(name=target.replace("/", "-")).freeze()
            if target in {"cn", "jp"}:
                path = next(getattr(f, target).glob("*.xhtml"))
            else:
                path = f.root / target
            path.write_bytes(path.read_bytes() + b" ")
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, "已变化"):
                packets.load_packet(f.root, "s01")

    def test_even_resealed_session_cannot_drop_or_duplicate_ownership(self):
        f = self.fixture().freeze()
        session = packets.load_session(f.root)
        session["slices"] = []
        f.reseal_session(session)
        with self.assertRaisesRegex(ValueError, "ID 归属"):
            packets.load_session(f.root)

    def test_report_targets_reject_distribution_books_and_reference_cache(self):
        repo = self.base / "repo"
        repo.mkdir()
        report_base = repo / ".cache/epub-work/proofread-review"
        with mock.patch.object(packets, "REPO_ROOT", repo), mock.patch.object(packets, "REPORT_BASE", report_base):
            for path in (repo / "EPUB/report.json", repo / ".cache/epub-work/japanese-text/report.json",
                         repo / "OneDrive/review/report.json", repo / "【S1_01】Book/review/report.json",
                         report_base, repo):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    packets.require_report_target(path)
            self.assertEqual(packets.require_report_target(report_base / "new-run"), report_base / "new-run")
        book = self.base / "staged-book"
        book.mkdir()
        (book / "page.xhtml").write_text("<p>book</p>", encoding="utf-8")
        (book / "META-INF").mkdir()
        (book / "META-INF/container.xml").write_text("container", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "书籍源目录"):
            packets.require_report_target(book / "reports/file.json")

    def test_report_source_overlap_is_rejected(self):
        f = self.fixture()
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "重叠"):
            packets.prepare_session(f.root, jp_base=f.jp, cn_base=f.root.parent, plan_path=f.plan_path)

    def test_atomic_artifacts_do_not_overwrite_and_rollback_only_new_files(self):
        first, second = self.base / "out/one.json", self.base / "out/two.json"
        packets.write_new_artifacts({first: b"one"})
        self.assertFalse(first.parent.exists())
        original_link = packets.os.link
        def fail_second(source, target):
            if target == second:
                second.write_bytes(b"concurrent")
                raise FileExistsError(str(second))
            return original_link(source, target)
        with mock.patch.object(packets.os, "link", side_effect=fail_second):
            with self.assertRaises(FileExistsError):
                packets.write_new_artifacts({first: b"one", second: b"two"}, apply=True)
        self.assertFalse(first.exists())
        self.assertEqual(second.read_bytes(), b"concurrent")
        self.assertEqual(list(first.parent.glob(".proofread-*")), [])
        with self.assertRaisesRegex(ValueError, "禁止覆盖"):
            packets.write_new_artifacts({second: b"replace"}, apply=True)
        self.assertEqual(second.read_bytes(), b"concurrent")

    def test_prepare_textual_image_header_exempts_line_count_and_provides_all_jp_lines(self):
        # S2_14-02 is in TEXTUAL_IMAGE_HEADERS
        f = Fixture(self.base, [
            Fixture.row(work="S2_14", file="S2_14-02_Ingredients1.xhtml", line="4", old="旧", new="新第四行")
        ])
        cn = f.cn / "S2_14-02_Ingredients1.xhtml"
        jp = f.jp / "S2_14-02.xhtml"
        # CN has 5 lines, JP has 3 lines (different line count)
        cn.write_text("<html>\n<body>\n<p>line3</p>\n<p>新第四行</p>\n<p>line5</p>\n", encoding="utf-8")
        jp.write_text("<html>\n<body>\n<p>jp_line3</p>\n", encoding="utf-8")
        f.init()
        f.plan()
        session = f.prepare(apply=True)
        self.assertEqual(len(session["slices"]), 1)
        packet = json.loads((f.root / session["slices"][0]["packet"]).read_text(encoding="utf-8"))
        item = packet["items"][0]
        self.assertEqual(item["item_id"], "C000001")
        # Evidence should contain all lines of JP
        self.assertEqual(len(item["evidence"]), 3)
        self.assertEqual(item["context"], [])

    def test_prepare_max_files_allows_cross_file_slices_and_validates_parameter(self):
        rows = [Fixture.row(file=f"S1_01-{i:02d}_Chapter.xhtml") for i in range(1, 5)]
        f = self.fixture(rows, name="max-files")
        f.init()
        f.plan()
        with self.assertRaisesRegex(ValueError, "超出切片硬边界"):
            f.prepare()
        result = f.prepare(max_files=5, apply=True)
        self.assertEqual(result["max_files"], 5)
        self.assertTrue((f.root / "session.json").exists())
        session = packets.load_session(f.root)
        self.assertEqual(session.get("max_files"), 5)
        f_bad = self.fixture(name="bad-max-files")
        f_bad.init()
        f_bad.plan()
        for bad_val in (0, -1, True, False, "3", 1.5):
            with self.subTest(max_files=bad_val), self.assertRaisesRegex(ValueError, "max_files 必须是正整数"):
                packets.prepare_session(f_bad.root, jp_base=f_bad.jp, cn_base=f_bad.cn,
                                        plan_path=f_bad.plan_path, max_files=bad_val)

    def test_scaffold_decisions_preview_apply_overwrite_and_escape(self):
        f = self.fixture([Fixture.row(), Fixture.row(line="4", new="新乙")]).freeze()
        preview = packets.scaffold_decisions(f.root, "s01", attempt=1)
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["items"], 2)
        target_path = Path(preview["output"])
        self.assertFalse(target_path.exists())

        applied = packets.scaffold_decisions(f.root, "s01", attempt=1, apply=True)
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["items"], 2)
        self.assertTrue(target_path.is_file())
        content = json.loads(target_path.read_text(encoding="utf-8"))
        self.assertEqual(content["discoveries"], [])
        self.assertEqual(len(content["items"]), 2)
        self.assertEqual([it["item_id"] for it in content["items"]], ["C000001", "C000002"])
        for it in content["items"]:
            self.assertEqual(it["decision"], "")
            self.assertEqual(it["reason"], "")
            self.assertIsNone(it["proposed_cn"])
            self.assertIsNone(it["original_fix"])

        with self.assertRaisesRegex(ValueError, "禁止覆盖"):
            packets.scaffold_decisions(f.root, "s01", attempt=1, apply=True)

        for bad_attempt in (0, 3, "1", True, False):
            with self.subTest(attempt=bad_attempt), self.assertRaisesRegex(ValueError, "attempt 必须为整数 1 或 2"):
                packets.scaffold_decisions(f.root, "s01", attempt=bad_attempt)

        escape_path = f.root.parent / "escape.json"
        with self.assertRaisesRegex(ValueError, "草稿输出路径必须位于本轮报告目录"):
            packets.scaffold_decisions(f.root, "s01", output_path=escape_path)

        custom_path = f.root / "slices" / "decisions" / "custom.json"
        res = packets.scaffold_decisions(f.root, "s01", output_path=custom_path, apply=True)
        self.assertTrue(res["applied"])
        self.assertTrue(custom_path.is_file())

    def test_render_packet_ruby_diff_and_neighbor_deduplication(self):
        f = self.fixture([
            Fixture.row(line="3", old="旧甲", new="新甲", grade="local"),
            Fixture.row(line="4", old="旧乙", new="新乙", grade="tiny")
        ]).freeze()
        data = packets.read_packet(f.root, "s01")
        rendered = packets.render_packet(data)

        # Line 3 evidence has ruby: prints both 底字 and 注音
        self.assertIn("底字: 不幸だ。", rendered)
        self.assertIn("注音: |不幸[ふこう]だ。", rendered)
        # Line 4 evidence has no ruby: prints only 底字, no duplicate 注音
        self.assertIn("底字: 次の文。", rendered)
        self.assertNotIn("注音: 次の文。", rendered)

        # local and tiny output minimal diff
        self.assertIn("差异: [旧] -> [新]", rendered)

        # When adjacent row is on the same page, collapse to reference
        self.assertIn("邻接 S1_01-01.xhtml:4 -> 见本页 [C000002]", rendered)
        self.assertIn("邻接 S1_01-01.xhtml:3 -> 见本页 [C000001]", rendered)
        self.assertNotIn("JP: 次の文。", rendered)

        # rewrite grade does not output minimal diff
        rewrite_data = {
            "run_id": "r", "slice_id": "s",
            "items": [{"item_id": "C000001", "file": "f.xhtml", "line": 1,
                       "grade": "rewrite", "flags": [], "old": "旧长句子", "new": "新长句子",
                       "evidence": [], "context": []}]
        }
        self.assertNotIn("差异:", packets.render_packet(rewrite_data))

        # Off-page neighbor prints JP/CN and ruby only when present
        off_page_data = {
            "run_id": "r", "slice_id": "s",
            "items": [
                {
                    "item_id": "C000001", "file": "f.xhtml", "line": 1,
                    "grade": "local", "flags": [], "old": "旧", "new": "新",
                    "evidence": [{"file": "f.xhtml", "line": 1, "plain": "日", "markup": "日"}],
                    "context": [
                        {"file": "f.xhtml", "line": 2, "plain": "素文", "markup": "素文", "cn": "中文1"},
                        {"file": "f.xhtml", "line": 3, "plain": "漢字", "markup": "|漢字[かんじ]", "cn": "中文2"}
                    ]
                }
            ]
        }
        rendered_off = packets.render_packet(off_page_data)
        self.assertIn("邻接 f.xhtml:2", rendered_off)
        self.assertIn("JP: 素文", rendered_off)
        self.assertNotIn("ruby: 素文", rendered_off)
        self.assertIn("CN: 中文1", rendered_off)
        self.assertIn("邻接 f.xhtml:3", rendered_off)
        self.assertIn("JP: |漢字[かんじ]", rendered_off)
        self.assertNotIn("ruby:", rendered_off)
        self.assertIn("CN: 中文2", rendered_off)

    def test_joined_multiline_new_and_shifted_pure_deletion(self):
        rows = [
            Fixture.row(line="3", old="旧甲", new="新甲 ‖ 新乙"),
            Fixture.row(line="5", old="被调换的旧行", new=""),
        ]
        f = self.fixture(rows, name="reordered")
        cn_path = next(f.cn.glob("*.xhtml"))
        jp_path = next(f.jp.glob("*.xhtml"))
        cn_path.write_text(
            "<html>\n<body>\n<p>新甲</p>\n<p>新乙</p>\n<p>移位行</p>\n</body>\n</html>\n",
            encoding="utf-8",
        )
        jp_path.write_text(
            "<html>\n<body>\n<p>日甲</p>\n<p>日乙</p>\n<p>日丙</p>\n</body>\n</html>\n",
            encoding="utf-8",
        )
        f.freeze()
        items = packets.load_packet(f.root, "s01")["items"]
        self.assertEqual([ev["line"] for ev in items[0]["evidence"]], [3, 4])
        self.assertEqual([row["line"] for row in items[0]["context"]], [2, 5])
        self.assertEqual([ev["line"] for ev in items[1]["evidence"]], [5])
        self.assertEqual(items[1]["evidence"][0]["cn"], "移位行")
        rendered = packets.render_packet(packets.read_packet(f.root, "s01"))
        self.assertIn("当前中文: 移位行", rendered)

        mismatch = self.fixture([Fixture.row(line="3", old="旧甲", new="新甲 ‖ 错行")], name="badspan")
        mismatch.init()
        mismatch.plan()
        with self.assertRaisesRegex(ValueError, "新译与中文源实际行不符"):
            mismatch.prepare()

        stale = self.fixture([Fixture.row(line="3", old="新甲", new="")], name="stalepuredel")
        stale.init()
        stale.plan()
        with self.assertRaisesRegex(ValueError, "新译与中文源实际行不符"):
            stale.prepare()

    def test_source_context_validates_keys_bounds_and_clamps_asymmetrical_files(self):
        f = self.fixture([Fixture.row(line="3", old="旧甲", new="新甲")], name="ctxbounds")
        f.freeze()
        session = packets.load_session(f.root)
        cn_path = next(f.cn.glob("*.xhtml"))
        jp_path = next(f.jp.glob("*.xhtml"))
        jp_text = "<html>\n<body>\n<p>j3</p>\n<p>j4</p>\n</html>\n"
        cn_text = "<html>\n<body>\n<p>c3</p>\n"
        jp_path.write_text(jp_text, encoding="utf-8")
        cn_path.write_text(cn_text, encoding="utf-8")
        session["source_files"]["jp:S1_01-01"]["sha256"] = hashlib.sha256(jp_path.read_bytes()).hexdigest()
        session["source_files"]["jp:S1_01-01"]["line_count"] = len(jp_text.splitlines())
        session["source_files"]["cn:S1_01-01"]["sha256"] = hashlib.sha256(cn_path.read_bytes()).hexdigest()
        session["source_files"]["cn:S1_01-01"]["line_count"] = len(cn_text.splitlines())
        f.reseal_session(session)

        ctx = packets.source_context(f.root, "s01", packets.load_packet(f.root, "s01")["items"][0]["item_id"], radius=3)
        self.assertEqual([c["line"] for c in ctx["context"]], [1, 2])

        session["source_files"].pop("cn:S1_01-01")
        f.reseal_session(session)
        with self.assertRaisesRegex(ValueError, "冻结会话缺少源文件记录"):
            packets.source_context(f.root, "s01", packets.load_packet(f.root, "s01")["items"][0]["item_id"])

    def test_render_packet_expands_risk_hints_only_for_non_echo_ruling_flags(self):
        data = {
            "run_id": "r",
            "slice_id": "s",
            "items": [
                {
                    "item_id": "C000001", "file": "f.xhtml", "line": 1,
                    "grade": "local", "flags": ["ruling_regress"],
                    "old": "「说起来，这是啥？」", "new": "「大概，这是啥？」",
                    "evidence": [{"file": "f.xhtml", "line": 1, "plain": "「大体、何？」", "markup": "「大体、何？」"}],
                    "context": [],
                },
                {
                    "item_id": "E000001", "file": "f.xhtml", "line": 2,
                    "grade": "echo", "flags": ["ruling_regress"], "basis": "引述", "unresolved": False,
                    "old": "", "new": "",
                    "evidence": [{"file": "f.xhtml", "line": 2, "plain": "「大体、何？」", "markup": "「大体、何？」",
                                  "cn_file": "f.xhtml", "cn_line": 2, "cn": "大概"}],
                    "context": [],
                },
            ],
        }
        rendered = packets.render_packet(data)
        self.assertIn("风险提示: [ruling_regress]", rendered)
        self.assertEqual(rendered.count("风险提示:"), 1)

    def test_frozen_risk_hints_are_searchable_and_budgeted_without_granting_evidence(self):
        hints = [{"flag": "speech_regress", "desc": "食蜂操祈的「質問力」从提问力变为提问"},
                 {"flag": "echo_change", "desc": "关联 S5_01_03-04:97"},
                 {"flag": "ruling_regress", "desc": "裁定表 §7 的固定台词"},
                 {"flag": "controlled_term", "desc": "核对原有术语"}]
        f = self.fixture([Fixture.row(flags="speech_regress,echo_change,ruling_regress,controlled_term",
                                      risk_hints=json.dumps(hints + hints[:2], ensure_ascii=False)),
                          Fixture.row(line="4", new="新乙", risk_hints="")])
        with mock.patch.object(packets, "_default_ruling_rules", side_effect=AssertionError):
            f.freeze()
            data = packets.read_packet(f.root, "s01", flag="speech_regress")
            self.assertEqual(data, packets.read_packet(f.root, "s01", flag="echo_change"))
            self.assertEqual(data["total"], 1)
            item = data["items"][0]
            self.assertEqual(item["risk_hints"], hints)
            self.assertEqual([(e["seq"], e["line"]) for e in item["evidence"]], [("S1_01-01", 3)])
            self.assertEqual([e["line"] for e in item["context"]], [2, 4])
            rendered = packets.render_packet(data)
            for hint in hints:
                self.assertEqual(rendered.count(f"风险提示: [{hint['flag']}] {hint['desc']}"), 1)
            full = packets.read_packet(f.root, "s01")
            self.assertNotIn("risk_hints", full["items"][1])
            part = packets.load_session(f.root)["slices"][0]
            self.assertEqual(part["input_chars"], len(packets.render_packet(full)))
        f.rows[0]["risk_hints"] = "[]"
        f.write_changes()
        with self.assertRaisesRegex(ValueError, "changes.tsv 已变化"):
            packets.read_packet(f.root, "s01")

    def test_risk_hints_must_be_descriptions_for_the_items_own_flags(self):
        for i, raw in enumerate(("not-json", '{}', '[{"flag":"ruling_regress","desc":"异项"}]',
                                 '[{"flag":"echo_change","desc":"关联","ref":1}]')):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "C000001 risk_hints"):
                self.fixture([Fixture.row(flags="echo_change", risk_hints=raw)], name=str(i)).freeze()

    def test_prepare_write_plan_includes_risk_column(self):
        f = self.fixture([Fixture.row(flags="ruling_regress,negation")], name="plan-risk-col")
        f.init()
        f.plan()
        f.prepare(write_plan=True, apply=True)
        plan_md = (f.root / "slices/plan.md").read_text(encoding="utf-8")
        self.assertIn("| 风险 |", plan_md)
        self.assertIn("ruling_regress=1", plan_md)


if __name__ == "__main__":
    unittest.main()
