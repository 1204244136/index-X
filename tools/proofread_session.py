#!/usr/bin/env python3
"""校对复核的输入包、分页阅读、报告装配与独立校验入口。"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from proofread_packets import (  # noqa: E402
    initialize_manifest,
    prepare_session,
    read_packet,
    render_packet,
    require_report_target,
    scaffold_decisions,
    source_context,
    write_new_artifacts,
)
from proofread_results import assemble_result, coverage_summary, validate_result
from sync_core import japanese_reference


REPO = Path(__file__).resolve().parents[1]


def write_artifact(path: Path, data: dict, *, seal: bool = False) -> None:
    """预先序列化，原子创建报告；已有产物始终保留。"""
    require_report_target(path)
    content = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    outputs = {path: content}
    if seal:
        outputs[path.with_suffix(".sha256")] = (
            hashlib.sha256(content).hexdigest() + "\n").encode("ascii")
    write_new_artifacts(outputs, apply=True)


def _write_mode(parser: argparse.ArgumentParser) -> None:
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="明确写入新报告产物")
    mode.add_argument("--dry-run", action="store_true", help="只预览（默认）")


def _planning_options(command):
    command.add_argument("--report-root", type=Path, required=True)
    command.add_argument("--jp-base", type=Path, default=japanese_reference(REPO))
    command.add_argument("--cn-base", type=Path, default=REPO / "EPUB")
    command.add_argument("--max-input-chars", type=int, default=60000,
                         help="每片标准阅读字符预算，按每页 30 条计")
    command.add_argument("--max-packet-chars", type=int, help="另设封包存储字符上限，默认不限")
    command.add_argument("--max-files", type=int, default=3, help="每片最大文件数，默认 3")
    _write_mode(command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    initialize = commands.add_parser("init", help="从 changes.tsv 或独立呼应候选建立清单")
    initialize.add_argument("--report-root", type=Path, required=True)
    initialize.add_argument("--echo", type=Path, help="从 check_echo 的结构化候选建立独立 E 轮")
    _write_mode(initialize)

    plan = commands.add_parser("plan", help="计算工作量并建议切片，须由主审核定语义边界")
    _planning_options(plan)
    plan.add_argument("--risk-pool", action="store_true",
                      help="按作品先将含风险标记的条目抽离为 risk-<作品>-s* 风险池切片")
    prepare = commands.add_parser("prepare", help="验证人工切片，冻结来源与最小上下文包")
    _planning_options(prepare)
    prepare.add_argument("--plan", type=Path, help="显式 JSON 归属；省略则读 slices/ids/*.txt")
    prepare.add_argument("--write-plan", action="store_true", help="从定稿 JSON 同批派生 slices/plan.md 和每片 ID 清单")

    read = commands.add_parser("read", help="按 ID、风险标签分页阅读冻结输入")
    read.add_argument("--report-root", type=Path, required=True)
    read.add_argument("--slice", required=True)
    read.add_argument("--ids", nargs="+")
    read.add_argument("--flag")
    read.add_argument("--page", type=int, default=1)
    read.add_argument("--page-size", type=int, default=30)
    read.add_argument("--context", type=int, choices=(0, 1), default=1)
    read.add_argument("--json", action="store_true")

    context = commands.add_parser("context", help="Lead 按具体依赖生成只读上下文补包")
    context.add_argument("--report-root", type=Path, required=True)
    context.add_argument("--slice", required=True)
    context.add_argument("--item-id", required=True)
    context.add_argument("--endpoint", type=int, default=1, help="E 候选的取证端点序号，从 1 起")
    context.add_argument("--radius", type=int, default=2, choices=range(1, 11))
    context.add_argument("--revision", type=int, default=1)
    _write_mode(context)

    scaffold = commands.add_parser("scaffold", help="生成按分配 ID 顺序排列的决策草稿骨架")
    scaffold.add_argument("--report-root", type=Path, required=True)
    scaffold.add_argument("--slice", required=True)
    scaffold.add_argument("--attempt", type=int, choices=(1, 2), default=1)
    scaffold.add_argument("--output", type=Path, help="显式草稿输出路径，限本轮报告目录")
    _write_mode(scaffold)

    assemble = commands.add_parser("assemble", help="装配逐条决策，缺项失败，不预设判定")
    assemble.add_argument("--report-root", type=Path, required=True)
    assemble.add_argument("--slice", required=True)
    assemble.add_argument("--decisions", type=Path, required=True)
    assemble.add_argument("--attempt", type=int, choices=(1, 2), default=1)
    assemble.add_argument("--revision", type=int, default=0,
                          help="纯格式修订编号；保留同 attempt 的旧产物")
    assemble.add_argument("--retry-from", type=Path, help="局部重审继承的同片 a1 正式结果")
    assemble.add_argument("--ids", nargs="+", help="主审核定的局部重审 ID，按原序列全依赖单元")
    assemble.add_argument("--retry-reason", help="仅重审所列语义单元的理由")
    _write_mode(assemble)

    validate = commands.add_parser("validate", help="独立核对结构、ID 与实际日文引用")
    validate.add_argument("--report-root", type=Path, required=True)
    validate.add_argument("--result", type=Path, required=True)
    validate.add_argument("--json", action="store_true")

    coverage = commands.add_parser("coverage", help="批量验收正式结果并按显式选择对账")
    coverage.add_argument("--report-root", type=Path, required=True)
    coverage.add_argument("--selection", type=Path, required=True)
    coverage.add_argument("--output", type=Path, help="显式输出路径，限本轮报告目录")
    coverage.add_argument("--summary", action="store_true", help="同批生成 review-summary.md 草稿，仍须人工验收")
    _write_mode(coverage)
    return parser


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        root = require_report_target(args.report_root)
        if args.command == "init":
            if args.echo:
                from proofread_echo import initialize_echo_manifest
                result = initialize_echo_manifest(root, args.echo, apply=args.apply)
            else:
                result = initialize_manifest(root, apply=args.apply)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command in ("plan", "prepare"):
            options = dict(jp_base=args.jp_base, cn_base=args.cn_base, max_input_chars=args.max_input_chars,
                           max_packet_chars=args.max_packet_chars, max_files=args.max_files, apply=args.apply)
            if args.command == "plan":
                from proofread_planning import suggest_plan
                result = suggest_plan(root, risk_pool=args.risk_pool, **options)
            else:
                if args.write_plan and not args.plan:
                    raise ValueError("--write-plan 须指定定稿 --plan JSON")
                result = prepare_session(root, plan_path=args.plan, write_plan=args.write_plan, **options)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "read":
            data = read_packet(
                root, args.slice, item_ids=args.ids, flag=args.flag,
                page=args.page, page_size=args.page_size, context=args.context,
            )
            print(json.dumps(data, ensure_ascii=False, indent=2)
                  if args.json else render_packet(data))
        elif args.command == "context":
            if args.revision < 1:
                raise ValueError("revision 必须是正整数")
            data = source_context(root, args.slice, args.item_id, radius=args.radius, endpoint=args.endpoint)
            output = root / "slices/context" / args.slice / (
                f"{args.item_id}.c{args.revision}.json")
            require_report_target(output)
            if args.apply:
                write_artifact(output, data, seal=True)
            print(json.dumps({"output": str(output), "applied": args.apply,
                              "context": data}, ensure_ascii=False, indent=2))
        elif args.command == "scaffold":
            result = scaffold_decisions(
                root, args.slice, output_path=args.output,
                attempt=args.attempt, apply=args.apply,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "assemble":
            if args.revision < 0:
                raise ValueError("revision 不能为负数")
            result = assemble_result(
                root, args.slice, args.decisions, attempt=args.attempt,
                revision=args.revision, apply=args.apply,
                retry_from=args.retry_from, retry_ids=args.ids, retry_reason=args.retry_reason,
            )
            suffix = f".r{args.revision}" if args.revision else ""
            output = root / "slices" / f"{args.slice}.a{args.attempt}{suffix}.json"
            print(json.dumps({"output": str(output), "applied": args.apply,
                              "items": len(result["items"]), "valid": True,
                              "readback_verified": args.apply}, ensure_ascii=False))
        elif args.command == "validate":
            issues = validate_result(root, args.result)
            if args.json:
                print(json.dumps({"valid": not issues, "issues": issues},
                                 ensure_ascii=False, indent=2))
            elif issues:
                for issue in issues:
                    print(f"[{issue['kind']}] {issue.get('item_id') or '-'}: "
                          f"{issue['message']}")
            else:
                print("结构、ID 与原文引用核验通过；语义判定仍须 Lead 验收。")
            return 1 if issues else 0
        elif args.command == "coverage":
            if args.apply and args.output is None:
                raise ValueError("写入 coverage 必须显式指定 --output")
            draft = [] if args.summary else None
            data = coverage_summary(root, args.selection, report_draft=draft)
            if args.apply and not data["coverage_complete"] and (
                    args.summary or args.output.resolve() == root / "coverage.json"):
                print(json.dumps(data, ensure_ascii=False, indent=2))
                raise ValueError("尚有未解决项，保留最终快照路径。可不带 --summary 另存具名中间对账文件")
            outputs = {}
            if args.output is not None:
                output = require_report_target(args.output)
                if not output.is_relative_to(root):
                    raise ValueError("coverage 输出必须位于本轮报告目录")
                outputs[output] = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
            if draft:
                summary = root / "review-summary.md"
                if summary in outputs:
                    raise ValueError("coverage 与主报告不能使用同一路径")
                outputs[summary] = draft[0].encode()
                data["summary"] = str(summary)
            write_new_artifacts(outputs, apply=args.apply)
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0 if data["ready_for_lead_acceptance"] else 1
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
