#!/usr/bin/env python3
"""管理、核验与变基单卷预发布分支及书目一致性。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import io
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import zipfile

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

if __package__:
    from .cli_output import configure_output
    from .epub_ids import book_id
    from .sync_core import (
        CATALOG_DATA_PATH,
        LOCAL_CACHE_REL,
        PRERELEASE_BRANCH_PREFIX,
        WORK_ID_RE,
        inspect_scope,
        japanese_reference,
        load_catalog_data,
        preview_books,
    )
    from .sync_lock import SyncLockBusy, cache_lock
else:
    from cli_output import configure_output
    from epub_ids import book_id
    from sync_core import (
        CATALOG_DATA_PATH,
        LOCAL_CACHE_REL,
        PRERELEASE_BRANCH_PREFIX,
        WORK_ID_RE,
        inspect_scope,
        japanese_reference,
        load_catalog_data,
        preview_books,
    )
    from sync_lock import SyncLockBusy, cache_lock

ROOT = TOOLS_DIR.parent
MASTER_REF = "refs/heads/master"
PRERELEASE_REF_PREFIX = "refs/heads/" + PRERELEASE_BRANCH_PREFIX


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="cmd", required=True)
    commands.add_parser("status", help="查看预发布登记、分支、工作树及越界改动")
    commands.add_parser("guard", help="核对正式归档、预发布登记与作品对照表一致性")
    chk = commands.add_parser("check", help="提取不可变提交中的单卷成品并执行预检")
    chk.add_argument("book", help="完整作品号（如 S3_12）")
    chk.add_argument("--require-jp", action="store_true", help="缺日文参考时阻断")
    rb = commands.add_parser("rebase", help="将干净且无越界的预发布工作树变基到 master")
    rb.add_argument("books", nargs="*", metavar="作品号", help="限定变基的完整作品号；省略时处理全部预发布分支")
    rb.add_argument("--dry-run", action="store_true", help="仅做冲突与状态预检并输出计划，不修改任何分支")
    pull = commands.add_parser("pull-scope", help="输出 pull.ps1 必须跳过的预发布中文作品号")
    pull.add_argument("--epub", type=Path, required=True)
    pull.add_argument("--cache", type=Path, required=True)
    return cli


_GIT_ENV_SCRUB = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
)


def _clean_git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in _GIT_ENV_SCRUB:
        env.pop(key, None)
    return env


def _git_run(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "core.quotepath=false", *args],
        capture_output=True,
        check=False,
        env=_clean_git_env(),
    )


def _git_bytes(root: Path, *args: str) -> bytes:
    result = _git_run(root, *args)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or f"git {args[0]} 失败")
    return result.stdout


def _git(root: Path, *args: str) -> str:
    return _git_bytes(root, *args).decode("utf-8").rstrip("\n")


def _archive_map(root: Path) -> dict[str, str]:
    epub_dir = root / "EPUB"
    if not epub_dir.is_dir():
        raise ValueError(f"缺少正式归档目录：{epub_dir}")
    books: dict[str, str] = {}
    for path in sorted(epub_dir.iterdir()):
        if not path.is_dir():
            continue
        uid = book_id(path.name)
        if not uid or uid in books:
            raise ValueError(f"正式书目作品号缺失或重复：{path.name}")
        books[uid] = path.name
    return books


def _worktree_map(root: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for block in _git(root, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(line.split(" ", 1) for line in block.split("\0") if " " in line)
        if "branch" in fields:
            result[fields["branch"]] = Path(fields["worktree"])
    return result


def _local_branches(root: Path) -> dict[str, str]:
    heads: dict[str, str] = {}
    for line in _git(root, "for-each-ref", "--format=%(refname) %(objectname)", PRERELEASE_REF_PREFIX).splitlines():
        ref, sha = line.split()
        key = ref.removeprefix(PRERELEASE_REF_PREFIX)
        if not WORK_ID_RE.fullmatch(key):
            raise ValueError(f"预发布分支名不是完整作品号：{ref}")
        heads[key] = sha
    return heads


def _inspect_branch(root: Path, directory: str, master: str, head: str) -> tuple[int, int, list[str], list[str]]:
    base = _git(root, "merge-base", master, head)
    behind, ahead = map(int, _git(root, "rev-list", "--left-right", "--count", f"{master}...{head}").split())
    changes = list(filter(None, _git(root, "diff", "--no-renames", "--name-only", "-z", base, head).split("\0")))
    prefix = f"EPUB/{directory}/"
    own = [p for p in changes if p.startswith(prefix)]
    foreign = [p for p in changes if not p.startswith(prefix)]
    return ahead, behind, own, foreign


def _extract_book_archive(root: Path, rev: str, directory: str, dest_root: Path) -> None:
    prefix = f"EPUB/{directory}"
    payload = _git_bytes(root, "-c", "core.quotepath=false", "archive", "--format=zip", rev, "--", prefix)
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        extracted = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            parts = PurePosixPath(info.filename).parts
            if (len(parts) < 3 or parts[0] != "EPUB" or parts[1] != directory
                    or "\\" in info.filename or ":" in info.filename
                    or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in parts)):
                raise ValueError(f"非法归档成员路径：{info.filename}")
            target = dest_root.joinpath(*parts[1:])
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(zf.read(info))
            extracted += 1
    if not extracted:
        raise ValueError(f"未在提交 {rev[:8]} 中找到成品：{directory}")


def check_guard(root: Path) -> int:
    data = load_catalog_data(root)
    if data is None:
        raise ValueError(f"缺少书目数据文件：{CATALOG_DATA_PATH}")
    previews = preview_books(root)
    archive = _archive_map(root)

    overlap = sorted(set(previews) & set(archive))
    if overlap:
        raise ValueError(f"正式归档混入预发布卷：{', '.join(overlap)}")

    catalog_done: dict[str, str] = {}
    for entry in data["books"]:
        status = entry.get("status")
        if status == "done":
            uid = entry["id"]
            title = entry.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError(f"{CATALOG_DATA_PATH} 中 {uid} 缺少书名")
            catalog_done[uid] = f"【{uid}】{title}"
        elif status != "pending":
            raise ValueError(f"{CATALOG_DATA_PATH} 中 {entry['id']} 状态未知：{status!r}")
    if catalog_done != archive:
        raise ValueError(f"{CATALOG_DATA_PATH} 的已成品条目与 EPUB/ 目录不一致")

    doc_path = root / "docs" / "work-correspondence.md"
    if doc_path.is_file():
        doc_done: dict[str, str] = {}
        doc_preview: dict[str, str] = {}
        seen_doc: set[str] = set()
        for line in doc_path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("| `S"):
                continue
            cols = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cols) != 5:
                raise ValueError(f"作品对照表列数有误：{line}")
            uid = cols[0].strip("`")
            if uid in seen_doc:
                raise ValueError(f"作品对照表存在重复作品号：{uid}")
            seen_doc.add(uid)
            status = cols[4]
            if status in ("✅ 已成品", "✅ 已成品（仅中文）"):
                doc_done[uid] = f"【{uid}】{cols[1]}"
            elif status == "📝 预发布":
                doc_preview[uid] = f"【{uid}】{cols[1]}"
        if doc_done != archive:
            raise ValueError("作品对照表已成品集合或书名与正式 EPUB 不符")
        if doc_preview != previews:
            raise ValueError("作品对照表预发布集合或书名与站点书目不符")

    print(f"正式归档 {len(archive)} 本、预发布登记 {len(previews)} 本，书目与归档一致且无重叠")
    return 0


def cmd_status(root: Path) -> int:
    released = _archive_map(root)
    previews = preview_books(root)
    refs_out = _git(root, "for-each-ref", "--format=%(refname) %(objectname)", MASTER_REF, PRERELEASE_REF_PREFIX)
    master = ""
    heads: dict[str, str] = {}
    for line in refs_out.splitlines():
        ref, sha = line.split()
        if ref == MASTER_REF:
            master = sha
        elif ref.startswith(PRERELEASE_REF_PREFIX):
            key = ref.removeprefix(PRERELEASE_REF_PREFIX)
            if not WORK_ID_RE.fullmatch(key):
                raise ValueError(f"预发布分支名不是完整作品号：{ref}")
            heads[key] = sha
    if not master:
        master = _git(root, "rev-parse", MASTER_REF)
    worktrees = _worktree_map(root)
    print(f"master {master[:8]}，正式 {len(released)} 本，预发布登记 {len(previews)} 本")
    all_uids = sorted(previews.keys() | heads.keys())
    to_inspect = [uid for uid in all_uids if uid in previews and uid in heads and not (uid in released and uid not in previews)]

    def _probe(uid: str) -> tuple[int, int, list[str], list[str], Path | None, bool]:
        ahead, behind, own, foreign = _inspect_branch(root, previews[uid], master, heads[uid])
        wt = worktrees.get(PRERELEASE_REF_PREFIX + uid)
        dirty = bool(wt and _git(wt, "status", "--porcelain"))
        return ahead, behind, own, foreign, wt, dirty

    inspected: dict[str, tuple[int, int, list[str], list[str], Path | None, bool]] = {}
    if len(to_inspect) >= 2:
        with ThreadPoolExecutor(max_workers=min(8, len(to_inspect))) as pool:
            for uid, info in zip(to_inspect, pool.map(_probe, to_inspect)):
                inspected[uid] = info
    else:
        for uid in to_inspect:
            inspected[uid] = _probe(uid)

    failed = False
    for uid in all_uids:
        if uid in released and uid not in previews and uid in heads:
            print(f"{uid} 已入库，可按需清理本地恢复分支 {PRERELEASE_BRANCH_PREFIX}{uid}")
            continue
        if uid not in previews:
            print(f"[{uid}] 未在 {CATALOG_DATA_PATH} 登记的本地预发布分支", file=sys.stderr)
            failed = True
            continue
        if uid not in heads:
            print(f"[{uid}] 已登记预发布但缺少本地分支 {PRERELEASE_BRANCH_PREFIX}{uid}", file=sys.stderr)
            failed = True
            continue
        ahead, behind, own, foreign, wt, dirty = inspected[uid]
        state = ("需拆分" if foreign else "制作中" if not own else
                 "待变基" if behind else "单卷")
        note = ""
        if wt:
            note = f"  {wt}" + ("（有未提交修改）" if dirty else "")
        print(f"{uid} {heads[uid][:8]} +{ahead}/-{behind}  本卷 {len(own)} 文件，越界 {len(foreign)}  {state}{note}")
        for path in foreign:
            print(f"  越界文件：{path}")
            failed = True
    return int(failed)


def cmd_check(root: Path, uid: str, *, require_jp: bool) -> int:
    if not WORK_ID_RE.fullmatch(uid):
        raise ValueError(f"需要完整作品号：{uid}")
    previews = preview_books(root)
    if uid not in previews:
        raise ValueError(f"{uid} 未在 {CATALOG_DATA_PATH} 标为预发布")
    directory = previews[uid]
    if uid in _archive_map(root):
        raise ValueError(f"{uid} 已正式入库，请在 master 维护")
    master = _git(root, "rev-parse", MASTER_REF)
    head = _git(root, "rev-parse", "--verify", PRERELEASE_REF_PREFIX + uid)
    ahead, behind, own, foreign = _inspect_branch(root, directory, master, head)
    if foreign:
        raise ValueError(f"{uid} 混入其他改动，须先拆分：" + "、".join(foreign))
    if not own:
        raise ValueError(f"{uid} 尚无本卷成品")
    if behind:
        print(f"[提示] {uid} 落后 master {behind} 笔（当前 +{ahead}/-{behind}，建议适时 rebase）")

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        _extract_book_archive(root, head, directory, tmp_path)
        cmd = [
            sys.executable,
            str(TOOLS_DIR / "publish_preflight.py"),
            "--source", str(tmp_path),
            "--only-books", "chinese-text/" + directory,
            "--illustration-doc", str(root / "docs" / "illustration-text-mapping.md"),
        ]
        jp = japanese_reference(root)
        if jp.is_dir():
            cmd += ["--jp-root", str(jp)]
        if require_jp:
            cmd.append("--require-jp")
        if subprocess.run(cmd, cwd=root).returncode:
            raise ValueError("publish_preflight.py 未通过")

        from check_epub_health import exempt, find_identifier_duplicates
        books = [path for path in (root / "EPUB").iterdir() if path.is_dir()]
        for name, problem in find_identifier_duplicates([*books, tmp_path / directory]):
            if name == directory and not exempt(uid, "identifier-unique"):
                raise ValueError(f"{name}：{problem}")

    print(f"{uid}（{head[:8]}）校验通过")
    return 0


def _worktree_in_progress_reasons(wt: Path) -> list[str]:
    wt_git_dir = Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-dir"))
    checks = (
        (("rebase-merge", "rebase-apply"), "正在进行的 rebase"),
        (("MERGE_HEAD",), "正在进行的 merge"),
        (("CHERRY_PICK_HEAD",), "正在进行的 cherry-pick"),
        (("REVERT_HEAD",), "正在进行的 revert"),
        (("BISECT_LOG",), "正在进行的 bisect"),
        (("index.lock",), "Git 索引锁（index.lock，可能有其他进程正在操作）"),
    )
    return [label for names, label in checks if any((wt_git_dir / name).exists() for name in names)]


def _inspect_commit_foreign_files(root: Path, directory: str, base: str, head: str) -> list[tuple[str, list[str]]]:
    prefix = f"EPUB/{directory}/"
    result: list[tuple[str, list[str]]] = []
    raw = _git_bytes(
        root, "log", "--reverse", "--no-renames", "--name-only", "-z", "--format=%x01%H", f"{base}..{head}"
    ).decode("utf-8", "replace")
    for block in raw.split("\x01"):
        if not block:
            continue
        tokens = block.split("\0")
        sha = tokens[0].strip()
        if not sha:
            continue
        paths: list[str] = []
        for idx, tok in enumerate(tokens[1:]):
            p = tok.lstrip("\n") if idx == 0 else tok
            if p and not p.startswith(prefix):
                paths.append(p)
        if paths:
            result.append((sha, paths))
    return result


def _master_book_conflicts(root: Path, master: str, uid: str, directory: str) -> list[str]:
    names = filter(None, _git(root, "ls-tree", "-z", "-d", "--name-only", master, "EPUB/").split("\0"))
    conflicts: list[str] = []
    for path in names:
        name = path.removeprefix("EPUB/")
        if name == directory or book_id(name) == uid:
            conflicts.append(path)
    return conflicts


def _format_paths(paths: list[str], limit: int = 5) -> str:
    shown = "、".join(paths[:limit])
    return f"{shown} 等共 {len(paths)} 项" if len(paths) > limit else shown


def _run_rebase_with_abort(
    wt: Path, target_rev: str, before_head: str, branch_ref: str
) -> tuple[bool, list[str]]:
    res = _git_run(wt, "rebase", target_rev)
    if res.returncode == 0:
        return True, []

    diagnostics: list[str] = []
    wt_git_dir = Path(_git(wt, "rev-parse", "--path-format=absolute", "--git-dir"))
    stopped_sha = ""
    for candidate in (wt_git_dir / "rebase-merge" / "stopped-sha", wt_git_dir / "rebase-apply" / "original-commit"):
        if candidate.is_file():
            stopped_sha = candidate.read_text(encoding="utf-8", errors="replace").strip()
            if stopped_sha:
                break
    if stopped_sha:
        info_res = _git_run(wt, "show", "-s", "--format=%h %s", stopped_sha)
        info = info_res.stdout.decode("utf-8", "replace").strip() if info_res.returncode == 0 else stopped_sha[:8]
        diagnostics.append(f"  冲突提交：{info}")

    unmerged_res = _git_run(wt, "diff", "--name-only", "--diff-filter=U", "-z")
    if unmerged_res.returncode == 0:
        unmerged = [p for p in unmerged_res.stdout.decode("utf-8", "replace").split("\0") if p]
        if unmerged:
            diagnostics.append(f"  冲突文件（{len(unmerged)} 个）：{_format_paths(unmerged, limit=10)}")

    raw_lines = [
        ln.strip()
        for ln in (res.stderr.decode("utf-8", "replace") + "\n" + res.stdout.decode("utf-8", "replace")).splitlines()
        if ln.strip()
    ]
    for ln in raw_lines[:6]:
        diagnostics.append(f"  git：{ln}")

    if (wt_git_dir / "rebase-merge").exists() or (wt_git_dir / "rebase-apply").exists():
        abort_res = _git_run(wt, "rebase", "--abort")
        head_res = _git_run(wt, "rev-parse", "HEAD")
        sym_res = _git_run(wt, "symbolic-ref", "-q", "HEAD")
        cur_head = head_res.stdout.decode("utf-8", "replace").strip() if head_res.returncode == 0 else ""
        cur_sym = sym_res.stdout.decode("utf-8", "replace").strip() if sym_res.returncode == 0 else ""
        if abort_res.returncode == 0 and cur_head == before_head and cur_sym == branch_ref:
            diagnostics.append(f"  已自动执行 git rebase --abort，工作树已恢复至变基前提交 {before_head[:8]}")
        else:
            abort_err = abort_res.stderr.decode("utf-8", "replace").strip()
            diagnostics.append(
                f"  [严重] 自动回滚未完全确认（当前 HEAD={cur_head[:8] or '未知'}，分支={cur_sym or '游离'}）"
                + (f"：{abort_err}" if abort_err else "")
                + f"；请手工执行 git -C \"{wt}\" rebase --abort"
            )
    else:
        diagnostics.append(f"  工作树未进入 rebase 中间态（变基前提交 {before_head[:8]}）")
    return False, diagnostics


def _preview_merge_tree_conflicts(root: Path, base: str, master: str, head: str) -> list[str] | None:
    """在支持 --write-tree --merge-base 的 Git 上只读探测潜在冲突。"""
    res = _git_run(root, "merge-tree", "--write-tree", "--name-only", "--merge-base", base, master, head)
    if res.returncode == 0:
        return []
    if res.returncode != 1:
        return None
    lines = res.stdout.decode("utf-8", "replace").splitlines()
    conflicts: list[str] = []
    if len(lines) > 1:
        for ln in lines[1:]:
            if not ln.strip():
                break
            conflicts.append(ln.strip())
    if not conflicts:
        conflicts = [ln.strip() for ln in lines if "CONFLICT" in ln]
    return conflicts or ["存在未知合并冲突"]


def cmd_rebase(root: Path, books: list[str], *, dry_run: bool) -> int:
    master = _git(root, "rev-parse", "--verify", MASTER_REF)
    released = _archive_map(root)
    previews = preview_books(root)
    heads = _local_branches(root)
    worktrees = _worktree_map(root)

    master_wt = worktrees.get(MASTER_REF)
    if master_wt and master_wt.is_dir():
        reasons = _worktree_in_progress_reasons(master_wt)
        if reasons:
            raise ValueError(f"主工作树正处于未完成操作或被锁（{'、'.join(reasons)}），请先完成或中止后再执行变基")

    if books:
        targets: list[str] = []
        seen: set[str] = set()
        for uid in books:
            if not WORK_ID_RE.fullmatch(uid):
                raise ValueError(f"需要完整作品号：{uid}")
            if uid in seen:
                continue
            seen.add(uid)
            if uid in released and uid not in previews:
                raise ValueError(f"{uid} 已正式入库，请在 master 维护")
            if uid not in previews:
                raise ValueError(f"{uid} 未在 {CATALOG_DATA_PATH} 标为预发布")
            targets.append(uid)
    else:
        targets = sorted(previews.keys() | heads.keys())

    action = "预览" if dry_run else "变基"
    print(f"master {master[:8]}，计划{action} {len(targets)} 个预发布分支")
    rebased = skipped = blocked = 0

    for uid in targets:
        if uid in released and uid not in previews:
            print(f"[跳过] {uid} 已正式入库，跳过变基，可按需清理本地分支 {PRERELEASE_BRANCH_PREFIX}{uid}")
            skipped += 1
            continue
        if uid not in previews:
            print(f"[阻断] {uid} 未在 {CATALOG_DATA_PATH} 登记的本地预发布分支，拒绝变基", file=sys.stderr)
            blocked += 1
            continue
        if uid not in heads:
            print(f"[阻断] {uid} 已登记预发布但缺少本地分支 {PRERELEASE_BRANCH_PREFIX}{uid}", file=sys.stderr)
            blocked += 1
            continue

        directory = previews[uid]
        branch_ref = PRERELEASE_REF_PREFIX + uid
        head = heads[uid]

        master_conflicts = _master_book_conflicts(root, master, uid, directory)
        if master_conflicts:
            print(
                f"[阻断] {uid} 已存在于 master 的 EPUB/（{'、'.join(master_conflicts)}），"
                "与预发布分支冲突（分支打架），请核对是否已转正或存在重复目录",
                file=sys.stderr,
            )
            blocked += 1
            continue

        wt = worktrees.get(branch_ref)
        if wt is None:
            print(
                f"[阻断] {uid} 未挂载独立 Git worktree，请先执行 "
                f"git worktree add <独立路径> {PRERELEASE_BRANCH_PREFIX}{uid} 后再变基",
                file=sys.stderr,
            )
            blocked += 1
            continue
        if not wt.is_dir():
            print(f"[阻断] {uid} 关联工作树目录不存在（{wt}），请先修复或清理 worktree", file=sys.stderr)
            blocked += 1
            continue
        if not (wt / ".git").is_file():
            print(f"[阻断] {uid} 检出在主工作树（{wt}），违反独立 worktree 隔离规范，拒绝变基", file=sys.stderr)
            blocked += 1
            continue

        sym_res = _git_run(wt, "symbolic-ref", "-q", "HEAD")
        cur_ref = sym_res.stdout.decode("utf-8", "replace").strip() if sym_res.returncode == 0 else ""
        if cur_ref != branch_ref:
            print(
                f"[阻断] {uid} 工作树当前检出不是 {branch_ref}（当前 {cur_ref or '游离 HEAD'}），已跳过（{wt}）",
                file=sys.stderr,
            )
            blocked += 1
            continue

        in_progress = _worktree_in_progress_reasons(wt)
        if in_progress:
            print(f"[阻断] {uid} 工作树正处于异常或并发状态（{'、'.join(in_progress)}），已跳过（{wt}）", file=sys.stderr)
            blocked += 1
            continue

        status_out = _git_run(wt, "status", "--porcelain").stdout.decode("utf-8", "replace")
        dirty_lines = [ln for ln in status_out.splitlines() if ln.strip()]
        if dirty_lines:
            print(
                f"[阻断] {uid} 工作树存在未提交改动（{_format_paths(dirty_lines)}），已跳过；请先提交或清理 {wt}",
                file=sys.stderr,
            )
            blocked += 1
            continue

        base = _git(root, "merge-base", master, head)
        ahead, behind, own, foreign = _inspect_branch(root, directory, master, head)
        master_changes = set(filter(None, _git(root, "diff", "--no-renames", "--name-only", "-z", base, master).split("\0")))
        commit_foreign = _inspect_commit_foreign_files(root, directory, base, head)
        all_commit_foreign = {p for _, paths in commit_foreign for p in paths}
        master_book_touched = sorted(p for p in master_changes if p.startswith(f"EPUB/{directory}/"))

        if foreign or commit_foreign or master_book_touched:
            overlap = sorted((set(foreign) | all_commit_foreign) & master_changes)
            print(f"[阻断] {uid} 存在越界改动或与 master 分支打架，拒绝自动变基（{wt}）：", file=sys.stderr)
            if overlap:
                print(f"  双向修改／分支打架文件：{_format_paths(overlap, limit=10)}", file=sys.stderr)
            if foreign:
                print(f"  净 diff 越界文件：{_format_paths(foreign, limit=10)}", file=sys.stderr)
            elif commit_foreign:
                print("  净 diff 无越界，但历史中间提交触碰了越界文件：", file=sys.stderr)
                for sha, paths in commit_foreign[:5]:
                    print(f"    {sha[:8]}：{_format_paths(paths, limit=6)}", file=sys.stderr)
                if len(commit_foreign) > 5:
                    print(f"    其余 {len(commit_foreign) - 5} 笔提交略", file=sys.stderr)
            if master_book_touched:
                print(f"  master 亦修改了本卷目录：{_format_paths(master_book_touched, limit=10)}", file=sys.stderr)
            print(f"  建议：先将越界或冲突改动拆分回 master，或在 {wt} 手工处理后重试", file=sys.stderr)
            blocked += 1
            continue

        merges = list(filter(None, _git(root, "rev-list", "--merges", f"{master}..{head}").splitlines()))
        if merges:
            short_merges = "、".join(m[:8] for m in merges[:5])
            suffix = f" 等共 {len(merges)} 个" if len(merges) > 5 else ""
            print(
                f"[阻断] {uid} 历史包含 {len(merges)} 个合并提交（{short_merges}{suffix}），"
                f"自动线性变基可能引发冲突或改动丢失，请在 {wt} 手工核查并变基",
                file=sys.stderr,
            )
            blocked += 1
            continue

        if behind == 0:
            print(f"[跳过] {uid} 已基于最新 master {master[:8]}（+{ahead}/-0，无需变基）")
            skipped += 1
            continue

        if dry_run:
            mt_conflicts = _preview_merge_tree_conflicts(root, base, master, head)
            if mt_conflicts:
                print(
                    f"[阻断] {uid} 预检检测到合并冲突（分支打架）：{_format_paths(mt_conflicts, limit=10)}",
                    file=sys.stderr,
                )
                blocked += 1
                continue
            print(f"[预览] {uid} 将变基至 master {master[:8]}（当前 +{ahead}/-{behind}，{wt}）")
            rebased += 1
            continue

        before_book_tree = _git(root, "rev-parse", f"{head}:EPUB/{directory}") if own else ""
        cache_dir = wt / LOCAL_CACHE_REL
        try:
            if cache_dir.is_dir():
                with cache_lock(cache_dir):
                    ok, diagnostics = _run_rebase_with_abort(wt, master, head, branch_ref)
            else:
                ok, diagnostics = _run_rebase_with_abort(wt, master, head, branch_ref)
        except SyncLockBusy as exc:
            print(f"[阻断] {uid} {exc}", file=sys.stderr)
            blocked += 1
            continue

        if not ok:
            print(f"[阻断] {uid} 变基发生冲突或异常（分支打架，{wt}）：", file=sys.stderr)
            for line in diagnostics:
                print(line, file=sys.stderr)
            blocked += 1
            continue

        after_head = _git(root, "rev-parse", branch_ref)
        after_ahead, after_behind, _, after_foreign = _inspect_branch(root, directory, master, after_head)
        after_book_tree = _git(root, "rev-parse", f"{after_head}:EPUB/{directory}") if own else ""
        if after_behind != 0 or after_foreign or (before_book_tree and after_book_tree != before_book_tree):
            print(
                f"[阻断] {uid} 变基后校验未通过（+{after_ahead}/-{after_behind}，越界 {len(after_foreign)}，"
                f"目录树{'一致' if after_book_tree == before_book_tree else '不一致'}）；"
                f"可回退：git -C \"{wt}\" reset --hard {head[:8]}",
                file=sys.stderr,
            )
            blocked += 1
            continue

        tree_note = f"，本卷目录树一致 {after_book_tree[:10]}" if after_book_tree else ""
        print(f"[完成] {uid} 已变基至 master {master[:8]}（{head[:8]} -> {after_head[:8]}，+{after_ahead}/-0{tree_note}）")
        rebased += 1

    print(f"汇总：{action} {rebased} 个，跳过 {skipped} 个，阻断 {blocked} 个")
    return 1 if blocked else 0


def run(root: Path, args: argparse.Namespace) -> int:
    if args.cmd == "guard":
        return check_guard(root)
    if args.cmd == "status":
        return cmd_status(root)
    if args.cmd == "check":
        return cmd_check(root, args.book, require_jp=args.require_jp)
    if args.cmd == "rebase":
        return cmd_rebase(root, args.books, dry_run=args.dry_run)
    for wid in sorted(inspect_scope(args.epub, args.cache, mode="A").excluded):
        print(wid)
    return 0


def main(argv: list[str] | None = None) -> int:
    configure_output()
    try:
        return run(ROOT, parser().parse_args(argv))
    except (OSError, ValueError) as exc:
        print(f"[阻断] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
