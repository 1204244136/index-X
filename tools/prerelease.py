#!/usr/bin/env python3
"""只读管理与核验单卷预发布分支及书目一致性。"""
from __future__ import annotations

import argparse
import io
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
        PRERELEASE_BRANCH_PREFIX,
        WORK_ID_RE,
        inspect_scope,
        japanese_reference,
        load_catalog_data,
        preview_books,
    )
else:
    from cli_output import configure_output
    from epub_ids import book_id
    from sync_core import (
        CATALOG_DATA_PATH,
        PRERELEASE_BRANCH_PREFIX,
        WORK_ID_RE,
        inspect_scope,
        japanese_reference,
        load_catalog_data,
        preview_books,
    )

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
    pull = commands.add_parser("pull-scope", help="输出 pull.ps1 必须跳过的预发布中文作品号")
    pull.add_argument("--epub", type=Path, required=True)
    pull.add_argument("--cache", type=Path, required=True)
    return cli


def _git_bytes(root: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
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
    master = _git(root, "rev-parse", MASTER_REF)
    released = _archive_map(root)
    previews = preview_books(root)
    heads = _local_branches(root)
    worktrees = _worktree_map(root)
    print(f"master {master[:8]}，正式 {len(released)} 本，预发布登记 {len(previews)} 本")
    failed = False
    for uid in sorted(previews.keys() | heads.keys()):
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
        ahead, behind, own, foreign = _inspect_branch(root, previews[uid], master, heads[uid])
        state = ("需拆分" if foreign else "制作中" if not own else
                 "待整理" if behind or ahead != 1 else "单卷")
        wt = worktrees.get(PRERELEASE_REF_PREFIX + uid)
        note = ""
        if wt:
            note = f"  {wt}" + ("（有未提交修改）" if _git(wt, "status", "--porcelain") else "")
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


def run(root: Path, args: argparse.Namespace) -> int:
    if args.cmd == "guard":
        return check_guard(root)
    if args.cmd == "status":
        return cmd_status(root)
    if args.cmd == "check":
        return cmd_check(root, args.book, require_jp=args.require_jp)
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
