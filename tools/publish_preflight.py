"""Read-only gates shared by synchronization and release builds."""
from __future__ import annotations

import argparse
import os
import posixpath
import sys
import subprocess
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from alignment_rules import READ_ONLY_PAIR_HEADERS
from change_tier import (
    TierAssessment,
    assess_git_changes,
    format_assessment,
)
from check_alignment import audit_roots
from check_epub_health import (
    CHECK_ORDER,
    audit_book,
    exempt,
    find_identifier_duplicates,
    load_book_snapshot,
)
from check_illustration_mapping import (
    DEFAULT_DOC as DEFAULT_ILLUSTRATION_DOC,
    _DASHES as ILLU_DASHES,
    check as check_illustration_mapping,
    print_illustration_reminder,
    scan_git_diff,
)
from check_note_order import check_book
from check_paired_text import audit_coverage as audit_paired_text
from check_project_docs import audit as audit_project_docs
from check_speech_habits import (
    DEFAULT_RULINGS as DEFAULT_SPEECH_RULINGS,
    check as check_speech_habits_files,
    export_csv as export_speech_habits_csv,
)
from check_term_anchors import audit_coverage as audit_term_coverage
from check_translation_spec import audit_book as audit_translation_spec
from epub_ids import book_id
from notes_core import NOTEFILE_RE
from package_cache_epubs import PackageError, validate_book
from sync_core import (
    CATALOG_DATA_PATH,
    SIDE_PREFIXES as _SIDE_PREFIXES,
    current_git_branch,
    japanese_reference,
    parse_only_books as _parse_only_books_shared,
    preview_books,
)
from text_norm import BOLD_RULE_ID, audit_xhtml_text


def parse_only_books(raw: str) -> list[str]:
    """解析逗号分隔的 `side/书目录`，归一化侧前缀并拒绝缺前缀或空值。"""
    return _parse_only_books_shared(raw, allow_empty=False)


def _validate_single_book(task: tuple[str, str, Path, bool]) -> list[str]:
    side, key, book, has_jp_root = task
    book_problems: list[str] = []
    try:
        snapshot = load_book_snapshot(book)
        if snapshot.escaped_paths:
            raise PackageError(f"resource escapes book directory: {snapshot.escaped_paths[0]}")
        validate_book(
            book,
            entries=snapshot.entries,
            parsed_xml=snapshot.parsed_xml,
            parse_errors=snapshot.parse_errors,
        )
        if side == "chinese-text":
            checks = set(CHECK_ORDER) - {"template"} if has_jp_root else None
            findings, _counts, _exempt, _covered = audit_book(book, checks, snapshot=snapshot)
            book_problems.extend(f"{key}: {f[0]} {f[2]} {f[5]}" for f in findings if f[4] == "error")
            text_prefix = "OEBPS/Text/"
            text_by_name: dict[str, str] = {}
            for rel in snapshot.all_xhtml_rels:
                xhtml_text = snapshot.get_text(rel)
                if rel.startswith(text_prefix) and "/" not in rel[len(text_prefix):]:
                    text_by_name[posixpath.basename(rel)] = xhtml_text
                hits, reason = audit_xhtml_text(
                    xhtml_text, nav_target=snapshot.get_xml if rel == "nav.xhtml" else None,
                )
                if reason:
                    book_problems.append(f"{key}: text-norm {rel} {reason}")
                    continue
                for lineno, rid, matched, _ctx in hits:
                    if rid == BOLD_RULE_ID:
                        continue  # bold-punct 已由 check_epub_health.audit_book 报告
                    book_problems.append(
                        f"{key}: text-norm {rel}:{lineno} {rid} {matched[:30]}（可用 text_norm.py --apply 修复）"
                    )
            text = book / "OEBPS" / "Text"
            if text.is_dir():
                opf_root = snapshot.get_xml("OEBPS/content.opf")
                for note_name in sorted(name for name in text_by_name if NOTEFILE_RE.match(name)):
                    _entry, issues = check_book(
                        book.name, str(text), note_name,
                        opf_root=opf_root, text_by_name=text_by_name,
                    )
                    book_problems.extend(f"{key}: {note_name} {issue}" for issue in issues)
                # 翻译规范 error 级接入阻断（`docs/translation-spec.md` 七的
                # P1–P26）。warning／info 只报告、不阻断：P7／P9／P15／P16 一类
                # 属提示级，P23（译注起句）等存量批次项也在此列。
                for fn, ln, cat, sev, msg, ex in audit_translation_spec(
                    text, errors_only=True, text_by_name=text_by_name
                ):
                    if sev == "error":
                        book_problems.append(f"{key}: {fn}:{ln} {cat} {msg}{ex}")
    except (OSError, UnicodeError, PackageError, ValueError) as exc:
        book_problems.append(f"{key}: {exc}")
    return book_problems


