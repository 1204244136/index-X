from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))

from xhtml_structure import PB_RE, iter_content_pairs, line_kind, pair_structure_problems
from sync_pb_tags import plan_sync, extract_header
from restore_cn_scene_breaks import plan
from fix_legacy_pagebreak_br import find_legacy_br


def xhtml(*body):
    return ['<?xml version="1.0"?>', '<!DOCTYPE html>', '<html><body>',
            '<h1>章</h1>', '', *body, '</body></html>']


class SharedStructureTests(unittest.TestCase):
    def test_registered_right_wrapper_is_limited_to_one_paragraph(self):
        jp = xhtml('<p>本文</p>', '<p class="align-end">了</p>')
        cn = xhtml('<p>正文</p>', '<div class="right"><p class="in0">（完）</p>')
        cn[-1] = '</div></body></html>'
        header = 'S5_04_01-09'
        self.assertEqual(pair_structure_problems(jp, cn, header=header), [])
        self.assertTrue(pair_structure_problems(jp, cn))
        self.assertTrue(pair_structure_problems(jp, cn, header='S5_01_02-09'))
        self.assertTrue(pair_structure_problems(jp, cn[:-1], header=header))
        for n, bad in ((-3, '<h2>节</h2>'), (-3, '<p class="pb">正文</p>'),
                       (-2, cn[-2].replace('in0', 'in4')), (-2, cn[-2] + '<p>多一段</p>'),
                       (-1, '</body></html>'), (-1, '</div></div></body></html>')):
            with self.subTest(bad=bad):
                altered = cn.copy()
                altered[n] = bad
                self.assertTrue(pair_structure_problems(jp, altered, header=header))

    def test_inline_signature_does_not_license_a_separate_closing_div(self):
        jp = xhtml('<p class="align-end"><ruby>華野<rt>はなの</rt></ruby>』</p>', '<p>次</p>')
        cn = xhtml('<div class="right"><p class="in0">——华野』</p></div>', '<p>下一段</p>')
        self.assertFalse(pair_structure_problems(jp, cn, header='S4_01-06'))
        cn[-1] = '</div></body></html>'
        self.assertTrue(pair_structure_problems(jp, cn, header='S4_01-06'))

    def test_line_types_distinguish_structure_and_ignore_inline_gaiji(self):
        for line, kind in (('<br/>', 'br'), ('  <BR  />  ', 'br'), ('', 'blank'), ('  \t ', 'blank'),
                           ('<html><head/><body class="x"><img src="i.jpg"/>', 'head'),
                           ('</body></html><img src="i.jpg"/>', 'close'),
                           ('</HTML>', 'close'),
                           ('<h1><img src="t.jpg"/></h1>', 'h1'),
                           ('<h1>标题</h1><h2>副标</h2>', 'h1'),
                           ('<h2>节</h2>', 'h2'),
                           ('<p><img src="i.jpg"/></p>', 'img'),
                           ('<p data-image-continuation="1">x</p>', 'img'),
                           ('<p>字<img class="gaiji" src="g.jpg"/></p>', 'p'),
                           ('<p>字<img class="height-2em" src="g.jpg"/></p>', 'p'),
                           ('<P>大写</P>', 'p'),
                           ('<DIV>块</DIV>', 'div'),
                           ('</body></html>', 'close'),
                           ('plain text', 'other')):
            with self.subTest(line=line):
                self.assertEqual(line_kind(line), kind)

    def test_equal_counts_with_shifted_image_slot_are_rejected(self):
        japanese = xhtml('<p class="pb">A</p>', '<p><img src="i.jpg"/></p>')
        chinese = xhtml('<p><img src="i.jpg"/></p>', '<p>B</p>')
        self.assertTrue(pair_structure_problems(japanese, chinese))
        out, reason, _, _ = plan_sync(japanese, chinese)
        self.assertIsNone(out)
        self.assertIn('行类型错位', reason)

    def test_pb_refuses_length_difference_and_chinese_only_marker(self):
        out, reason, _, _ = plan_sync(xhtml('<p class="pb">A</p>'), xhtml('<p>B</p>', '<p>C</p>'))
        self.assertIsNone(out)
        self.assertIn('行数不同', reason)
        out, reason, _, _ = plan_sync(xhtml('<p>A</p>'), xhtml('<p class="pb">B</p>'))
        self.assertIsNone(out)
        self.assertIn('无日文对应', reason)

    def test_pb_refuses_xml_errors(self):
        out, reason, _, _ = plan_sync(xhtml('<p class="pb">A</p>'), xhtml('<p>B</p></x>'))
        self.assertIsNone(out)
        self.assertIn('XML', reason)

    def test_pb_is_a_class_token_and_applies_to_paragraph_only(self):
        self.assertIsNone(PB_RE.search('<p class="no-pb">A</p>'))
        self.assertIsNone(PB_RE.search('<p class="PB">A</p>'))
        japanese = xhtml('<p class="pb"><img class="fit" src="i.jpg"/></p>')
        chinese = xhtml('<p><img class="fit" src="i.jpg"/></p>')
        out, reason, _, added = plan_sync(japanese, chinese)
        self.assertEqual(reason, '')
        self.assertEqual(added, 1)
        self.assertEqual(out[5], '<p class="pb"><img class="fit" src="i.jpg"/></p>')

    def test_complete_stable_headers_are_shared(self):
        self.assertEqual(extract_header('S5_01_03-02_Chapter1.xhtml'), 'S5_01_03-02')
        self.assertEqual(extract_header('S6_24.06.07-02_Chapter1.xhtml'), 'S6_24.06.07-02')
        self.assertEqual(extract_header('S1_25-Uiharu_Kazari.xhtml'), 'S1_25-UIHARU_KAZARI')

    def test_duplicate_headers_fail_instead_of_selecting_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            cn_book, jp_book = cn / '【S1_01】书', jp / '【S1_01】本'
            cn_book.mkdir(parents=True)
            jp_book.mkdir(parents=True)
            for name in ('S1_01-01_Chapter1.xhtml', 'S1_01-01_Chapter2.xhtml'):
                (cn_book / name).write_text('')
            (jp_book / 'S1_01-01.xhtml').write_text('')
            with self.assertRaisesRegex(ValueError, '重复表头'):
                list(iter_content_pairs(cn, jp))

    def test_read_only_coverage_does_not_expand_repair_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            for side in (cn, jp):
                for work, seq in [('S5_01_02', '09'), ('S1_05', '03')]:
                    book = side / f'【{work}】书'
                    book.mkdir(parents=True)
                    (book / f'{work}-{seq}.xhtml').write_text('')
            self.assertEqual(list(iter_content_pairs(cn, jp)), [])

    def test_required_reference_rejects_missing_books_and_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            cn_book = cn / '【S1_01】书'
            cn_book.mkdir(parents=True)
            jp.mkdir()
            (cn_book / 'S1_01-01.xhtml').write_text('正文', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '缺日文参考'):
                list(iter_content_pairs(cn, jp, require_reference=True))
            jp_book = jp / '【S1_01】本'
            jp_book.mkdir()
            with self.assertRaisesRegex(ValueError, 'S1_01-01'):
                list(iter_content_pairs(cn, jp, require_reference=True))

    def test_required_reference_rejects_unknown_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            cn.mkdir()
            jp.mkdir()
            with self.assertRaisesRegex(ValueError, '没有匹配'):
                list(iter_content_pairs(cn, jp, 'S1_99', require_reference=True))

    def test_empty_book_cannot_hide_behind_a_registered_non_pair_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            (cn / '【S1_01】空').mkdir(parents=True)
            (cn / '【S5_02_03】非同形').mkdir()
            jp.mkdir()
            with self.assertRaisesRegex(ValueError, 'S1_01.*正文'):
                list(iter_content_pairs(cn, jp, require_reference=True))

    def test_empty_book_is_rejected_before_yielding_an_earlier_valid_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            for side in (cn, jp):
                book = side / '【S1_01】正文'
                book.mkdir(parents=True)
                (book / 'S1_01-01.xhtml').write_text('<p>正文</p>', encoding='utf-8')
            (cn / '【S1_02】空').mkdir()
            pairs = iter_content_pairs(cn, jp, require_reference=True)
            with self.assertRaisesRegex(ValueError, 'S1_02.*正文'):
                next(pairs)

    def test_required_reference_rejects_empty_content_before_any_pair_is_yielded(self):
        for side_name, empty in (('cn', ''), ('jp', ''), ('cn', '\ufeff \n\t'), ('jp', '\ufeff \n\t')):
            with self.subTest(side=side_name, empty=repr(empty)), tempfile.TemporaryDirectory() as tmp:
                cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
                for side in (cn, jp):
                    book = side / '【S1_01】书'
                    book.mkdir(parents=True)
                    for sequence in ('01', '02'):
                        (book / f'S1_01-{sequence}.xhtml').write_text('<p>正文</p>', encoding='utf-8')
                empty_path = (cn if side_name == 'cn' else jp) / '【S1_01】书' / 'S1_01-02.xhtml'
                empty_path.write_text(empty, encoding='utf-8')
                pairs = iter_content_pairs(cn, jp, require_reference=True)
                side_label = '中文' if side_name == 'cn' else '日文'
                with self.assertRaisesRegex(ValueError, f'S1_01-02.*{side_label}.*为空'):
                    next(pairs)

    def test_required_reference_preserves_nonempty_pure_image_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
            for side in (cn, jp):
                book = side / '【S1_01】书'
                book.mkdir(parents=True)
                (book / 'S1_01-01.xhtml').write_text('<p><img src="page.jpg"/></p>', encoding='utf-8')
            self.assertEqual(len(list(iter_content_pairs(cn, jp, require_reference=True))), 1)

    def test_packaging_only_and_registered_exception_scopes_are_inapplicable(self):
        for wid, header in (('S1_01', 'S1_01-Cover'), ('S2_14', 'S2_14-02')):
            with self.subTest(header=header), tempfile.TemporaryDirectory() as tmp:
                cn, jp = Path(tmp) / 'cn', Path(tmp) / 'jp'
                book = cn / f'【{wid}】书'
                book.mkdir(parents=True)
                jp.mkdir()
                (book / f'{header}.xhtml').write_text('<p>内容</p>', encoding='utf-8')
                self.assertEqual(list(iter_content_pairs(cn, jp, require_reference=True)), [])

    def test_scene_restore_does_not_relocate_chinese_separator(self):
        japanese = xhtml('<p>A</p>', '<br/>', '<p>B</p>', '<p>C</p>', '<br/>')
        chinese = xhtml('<p>甲</p>', '<p>乙</p>', '<br/>', '<p>丙</p>')
        out, reason = plan(japanese, chinese)
        self.assertIsNone(out)
        self.assertIn('不擅自搬动', reason)

    def test_legacy_cleanup_refuses_structure_drift(self):
        japanese = xhtml('<p class="pb">A</p>', '<h2>节</h2>')
        chinese = xhtml('<p>甲</p>', '<br/>', '<p>乙</p>')
        self.assertEqual(find_legacy_br(japanese, chinese), [])


if __name__ == '__main__':
    unittest.main()
