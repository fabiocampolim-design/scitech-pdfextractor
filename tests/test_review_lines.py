# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Generated source-line omissions and native cross-page movement evidence."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import review_document as reader
try:
    import review_lines as lines
except ImportError:
    lines = None


class SourceLineTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(lines, "source-local line diagnostics are required")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.doc = pymupdf.open()
        self.addCleanup(self.doc.close)

    def page(self, rows, *, rotation=0):
        page = self.doc.new_page(width=600, height=800)
        for x, y, text in rows:
            page.insert_text((x, y), text, fontsize=11)
        page.set_rotation(rotation)
        return page

    @staticmethod
    def region(page, rect):
        box = pymupdf.Rect(rect) * page.rotation_matrix
        return [round(v * 1000 / size, 2) for v, size in
                zip(box, (page.rect.width, page.rect.height) * 2)]

    def item(self, page, box, text, kind="para"):
        return dict(kind=kind, text=text, locations=[dict(page=page.number + 1,
                                                       bbox=self.region(page, box))])

    def test_missing_line_inside_matched_byline_is_not_masked_by_names_elsewhere(self):
        first = "The complete scientific author list follows"
        omitted = "Ada Lovelace and Grace Hopper"
        last = "Alan Turing and Katherine Johnson"
        page = self.page([(50, 160, "\n".join((first, omitted, last)))])
        item = self.item(page, [45, 145, 420, 200], first + " " + last)
        page = self.page([(50, 160, omitted + " have registered identifiers")])
        items = [item, self.item(page, [45, 145, 450, 185], omitted + " have registered identifiers")]
        before = copy.deepcopy(items)
        report = lines.check_source_lines(self.doc, items)
        self.assertEqual([entry["text"] for entry in report["missing"]], [omitted])
        self.assertEqual(report["missing"][0]["page"], 1)
        self.assertEqual(report["moved"], [])
        self.assertEqual(items, before)

    def test_ordered_coverage_cannot_reuse_one_observed_line_for_two_occurrences(self):
        repeated = "The measured control response stayed stable"
        middle = "An independent comparison followed the first observation"
        page = self.page([(50, 160, "\n".join((repeated, middle, repeated)))])
        report = lines.check_source_lines(self.doc, [self.item(page, [45, 140, 500, 215], repeated + " " + middle)])
        self.assertEqual([entry["text"] for entry in report["missing"]], [repeated])

    def test_one_printed_byline_row_split_into_short_pdf_fragments_is_still_checked(self):
        kept = "The complete scientific author list follows"
        last = "Alan Turing and Katherine Johnson"
        page = self.page([(50, 150, kept), (50, 170, "Everett Bantam6"),
                          (150, 170, ", David Z de Fleur1"), (270, 170, ", Fiona C Fenwick7"),
                          (50, 190, last)])
        report = lines.check_source_lines(self.doc, [self.item(page, [45, 130, 500, 210], kept + " " + last)])
        self.assertEqual(len(report["missing"]), 1)
        self.assertIn("Everett Bantam6", report["missing"][0]["text"])
        self.assertIn("Fiona C Fenwick7", report["missing"][0]["text"])

    def moved_example(self, delivered=True):
        receiving = "The previous paragraph continues with the final observation"
        moved = "These factors occur on the upper horizontal bonds"
        page = self.page([(50, 500, receiving)])
        first = self.item(page, [45, 480, 550, 520], receiving + (" " + moved if delivered else ""))
        page = self.page([(50, 80, moved), (50, 200, "The next paragraph records an independent measurement")])
        second = self.item(page, [45, 180, 550, 220], "The next paragraph records an independent measurement")
        native = {"pdf_info": [
            {"page_idx": 0, "page_size": [600, 800], "para_blocks": [{
                "type": "text", "bbox": [45, 480, 550, 520],
                "lines": [{"bbox": [50, 68, 500, 84], "spans": [
                    {"type": "text", "content": moved, "cross_page": True}]}]}]},
            {"page_idx": 1, "page_size": [600, 800], "para_blocks": [{
                "type": "text", "bbox": [45, 65, 550, 88], "lines": [], "lines_deleted": True}]},
        ]}
        return [first, second], native, moved

    def test_native_cross_page_line_is_moved_only_when_receiver_keeps_its_text(self):
        items, native, moved = self.moved_example()
        before = copy.deepcopy(native)
        report = lines.check_source_lines(self.doc, items, middle=native)
        self.assertEqual(report["missing"], [])
        self.assertEqual([entry["text"] for entry in report["moved"]], [moved])
        self.assertEqual(report["moved"][0]["page"], 2)
        self.assertEqual(native, before)
        items[0]["text"] = "The previous paragraph continues with the final observation"
        # Native merge evidence alone does not establish surviving delivered text.
        self.assertEqual(lines.check_source_lines(self.doc, items, middle=native)["moved"], [])

    def test_receiver_cannot_reuse_an_earlier_copy_as_the_deleted_cross_page_line(self):
        items, native, moved = self.moved_example()
        receiving = "The previous paragraph continues with the final observation"
        block = native["pdf_info"][0]["para_blocks"][0]
        block["lines"][:0] = [
            {"bbox": [45, 480, 550, 495], "spans": [{"type": "text", "content": moved}]},
            {"bbox": [45, 496, 550, 520], "spans": [{"type": "text", "content": receiving}]},
        ]
        items[0]["text"] = moved + " " + receiving
        self.assertEqual(lines.check_source_lines(self.doc, items, native)["moved"], [])

    def test_rotation_and_non_prose_short_or_scan_content_are_conservative(self):
        kept = "The first scientific observation remains visible"
        missing = "The second scientific observation disappeared completely"
        page = self.page([(50, 160, kept + "\n" + missing)], rotation=90)
        item = self.item(page, [45, 140, 500, 200], kept)
        report = lines.check_source_lines(self.doc, [item])
        self.assertEqual([entry["text"] for entry in report["missing"]], [missing])
        self.assertGreater(report["missing"][0]["bbox"][0], 700)
        for kind in ("table", "display", "image", "heading"):
            self.assertEqual(lines.check_source_lines(self.doc, [{**item, "kind": kind}])["missing"], [])
        scan = self.doc.new_page()
        self.assertEqual(lines.check_source_lines(self.doc, [self.item(scan, [0, 0, 100, 100], "")])["missing"], [])

    def test_native_unrotated_crop_size_maps_to_rotated_reader_coordinates(self):
        page = self.page([])
        page.set_cropbox(pymupdf.Rect(100, 100, 500, 700))
        page.set_rotation(90)
        box = [50, 68, 350, 84]
        expected = lines._page_box(page, box)
        self.assertEqual(expected, [860.0, 125.0, 886.67, 875.0])
        self.assertEqual(lines._native_box(box, {"page_size": [400, 600]}, page), expected)
        # A producer that already used the rendered dimensions must not rotate twice.
        rendered = list(pymupdf.Rect(box) * page.rotation_matrix)
        self.assertEqual(lines._native_box(rendered, {"page_size": [600, 400]}, page), expected)

    def test_fresh_document_adds_empty_optional_warning_without_inserting_source_text(self):
        kept = "The beginning of the complete author list"
        omitted = "Ada Lovelace and Grace Hopper"
        last = "Alan Turing and Katherine Johnson"
        page = self.page([(50, 160, "\n".join((kept, omitted, last)))])
        pdf = self.root / "paper.pdf"
        self.doc.save(pdf)
        md = self.root / "paper.md"
        original = kept + " " + last
        md.write_text(original)
        md.with_suffix(".blocks.json").write_text(json.dumps([
            dict(type="text", page_idx=0, bbox=self.region(page, [45, 140, 500, 215]), text=original)]))
        assets = self.root / "assets"
        assets.mkdir()
        record = dict(engine="mineru", sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(), run_id="sample")
        result = reader.build_document(record, pdf, md, {"mineru": (md, self.root)}, assets)
        items = [item for section in result["sections"] for item in section["items"]]
        warning, = [item for item in items if item.get("source_line")]
        self.assertEqual(warning["source_line"]["text"], omitted)
        self.assertTrue(warning["source_gap"] and warning["optional"])
        self.assertFalse(warning["text"] or warning["included"])
        self.assertIn("uncertain", warning["reason"].lower())
        self.assertEqual(md.read_text(), original)

    def test_book_loader_uses_actual_engine_evidence_offsets_and_rejects_escape(self):
        md = self.root / "book.md"
        md.write_text("The selected book reading")
        folder = self.root / "parts" / "chapter" / "direct"
        folder.mkdir(parents=True)
        (folder / "part.md").write_text("The selected book reading")
        middle = folder / "part.middle.json"
        original = {"pdf_info": [{"page_idx": 0, "page_size": [600, 800], "para_blocks": []}]}
        middle.write_text(json.dumps(original))
        record = dict(engine="mineru", sha256="sample", book={"parts": [{
            "pages": [5, 6], "engines": {
                "direct": dict(engine="mineru", ok=True, directory="parts/chapter/direct",
                               checkpoint={"markdown": "part.md"}),
                "other": dict(engine="quick", ok=True, directory="parts/chapter/direct",
                              checkpoint={"markdown": "part.md"})}}]})
        result = lines.load_middle(record, md, self.root, "mineru")
        self.assertEqual(result["pdf_info"][0]["page_idx"], 4)
        self.assertEqual(json.loads(middle.read_text()), original)
        self.assertIsNone(lines.load_middle(record, md, self.root, "quick"))
        outside = self.root.parent / (self.root.name + "-outside.json")
        outside.write_text(json.dumps(original))
        self.addCleanup(outside.unlink)
        middle.unlink()
        middle.symlink_to(outside)
        self.assertIsNone(lines.load_middle(record, md, self.root, "mineru"))

    def test_explicit_alternative_root_supplies_its_own_book_evidence(self):
        md = self.root / "alternative.md"
        md.write_text("Selected alternative")
        folder = self.root / "part"
        folder.mkdir()
        (folder / "reading.middle.json").write_text(json.dumps({"pdf_info": [{"page_idx": 0}]}))
        owner = dict(sha256="sample", book={"parts": [{"pages": [3, 3], "engines": {
            "mineru": dict(engine="mineru", ok=True, directory="part", checkpoint={"markdown": "reading.md"})}}]})
        (self.root / "run.json").write_text(json.dumps(owner))
        self.assertEqual(lines.load_middle(dict(sha256="sample"), md, self.root, "mineru")["pdf_info"],
                         [{"page_idx": 2}])

    def test_malformed_optional_native_evidence_does_not_abort_line_checks(self):
        page = self.page([(50, 160, "The scientific observation remains visible")])
        item = self.item(page, [45, 140, 500, 190], "The scientific observation remains visible")
        for native in ({"pdf_info": None}, {"pdf_info": [None, {"page_idx": 0, "para_blocks": None}]}):
            with self.subTest(native=native):
                self.assertEqual(lines.check_source_lines(self.doc, [item], native), dict(missing=[], moved=[]))

    def test_native_furniture_and_short_noisy_lines_do_not_become_omission_warnings(self):
        kept = "The scientific observation remains visible"
        furniture = "A repeated running title of the journal"
        page = self.page([(50, 160, kept), (50, 190, "x 2"), (50, 220, furniture)])
        item = self.item(page, [45, 140, 500, 240], kept)
        native = {"pdf_info": [{"page_idx": 0, "page_size": [600, 800],
                                "discarded_blocks": [{"type": "footer", "bbox": [45, 205, 500, 235]}]}]}
        self.assertEqual(lines.check_source_lines(self.doc, [item], native)["missing"], [])
        native["pdf_info"][0]["discarded_blocks"] = []
        native["pdf_info"][0]["para_blocks"] = [{"type": "table", "bbox": [45, 205, 500, 235]}]
        self.assertEqual(lines.check_source_lines(self.doc, [item], native)["missing"], [])

    def test_existing_approved_review_is_not_rebuilt_to_add_new_line_warnings(self):
        from review_state import Review
        first = "The beginning of the complete author list"
        omitted = "Ada Lovelace and Grace Hopper"
        page = self.page([(50, 160, first + "\n" + omitted)])
        pdf = self.root / "paper.pdf"
        self.doc.save(pdf)
        md = self.root / "paper.md"
        md.write_text(first)
        md.with_suffix(".blocks.json").write_text(json.dumps([
            dict(type="text", page_idx=0, bbox=self.region(page, [45, 140, 500, 200]), text=first)]))
        record = dict(engine="mineru", sha256=hashlib.sha256(pdf.read_bytes()).hexdigest(),
                      run_id="sample", status="succeeded", markdown="paper.md", source=str(pdf))
        (self.root / "run.json").write_text(json.dumps(record))
        review = Review(self.root)
        state = review.read()
        for section in state["sections"]:
            section["status"] = "approved"
            section["items"] = [item for item in section["items"] if not item.get("source_line")]
        state["revision"] = 7
        review.path.write_text(json.dumps(state))
        before = review.path.read_bytes()
        reopened = Review(self.root).view()
        self.assertEqual(review.path.read_bytes(), before)
        self.assertEqual(reopened["revision"], 7)
        self.assertTrue(all(section["status"] == "approved" for section in reopened["sections"]))
        self.assertFalse(any(item.get("source_line") for section in reopened["sections"] for item in section["items"]))

    def test_native_move_suppresses_only_verified_empty_source_regions(self):
        items, middle, moved = self.moved_example()
        pdf = self.root / "paper.pdf"
        self.doc.save(pdf)
        md = self.root / "paper.md"
        md.write_text("\n\n".join(item["text"] for item in items))
        blocks = [dict(type="text", page_idx=item["locations"][0]["page"] - 1,
                       bbox=item["locations"][0]["bbox"], text=item["text"]) for item in items]
        blocks.append(dict(type="text", page_idx=1, bbox=[75, 81, 917, 110], text=""))
        md.with_suffix(".blocks.json").write_text(json.dumps(blocks))
        md.with_suffix(".middle.json").write_text(json.dumps(middle))
        assets = self.root / "assets"
        assets.mkdir()
        record = dict(engine="mineru", sha256="sample", run_id="sample")
        result = reader.build_document(record, pdf, md, {"mineru": (md, self.root)}, assets)
        gaps = [i for s in result["sections"] for i in s["items"] if i.get("source_gap")]
        self.assertFalse(gaps)
        md.write_text(md.read_text().replace(" " + moved, ""))
        result = reader.build_document(record, pdf, md, {"mineru": (md, self.root)}, assets)
        self.assertTrue(any(i.get("source_gap") for s in result["sections"] for i in s["items"]))


if __name__ == "__main__":
    unittest.main()
