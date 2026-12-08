# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
import json
from pathlib import Path
import sys
import tempfile
import unittest

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from review_state import Review
from run_storage import start_run


SENTENCE = (
    "After the instrument reached the target temperature we measured a current of 5 mA "
    "across the sample and repeated the measurement under the same conditions."
)


class NumericReviewTests(unittest.TestCase):
    def make_review(self, primary=SENTENCE, alternative=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pdf = root / "measurement.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((45, 45), "Results")
            for index, paragraph in enumerate(primary.split("\n\n")):
                top = 90 + index * 150
                page.insert_textbox(pymupdf.Rect(45, top, 500, top + 130), paragraph)
            doc.save(pdf)
        with start_run(pdf, root / "out", root / "log") as run:
            md = run.directory / "measurement.md"
            md.write_text("# Results\n\n" + primary + "\n")
            alt = md.with_suffix(".alt")
            alt.mkdir()
            text = primary.replace("5 mA", "6 mA") if alternative is None else alternative
            (alt / "marker.md").write_text("# Results\n\n" + text + "\n")
            run.save(status="succeeded", engine="mineru", markdown=md.name)
        return Review(run.directory)

    @staticmethod
    def act(review, name, item=None, **fields):
        return review.act(dict(action=name, revision=review.view()["revision"], section="s0", item=item, **fields))

    def test_each_explicit_reading_choice_allows_reviewed_export(self):
        for action, fields, expected in (
            ("select", {"engine": "mineru"}, "5 mA"),
            ("select", {"engine": "marker"}, "6 mA"),
            ("edit", {"text": SENTENCE.replace("5 mA", "7 mA")}, "7 mA"),
        ):
            with self.subTest(action=action, expected=expected):
                review = self.make_review()
                self.assertIn(b"5 mA", review.export(False))
                with self.assertRaisesRegex(ValueError, "number"):
                    self.act(review, "approve")
                self.act(review, action, "i1", **fields)
                resumed = Review(review.run)
                self.act(resumed, "approve")
                self.assertIn(expected.encode(), resumed.export(True))
                self.assertIn("5 mA", (review.run / "measurement.md").read_text())

    def test_old_section_approval_stands_until_reopened(self):
        review = self.make_review()
        legacy = review.read()
        legacy["sections"][0]["status"] = "approved"
        review.path.write_text(json.dumps(legacy))
        saved = review.path.read_bytes()
        resumed = Review(review.run)
        self.assertIn(b"5 mA", resumed.export(True))
        self.assertEqual(resumed.path.read_bytes(), saved)
        self.assertFalse(resumed.view()["sections"][0]["items"][1].get("needs_decision"))
        result = self.act(resumed, "reopen")
        self.assertTrue(result["sections"][0]["items"][1].get("needs_decision"))
        with self.assertRaises(ValueError):
            self.act(resumed, "approve")
        self.act(resumed, "undo")
        self.assertIn(b"5 mA", resumed.export(True))

    def test_undo_restores_pending_number_even_after_unrelated_cleanup(self):
        review = self.make_review()
        state = review.read()
        state["sections"][0]["items"][1]["cleanup"] = [dict(original="instrument", proposed="Instrument")]
        review.save(state)
        self.act(review, "cleanup", "i1", index=0)
        self.act(review, "edit", "i1", text=SENTENCE)
        self.act(review, "select", "i1", engine="marker")
        self.act(review, "undo")
        self.act(review, "approve")
        self.act(review, "undo")
        self.act(review, "undo")
        resumed = Review(review.run)
        with self.assertRaisesRegex(ValueError, "number"):
            self.act(resumed, "approve")

    def test_merge_keeps_the_numeric_decision_on_either_side(self):
        for left, right in [("i0", "i1"), ("i1", "i2")]:
            with self.subTest(left=left):
                review = self.make_review(SENTENCE + "\n\nEnd of measurements.")
                self.act(review, "merge", left, other=right)
                with self.assertRaisesRegex(ValueError, "number"):
                    self.act(review, "approve")
                resumed = Review(review.run)
                self.act(resumed, "select", left, engine="marker")
                self.act(resumed, "approve")
                exported = resumed.export(True)
                self.assertIn(b"6 mA", exported)
                self.assertIn(b"End of measurements.", exported)
                self.assertIn(b"# Results", exported)
                for _ in range(3):
                    self.act(resumed, "undo")
                pending = [i["id"] for i in resumed.view()["sections"][0]["items"] if i.get("number_choice_required")]
                self.assertEqual(pending, ["i1"])

    def test_merging_confirmed_and_unconfirmed_numbers_requires_the_second_choice(self):
        other = "The second sample produced a current of 8 mA under these operating conditions."
        primary = SENTENCE + "\n\n" + other
        alternative = primary.replace("5 mA", "6 mA").replace("8 mA", "9 mA")
        review = self.make_review(primary, alternative)
        self.act(review, "select", "i1", engine="mineru")
        with self.assertRaisesRegex(ValueError, "number"):
            self.act(review, "approve")
        self.act(review, "merge", "i1", other="i2")
        with self.assertRaisesRegex(ValueError, "number"):
            self.act(review, "approve")
        self.act(review, "select", "i1", engine="reviewer")
        self.act(review, "approve")
        result = review.export(True)
        self.assertIn(b"5 mA", result)
        self.assertIn(b"8 mA", result)

    def test_partial_engine_reading_remains_context_after_merge(self):
        primary = SENTENCE + "\n\nEnd of measurements."
        review = self.make_review(primary, SENTENCE.replace("5 mA", "6 mA"))
        state = review.read()
        second = next(i for i in state["sections"][0]["items"] if i["id"] == "i2")
        second["context_candidates"] = {"docling": "The measurement ended here."}
        review.save(state)
        merged = self.act(review, "merge", "i1", other="i2")
        item = next(i for i in merged["sections"][0]["items"] if i["id"] == "i1")
        self.assertNotIn("marker", item["alternatives"])
        self.assertIn("6 mA", item["context_candidates"]["marker"])
        self.assertIn("ended here", item.get("context_candidates", {}).get("docling", ""))

    def test_legacy_excerpt_choice_counts_only_if_it_still_stands(self):
        review = self.make_review()
        state = review.read()
        item = next(i for i in state["sections"][0]["items"] if i["id"] == "i1")
        item["history"] = [{"action": "select", "revision": 0}]
        review.save(state)
        resumed = Review(review.run)
        self.act(resumed, "approve")
        state = resumed.read()
        state["sections"][0]["status"] = "pending"
        item = next(i for i in state["sections"][0]["items"] if i["id"] == "i1")
        item["history"].append({"action": "undo", "undone": "select", "revision": 1})
        resumed.save(state)
        with self.assertRaisesRegex(ValueError, "number"):
            self.act(Review(review.run), "approve")

    def test_equal_numbers_allow_direct_approval(self):
        review = self.make_review(alternative=SENTENCE)
        self.act(review, "approve")
        self.assertIn(b"5 mA", review.export(True))

    def test_later_list_entry_preserves_earlier_numeric_conflict(self):
        source = "- " + SENTENCE + "\n\n- The instrument remained stable throughout the observation."
        review = self.make_review(source)
        item = review.view()["sections"][0]["items"][1]
        self.assertEqual(item["kind"], "list")
        self.assertEqual(set(item.get("numbers_differ", [])), {"5", "6"})
        with self.assertRaisesRegex(ValueError, "number"):
            self.act(review, "approve")

    def test_repeated_reference_passages_flag_only_the_disputed_occurrence(self):
        primary = SENTENCE + "\n\n" + SENTENCE
        review = self.make_review(primary, SENTENCE + "\n\n" + SENTENCE.replace("5 mA", "6 mA"))
        items = review.view()["sections"][0]["items"]
        self.assertEqual([i["id"] for i in items if i.get("needs_decision") and i.get("numbers_differ")], ["i2"])