def validate_publication(cn_root: Path, jp_root: Path | None = None,
                         book_keys: list[str] | None = None, *, allow_removed: bool = False,
                         require_reference: bool = False, jobs: int | None = None,
                         illustration_doc: Path | None = None) -> bool:
    """Validate the selected current copies before any mirror/upload mutation.

    book_keys use side/book identities. Deleted books have no container to check;
    deletion policy remains the caller's responsibility. Optional references
    retain single-sided publication; require_reference makes incomplete coverage
    blocking for callers explicitly requesting bilingual validation.
    """
    selected = set(book_keys) if book_keys is not None else None
    roots = {"chinese-text": cn_root, "japanese-text": jp_root}
    problems: list[str] = []
    work_ids: set[str] = set()
    checked = 0
    cn_books: list[Path] = []
    book_tasks: list[tuple[str, str, Path, bool]] = []
    has_jp_root = jp_root is not None
    side_books: dict[str, list[Path]] = {}
    existing_by_key: dict[str, tuple[str, Path]] = {}
    for side, root in roots.items():
        if root is None or not root.is_dir():
            continue
        books = sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".extract-"))
        side_books[side] = books
        for book in books:
            existing_by_key[f"{side}/{book.name}"] = (side, book)
    all_cn_books = side_books.get("chinese-text", [])

    # 显式选书只在请求侧按精确 `side/书目录` 命中，并按作品号联动对侧参考；
    # 未命中的键（含同作品号错书名或缺 `side/` 前缀）不触发同侧宽松匹配。
    found_selected: set[str] = set()
    pull_on_side: dict[str, set[str]] = {"chinese-text": set(), "japanese-text": set()}
    if selected is not None:
        for key in selected:
            match = existing_by_key.get(key)
            if match is None:
                continue
            found_selected.add(key)
            matched_side, matched_book = match
            matched_wid = book_id(matched_book.name)
            if matched_wid:
                other_side = "japanese-text" if matched_side == "chinese-text" else "chinese-text"
                pull_on_side[other_side].add(matched_wid)

    for side, books in side_books.items():
        seen: set[str] = set()
        for book in books:
            key = f"{side}/{book.name}"
            wid = book_id(book.name)
            if selected is not None and key not in found_selected and (not wid or wid not in pull_on_side[side]):
                continue
            if not wid or wid in seen:
                problems.append(f"{key}: 缺少或重复作品号")
                continue
            seen.add(wid)
            work_ids.add(wid)
            checked += 1
            if side == "chinese-text":
                cn_books.append(book)
            book_tasks.append((side, key, book, has_jp_root))
    if book_tasks:
        workers = jobs if jobs is not None else (min(os.cpu_count() or 1, 8) if len(book_tasks) >= 8 else 1)
        workers = min(workers, len(book_tasks))
        if workers > 1:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                for book_problems in pool.map(_validate_single_book, book_tasks):
                    problems.extend(book_problems)
        else:
            for task in book_tasks:
                problems.extend(_validate_single_book(task))
    if checked == 0 and not allow_removed:
        problems.append("没有匹配的书籍，未执行发布验证")
    if selected is not None and not allow_removed:
        problems.extend(f"显式请求的书籍不存在，未执行发布验证：{key}"
                        for key in sorted(selected - found_selected))
    # Compare selected books with the whole source; unrelated collisions stay out of scope.
    selected_cn_names = {book.name for book in cn_books}
    for name, msg in find_identifier_duplicates(all_cn_books):
        if name not in selected_cn_names:
            continue
        if exempt(book_id(name), "identifier-unique"):
            continue
        problems.append(f"chinese-text/{name}: identifier-unique {msg}")
    term_result = None
    lines_cache: dict[Path, list[str]] = {}
    if require_reference and jp_root is None:
        problems.append("完整双语预检需要日文参考，请指定 --jp-root")
    if jp_root is not None:
        if not jp_root.is_dir():
            problems.append(f"日文参考目录不存在：{jp_root}")
        else:
            pair_struct_cache: dict[tuple[Path, Path], list[str]] = {}
            headers_cache: dict[tuple[Path, bool], dict[str, Path]] = {}
            cn_books_map = {book_id(b.name): b for b in cn_books if book_id(b.name)}
            jp_books_map = {
                book_id(b.name): b for b in side_books.get("japanese-text", []) if book_id(b.name)
            }
            if selected is not None:
                from epub_ids import japanese_book_id as _jp_wid
                target_jp_ids = {_jp_wid(w) for w in work_ids}
                jp_books_map = {k: v for k, v in jp_books_map.items() if k in target_jp_ids}
            else:
                cn_books_map = {book_id(b.name): b for b in all_cn_books if book_id(b.name)}
            try:
                _rows, bad, _checked = audit_roots(
                    cn_root,
                    jp_root,
                    work_ids if selected is not None else None,
                    lines_cache=lines_cache,
                    pair_struct_cache=pair_struct_cache,
                    cn_books=cn_books_map,
                    jp_books=jp_books_map,
                )
                problems.extend(f"{r[1]} {r[2]}: {r[5]}" for r in bad)
            except (OSError, UnicodeError, ValueError) as exc:
                problems.append(f"中日对齐检查失败：{exc}")
            # 结构与字符检查不覆盖术语回落；按配对原文与裁定表另查误形。
            try:
                cn_ids = {book_id(book.name) for book in cn_books}
                if cn_ids:
                    term_result = audit_term_coverage(
                        cn_root,
                        jp_root,
                        cn_ids,
                        exclude_headers=READ_ONLY_PAIR_HEADERS,
                        lines_cache=lines_cache,
                        pair_struct_cache=pair_struct_cache,
                        cn_books={k: v for k, v in cn_books_map.items() if k in cn_ids},
                        jp_books=jp_books_map,
                        headers_cache=headers_cache,
                    )
                term_rows = term_result.rows if term_result is not None else []
                problems.extend(
                    f"{r['book']} {r['file']}:{r['line']} 术语锚点 {r['anchor']} "
                    f"应作「{r['expected']}」，现含「{r['found']}」"
                    for r in term_rows)
                if require_reference and term_result is not None:
                    problems.extend(f"双语覆盖未完成：{message}" for message in term_result.incomplete)
            except (OSError, UnicodeError, ValueError) as exc:
                problems.append(f"术语锚点检查失败：{exc}")
            # 术语与注音格式都不覆盖「整句只剩术语」的截断形态，另查对话行。
            try:
                cn_ids = {book_id(book.name) for book in cn_books}
                if cn_ids:
                    paired_result = audit_paired_text(
                        cn_root,
                        jp_root,
                        cn_ids,
                        exclude_headers=READ_ONLY_PAIR_HEADERS,
                        lines_cache=lines_cache,
                        pair_struct_cache=pair_struct_cache,
                        cn_books={k: v for k, v in cn_books_map.items() if k in cn_ids},
                        jp_books=jp_books_map,
                        headers_cache=headers_cache,
                    )
                    problems.extend(
                        f"{r['book']} {r['file']}:{r['line']} 疑似整句截断（{r['detail']}）"
                        for r in paired_result.rows)
            except (OSError, UnicodeError, ValueError) as exc:
                problems.append(f"对照完整性检查失败：{exc}")
    scope = "容器/资源/单侧成品/字符规范化/译注/翻译规范 error 级"
    if term_result is not None:
        print(f"日文参考覆盖：已核对文件 {term_result.checked}；未核对文件 {term_result.skipped}；"
              f"豁免作品 {term_result.exempt_books}／单元 {term_result.exempt_units}；{term_result.status}")
        for note in term_result.notes:
            print(f"  [参考范围] {note}")
        if term_result.checked:
            scope += f"/中日模板与对齐/术语锚点/对照完整性（{term_result.status}）"
        else:
            scope += "（仅单侧；无适用日文逐行核验结果）"
    else:
        scope += "（仅单侧；无日文参考）" if jp_root is None else "（仅单侧；日文逐行核验未执行）"
    eff_illu_doc = illustration_doc
    if eff_illu_doc is None and DEFAULT_ILLUSTRATION_DOC.is_file():
        repo_root = DEFAULT_ILLUSTRATION_DOC.parent.parent
        auto_roots = {
            (repo_root / "EPUB").resolve(),
            (repo_root / ".cache" / "epub-work" / "chinese-text").resolve(),
        }
        if cn_root.resolve() in auto_roots:
            eff_illu_doc = DEFAULT_ILLUSTRATION_DOC
    if eff_illu_doc is not None and checked > 0:
        selected_ids = {book_id(book.name) for book in cn_books if book_id(book.name)}
        if selected_ids:
            has_jp_ref = jp_root is not None and jp_root.is_dir()
            _ic, illu_probs, illu_errs = check_illustration_mapping(
                eff_illu_doc,
                jp_root if has_jp_ref else None,
                cn_root=cn_root,
                books=selected_ids,
                check_jp=has_jp_ref,
                check_cn=True,
                lines_cache=lines_cache,
            )
            for err in illu_errs:
                problems.append(f"插图映射格式错误：{err}")
            cn_hit_imgs: list[str] = []
            for p in illu_probs:
                row = p["row"]
                suffix = f"（疑似移至 {p['suggest_file']}:{p['suggest']}）" if p.get("suggest_file") and p.get("suggest") else ""
                problems.append(f"插图映射[{row.get('卷号', '?')}]: {p['message']}{suffix}")
                if p.get("side") == "cn" and row.get("中文图片") not in {"", "—", None}:
                    cn_hit_imgs.append(f"{row.get('卷号')}/{row.get('中文图片')}")
            if cn_hit_imgs:
                uniq_imgs = ", ".join(dict.fromkeys(cn_hit_imgs))
                problems.append(
                    f"【插图文本联动提醒】受影响中文彩图（{uniq_imgs}）："
                    "请同步更新 docs/illustration-text-mapping.tsv 对应正文行号／原句（如涉及待重嵌状态或清单，同步 .md），并在最终回复末尾额外提醒受影响的中文插图"
                )
            scope += "／插图映射"

    print(f"发布预检：{checked} 本；{scope}；问题 {len(problems)} 条")
    for problem in problems:
        print(f"  [阻断] {problem}", file=sys.stderr)
    return not problems


