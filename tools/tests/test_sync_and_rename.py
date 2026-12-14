from __future__ import annotations

import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from fix_empty_placeholders import apply_candidate, candidates, is_empty  # noqa: E402
from manifest import compute_hash, scan_cache, scan_epub  # noqa: E402
from publish import publish_book  # noqa: E402
from publish_epub import publish_book_reverse  # noqa: E402
from sync_core import (  # noqa: E402
    UNIX_TO_DOTNET_TICKS_OFFSET,
    current_git_branch,
    detect_changes,
    enforce_upload_block,
    find_conflicts,
    missing_baseline_sides,
    read_pull_state,
    remove_pull_state_record,
    sync_file_changes,
    upload_block_reason,
    upload_book,
)


class UploadBlockTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        # 防止临时目录向上命中外层 Git 工作区
        env = patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.root.parent)})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(self._tmp.cleanup)

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

    def test_non_git_directory_is_not_blocked(self):
        self.assertIsNone(current_git_branch(self.root))
        self.assertIsNone(upload_block_reason(self.root))
        self.assertFalse(enforce_upload_block(self.root, False))

    def test_prerelease_branch_blocks_and_other_branches_do_not(self):
        self.git("init", "-q")
        epub = self.root / "EPUB"
        epub.mkdir()
        self.git("symbolic-ref", "HEAD", "refs/heads/prerelease/S9_99")
        self.assertEqual(current_git_branch(epub), "prerelease/S9_99")
        self.assertIn("prerelease/S9_99", upload_block_reason(epub) or "")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertTrue(enforce_upload_block(epub, False))
        self.assertIn("[上传阻断]", output.getvalue())
        # 已显式 --no-upload 时不重复提示
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertTrue(enforce_upload_block(epub, True))
        self.assertEqual(output.getvalue(), "")
        for branch in ("master", "feature/prerelease", "prerelease"):
            with self.subTest(branch=branch):
                self.git("symbolic-ref", "HEAD", f"refs/heads/{branch}")
                self.assertIsNone(upload_block_reason(epub))

    def test_missing_git_executable_is_not_blocked(self):
        with patch("sync_core.subprocess.run", side_effect=FileNotFoundError("git")):
            self.assertIsNone(current_git_branch(self.root))


