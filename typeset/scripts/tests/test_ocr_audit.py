"""Regression tests for the vertical punctuation pixel audit."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

try:
    import numpy as np
    from ocr_audit import PsdTextLayer, check_vertical_low_punct_gaps
    _HAS_CV_DEPS = True
except ModuleNotFoundError:
    _HAS_CV_DEPS = False


@unittest.skipUnless(_HAS_CV_DEPS, "Optional typeset CV dependencies (numpy/cv2/PIL) not installed")
class VerticalLowPunctuationTests(unittest.TestCase):
    def test_period_to_closing_quote_gap(self) -> None:
        font = "FZFW-ZZABTMC--GB1-0"
        cases = (
            (21, 54.0, 1.0, False, False),
            (50, 54.0, 1.0, False, True),
            (50, 54.0, 1.0, True, True),
            (35, 36.0, 1.5, False, False),
        )
        for quote in ("\u300d", "\u300f"):
            for gap, font_size, scale, halo, expected in cases:
                with self.subTest(quote=quote, gap=gap, scale=scale, halo=halo):
                    quote_top = 75 + gap
                    bg = np.full((quote_top + 14, 54, 3), 100 if halo else 255, dtype=np.uint8)
                    rendered = bg.copy()
                    if halo:
                        rendered[:, 2:52] = 210
                    rendered[:48, 2:52] = 0
                    rendered[63:75, 37:49] = 0
                    rendered[quote_top:, 2:52] = 0
                    layer = PsdTextLayer(
                        index=0,
                        name="S3_13 ending",
                        visible=True,
                        bounds=[0, 0, 54, len(bg)],
                        group_path=[],
                        text="\u7684\u3002" + quote,
                        orientation="vertical",
                        primary_fonts=[font],
                        all_fonts=[font],
                        min_tracking=-150,
                        max_tracking=150,
                        min_scale_x=1.0,
                        min_scale_y=1.0,
                        font_sizes=[font_size],
                        rotated=False,
                        matrix=[1.0, 0.0, 0.0, scale, 0.0, 0.0],
                    )
                    anomalous, metrics = check_vertical_low_punct_gaps(bg, rendered, layer)
                    self.assertEqual(anomalous, expected)
                    if expected:
                        self.assertEqual(metrics["long_after_gaps"], [gap])
                        self.assertEqual(metrics["samples"][0]["after_gap"], gap)
                        if not halo:
                            self.assertEqual(metrics["gaps"], [15])


if __name__ == "__main__":
    unittest.main()