def _positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("必须是 ≥1 的整数")
    return parsed


def _resolve_git_root(source: Path) -> Path:
    resolved = source.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / ".git").exists():
            return candidate
    return Path(__file__).resolve().parents[1]


def _resolve_illustration_doc(
    repo_root: Path, cn_root: Path, explicit_doc: Path | None
) -> Path | None:
    if explicit_doc is not None:
        return explicit_doc
    candidate = repo_root / "docs" / "illustration-text-mapping.md"
    if candidate.is_file():
        return candidate
    return DEFAULT_ILLUSTRATION_DOC if DEFAULT_ILLUSTRATION_DOC.is_file() else None


def _run_diff_illustration_scan(
    repo_root: Path,
    ref: str,
    cn_root: Path,
    doc: Path | None,
) -> bool:
    """运行插图改动影响扫描并按命中情况输出提醒；git 失败返回 False。"""
    if doc is None or not doc.is_file():
        return True
    result = scan_git_diff(ref, repo_root=repo_root, doc=doc, cn_root=cn_root)
    if result["error"]:
        print(f"错误：{result['error']}", file=sys.stderr)
        return False
    line_hits = result["line_hits"]
    heading_hits = result["heading_hits"]
    asset_hits = result["asset_hits"]
    total_hits = len(line_hits) + len(heading_hits) + len(asset_hits)
    print(
        f"插图改动影响扫描（基线 {ref}）：正文锚点命中 {len(line_hits)} 条／"
        f"目录标题联动 {len(heading_hits)} 处／插图资源变动 {len(asset_hits)} 项"
    )
    if total_hits:
        reminders: list[tuple[str, str, str]] = []
        for h in line_hits:
            for row in h["rows"]:
                reminders.append((
                    h["vol"],
                    row["中文图片"],
                    f"{h['file']}:{h['line']}｜当前状态={row['嵌字状态']}｜图上「{row['中文图片文字']}」",
                ))
        for h in heading_hits:
            reminders.append((
                h["vol"],
                h["contents_img"],
                f"{h['file']}:{h['line']} 修改了标题「{h['heading']}」（涉及目录彩图对照文本）",
            ))
        for rel in asset_hits:
            book_seg = next((p for p in Path(rel).parts if p.startswith("【") and "】" in p), "")
            vol = book_id(book_seg) if book_seg else Path(rel).stem
            reminders.append((vol or rel, Path(rel).name, f"直接变动：{rel}"))
        print_illustration_reminder(reminders)
    return True


