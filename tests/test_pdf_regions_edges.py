# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Retry crops retain intersecting glyphs while discarding exterior text."""
import math
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

import pymupdf

from tests import test_review_ocr as ocr_harness

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from pdf_regions import prepare_regions


class RegionEdgeTests(unittest.TestCase):
    def test_overlapping_exterior_and_intersecting_glyph_boxes_use_ocr_suitable_input(self):
        from pdf_regions import region_requires_raster
        with tempfile.TemporaryDirectory() as temporary:
            source, target = Path(temporary) / "source.pdf", Path(temporary) / "crop.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page(width=300, height=300)
                page.insert_text((50, 120), "W", fontsize=100)
                page.insert_text((60, 115), "x", fontsize=5)
                self.assertTrue(region_requires_raster(page, [460, 300, 800, 600]))
                self.assertFalse(region_requires_raster(page, [460, 300, 800, 600], full_pages=True))
                doc.save(source)
            transforms, _ = prepare_regions(source, target, [dict(page=1, bbox=[460, 300, 800, 600])])
            self.assertTrue(transforms["pages"][0]["rasterized"])
            with pymupdf.open(target) as doc:
                self.assertEqual(doc[0].get_text(), "")
                self.assertTrue(doc[0].get_images())

    def test_native_crop_keeps_glyphs_intersecting_each_edge_and_their_visible_ink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page(width=400, height=300)
                page.insert_text((50, 100), "Value 4.25 eV", fontsize=14)
                page.insert_text((250, 240), "EXTERIOR_SENTINEL", fontsize=10)
                chars = page.get_text("rawdict")["blocks"][0]["lines"][0]["spans"][0]["chars"]
                first = pymupdf.Rect(chars[0]["bbox"])
                five = pymupdf.Rect(next(c["bbox"] for c in chars if c["c"] == "5"))
                doc.save(source)
            boundaries = {
                "left": pymupdf.Rect(math.floor((first.x0 + first.x1) / 2), 70, 200, 130),
                "right": pymupdf.Rect(40, 70, math.floor((five.x0 + five.x1) / 2), 130),
                "top": pymupdf.Rect(40, math.floor((first.y0 + first.y1) / 2), 200, 130),
                "bottom": pymupdf.Rect(40, 70, 200, math.floor((first.y0 + first.y1) / 2)),
            }
            for edge, rect in boundaries.items():
                with self.subTest(edge=edge):
                    crop = root / (edge + ".pdf")
                    bbox = [rect.x0 * 1000 / 400, rect.y0 * 1000 / 300,
                            rect.x1 * 1000 / 400, rect.y1 * 1000 / 300]
                    transforms, _ = prepare_regions(source, crop, [dict(page=1, bbox=bbox)])
                    self.assertFalse(transforms["pages"][0]["rasterized"])
                    with pymupdf.open(crop) as doc, pymupdf.open(source) as original:
                        text = doc[0].get_text(flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP,
                                               clip=pymupdf.INFINITE_RECT())
                        self.assertIn("Value 4.25", text)
                        self.assertNotIn("EXTERIOR_SENTINEL", text)
                        if edge == "right":
                            self.assertNotIn("eV", text)
                        expected = original[0].get_pixmap(clip=rect, alpha=False)
                        actual = doc[0].get_pixmap(alpha=False)
                        self.assertEqual((actual.width, actual.height), (expected.width, expected.height))
                        self.assertEqual(actual.samples, expected.samples)


class ReaderRasterEligibilityTests(unittest.TestCase):
    setUp = ocr_harness.ForcedOCRTests.setUp
    write_registry = ocr_harness.ForcedOCRTests.write_registry
    action = ocr_harness.ForcedOCRTests.action
    call_rows = ocr_harness.ForcedOCRTests.call_rows

    def test_overlapping_glyph_fallback_never_dispatches_a_non_ocr_engine(self):
        with pymupdf.open() as doc:
            page = doc.new_page(width=300, height=200)
            page.insert_text((50, 120), "W", fontsize=100)
            page.insert_text((60, 115), "x", fontsize=5)
            updated = doc.tobytes()
        self.review.pdf.write_bytes(updated)
        state = self.review.read()
        state["sha256"] = hashlib.sha256(updated).hexdigest()
        state["sections"][0]["items"][0]["locations"] = [dict(page=1, bbox=[460, 450, 800, 900])]
        self.review.save(state)
        self.write_registry(key="quick", ocr=False)
        from engines import load_registry
        self.review.registry = load_registry(self.registry)
        item = self.action("retry", reason="Read overlapping glyph region")["sections"][0]["items"][0]
        self.assertEqual(self.call_rows(), [])
        self.assertIn("No further suitable engine", item["retry_status"])


if __name__ == "__main__":
    unittest.main()
