"""译名裁定总表 §6 说话习惯结构门禁与本地 CSV 单向导出器。

说话习惯规则的唯一事实源是 `docs/translation-name-rulings.md` §6「角色口癖与自称」。
逐处适用位置另存，`--coverage` 只读展示核对范围。本工具校验 §6 表格结构，并在 `--export` 模式下
单向生成本地 `.cache/character-speech-habits.csv`（7 列，UTF-8 无 BOM、LF，不入库）。

口径正文见 `docs/translation-name-rulings.md` §12「角色说话习惯表」，本文件实现可机器判定部分：

1. 表头与列序固定（7 列：`角色`、`日文锚点`、`裁定`、`被否决或并存的候选`、`备注`、`判定`、`机检`）。
2. 表格须至少包含一行有效记录；每行列数须等于 7。
3. `角色`、`日文锚点`、`裁定` 不得为空，且 `(角色, 日文锚点)` 清理 Markdown 装饰符后唯一。
4. `判定` 列剥除 `VALID_JUDGE_TOKENS` 与分隔符后必须为空；`机检` 列只允许留空或填 `是`。

退出码：0 通过；1 有问题；2 输入缺失或格式错误。
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys
import tempfile
from pathlib import Path

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RULINGS = REPO_ROOT / "docs" / "translation-name-rulings.md"
DEFAULT_OUT_CSV = REPO_ROOT / ".cache" / "character-speech-habits.csv"

RULING_SECTION = "## 6. 角色口癖与自称"
RULING_COLUMNS = ("角色", "日文锚点", "裁定", "被否决或并存的候选", "备注", "判定", "机检")
CSV_COLUMNS = RULING_COLUMNS
VALID_JUDGE_TOKENS = ("人读", "匹配基文", "严格全文", "匹配注文")
JUDGE_SEP_RE = re.compile(r"[\s／/、＋+·・]+")


def clean_cell(cell: str) -> str:
    """剥除 Markdown 粗体与反引号装饰符并去除首尾空白。"""
    return (cell or "").replace("**", "").replace("`", "").strip()


def read_rulings(path: Path) -> tuple[list[str], list[tuple[int, dict[str, str]]], list[str]]:
    """读取 `RULING_SECTION` 下的 Markdown 表格，返回 `(表头, [(行号, 行字典)], 格式问题)`。"""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if line.startswith(RULING_SECTION))
    except StopIteration:
        raise ValueError(f"{path}: 找不到小节「{RULING_SECTION}」") from None

    header: list[str] | None = None
    rows: list[tuple[int, dict[str, str]]] = []
    problems: list[str] = []
    for offset, raw in enumerate(lines[start + 1:], start=start + 2):
        if raw.startswith("## "):
            break
        stripped = raw.strip()
        if not stripped.startswith("|"):
            if header is not None:
                break
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if cells and all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        if len(cells) != len(RULING_COLUMNS):
            problems.append(f"第 {offset} 行：列数应为 {len(RULING_COLUMNS)}，实际 {len(cells)}")
            continue
        rows.append((offset, dict(zip(RULING_COLUMNS, cells))))

    if header is None:
        return [], [], [f"小节「{RULING_SECTION}」下未找到表格"]
    return header, rows, problems


def resolve_csv_rows(
    rulings_path: Path = DEFAULT_RULINGS,
) -> tuple[list[dict[str, str]], list[str], int]:
    """校验裁定表 §6 表格结构，并生成清理 Markdown 装饰符后的 7 列 CSV 行列表。"""
    header, rows, problems = read_rulings(rulings_path)
    if tuple(header) != RULING_COLUMNS:
        problems.append(
            f"表头不符：期望 {'、'.join(RULING_COLUMNS)}；实际 {'、'.join(header) or '（空）'}"
        )
        return [], problems, len(rows)

    if not rows:
        if not problems:
            problems.append(f"小节「{RULING_SECTION}」表格无有效数据行")
        return [], problems, 0

    seen: dict[tuple[str, str], int] = {}
    csv_rows: list[dict[str, str]] = []
    for lineno, row in rows:
        cleaned = {col: clean_cell(row.get(col, "")) for col in RULING_COLUMNS}
        role = cleaned["角色"]
        anchor = cleaned["日文锚点"]
        decision = cleaned["裁定"]
        judge = cleaned["判定"]
        machine = cleaned["机检"]

        for required_col, value in (("角色", role), ("日文锚点", anchor), ("裁定", decision)):
            if not value:
                problems.append(f"第 {lineno} 行：`{required_col}` 不得为空")

        if role and anchor:
            key = (role, anchor)
            if key in seen:
                problems.append(f"第 {lineno} 行：`(角色, 日文锚点)` 重复（首见第 {seen[key]} 行）")
            else:
                seen[key] = lineno

        if judge:
            rem = judge
            for token in VALID_JUDGE_TOKENS:
                rem = rem.replace(token, "")
            rem = JUDGE_SEP_RE.sub("", rem)
            if rem:
                problems.append(
                    f"第 {lineno} 行 `判定`：`{judge}` 含未识别取值（允许：{'／'.join(VALID_JUDGE_TOKENS)} 或留空）"
                )

        if machine not in ("", "是"):
            problems.append(f"第 {lineno} 行 `机检`：`{machine}` 非法（只允许留空或填 `是`）")

        csv_rows.append(cleaned)

    return csv_rows, problems, len(rows)


def check(rulings_path: Path = DEFAULT_RULINGS) -> tuple[list[str], int]:
    """只读核对裁定表 §6，返回 `(问题列表, §6 条目数)`。"""
    _rows, problems, count = resolve_csv_rows(rulings_path)
    return problems, count


def render_csv(rows: list[dict[str, str]]) -> str:
    """将 7 列行列表渲染为 UTF-8 LF CSV 字符串。"""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def export_csv(
    rulings_path: Path = DEFAULT_RULINGS,
    out_path: Path = DEFAULT_OUT_CSV,
) -> tuple[bool, int, list[str]]:
    """校验通过后原子写出本地 CSV；内容未变或存在问题时不覆写。

    返回 `(是否实际写入, §6 条目数, 问题列表)`。
    """
    rows, problems, count = resolve_csv_rows(rulings_path)
    if problems:
        return False, count, problems
    payload = render_csv(rows).encode("utf-8")
    if out_path.is_file() and out_path.read_bytes() == payload:
        return False, count, []
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".speech-habits-", suffix=".tmp", dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
        os.replace(tmp_path, out_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return True, count, []


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="译名裁定总表 §6 说话习惯结构门禁与本地 CSV 单向导出器")
    parser.add_argument("--rulings", type=Path, default=DEFAULT_RULINGS, help="译名裁定总表路径")
    parser.add_argument("--export", action="store_true", help="校验通过后从 §6 单向生成本地 CSV")
    parser.add_argument("--coverage", action="store_true", help="校验位置索引，列出各卷核准范围和日文位置数")
    parser.add_argument("--jp-root", type=Path, help="配合 --coverage 指定日文工作源")
    parser.add_argument("--book", action="append", help="配合 --coverage 限定作品号，可重复")
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT_CSV,
        help="本地 CSV 输出路径（默认 .cache/character-speech-habits.csv）",
    )
    parser.add_argument("--quiet", action="store_true", help="仅在错误或存在问题时输出（供钩子调用）")
    parser.add_argument("--limit", type=int, default=0, help="只显示前 N 条问题（0 = 全部）")
    args = parser.parse_args(argv)
    if (args.coverage and args.export) or (not args.coverage and (args.jp_root or args.book)):
        parser.error("--coverage 与 --export 分开执行；--jp-root 和 --book 仅用于 --coverage")

    if not args.rulings.is_file():
        print(f"缺少译名裁定总表：{args.rulings}", file=sys.stderr)
        return 2

    try:
        if args.coverage:
            from speech_occurrences import read_ledger, verified_positions
            from sync_core import japanese_reference

            docs = args.rulings.parent
            jp = args.jp_root or japanese_reference(args.rulings.resolve().parents[1])
            index = read_ledger(docs)
            notes = []
            checked = verified_positions(docs, jp, set(args.book or []), notes, audit=True, index=index)
            if notes:
                raise ValueError("、".join(notes))
            print("作品号\t已核锚点\t日文位置数")
            for work, scopes in checked.items():
                approved = " ".join(sorted(index.reviewed.get(work, ()))) or "未启用"
                total = sum(len(group) for scope in scopes.values() for group in scope.values())
                print(f"{work}\t{approved}\t{total}")
            return 0
        if args.export:
            wrote, count, problems = export_csv(args.rulings, args.out)
        else:
            problems, count = check(args.rulings)
            wrote = False
    except (ValueError, OSError, csv.Error) as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    if problems:
        print(f"说话习惯表结构核对（仅校表格，不检正文落地）：§6 {count} 条；问题 {len(problems)} 条")
        for item in problems[: args.limit] if args.limit else problems:
            print(f"  {item}")
        if args.limit and len(problems) > args.limit:
            print(f"  …另有 {len(problems) - args.limit} 条；用 --limit 0 显示全部")
        return 1

    if not args.quiet:
        suffix = f"；已生成 {args.out}" if (args.export and wrote) else (f"；未变化 {args.out}" if args.export else "")
        print(f"说话习惯表结构核对（仅校表格，不检正文落地）：§6 {count} 条；问题 0 条{suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