def _check_prerelease_scope(repo: Path, assessment: TierAssessment) -> None:
    """在有预发布登记的真实归档内，按写入归属核对本批路径。"""
    if not (repo / CATALOG_DATA_PATH).is_file():
        return
    branch = current_git_branch(repo)
    books = preview_books(repo)
    if branch and branch.startswith("prerelease/"):
        key = branch.removeprefix("prerelease/")
        if key not in books:
            raise ValueError(f"{key} 未登记，先在 master 登记预发布作品")
        invalid = [*assessment.non_epub_files,
                   *(p for p in assessment.epub_files if not p.startswith(f"EPUB/{books[key]}/"))]
        if invalid:
            raise ValueError(f"预发布工作树只允许修改 {key} 成品，请拆分：" + "、".join(invalid))
    elif branch == "master":
        for path in assessment.epub_files:
            if any(path.startswith(f"EPUB/【{key}】") for key in books):
                raise ValueError(f"主线不能混入预发布稿：{path}")
        if set(assessment.non_epub_files) & {CATALOG_DATA_PATH, "docs/work-correspondence.md"}:
            from prerelease import check_guard
            check_guard(repo)


def _run_doc_gates_if_needed(
    assessment: TierAssessment,
    repo_root: Path,
    cn_root: Path,
    jp_root: Path | None,
    illu_doc: Path | None,
) -> list[str]:
    """根据受影响文档按需联动项目文档、说话习惯表与映射表检查。"""
    problems: list[str] = []
    if assessment.touched_docs or assessment.touched_rulings_or_habits or assessment.touched_mapping_doc:
        doc_issues = audit_project_docs(repo_root)
        print(f"项目文档联动检查：问题 {len(doc_issues)} 条")
        problems.extend(f"文档检查: {issue}" for issue in doc_issues)
    rulings_path = repo_root / "docs" / "translation-name-rulings.md"
    out_csv_path = repo_root / ".cache" / "character-speech-habits.csv"
    if any(p.startswith("docs/character-speech-") for p in assessment.non_epub_files):
        # 资料维护也显示位置漂移，但不参加原有说话习惯表的结构阻断。
        try:
            from speech_occurrences import read_ledger, verified_positions
            docs = repo_root / "docs"
            if jp_root is None:
                read_ledger(docs)
                print("[口癖位置未核验] 已读索引结构，缺少日文参考。")
            else:
                notices = []
                covered = verified_positions(docs, jp_root, set(), notices, audit=True)
                count = sum(len(group) for book in covered.values() for scope in book.values()
                            for group in scope.values())
                print(f"[口癖位置] 已核对日文位置 {count} 枚。")
                for note in notices:
                    print(f"[口癖位置未核验] {note}")
        except Exception as exc:
            print(f"[口癖位置未核验] {exc}", file=sys.stderr)
    if assessment.touched_rulings_or_habits:
        if rulings_path.is_file():
            try:
                wrote, rulings, habit_issues = export_speech_habits_csv(rulings_path, out_csv_path)
                print(f"说话习惯表结构联动检查（仅校表格，不检正文落地）：§6 {rulings} 条；问题 {len(habit_issues)} 条")
                problems.extend(f"说话习惯表: {issue}" for issue in habit_issues)
                if wrote:
                    print(f"  [自动刷新] 已单向生成本地说话习惯表：{out_csv_path}")
            except (ValueError, OSError) as exc:
                problems.append(f"说话习惯表检查失败：{exc}")
        elif repo_root == Path(__file__).resolve().parents[1]:
            habit_issues, rulings = check_speech_habits_files(DEFAULT_SPEECH_RULINGS)
            print(f"说话习惯表结构联动检查（仅校表格，不检正文落地）：§6 {rulings} 条；问题 {len(habit_issues)} 条")
            problems.extend(f"说话习惯表: {issue}" for issue in habit_issues)
    elif rulings_path.is_file() and not out_csv_path.is_file():
        try:
            wrote, _rulings, habit_issues = export_speech_habits_csv(rulings_path, out_csv_path)
            if wrote and not habit_issues:
                print(f"  [自动刷新] 已单向生成本地说话习惯表：{out_csv_path}")
        except (ValueError, OSError) as exc:
            print(f"  [警告] 自动生成本地说话习惯表失败：{exc}", file=sys.stderr)
    if assessment.tier == "G0" and assessment.touched_mapping_doc:
        eff_doc = _resolve_illustration_doc(repo_root, cn_root, illu_doc)
        if eff_doc is not None and cn_root.is_dir():
            has_jp = jp_root is not None and jp_root.is_dir()
            mapping_notes: list[str] = []
            ic, probs, errs = check_illustration_mapping(
                eff_doc,
                jp_root if has_jp else None,
                cn_root=cn_root,
                check_jp=has_jp,
                check_cn=True,
                notes=mapping_notes,
            )
            for note in mapping_notes:
                print(f"[提示] {note}")
            print(f"插图映射联动检查：已核锚点 {ic} 个／问题 {len(probs) + len(errs)} 条")
            problems.extend(f"插图映射格式错误：{err}" for err in errs)
            for p in probs:
                row = p["row"]
                suffix = f"（疑似移至 {p['suggest_file']}:{p['suggest']}）" if p.get("suggest_file") and p.get("suggest") else ""
                problems.append(f"插图映射[{row.get('卷号', '?')}]: {p['message']}{suffix}")
                if p.get("side") == "cn" and row.get("中文图片") not in ILLU_DASHES and row.get("中文图片") is not None:
                    problems.append(f"【插图文本联动提醒】受影响中文彩图（{row.get('卷号')}/{row.get('中文图片')}）")
    return problems


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="发布前只读预检，任一硬失败即阻断")
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1] / "EPUB")
    parser.add_argument("--jp-root", type=Path, help="完整双语预检的日文参考；缺省仅检查中文成品")
    parser.add_argument("--only-books", help="逗号分隔 side/书目录（支持 chinese-text/japanese-text 及 chinese/japanese 简写）")
    parser.add_argument("--jobs", type=_positive_int, default=None,
                        help="单侧单本检查并行进程数（默认自动：至少 8 本书时启用多进程）")
    parser.add_argument("--calibre", action="store_true", help="追加 calibre 完整结构校验，需要本机安装")
    parser.add_argument("--illustration-doc", type=Path, default=None,
                        help="显式指定插图文字映射文档路径（发布实库时默认自动核对）")
    parser.add_argument("--from-git", action="store_true",
                        help="自动识别 Git 改动范围与风险档位（G0–G3），并执行单入口门禁")
    parser.add_argument("--cross-book", action="store_true",
                        help="配合 --from-git，在 G1 也自动寻找未登记的跨卷同句")
    parser.add_argument("--diff", nargs="?", const="HEAD", default=None,
                        help="联动扫描相对 Git 基线（默认 HEAD）的插图改动影响；--from-git 同时据此复核裁定与呼应")
    parser.add_argument("--cn-only", action="store_true",
                        help="在 --from-git 模式下强制仅单侧检查（跳过自动挂载默认日文参考）")
    parser.add_argument("--require-jp", action="store_true",
                        help="要求日文参考必须就位且完整覆盖（否则非零失败）")
    args = parser.parse_args(argv)
    if args.cross_book and not args.from_git:
        parser.error("--cross-book 仅用于 --from-git")
    if args.cn_only and args.jp_root is not None:
        print("错误：--cn-only 与 --jp-root 不能同时使用", file=sys.stderr)
        return 2
    if not args.from_git and not args.source.is_dir():
        print(f"中文成品目录不存在：{args.source}", file=sys.stderr)
        return 2
    if args.jp_root is not None and not args.jp_root.is_dir():
        print(f"日文参考目录不存在：{args.jp_root}；请指定已解包的日文工作源。", file=sys.stderr)
        return 2
    keys: list[str] | None = None
    if args.only_books is not None:
        try:
            keys = parse_only_books(args.only_books)
        except ValueError as exc:
            print(f"错误: --only-books {exc}（正确写法：chinese-text/书目录）", file=sys.stderr)
            return 2

    repo_root = _resolve_git_root(args.source)
    diff_ref = args.diff if args.diff is not None else "HEAD"
    eff_jp_root = args.jp_root
    require_reference = args.jp_root is not None or args.require_jp

    if args.from_git:
        try:
            assessment = assess_git_changes(
                repo_root,
                ref=diff_ref,
                epub_root=args.source,
                book_filter=set(keys) if keys else None,
            )
            if args.source.resolve() == repo_root / "EPUB":
                _check_prerelease_scope(repo_root, assessment)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"错误：{exc}", file=sys.stderr)
            return 2
        for line in format_assessment(assessment):
            print(line)

        if eff_jp_root is None and not args.cn_only:
            auto_jp = japanese_reference(repo_root)
            if auto_jp.is_dir():
                eff_jp_root = auto_jp
            elif args.require_jp:
                print(f"错误：默认日文参考目录不存在：{auto_jp}", file=sys.stderr)
                return 2
            elif assessment.tier != "G0":
                print(f"[提示] 日文参考缓存缺失，本次按单侧预检执行（跳过中日逐行对比）：{auto_jp}")

        if assessment.tier == "G0":
            doc_problems = _run_doc_gates_if_needed(
                assessment, repo_root, args.source, eff_jp_root, args.illustration_doc
            )
            for problem in doc_problems:
                print(f"  [阻断] {problem}", file=sys.stderr)
            return 1 if doc_problems else 0

        if not args.source.is_dir():
            print(f"中文成品目录不存在：{args.source}", file=sys.stderr)
            return 2

        target_keys = keys if keys is not None else list(assessment.epub_books)
        # 独立于硬门禁。包括诊断自身失败在内，均不得改写原有预检结论。
        try:
            from proofread_review import review_git_changes
            review_git_changes(repo_root, args.source, eff_jp_root, diff_ref, assessment.epub_files,
                               cross_book=args.cross_book or assessment.tier != "G1")
        except Exception as exc:
            print(f"[裁定与呼应未核验] 改动复核未完成：{exc}", file=sys.stderr)
        eff_doc = _resolve_illustration_doc(repo_root, args.source, args.illustration_doc)
        ok = validate_publication(
            args.source,
            eff_jp_root,
            target_keys,
            require_reference=require_reference,
            jobs=args.jobs,
            illustration_doc=eff_doc,
        )
        diff_ok = _run_diff_illustration_scan(repo_root, diff_ref, args.source, eff_doc)
        if not diff_ok:
            return 2
        doc_problems = _run_doc_gates_if_needed(
            assessment, repo_root, args.source, eff_jp_root, eff_doc
        )
        for problem in doc_problems:
            print(f"  [阻断] {problem}", file=sys.stderr)
        if not ok or doc_problems:
            return 1
        if args.calibre:
            print(
                "提示：--from-git 模式下不整库跑 calibre，请按 G3 提示对受影响书目录单独运行 check_epub_validity.py。",
                file=sys.stderr,
            )
        return 0

    if not validate_publication(
        args.source,
        eff_jp_root,
        keys,
        require_reference=require_reference,
        jobs=args.jobs,
        illustration_doc=args.illustration_doc,
    ):
        return 1
    if args.diff is not None:
        eff_doc = _resolve_illustration_doc(repo_root, args.source, args.illustration_doc)
        if not _run_diff_illustration_scan(repo_root, args.diff, args.source, eff_doc):
            return 2
    if args.calibre:
        if keys:
            parser.error("--calibre 不与 --only-books 同用；请直接对选定书籍运行 check_epub_validity")
        return subprocess.run([sys.executable, str(Path(__file__).with_name("check_epub_validity.py")),
                               str(args.source), "--structural", "--strict"], check=False).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
