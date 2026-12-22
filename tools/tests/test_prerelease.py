"""预发布书目、只读守门检查、独立 worktree 同步边界与拉取隔离测试。"""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "tests"))

import prerelease as pr
import publish
import publish_auto
import publish_epub
import sync_core
from manifest import load_manifest, save_manifest, scan_cache, scan_epub
from sync_core import (
    CATALOG_DATA_PATH,
    CATALOG_PREFIX,
    LOCAL_CACHE_REL,
    ONEDRIVE_DEFAULTS,
    inspect_scope,
    load_catalog_data,
    preview_books,
    validate_work_entry,
)
from test_publish_auto import BOOK_CN, BOOK_CN2, Fixture


def _git(root: Path, *args: str) -> str:
    res = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if res.returncode:
        raise AssertionError(res.stderr.decode("utf-8", "replace") or f"git {args[0]} failed")
    return res.stdout.decode("utf-8").rstrip("\n")


def _catalog_text(books: list[dict]) -> str:
    return CATALOG_PREFIX + json.dumps({"series": [], "books": books}, ensure_ascii=False) + ";\n"


class CatalogPreviewTests(unittest.TestCase):
    def test_ids_and_entries(self):
        for uid in ("S5_03_01", "S6_22.06.10", "S3_12"):
            validate_work_entry(uid, f"【{uid}】书名")
        for uid in ("S5_03", "S6_22", "s3_12", "S3_12/other", "S3_12_01"):
            with self.assertRaises(ValueError):
                validate_work_entry(uid, f"【{uid}】书名")
        for name in ("【S3_13】错误", "【S3_12】", "【S3_12】../书", "【S3_12】书,书", "【S3_12】*"):
            with self.assertRaises(ValueError):
                validate_work_entry("S3_12", name)

    def test_corrupt_and_conflicting_catalog_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cat = root / CATALOG_DATA_PATH
            cat.parent.mkdir(parents=True)
            self.assertEqual(preview_books(root), {})
            self.assertIsNone(load_catalog_data(root))
            for bad in (
                "not-catalog",
                CATALOG_PREFIX + "[]",
                CATALOG_PREFIX + '{"books": [{"id": "S3_12", "status": "done", "preview": true, "title": "A"}]};\n',
                CATALOG_PREFIX + '{"books": [{"id": "S3_12", "status": "pending", "preview": "yes", "title": "A"}]};\n',
                CATALOG_PREFIX + '{"books": [{"id": "S3_12", "status": "pending", "title": "A"}, {"id": "S3_12", "status": "pending", "title": "B"}]};\n',
            ):
                cat.write_text(bad, encoding="utf-8")
                with self.assertRaises(ValueError):
                    preview_books(root)

    def test_guard_validates_archive_catalog_and_correspondence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "EPUB" / "【S1_01】第一卷").mkdir(parents=True)
            (root / "site").mkdir()
            (root / "docs").mkdir()
            books = [
                {"id": "S1_01", "series": "S1", "title": "第一卷", "source": "台版", "status": "done", "note": ""},
                {"id": "S3_12", "series": "S3", "title": "第十二卷", "source": "网翻", "status": "pending", "note": "", "preview": True},
            ]
            (root / CATALOG_DATA_PATH).write_text(_catalog_text(books), encoding="utf-8")
            (root / "docs" / "work-correspondence.md").write_text(
                "# 对应表\n"
                "| `S1_01` | 第一卷 | JP1 | 台版 | ✅ 已成品 |\n"
                "| `S3_12` | 第十二卷 | JP12 | 网翻 | 📝 预发布 |\n",
                encoding="utf-8",
            )
            self.assertEqual(pr.check_guard(root), 0)

            # 混入预发布目录立即阻断
            (root / "EPUB" / "【S3_12】第十二卷").mkdir()
            with self.assertRaisesRegex(ValueError, "混入预发布卷"):
                pr.check_guard(root)
            (root / "EPUB" / "【S3_12】第十二卷").rmdir()

            # 对照表书名或状态不一致即阻断
            (root / "docs" / "work-correspondence.md").write_text(
                "| `S1_01` | 改名 | JP1 | 台版 | ✅ 已成品 |\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                pr.check_guard(root)


class PrereleaseGuardCliTests(unittest.TestCase):
    key, name = "S3_12", "【S3_12】第十二卷"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        _git(self.root, "init", "-q", "-b", "master")
        _git(self.root, "config", "user.email", "test@example.invalid")
        _git(self.root, "config", "user.name", "Test")
        _git(self.root, "config", "commit.gpgsign", "false")
        _git(self.root, "config", "core.autocrlf", "false")
        books = [
            {"id": "S3_11", "series": "S3", "title": "前卷", "source": "网翻", "status": "done", "note": ""},
            {"id": self.key, "series": "S3", "title": "第十二卷", "source": "网翻", "status": "pending", "note": "", "preview": True},
        ]
        self._write(CATALOG_DATA_PATH, _catalog_text(books).encode("utf-8"))
        self._write("EPUB/【S3_11】前卷/OEBPS/Text/S3_11-01.xhtml", b"<p>old</p>\n")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "base")
        _git(self.root, "switch", "-qc", "prerelease/" + self.key)
        self.book_file = f"EPUB/{self.name}/OEBPS/Text/S3_12-01.xhtml"
        self._write(self.book_file, "<p>校订正文</p>\n".encode("utf-8"))
        self._write(f"EPUB/{self.name}/OEBPS/content.opf", b"<package unique-identifier=\"u\"><dc:identifier id=\"u\">urn:uuid:1111</dc:identifier></package>\n")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "import S3_12")
        _git(self.root, "switch", "-q", "master")

    def _write(self, rel: str, data: bytes) -> None:
        dest = self.root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def _cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pr.run(self.root, pr.parser().parse_args(args))
        return code, out.getvalue(), err.getvalue()

    def test_status_and_check_extract_and_detect_foreign_and_uuid_dup(self):
        code, out, _ = self._cli("status")
        self.assertEqual(code, 0, out)
        self.assertIn("S3_12", out)
        self.assertIn("单卷", out)

        real_run = subprocess.run
        preflight_calls = []

        def run_side_effect(cmd, *args, **kwargs):
            if len(cmd) > 1 and "publish_preflight.py" in str(cmd[1]):
                preflight_calls.append(cmd)
                src = Path(cmd[cmd.index("--source") + 1])
                self.assertTrue((src / self.name / "OEBPS/Text/S3_12-01.xhtml").is_file())
                return subprocess.CompletedProcess(cmd, 0)
            return real_run(cmd, *args, **kwargs)

        with patch.object(pr.subprocess, "run", side_effect=run_side_effect), \
                patch("check_epub_health.find_identifier_duplicates", return_value=[]):
            code, out, _ = self._cli("check", self.key)
        self.assertEqual(code, 0, out)
        self.assertIn("校验通过", out)
        self.assertIn("chinese-text/" + self.name, preflight_calls[0])

        with patch.object(pr.subprocess, "run", side_effect=run_side_effect), \
                patch("check_epub_health.find_identifier_duplicates", return_value=[(self.name, "duplicate uuid")]):
            with self.assertRaisesRegex(ValueError, "duplicate uuid"):
                pr.run(self.root, pr.parser().parse_args(["check", self.key]))

        # 混入越界改动时，status 返回 1 且 check 阻断
        _git(self.root, "switch", "-q", "prerelease/" + self.key)
        self._write("tools/extra.py", b"# leak\n")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "leak")
        _git(self.root, "switch", "-q", "master")
        code, out, _ = self._cli("status")
        self.assertEqual(code, 1)
        self.assertIn("需拆分", out)
        self.assertIn("tools/extra.py", out)
        with self.assertRaisesRegex(ValueError, "混入其他改动"):
            pr.run(self.root, pr.parser().parse_args(["check", self.key]))

    def test_status_allows_multiple_ahead_commits_and_flags_behind_master(self):
        _git(self.root, "switch", "-q", "prerelease/" + self.key)
        self._write(self.book_file, "<p>第二笔校订</p>\n".encode("utf-8"))
        _git(self.root, "add", self.book_file)
        _git(self.root, "commit", "-qm", "revise S3_12")
        _git(self.root, "switch", "-q", "master")

        code, out, _ = self._cli("status")
        self.assertEqual(code, 0, out)
        self.assertIn("+2/-0", out)
        self.assertIn("单卷", out)
        self.assertNotIn("待变基", out)
        self.assertNotIn("待整理", out)

        self._write("docs/note.md", b"master update\n")
        _git(self.root, "add", "docs/note.md")
        _git(self.root, "commit", "-qm", "advance master")

        code, out, _ = self._cli("status")
        self.assertEqual(code, 0, out)
        self.assertIn("+2/-1", out)
        self.assertIn("待变基", out)

    def test_preflight_from_git_blocks_cross_branch_leak(self):
        from publish_preflight import main as preflight_main
        args = ["--source", str(self.root / "EPUB"), "--from-git"]
        self._write(self.book_file, b"<p>leak</p>\n")
        with patch("publish_preflight.validate_publication") as validate:
            self.assertNotEqual(preflight_main(args), 0)
            validate.assert_not_called()
        (self.root / self.book_file).unlink()
        _git(self.root, "switch", "-q", "prerelease/" + self.key)
        self._write("tools/other.py", b"shared")
        with patch("publish_preflight.validate_publication") as validate:
            self.assertNotEqual(preflight_main(args), 0)
            validate.assert_not_called()


class PrereleaseSyncGuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.master, self.preview = self.root / "main", self.root / "preview"
        self.cache = self.master / LOCAL_CACHE_REL
        self.local = self.preview / LOCAL_CACHE_REL
        self.key = f"chinese-text/{BOOK_CN}"
        catalog = _catalog_text([
            {"id": "S1_01", "series": "S1", "title": BOOK_CN.removeprefix("【S1_01】"), "source": "网翻", "status": "pending", "note": "", "preview": True},
            {"id": "S1_02", "series": "S1", "title": BOOK_CN2.removeprefix("【S1_02】"), "source": "台版", "status": "done", "note": ""},
        ])
        for root in (self.master, self.preview):
            (root / "EPUB").mkdir(parents=True)
            (root / "site").mkdir(parents=True)
            (root / CATALOG_DATA_PATH).write_text(catalog, encoding="utf-8")
        _git(self.master, "init", "-q", "-b", "master")
        _git(self.preview, "init", "-q", "-b", "prerelease/S1_01", "--separate-git-dir", str(self.root / "preview-git"))
        for root in (self.master, self.preview):
            _git(root, "config", "core.autocrlf", "false")
            _git(root, "config", "commit.gpgsign", "false")
            _git(root, "config", "user.name", "Test")
            _git(root, "config", "user.email", "test@example.invalid")
            Fixture._populate(root / "EPUB" / BOOK_CN2, "<p>旧卷</p>")
            if root == self.preview:
                Fixture._populate(root / "EPUB" / BOOK_CN, "<p>新卷</p>")
            _git(root, "add", "EPUB", "site")
            _git(root, "commit", "-qm", "fixture")
        for name in (BOOK_CN, BOOK_CN2):
            shutil.copytree(self.preview / "EPUB" / name, self.cache / "chinese-text" / name)
        save_manifest(self.cache)
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))
        self.enterContext(contextlib.redirect_stderr(self.output))

    def command(self, module, *extra: str, master=False, cache=None):
        root = self.master if master else self.preview
        args = ["--epub", str(root / "EPUB"), "--cache", str(cache or root / LOCAL_CACHE_REL)]
        return module.main(args + list(extra))

    def test_first_sync_and_isolation_in_preview_worktree(self):
        with patch.object(publish_auto, "detect_onedrive_drift", side_effect=AssertionError):
            self.assertEqual(self.command(publish_auto, "--dry-run"), 0, self.output.getvalue())
            self.assertFalse(self.local.exists())
            self.assertEqual(self.command(publish_auto), 0, self.output.getvalue())
            self.assertIn("[上传阻断]", self.output.getvalue())
            self.assertEqual(scan_cache(self.local), scan_epub(self.preview / "EPUB", only_books={self.key}))
            self.assertEqual(load_manifest(self.local), scan_cache(self.local))
            self.assertFalse((self.local / "pull-state.tsv").exists())
            self.assertTrue((self.local / "packed-epubs" / f"{self.key}.epub").is_file())
            self.assertEqual(self.command(publish_auto), 0)
            self.assertIn("没有检测到需要发布的内容", self.output.getvalue())

        before = scan_cache(self.cache)
        for module in (publish_auto, publish_epub, publish):
            self.assertEqual(self.command(module, "--force", "--no-upload", cache=self.cache), 1)
            self.assertEqual(self.command(module, "--only-books", "chinese-text/" + BOOK_CN2), 1)
        self.assertEqual(self.command(publish, "--sync-only", "--only-books", self.key), 1)
        for direction in ("onedrive", "cache"):
            self.assertEqual(self.command(publish_auto, "--from", direction, "--force"), 1)
        with self.assertRaisesRegex(ValueError, "禁止拉取"):
            inspect_scope(self.preview / "EPUB", self.local, mode="A")
        self.assertEqual(scan_cache(self.cache), before)

    def test_preview_cache_edit_and_primary_checkout_and_archived_branch_blocked(self):
        self.assertEqual(self.command(publish_epub), 0, self.output.getvalue())
        (self.local / self.key / "mimetype").write_bytes(b"modified")
        before = scan_epub(self.preview / "EPUB")
        self.assertEqual(self.command(publish_auto), 1)
        self.assertEqual(scan_epub(self.preview / "EPUB"), before)

        _git(self.master, "switch", "-qc", "prerelease/S1_01")
        self.assertEqual(self.command(publish_auto, "--dry-run", master=True), 1)
        self.assertIn("独立 Git worktree", self.output.getvalue())

        _git(self.preview, "branch", "master")
        with self.assertRaisesRegex(ValueError, "已正式入库"):
            inspect_scope(self.preview / "EPUB", self.local, mode="C")

    def test_master_excludes_preview_and_protects_production(self):
        for module in (publish_auto, publish_epub, publish):
            self.assertEqual(self.command(module, "--only-books", self.key, "--dry-run", master=True), 1)
        current = self.master / "EPUB" / BOOK_CN2
        (current / "mimetype").write_bytes(b"edited")
        plan = publish_auto.prepare_plan(publish_auto.parse_args([
            "--cache", str(self.cache), "--epub", str(self.master / "EPUB"), "--dry-run",
            "--chinese-onedrive", str(self.root / "local-cn"),
            "--japanese-onedrive", str(self.root / "local-jp"),
        ]))
        self.assertEqual(plan.status, "ready", plan.diagnostics)
        self.assertEqual(len(plan.steps), 1)
        argv = plan.steps[0].argv
        self.assertEqual(argv[argv.index("--only-books") + 1], "chinese-text/" + BOOK_CN2)
        self.assertTrue(inspect_scope(self.master / "EPUB", self.cache, mode="A").permits("japanese-text/【S1_01】日本語"))

        # 遗留本地预发布分支未在书目登记时仍从主线排除，已正式入库则放行
        (self.master / CATALOG_DATA_PATH).unlink()
        for wid in ("S1_01", "S1_02"):
            _git(self.master, "branch", "prerelease/" + wid)
        self.assertEqual(inspect_scope(self.master / "EPUB", self.cache, mode="C").excluded, {"S1_01"})

        prod = ONEDRIVE_DEFAULTS["chinese-text"]
        _git(self.master, "switch", "-qc", "feature")
        with self.assertRaisesRegex(ValueError, "只有 master"):
            inspect_scope(self.master / "EPUB", self.master / "temp", mode="C", destinations=(prod,))
        _git(self.master, "switch", "--detach", "-q")
        with self.assertRaisesRegex(ValueError, "游离"):
            inspect_scope(self.master / "EPUB", self.cache, mode="C", destinations=(prod,))

    def test_pull_skips_preview_and_rejects_explicit_only_books(self):
        shell = shutil.which("pwsh") or shutil.which("powershell")
        if not shell:
            self.skipTest("PowerShell unavailable")
        source = self.root / "staging"
        source.mkdir()
        (source / f"{BOOK_CN}.epub").write_bytes(b"must not be opened")
        args = [
            shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(TOOLS / "pull.ps1"),
            "-CacheDirectory", str(self.cache), "-EpubDirectory", str(self.master / "EPUB"),
            "-ChineseSourceDirectory", str(source), "-Side", "chinese", "-WhatIf",
        ]
        env = os.environ.copy()
        env.pop("USERPROFILE", None)
        env["HOME"] = str(self.root)
        for extra, code in (([], 0), (["-OnlyBooks", self.key], 1)):
            result = subprocess.run(
                args + extra, env=env, capture_output=True, encoding="utf-8", errors="replace",
            )
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            self.assertIn("预发布中文卷", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
