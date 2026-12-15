"""SP 分页合并的两条入口使用同一份合成版式，所有产物都在临时目录中。"""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(TOOLS / "tests"))

import bw_preprocess as bw  # noqa: E402
import merge_bw_pages  # noqa: E402
from test_bw_preprocess import raw_page, write_epub  # noqa: E402


CHAPTERS = (
    (2, "Stiyl_Magnus", "ステイル＝マグヌス"),
    (27, "Mark_Space", "マーク＝スペース"),
    (29, "Kamijou_Touma", "上条当麻"),
    (31, "Uiharu_Kazari", "初春飾利"),
    (33, "Afterwords", "あとがき"),
)
NAV = "item/navigation-documents.xhtml"
NCX = "item/toc.ncx"
OPF = "item/standard.opf"


def source_pages() -> dict[str, str]:
    starts = {p: i for i, (p, _, _) in enumerate(CHAPTERS, 1)}
    pages = {}
    for number in range(1, 37):
        name = f"item/xhtml/p-{number:03d}.xhtml"
        if number in (1, 34, 35, 36):
            pages[name] = raw_page([f"<p>附属頁{number}</p>"])
        elif number in (5, 9, 13, 17, 22, 26, 28, 32):
            pages[name] = raw_page([f"<p>本文{number}</p>"])
        elif number == 30:
            pages[name] = raw_page([
                "<p>最初の一〇万三</p>", "<p>〇〇〇冊の本。</p>", "<p>独立段落。</p>",
                "<p>夜に近い状態に、あります。</p>", "<p>……我々を、維持するための水。</p>",
            ])
        elif number == 33:
            # 原始标题有段首全角空格，在通用标题提取之后才会被清理。
            body = ['<p class="font-1em10" id="toc-005">　　　あとがき</p>', "<br/>"]
            for i in range(24):
                if i and i % 3 == 0:
                    body.extend(["<br/>", "<br/>"])
                body.append(f"<p>結び{i}</p>")
            pages[name] = raw_page(body + ["<br/>", '<p class="align-end">鎌池和馬</p>'])
        else:
            anchor = f' id="toc-{starts[number]:03d}"' if number in starts else ""
            pages[name] = raw_page([
                f'<p{anchor}><img class="fit" src="../image/t{number:03d}.jpg" alt=""/></p>'
            ], body_class="p-image")
    links = [(f"xhtml/p-{p:03d}.xhtml#toc-{i:03d}", title)
             for i, (p, _, title) in enumerate(CHAPTERS, 1)]
    pages[NAV] = (
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><ol>'
        + "".join(f'<li><a href="{href}">{title}</a></li>' for href, title in links)
        + "</ol></nav></body></html>"
    )
    pages[NCX] = (
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>'
        + "".join(f'<navPoint><content src="{href}"/></navPoint>' for href, _ in links)
        + "</navMap></ncx>"
    )
    return pages


class SpMergeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "raw.epub"
        self.rules = bw.load_rules(None)
        write_epub(self.source, source_pages())

    def paged(self):
        output = self.root / "pages.epub"
        stats = bw.process_epub(self.source, self.rules, output, False, "S1_25", merge_pages=False)
        self.assertEqual(stats["issues"], [])
        with zipfile.ZipFile(output) as z:
            return {name: z.read(name) for name in z.namelist()}, z.infolist()

    def test_default_epub_merge_rewrites_container_and_preserves_all_anchors(self):
        output = self.root / "merged.epub"
        self.assertEqual(bw.check_epub(self.source, self.rules, "s1_25")["issues"], [])
        stats = bw.process_epub(self.source, self.rules, output, False, "S1_25")
        self.assertEqual(stats["issues"], [])
        with zipfile.ZipFile(output) as z:
            entries = {name: z.read(name) for name in z.namelist()}
            self.assertEqual(len(z.infolist()), len(entries))
        chapters = [f"xhtml/S1_25-{stem}.xhtml" for _, stem, _ in CHAPTERS]
        wrappers = [f"xhtml/p-{n:03d}.xhtml" for n in (1, 34, 35, 36)]
        self.assertEqual({path for path in entries if path.startswith("item/xhtml/")},
                         {"item/" + path for path in chapters + wrappers})
        for path in wrappers:
            self.assertIn("附属頁", entries["item/" + path].decode())
        opf = ET.fromstring(entries[OPF])
        manifest = {item.get("id"): item.get("href") for item in opf.findall(".//{*}item")}
        self.assertCountEqual([href for href in manifest.values() if href.startswith("xhtml/")],
                              chapters + wrappers)
        self.assertEqual([manifest[item.get("idref")] for item in opf.findall(".//{*}itemref")
                          if manifest[item.get("idref")].startswith("xhtml/")],
                         wrappers[:1] + chapters + wrappers[1:])
        targets = [f"{path}#toc-{i:03d}" for i, path in enumerate(chapters, 1)]
        for name, tag, attr in ((NAV, "a", "href"), (NCX, "content", "src")):
            links = ET.fromstring(entries[name]).findall(f".//{{*}}{tag}")
            self.assertEqual([link.get(attr) for link in links], targets)
        for target, (_, _, title) in zip(targets, CHAPTERS):
            path, anchor = target.split("#")
            doc = ET.fromstring(entries["item/" + path])
            self.assertEqual(len(doc.findall(f'.//*[@id="{anchor}"]')), 1)
            self.assertEqual(doc.find(".//{*}h1").text, title)

    def run_cli(self, entries):
        source = self.root / "pages"
        for name, data in entries.items():
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        output = self.root / "out"
        stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            rc = merge_bw_pages.main([str(source), "--out", str(output), "--apply", "--staging"])
        return output, rc, stderr.getvalue()

    def test_cli_and_epub_merge_agree_on_chapter_content(self):
        entries, infos = self.paged()
        merged, _, _ = bw.merge_epub_pages(entries, "S1_25", infos)
        output, rc, error = self.run_cli(entries)
        self.assertEqual(rc, 0, error)
        names = {f"S1_25-{stem}.xhtml" for _, stem, _ in CHAPTERS}
        self.assertEqual({p.name for p in output.iterdir()}, names)
        for name in names:
            self.assertEqual((output / name).read_bytes(), merged["item/xhtml/" + name])
        stiyl = (output / "S1_25-Stiyl_Magnus.xhtml").read_text(encoding="utf-8").splitlines()
        self.assertEqual(stiyl[2].count("<img "), 3)
        self.assertEqual(stiyl[4:6], ["<h2>1</h2>", "<p>本文5</p>"])
        self.assertEqual([line for line in stiyl if line.startswith("<h2>")],
                         [f"<h2>{n}</h2>" for n in range(1, 7)])
        kamijou = (output / "S1_25-Kamijou_Touma.xhtml").read_text(encoding="utf-8").splitlines()
        self.assertEqual(kamijou[5:-1], [
            "<p>最初の一〇万三〇〇〇冊の本。</p>", "<p>独立段落。</p>",
            "<p>夜に近い状態に、あります。……我々を、維持するための水。</p>",
        ])
        after = (output / "S1_25-Afterwords.xhtml").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(after), 38)
        self.assertEqual(after[3:6], ['<h1 id="toc-005">あとがき</h1>', "", "<p>結び0</p>"])
        self.assertEqual(after.count("<br/>"), 7)
        self.assertEqual(after[-3:-1], ["<p>結び23</p>", '<p class="align-end">鎌池和馬</p>'])

    def test_rejects_missing_pages_anchors_and_text_drift(self):
        entries, infos = self.paged()
        for name, before, after in (
            ("item/xhtml/S1_25-01_p-006.xhtml", None, None),
            ("item/xhtml/S1_25-02_p-027.xhtml", ' id="toc-002"', ""),
            ("item/xhtml/S1_25-02_p-027.xhtml", ' id="toc-002"', ' data-id="toc-002"'),
            (NAV, "上条当麻", "別の篇"),
            ("item/xhtml/S1_25-03_p-030.xhtml", "一〇万三", "一〇万四"),
            ("item/xhtml/S1_25-03_p-030.xhtml", "……我々を", "……誰かを"),
            ("item/xhtml/S1_25-05_p-033.xhtml", "<p>結び1</p>", ""),
        ):
            with self.subTest(name=name, before=before):
                changed = entries.copy()
                if before is None:
                    del changed[name]
                else:
                    self.assertIn(before.encode(), changed[name])
                    changed[name] = changed[name].replace(before.encode(), after.encode())
                with self.assertRaisesRegex(ValueError, "S1_25"):
                    bw.merge_epub_pages(changed, "S1_25", infos)

    def test_cli_rejects_missing_navigation_without_partial_output(self):
        entries, _ = self.paged()
        del entries[NAV]
        output, rc, error = self.run_cli(entries)
        self.assertEqual(rc, 1)
        self.assertIn("S1_25", error)
        self.assertFalse(output.exists())

    def test_only_unused_sp_assets_are_removed_from_zip_and_manifest(self):
        entries, infos = self.paged()
        assets = {
            "style/style-check.css": "text/css",
            "image/S1_25-logo-dengeki.png": "image/png",
            "image/S1_25-extra.png": "image/png",
        }
        for i, (href, media) in enumerate(assets.items()):
            path = "item/" + href
            entries[path] = b""
            infos.append(zipfile.ZipInfo(path))
            item = f'<item id="asset{i}" href="{href}" media-type="{media}"/>\n'
            entries[OPF] = entries[OPF].replace(b"</manifest>", item.encode() + b"</manifest>")
        css = b'@import "style-check.css"; p { background:url(../image/S1_25-logo-dengeki.png) }'
        for referenced in (False, True):
            with self.subTest(referenced=referenced):
                entries["item/style/book-style.css"] = css if referenced else b"/*" + css + b"*/"
                merged, result_infos, _ = bw.merge_epub_pages(entries, "S1_25", infos)
                self.assertCountEqual([info.filename for info in result_infos], merged.keys())
                items = ET.fromstring(merged[OPF]).findall(".//{*}item")
                hrefs = {item.get("href") for item in items}
                for href in assets:
                    retained = referenced or href.endswith("extra.png")
                    self.assertEqual(href in hrefs, retained)
                    self.assertEqual("item/" + href in merged, retained)


if __name__ == "__main__":
    unittest.main()
