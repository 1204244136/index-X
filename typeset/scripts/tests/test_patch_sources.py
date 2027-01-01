"""Exercise the three patch entry points with real file fingerprints, without a graphics app."""
from __future__ import annotations

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import patch_text as cli
from lib import layer_hosts, psd_locate
from lib.layer_hosts import hosts


class PatchSourcesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.name = "S1_01-Illustrations1.jpg"
        self.image = root / "EPUB" / "【S1_01】测试" / "OEBPS/Images" / self.name
        self.render = root / "out/S1" / self.image.with_suffix(".psd").name
        self.original = root / "source" / self.render.name
        self.active = root / "active.jsx"
        for p, data in [(self.image, b"jpg"), (self.original, b"old"), (self.render, b"current")]:
            p.parent.mkdir(parents=True)
            p.write_bytes(data)
        self.render.with_suffix(".jpg").write_bytes(self.image.read_bytes())
        self.record = {"psd": hosts.fingerprint(self.render), "jpg": hosts.fingerprint(self.image)}
        self.enterContext(patch.object(hosts, "load_catalog", return_value={self.name: self.record}))
        self.enterContext(patch.object(psd_locate, "PSD_ROOT", self.original.parent))
        self.enterContext(patch.object(layer_hosts, "OUT_ROOT", root / "out"))
        self.enterContext(patch.multiple(cli, OUT_ROOT=root / "out", EPUB_DIR=root / "EPUB",
                                         ACTIVE_PATCH_JSX=self.active))
        self.extract = self.enterContext(patch.object(cli, "_extract_layers_from_psd", return_value=[
            dict(name="A", text="旧句", group="", index=1, orient="vertical", bounds=[], fonts=[], size=30)
        ]))

    def invoke(self, command, *args, name=None):
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(buf):
            rc = cli.main([command, "--img", name or self.name, *args])
        return rc, buf.getvalue()

    def test_cached_pair_used_once_for_locate_and_for_diff(self):
        with patch.object(hosts, "fingerprint", wraps=hosts.fingerprint) as digest:
            self.assertEqual(self.invoke("locate")[0], 0)
        self.extract.assert_called_once_with(self.render)
        self.assertCountEqual([c.args[0] for c in digest.call_args_list], [self.image, self.render])
        output = io.StringIO()
        with patch.object(cli.subprocess, "run", return_value=CompletedProcess([], 0, self.name, "")), \
                redirect_stdout(output):
            self.assertEqual(cli.main(["sync-from-diff"]), 0)
        self.assertIn(str(self.render), output.getvalue())

    def test_prepare_never_overwrites_input_or_silently_uses_old_source(self):
        self.active.write_bytes(b"keep")
        args = ("--replace", "旧句", "新句")
        self.assertEqual(self.invoke("prepare", *args)[0], 2)
        self.assertEqual(self.invoke("prepare", *args, "--psd", str(self.render))[0], 2)
        self.render.unlink()
        self.assertEqual(self.invoke("prepare", *args)[0], 2)
        self.assertEqual(self.active.read_bytes(), b"keep")
        self.extract.assert_not_called()

    def test_explicit_psd_is_never_substituted_and_hardlinks_rejected(self):
        rc, msg = self.invoke("locate", "--psd", str(self.original))
        self.assertEqual(rc, 0)
        self.assertIn("待核", msg)
        self.extract.assert_called_once_with(self.original)
        other = self.original.with_name("editable.psd")
        other.hardlink_to(self.render)
        args = ("--psd", str(other), "--replace", "旧句", "新句")
        self.assertEqual(self.invoke("prepare", *args)[0], 2)
        self.assertFalse(self.active.exists())
        other.unlink()
        other.write_bytes(self.render.read_bytes())
        self.assertEqual(self.invoke("prepare", *args)[0], 0)
        self.assertIn(other.as_posix(), self.active.read_text(encoding="utf-8-sig"))

    def test_filename_variants_never_bypass_registered_version(self):
        self.render.unlink()
        for name in (self.name.lower(), self.name.upper(), Path(self.name).stem):
            with self.subTest(name=name):
                rc, msg = self.invoke("prepare", "--replace", "旧句", "新句", name=name)
                self.assertEqual(rc, 2)
                self.assertIn("登记版本", msg)
        self.extract.assert_not_called()
        self.assertFalse(self.active.exists())

    def test_image_argument_must_be_a_filename(self):
        for name in ("../a.jpg", r"dir\a.jpg", "S1_01-*.jpg"):
            with self.subTest(name=name):
                with self.assertRaises(SystemExit) as exc:
                    self.invoke("locate", name=name)
                self.assertEqual(exc.exception.code, 2)
