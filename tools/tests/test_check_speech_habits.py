from __future__ import annotations

import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_speech_habits

RULING_HEAD = (
    "## 6. 角色口癖与自称\n\n"
    "| 角色 | 日文锚点 | 裁定 | 被否决或并存的候选 | 备注 | 判定 | 机检 |\n"
    "| --- | --- | --- | --- | --- | --- | --- |\n"
)


class SpeechHabitsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.rulings = self.root / "translation-name-rulings.md"
        self.out_csv = self.root / "out.csv"

    def write(self, content: str) -> None:
        self.rulings.write_text(content, encoding="utf-8", newline="\n")

    def write_rows(self, rows: list[str]) -> None:
        self.write(RULING_HEAD + "".join(rows) + "\n## 7. 台词固定句式\n")

    def run_check(self) -> list[str]:
        problems, _ = check_speech_habits.check(self.rulings)
        return problems

    # ── 通过路径 ──

    def test_minimal_pass_and_idempotent_export(self):
        self.write_rows(["| 甲 | `あ` | **阿** | — | 说明 |  | 是 |\n"])
        self.assertEqual(self.run_check(), [])
        wrote, count, probs = check_speech_habits.export_csv(self.rulings, self.out_csv)
        self.assertTrue(wrote)
        self.assertEqual((count, probs), (1, []))
        raw = self.out_csv.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", raw)
        parsed = list(csv.DictReader(io.StringIO(raw.decode("utf-8"))))
        self.assertEqual(tuple(parsed[0].keys()), check_speech_habits.CSV_COLUMNS)
        self.assertEqual(parsed[0]["日文锚点"], "あ")
        self.assertEqual(parsed[0]["裁定"], "阿")
        self.assertEqual(parsed[0]["机检"], "是")
        # 幂等：内容未变不重复写入
        wrote_again, _, _ = check_speech_habits.export_csv(self.rulings, self.out_csv)
        self.assertFalse(wrote_again)

    def test_prose_rule_row_and_valid_judge_tokens_pass(self):
        self.write_rows(
            [
                "| 乙 | —（古风遣词，无固定字面锚点） | 按近似文言文的古风语域译出 | — | 说明 | 人读 |  |\n",
                "| 丙 | `い` | 伊 | — | 说明 | 人读／严格全文 |  |\n",
            ]
        )
        self.assertEqual(self.run_check(), [])

    # ── 失败路径 ──

    def test_missing_section_raises_and_cli_returns_two(self):
        self.write("## 5. 其他\n")
        with self.assertRaises(ValueError):
            self.run_check()
        code = check_speech_habits.main(["--rulings", str(self.rulings)])
        self.assertEqual(code, 2)

    def test_missing_table_or_empty_rows_rejected(self):
        self.write("## 6. 角色口癖与自称\n\n仅有说明。\n\n## 7. 下一节\n")
        self.assertTrue(any("未找到表格" in p for p in self.run_check()))

        self.write_rows([])
        self.assertTrue(any("无有效数据行" in p for p in self.run_check()))

    def test_header_mismatch(self):
        self.write(
            "## 6. 角色口癖与自称\n\n"
            "| 角色 | 日文锚点 | 裁定 | 候选 | 备注 | 判定 |\n"
            "| --- | --- | --- | --- | --- | --- |\n"
            "| 甲 | `あ` | 阿 | — | 说明 |  |\n"
        )
        problems = self.run_check()
        self.assertTrue(any("表头不符" in p for p in problems))

    def test_bad_column_count(self):
        self.write_rows(["| 甲 | `あ` | 阿 |\n"])
        self.assertTrue(any("列数应为 7" in p for p in self.run_check()))

    def test_required_fields_non_empty(self):
        self.write_rows(
            [
                "|  | `あ` | 阿 | — | 说明 |  |  |\n",
                "| 甲 | `` | 阿 | — | 说明 |  |  |\n",
                "| 乙 | `い` | ** | — | 说明 |  |  |\n",
            ]
        )
        problems = self.run_check()
        self.assertTrue(any("`角色` 不得为空" in p for p in problems))
        self.assertTrue(any("`日文锚点` 不得为空" in p for p in problems))
        self.assertTrue(any("`裁定` 不得为空" in p for p in problems))

    def test_duplicate_role_anchor_rejected(self):
        self.write_rows(
            [
                "| 甲 | `あ` | 阿 | — | 说明 1 |  |  |\n",
                "| 甲 | あ | 啊 | — | 说明 2 |  |  |\n",
            ]
        )
        self.assertTrue(any("重复" in p for p in self.run_check()))

    def test_invalid_judge_and_machine_rejected_and_no_export(self):
        self.write_rows(
            [
                "| 甲 | `あ` | 阿 | — | 说明 | 未知判定 |  |\n",
                "| 乙 | `い` | 伊 | — | 说明 | 人读 | 否 |\n",
            ]
        )
        wrote, _, probs = check_speech_habits.export_csv(self.rulings, self.out_csv)
        self.assertFalse(wrote)
        self.assertTrue(any("未识别取值" in p for p in probs))
        self.assertTrue(any("`机检`" in p for p in probs))
        self.assertFalse(self.out_csv.exists())

    def test_missing_input_returns_two(self):
        missing = self.root / "nope.md"
        code = check_speech_habits.main(["--rulings", str(missing)])
        self.assertEqual(code, 2)

    def test_repo_rulings_export_cleanly(self):
        wrote, count, probs = check_speech_habits.export_csv(
            check_speech_habits.DEFAULT_RULINGS,
            self.out_csv,
        )
        self.assertTrue(wrote)
        self.assertEqual(probs, [])
        self.assertEqual(count, 57)
        reader = csv.DictReader(io.StringIO(self.out_csv.read_text(encoding="utf-8")))
        self.assertEqual(tuple(reader.fieldnames or ()), check_speech_habits.CSV_COLUMNS)
        rows = list(reader)
        self.assertEqual(len(rows), count)
        full_name, = (r for r in rows if r["日文锚点"] == "上条当麻さん")
        self.assertEqual((full_name["裁定"], full_name["判定"], full_name["机检"]),
                         ("上条当麻先生", "人读", ""))

    def test_cli_output_clarifies_table_structure_scope(self):
        import io
        from contextlib import redirect_stdout

        self.write_rows(["| 甲 | `あ` | 阿 | — | 说明 |  |  |\n"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = check_speech_habits.main(["--rulings", str(self.rulings)])
        self.assertEqual(code, 0)
        self.assertIn("仅校表格，不检正文落地", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