class SyncCoreTests(unittest.TestCase):
    def test_upload_records_destination_and_preserves_other_books(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            packed, destination = root / "packed.epub", root / "uploaded.epub"
            packed.write_bytes(b"packaged book")
            (root / "pull-state.tsv").write_text(
                "\ufeffjapanese-text\tother\t123\t456\ninvalid\n",
                encoding="utf-8",
            )
            upload_book(packed, destination, root, "chinese-text/book")
            self.assertEqual(destination.read_bytes(), packed.read_bytes())
            stat = destination.stat()
            self.assertEqual(read_pull_state(root), {
                "japanese-text/other": ("123", "456"),
                "chinese-text/book": (
                    str(stat.st_mtime_ns // 100 + UNIX_TO_DOTNET_TICKS_OFFSET),
                    str(stat.st_size),
                ),
            })

    def test_failed_upload_does_not_advance_pull_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "pull-state.tsv"
            original = b"chinese-text\tbook\t123\t456\n"
            state.write_bytes(original)
            with self.assertRaises(OSError):
                upload_book(root / "missing.epub", root / "dest.epub", root,
                            "chinese-text/book")
            self.assertEqual(state.read_bytes(), original)

    def test_upload_state_failure_restores_destination_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            packed, destination = root / "packed.epub", root / "uploaded.epub"
            packed.write_bytes(b"new package")
            destination.write_bytes(b"old package")
            state = root / "pull-state.tsv"
            state.write_bytes(b"chinese-text\tbook\t123\t456\n")
            with patch("sync_core.update_pull_state_record",
                       side_effect=OSError("state failed")):
                with self.assertRaises(OSError):
                    upload_book(packed, destination, root, "chinese-text/book")
            self.assertEqual(destination.read_bytes(), b"old package")
            self.assertEqual(state.read_bytes(), b"chinese-text\tbook\t123\t456\n")

    def test_reverse_upload_state_failure_stops_cache_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            epub, cache, onedrive = root / "epub", root / "cache", root / "onedrive"
            (epub / "book").mkdir(parents=True)
            (cache / "chinese-text/book").mkdir(parents=True)
            onedrive.mkdir()
            target = cache / "chinese-text/book/a.txt"
            target.write_bytes(b"old")
            (epub / "book/a.txt").write_bytes(b"new")
            with patch("publish_epub.package_book", return_value=3), \
                    patch("publish_epub.upload_book", side_effect=OSError("state failed")):
                ok, message = publish_book_reverse(
                    "chinese-text/book", {"a.txt": "modified"}, epub, cache, onedrive,
                )
            self.assertFalse(ok)
            self.assertIn("state failed", message)
            self.assertEqual(target.read_bytes(), b"old")

    def test_forward_upload_failure_restores_epub_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, epub, onedrive = root / "cache", root / "epub", root / "onedrive"
            source = cache / "chinese-text/book"
            target = epub / "book"
            source.mkdir(parents=True)
            target.mkdir(parents=True)
            onedrive.mkdir()
            (source / "a.txt").write_bytes(b"new")
            (target / "a.txt").write_bytes(b"old")
            with patch("publish.package_book", return_value=3), \
                    patch("publish.upload_book", side_effect=OSError("upload failed")):
                ok, message = publish_book(
                    "chinese-text/book", {"a.txt": "modified"}, cache, epub,
                    {"chinese-text": onedrive},
                )
            self.assertFalse(ok)
            self.assertIn("upload failed", message)
            self.assertEqual((target / "a.txt").read_bytes(), b"old")

    def test_detect_and_apply_delta(self):
        current = {"chinese-text/book/a.txt": "new", "chinese-text/book/b.txt": "b"}
        baseline = {"chinese-text/book/a.txt": "old", "chinese-text/book/c.txt": "c"}
        changes = detect_changes(current, baseline)["chinese-text/book"]
        self.assertEqual(changes, {"a.txt": "modified", "b.txt": "added", "c.txt": "deleted"})

        with tempfile.TemporaryDirectory() as tmp:
            source, destination = Path(tmp) / "src", Path(tmp) / "dst"
            source.mkdir()
            destination.mkdir()
            (source / "a.txt").write_text("new", encoding="utf-8")
            (source / "b.txt").write_text("b", encoding="utf-8")
            (destination / "a.txt").write_text("old", encoding="utf-8")
            (destination / "c.txt").write_text("c", encoding="utf-8")
            self.assertEqual(sync_file_changes(source, destination, changes), (2, 1))
            self.assertEqual((destination / "a.txt").read_text(encoding="utf-8"), "new")
            self.assertFalse((destination / "c.txt").exists())

    def test_missing_source_is_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, destination = Path(tmp) / "src", Path(tmp) / "dst"
            source.mkdir()
            with self.assertRaises(FileNotFoundError):
                sync_file_changes(source, destination, {"missing": "added"})

    def test_full_mirror_copy_failure_preserves_previous_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, destination = root / "src", root / "dst"
            source.mkdir()
            destination.mkdir()
            (source / "a.txt").write_bytes(b"new a")
            (source / "b.txt").write_bytes(b"new b")
            (destination / "old.txt").write_bytes(b"old")
            original_copy2 = __import__("sync_core").shutil.copy2
            calls = 0

            def fail_after_first(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == 2:
                    raise OSError("copy failed")
                return original_copy2(*args, **kwargs)

            with patch("sync_core.shutil.copy2", side_effect=fail_after_first):
                with self.assertRaises(OSError):
                    sync_file_changes(source, destination, {}, full_mirror=True)
            self.assertEqual((destination / "old.txt").read_bytes(), b"old")
            self.assertFalse((destination / "a.txt").exists())

    def test_missing_upload_target_fails_before_mirroring(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, epub = root / "cache", root / "epub"
            source = cache / "chinese-text" / "book"
            source.mkdir(parents=True)
            epub.mkdir()
            (source / "a.txt").write_text("a", encoding="utf-8")
            missing = root / "missing-onedrive"
            ok, message = publish_book(
                "chinese-text/book", {"a.txt": "added"}, cache, epub,
                {"chinese-text": missing},
            )
            self.assertFalse(ok)
            self.assertIn("OneDrive", message)
            self.assertFalse((epub / "book").exists())

            ok, message = publish_book_reverse(
                "chinese-text/book", {"a.txt": "added"}, epub, cache, missing,
            )
            self.assertFalse(ok)
            self.assertIn("OneDrive", message)

    def test_removed_book_is_retired_not_packaged(self):
        """整本已从缓存移除的书走清理路径：删 OneDrive 旧 EPUB 与 pull-state 记录，不打包。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, epub, onedrive = (
                root / "cache", root / "epub", root / "onedrive")
            cache.mkdir()
            onedrive.mkdir()
            epub.mkdir()
            (cache / "pull-state.tsv").write_text(
                "japanese-text\t【S5_01】旧合订卷\t123\t456\n"
                "japanese-text\t【S5_01_01】新拆分\t789\t10\n",
                encoding="utf-8",
            )
            (onedrive / "【S5_01】旧合订卷.epub").write_bytes(b"old")

            ok, message = publish_book(
                "japanese-text/【S5_01】旧合订卷",
                {"mimetype": "deleted", "item/a.xhtml": "deleted"},
                cache, epub,
                {"japanese-text": onedrive},
            )
            self.assertTrue(ok, message)
            self.assertFalse((onedrive / "【S5_01】旧合订卷.epub").exists())
            state = (cache / "pull-state.tsv").read_text(encoding="utf-8")
            self.assertNotIn("旧合订卷", state)
            self.assertIn("【S5_01_01】新拆分", state)

    def test_removed_chinese_book_also_drops_epub_archive(self):
        """中文侧整本删除时，EPUB/ 归档目录一并删除。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, epub, onedrive = (
                root / "cache", root / "epub", root / "onedrive")
            cache.mkdir()
            onedrive.mkdir()
            epub.mkdir()
            (epub / "【S1_01】旧书").mkdir()
            (epub / "【S1_01】旧书" / "a.xhtml").write_text("x", encoding="utf-8")

            ok, message = publish_book(
                "chinese-text/【S1_01】旧书", {"a.xhtml": "deleted"},
                cache, epub, {"chinese-text": onedrive},
                no_upload=True,
            )
            self.assertTrue(ok, message)
            self.assertFalse((epub / "【S1_01】旧书").exists())


    def test_missing_baseline_side_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / "chinese-text" / "book").mkdir(parents=True)
            (cache / "japanese-text" / "book").mkdir(parents=True)
            baseline = {"chinese-text/book/a.txt": "h"}
            self.assertEqual(missing_baseline_sides(cache, baseline), ["japanese-text"])
            self.assertEqual(
                missing_baseline_sides(cache, baseline, ("chinese-text",)), []
            )

    def test_missing_baseline_side_ignores_side_without_books(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            (cache / "chinese-text" / "book").mkdir(parents=True)
            (cache / "japanese-text").mkdir()
            baseline = {"chinese-text/book/a.txt": "h"}
            self.assertEqual(missing_baseline_sides(cache, baseline), [])

    def test_internal_extract_directories_are_ignored_by_scans_and_mirror(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache, epub = root / "cache", root / "epub"
            cache_book = cache / "chinese-text" / "book"
            epub_book = epub / "book"
            cache_book.mkdir(parents=True)
            epub_book.mkdir(parents=True)
            (cache_book / "a.txt").write_text("a", encoding="utf-8")
            (epub_book / "a.txt").write_text("a", encoding="utf-8")
            for base, name in (
                (cache / "chinese-text", ".extract-orphan"),
                (cache_book, ".extract-nested"),
                (epub, ".extract-orphan"),
                (epub_book, ".extract-nested"),
            ):
                target = base / name / "OEBPS" / "leak.txt"
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("leak", encoding="utf-8")

            self.assertEqual(set(scan_cache(cache)), {"chinese-text/book/a.txt"})
            self.assertEqual(set(scan_epub(epub)), {"chinese-text/book/a.txt"})

            source, destination = root / "source", root / "destination"
            source.mkdir()
            (source / "a.txt").write_text("a", encoding="utf-8")
            nested = source / ".extract-nested" / "leak.txt"
            nested.parent.mkdir()
            nested.write_text("leak", encoding="utf-8")
            copied, deleted = sync_file_changes(
                source, destination, {}, full_mirror=True
            )
            self.assertEqual((copied, deleted), (1, 0))
            self.assertFalse((destination / ".extract-nested").exists())

    def test_reverse_conflicts_cover_added_modified_and_deleted_cache_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            book_key = "chinese-text/book"
            book = cache / book_key
            book.mkdir(parents=True)
            unchanged = book / "unchanged.txt"
            modified = book / "modified.txt"
            unchanged.write_text("same", encoding="utf-8")
            modified.write_text("cache edit", encoding="utf-8")
            (book / "added.txt").write_text("cache addition", encoding="utf-8")
            baseline = {
                f"{book_key}/unchanged.txt": compute_hash(unchanged),
                f"{book_key}/modified.txt": "baseline hash",
                f"{book_key}/deleted.txt": "baseline hash",
            }

            epub_current = {
                f"{book_key}/deleted.txt": "baseline hash",
            }
            conflicts = find_conflicts(
                book_key, scan_cache(cache), epub_current, baseline
            )

            report = "\n".join(conflicts)
            self.assertIn("added.txt", report)
            self.assertIn("modified.txt", report)
            self.assertIn("deleted.txt", report)
            self.assertNotIn("unchanged.txt", report)

    def test_reverse_conflict_ignores_cache_edits_already_in_epub(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = root / "cache"
            book_key = "chinese-text/book"
            book = cache / book_key
            book.mkdir(parents=True)
            modified = book / "modified.txt"
            added = book / "added.txt"
            modified.write_text("same edit", encoding="utf-8")
            added.write_text("same addition", encoding="utf-8")
            baseline = {
                f"{book_key}/modified.txt": "baseline hash",
                f"{book_key}/deleted.txt": "baseline hash",
            }
            epub_current = {
                f"{book_key}/modified.txt": compute_hash(modified),
                f"{book_key}/added.txt": compute_hash(added),
            }

            conflicts = find_conflicts(
                book_key, scan_cache(cache), epub_current, baseline
            )

            self.assertEqual(conflicts, [])


class RemovedBookTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cache = self.root / "cache"
        self.epub = self.root / "archive"
        self.onedrive = self.root / "distribution"
        self.cache.mkdir()
        self.onedrive.mkdir()
        self.archive = self.epub / "book"
        self.destination = self.onedrive / "book.epub"
        self.state = self.cache / "pull-state.tsv"
        self.original_state = (
            b"chinese-text\tbook\t123\t456\n"
            b"japanese-text\tbook\t789\t100\n"
            b"chinese-text\tother\t111\t222\n"
        )
        self.seed()

    def seed(self):
        self.archive.mkdir(parents=True, exist_ok=True)
        (self.archive / "a.xhtml").write_bytes(b"archive body")
        (self.archive / "b.xhtml").write_bytes(b"archive second body")
        self.destination.write_bytes(b"distributed package")
        self.state.write_bytes(self.original_state)

    def retire(self, side="chinese-text", **kwargs):
        return publish_book(
            f"{side}/book", {"a.xhtml": "deleted"}, self.cache, self.epub,
            {side: self.onedrive}, **kwargs,
        )

    def assert_originals(self):
        self.assertEqual((self.archive / "a.xhtml").read_bytes(), b"archive body")
        self.assertEqual((self.archive / "b.xhtml").read_bytes(), b"archive second body")
        self.assertEqual(self.destination.read_bytes(), b"distributed package")
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_japanese_retirement_keeps_same_named_chinese_archive(self):
        ok, message = self.retire("japanese-text")
        self.assertTrue(ok, message)
        self.assertEqual((self.archive / "a.xhtml").read_bytes(), b"archive body")
        self.assertEqual((self.archive / "b.xhtml").read_bytes(), b"archive second body")
        self.assertFalse(self.destination.exists())
        self.assertEqual(read_pull_state(self.cache), {
            "chinese-text/book": ("123", "456"),
            "chinese-text/other": ("111", "222"),
        })

    def test_missing_upload_target_fails_before_retiring_archive(self):
        for destination in (None, self.root / "missing"):
            with self.subTest(destination=destination):
                ok, message = publish_book(
                    "chinese-text/book", {"a.xhtml": "deleted"},
                    self.cache, self.epub, {"chinese-text": destination},
                )
                self.assertFalse(ok)
                self.assertIn("OneDrive", message)
                self.assert_originals()

    def test_partial_archive_deletion_failure_restores_all_outputs(self):
        original_rmtree = shutil.rmtree

        def fail_archive(path, *args, **kwargs):
            if Path(path) == self.archive:
                (self.archive / "a.xhtml").unlink()
                raise OSError("archive deletion failed")
            return original_rmtree(path, *args, **kwargs)

        with patch("publish.shutil.rmtree", side_effect=fail_archive):
            ok, message = self.retire()
        self.assertFalse(ok)
        self.assertIn("archive deletion failed", message)
        self.assert_originals()

    def test_external_deletion_failure_restores_archive_and_state(self):
        original_unlink = Path.unlink

        def fail_destination(path, *args, **kwargs):
            if path == self.destination:
                raise OSError("external deletion failed")
            return original_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", fail_destination):
            ok, message = self.retire()
        self.assertFalse(ok)
        self.assertIn("external deletion failed", message)
        self.assert_originals()

    def test_state_failure_restores_deleted_archive_package_and_state(self):
        def fail_after_state_write(cache, book_key):
            remove_pull_state_record(cache, book_key)
            raise OSError("state write failed")

        with patch("publish.remove_pull_state_record", side_effect=fail_after_state_write):
            ok, message = self.retire()
        self.assertFalse(ok)
        self.assertIn("state write failed", message)
        self.assert_originals()

    def test_local_only_retirement_preserves_external_package(self):
        for mode in ("no_upload", "sync_only"):
            with self.subTest(mode=mode):
                self.seed()
                ok, message = self.retire(**{mode: True})
                self.assertTrue(ok, message)
                self.assertFalse(self.archive.exists())
                self.assertEqual(self.destination.read_bytes(), b"distributed package")
                self.assertEqual(read_pull_state(self.cache), {
                    "japanese-text/book": ("789", "100"),
                    "chinese-text/other": ("111", "222"),
                })


class PlaceholderTests(unittest.TestCase):
    def test_is_empty_requires_no_image_or_svg(self):
        """空页资格必须能触发失败：含 <img>/<svg> 的页不算空，纯空白页才算。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {
                "image.xhtml": '<body><p class="fit"><img src="../Images/a.jpg"/></p></body>',
                "svg.xhtml": '<body><p><svg viewBox="0 0 1 1"><path d="M0 0"/></svg></p></body>',
                "bare_img.xhtml": "<body><img/></body>",
                "blank.xhtml": "<body>\n<p> </p>\n</body>",
                "tags_only.xhtml": "<body><div></div></body>",
                "text.xhtml": "<body><p>正文</p></body>",
                "entity_text.xhtml": "<body><p>&#12288;</p><p>字</p></body>",
            }
            for name, body in cases.items():
                (root / name).write_text(body, encoding="utf-8")
            expected_empty = {"blank.xhtml", "tags_only.xhtml"}
            for name in cases:
                with self.subTest(name=name):
                    self.assertEqual(is_empty(root / name), name in expected_empty)

    def test_is_empty_ignores_head_content(self):
        """<head> 里的 title/style 不算正文：只剩 head 内容时判空。"""
        with tempfile.TemporaryDirectory() as tmp:
            head_only = Path(tmp) / "head.xhtml"
            head_only.write_text(
                '<html><head><title>书名</title><style>p{color:red}</style></head><body></body></html>',
                encoding="utf-8")
            self.assertTrue(is_empty(head_only))
            body_text = Path(tmp) / "body.xhtml"
            body_text.write_text(
                '<html><head><title>书名</title></head><body><p>正文</p></body></html>',
                encoding="utf-8")
            self.assertFalse(is_empty(body_text))

    def test_candidates_require_numbered_neighbours(self):
        """候选页必须在编号链中间：缺前一位、缺后一位、或编号断档都不算候选。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            def page(number: int, body: str = "<body></body>") -> None:
                (root / f"S5_01_03-{number:02d}_p-{number:03d}.xhtml").write_text(body, encoding="utf-8")

            # 只有一页 → 没有前后邻居
            page(1)
            self.assertEqual(candidates(root), [])
            # 01、02 两页，02 是末页 → 仍无后邻居
            page(2)
            self.assertEqual(candidates(root), [])
            # 补上 03：中间的空页 02 成为候选
            page(3, "<body><p>正文</p></body>")
            self.assertEqual([p.name for p in candidates(root)],
                             ["S5_01_03-02_p-002.xhtml"])
            # 02 有正文 → 不再是候选
            page(2, "<body><p>正文</p></body>")
            self.assertEqual(candidates(root), [])

    def test_candidates_skip_numbering_gap(self):
        """编号断档（01、03、04）不算候选：每一页都缺一侧邻居。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for number in (1, 3, 4):
                (root / f"S5_01_03-{number:02d}_p-{number:03d}.xhtml").write_text(
                    "<body></body>", encoding="utf-8")
            self.assertEqual(candidates(root), [])

    def test_rename_updates_metadata_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = Path(tmp)
            (book / "META-INF").mkdir()
            (book / "META-INF" / "container.xml").write_text("container", encoding="utf-8")
            (book / "mimetype").write_text("application/epub+zip", encoding="ascii")
            text = book / "OEBPS" / "Text"
            text.mkdir(parents=True)
            one = text / "S5_01_03-01_p-001.xhtml"
            empty = text / "S5_01_03-02_p-002.xhtml"
            three = text / "S5_01_03-03_p-003.xhtml"
            one.write_text("<body><p>one</p></body>", encoding="utf-8")
            empty.write_text("<body></body>", encoding="utf-8")
            three.write_text("<body><p>three</p></body>", encoding="utf-8")
            opf = book / "OEBPS" / "content.opf"
            opf.write_text(
                '<package><manifest>'
                f'<item id="empty" href="Text/{empty.name}"/>'
                f'<item id="three" href="Text/{three.name}"/>'
                '</manifest><spine><itemref idref="empty"/><itemref idref="three"/>'
                '</spine></package>',
                encoding="utf-8",
            )
            nav = text / "nav.xhtml"
            nav.write_text(
                f'<ol><li><a href="{empty.name}">empty</a></li>'
                f'<li><a href="{three.name}">three</a></li></ol>',
                encoding="utf-8",
            )
            ncx = book / "OEBPS" / "toc.ncx"
            ncx.write_text(
                f'<navMap><navPoint id="empty"><content src="Text/{empty.name}"/></navPoint>'
                f'<navPoint id="three"><content src="Text/{three.name}"/></navPoint></navMap>',
                encoding="utf-8",
            )

            renamed, refs = apply_candidate(empty)
            target = text / "S5_01_03-02_p-002.xhtml"
            self.assertEqual(len(renamed), 1)
            self.assertEqual(refs, 3)
            self.assertTrue(target.is_file())
            opf_text = opf.read_text(encoding="utf-8")
            self.assertIn(target.name, opf_text)
            self.assertNotIn(three.name, opf_text)
            self.assertNotIn('id="empty"', opf_text)
            self.assertNotIn('idref="empty"', opf_text)
            self.assertNotIn("empty</a>", nav.read_text(encoding="utf-8"))
            self.assertIn(target.name, nav.read_text(encoding="utf-8"))
            self.assertNotIn('id="empty"', ncx.read_text(encoding="utf-8"))
            self.assertIn(target.name, ncx.read_text(encoding="utf-8"))

    def test_nested_nav_li_and_write_failure_rollback(self):
        import xml.etree.ElementTree as ET
        with tempfile.TemporaryDirectory() as tmp:
            book = Path(tmp)
            (book / "META-INF").mkdir()
            (book / "META-INF" / "container.xml").write_text("container", encoding="utf-8")
            (book / "mimetype").write_text("application/epub+zip", encoding="ascii")
            text = book / "OEBPS" / "Text"
            text.mkdir(parents=True)
            one = text / "S5_01_03-01_p-001.xhtml"
            empty = text / "S5_01_03-02_p-002.xhtml"
            three = text / "S5_01_03-03_p-003.xhtml"
            one.write_text("<body><p>one</p></body>", encoding="utf-8")
            empty.write_text("<body></body>", encoding="utf-8")
            three.write_text("<body><p>three</p></body>", encoding="utf-8")
            nav = text / "nav.xhtml"
            nav.write_text(
                f'<ol><li><a href="{empty.name}">outer</a>'
                f'<ol><li><a href="{one.name}">child</a></li></ol></li>'
                f'<li><a href="{three.name}">three</a></li></ol>',
                encoding="utf-8",
            )
            snapshot = {p: p.read_bytes() for p in (one, empty, three, nav)}
            with patch("fix_empty_placeholders.rewrite_references", side_effect=OSError("fail")):
                with self.assertRaises(OSError):
                    apply_candidate(empty)
            self.assertEqual({p: p.read_bytes() for p in (one, empty, three, nav)}, snapshot)

            apply_candidate(empty)
            ET.fromstring(nav.read_bytes())
            nav_after = nav.read_text(encoding="utf-8")
            self.assertNotIn("outer", nav_after)
            self.assertNotIn("child", nav_after)
            self.assertIn(f'<a href="{empty.name}">three</a>', nav_after)

    def test_update_manifest_books_rejects_traversal_and_invalid_side(self):
        from manifest import update_manifest_books
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            selected = root / "chinese-text/book"
            selected.mkdir(parents=True)
            (selected / "chapter").write_bytes(b"new")
            for bad in ("chinese-text/..", "other-side/book", "chinese-text/a/b"):
                records = {"chinese-text/book/chapter": "previous"}
                with self.subTest(bad=bad), patch("manifest.compute_hash") as digest:
                    with self.assertRaises(ValueError):
                        update_manifest_books(root, ["chinese-text/book", bad], records)
                    digest.assert_not_called()
                    self.assertEqual(records, {"chinese-text/book/chapter": "previous"})


if __name__ == "__main__":
    unittest.main()
