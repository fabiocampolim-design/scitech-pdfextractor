# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""A selected book range keeps original page numbers without false omissions."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import extract  # noqa: E402
from review_document import build_document  # noqa: E402
from review_state import Review  # noqa: E402


class BookReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "book.pdf"
        self.md = self.root / "book.md"
        self.assets = self.root / "assets"
        self.assets.mkdir()
        with pymupdf.open() as document:
            for text in ("First chapter outside the selection.",
                         "Selected chapter in the middle.",
                         "Later chapter outside the selection."):
                page = document.new_page(width=600, height=800)
                page.insert_text((60, 100), text)
            document.save(self.pdf)
        self.md.write_text("Selected chapter in the middle.\n")
        self.md.with_suffix(".blocks.json").write_text(json.dumps([
            dict(type="text", text="Selected chapter in the middle.",
                 page_idx=1, bbox=[90, 100, 600, 150]),
        ]))

    def build(self, ranges=None, engine="mineru"):
        record = dict(engine=engine, sha256="source", run_id="book-run")
        if ranges is not None:
            record["page_ranges"] = ranges
            record["book"] = {"parts": []}
        return build_document(record, self.pdf, self.md,
                              {engine: (self.md, self.root)}, self.assets)

    @staticmethod
    def items(document):
        return [item for section in document["sections"] for item in section["items"]]

    def test_unextracted_pages_are_not_reported_as_missing(self):
        document = self.build([[2, 2]])
        self.assertEqual(len(document["pages"]), 3)
        self.assertFalse([item for item in self.items(document) if item.get("source_gap")])
        self.assertEqual(self.items(document)[0]["locations"][0]["page"], 2)

    def test_an_unplaced_selected_page_still_requires_review(self):
        gaps = [item for item in self.items(self.build([[2, 3]])) if item.get("source_gap")]
        self.assertEqual([item["locations"][0]["page"] for item in gaps], [3])
        self.assertTrue(gaps[0]["needs_decision"])

    def test_unlocated_preface_anchors_at_first_selected_page(self):
        self.md.write_text("# Unlocated preface\n\nSelected chapter in the middle.\n")
        first = self.items(self.build([[2, 2]]))[0]
        self.assertEqual(first["text"], "# Unlocated preface")
        self.assertTrue(first["position_uncertain"])
        self.assertEqual(first["anchor_page"], 2)

    def test_marker_part_page_markers_keep_unlocated_readings_on_original_pages(self):
        self.md.write_text("<!-- PDF pages 2-3 -->\n\n{0}----------\n\n"
                           "Unmatched OCR paragraph.\n\n{1}----------\n\nAnother OCR paragraph.\n")
        items = self.items(self.build([[2, 3]], engine="marker"))
        first = next(item for item in items if item["text"] == "Unmatched OCR paragraph.")
        second = next(item for item in items if item["text"] == "Another OCR paragraph.")
        self.assertEqual(first["anchor_page"], 2)
        self.assertEqual(second["anchor_page"], 3)

    def test_runs_without_selection_metadata_keep_whole_document_gap_checks(self):
        gaps = [item for item in self.items(self.build()) if item.get("source_gap")]
        self.assertEqual([item["locations"][0]["page"] for item in gaps], [1, 3])

    def test_text_matching_ignores_identical_passages_outside_the_selection(self):
        replacement = self.root / "repeated.pdf"
        with pymupdf.open() as document:
            for _ in range(3):
                page = document.new_page(width=600, height=800)
                page.insert_text((60, 100), "Selected chapter in the middle.")
            document.save(replacement)
        replacement.replace(self.pdf)
        self.md.with_suffix(".blocks.json").unlink()
        items = self.items(self.build([[2, 2]]))
        self.assertFalse([item for item in items if item.get("source_gap")])
        self.assertEqual(items[0]["locations"][0]["page"], 2)

    def test_assembled_cleanup_targets_the_right_repeated_reading(self):
        self.md.write_text("First ˜N reading.\n\nSecond ˜N reading.\n")
        proposal = dict(line=1, source_markdown="parts/2/part.raw.md", delivered_line=3,
                        original="˜N", proposed="Ñ", reason="Ambiguous spacing accent.")
        self.md.with_suffix(".cleanup.json").write_text(json.dumps(dict(suggestions=[proposal])))
        items = [item for item in self.items(self.build([[2, 2]])) if item["text"]]
        self.assertEqual(items[0]["cleanup"], [])
        self.assertEqual(items[1]["cleanup"], [proposal])

    def test_uncertain_part_local_cleanup_stays_visible_on_its_possible_targets(self):
        self.md.write_text("First ˜N reading.\n\nSecond ˜N reading.\n")
        proposal = dict(line=1, source_markdown="parts/2/part.raw.md", delivered_range=[1, 3],
                        position_uncertain=True, original="˜N", proposed="Ñ", reason="Check both occurrences.")
        self.md.with_suffix(".cleanup.json").write_text(json.dumps(dict(suggestions=[proposal])))
        items = [item for item in self.items(self.build([[2, 2]])) if item["text"]]
        self.assertEqual([item["cleanup"] for item in items], [[proposal], [proposal]])

    def saved_run(self, name, engine, ranges=None):
        folder = self.root / name
        folder.mkdir()
        (folder / "book.md").write_text(self.md.read_text())
        record = dict(status="succeeded", engine=engine, markdown="book.md",
                      run_id=name, sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
                      source=str(self.pdf))
        if ranges is not None:
            record["page_ranges"] = ranges
        (folder / "run.json").write_text(json.dumps(record))
        return folder

    def test_alternative_run_must_cover_the_same_source_selection(self):
        primary = self.saved_run("primary", "mineru", [[2, 2]])
        alternate = self.saved_run("alternate", "marker")
        with self.assertRaisesRegex(ValueError, "page range"):
            Review(primary, alternatives=[alternate])

    def test_explicit_full_range_can_use_an_older_whole_document_alternative(self):
        primary = self.saved_run("primary", "mineru", [[1, 3]])
        alternate = self.saved_run("alternate", "marker")
        review = Review(primary, alternatives=[alternate])
        self.assertEqual(set(review.read()["candidate_runs"]), {"mineru", "marker"})

    def test_same_selected_pages_can_be_partitioned_differently_by_alternative(self):
        primary = self.saved_run("primary", "mineru", [[2, 2], [3, 3]])
        alternate = self.saved_run("alternate", "marker", [[2, 3]])
        review = Review(primary, alternatives=[alternate])
        self.assertEqual(set(review.read()["candidate_runs"]), {"mineru", "marker"})

    def test_opening_an_incomplete_book_does_not_launch_whole_book_fallback(self):
        folder = self.saved_run("failed-book", "mineru", [[2, 3]])
        path = folder / "run.json"
        record = json.loads(path.read_text())
        record.update(status="failed", engine=None, markdown=None, book={"parts": []},
                      engines=[dict(engine="mineru", ok=False, note="part failed")])
        path.write_text(json.dumps(record))
        registry = self.root / "engines.toml"
        registry.write_text('[python]\nreader = ' + json.dumps(sys.executable) + '\n'
                            '[[engines]]\nkey = "quick"\nenv = "reader"\ndefault = true\n'
                            'command = ["{python}"]\noutput = "{out}/{stem}.md"\n')
        with patch("review_state.run_engine", side_effect=AssertionError("unbounded fallback")):
            review = Review(folder, registry=registry)
        self.assertEqual(review.read()["sections"], [])
        self.assertEqual(review.read()["attempts"], record["engines"])

    def test_missing_direct_binary_still_records_the_failed_book_selection(self):
        output = self.root / "failed-output"
        args = extract.build_parser().parse_args([str(self.pdf), "--pages", "2-3", "--out", str(output)])
        with patch("extract.find_mineru_binary", side_effect=FileNotFoundError("not installed")):
            with self.assertRaises(FileNotFoundError):
                extract.extract_to_history(self.pdf, args, [], None, False, self.root / "audit.log", [])
        record = json.loads(next(output.glob("documents/*/runs/*/run.json")).read_text())
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record.get("page_ranges"), [[2, 3]])
        self.assertIn("book", record)


if __name__ == "__main__":
    unittest.main()
