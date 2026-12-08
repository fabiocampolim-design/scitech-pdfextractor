# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
import contextlib
import io
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from compare import compare, main, render_report
from review_state import Conflict, Review
from run_storage import start_run


class ReferenceChoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        registry = str(Path(__file__).resolve().parents[1] / "engines.toml")
        environment = patch.dict(os.environ, {"PDFEXTRACT_REGISTRY": registry})
        environment.start()
        self.addCleanup(environment.stop)
        self.pdf = self.root / "paper.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((60, 60), "Measured current")
            doc.save(self.pdf)

    def run_with(self, engine, text, bundled=None):
        with start_run(self.pdf, self.root / "out", self.root / "log") as run:
            md = run.directory / "paper.md"
            md.write_text(text)
            if bundled:
                folder = md.with_suffix(".alt")
                folder.mkdir()
                for key, reading in bundled.items():
                    (folder / (key + ".md")).write_text(reading)
            run.save(status="succeeded", engine=engine, markdown=md.name)
        return run.directory

    def test_empty_reference_yields_candidates_without_verdicts(self):
        for blank in ("", " \n", "<!-- blank\n page -->"):
            with self.subTest(blank=blank):
                readings = dict(quick=blank, marker="$$x=2$$", docling="Measured current")
                report = compare(readings, "quick")
                data = report.as_dict()
                self.assertEqual(data.get("status"), "reference_required")
                self.assertEqual(data["reference_candidates"], ["marker", "docling"])
                self.assertIsNone(data["counts"])
                self.assertEqual(data["spots"], [])
                self.assertIn("--ref", render_report(report))
                self.assertNotIn("status", compare(readings, "marker").as_dict())
        all_blank = compare(dict(a="", b="<!-- page -->"), "a")
        self.assertEqual(all_blank.as_dict()["reference_candidates"], [])
        self.assertIn("supply", render_report(all_blank).lower())

    def test_comparison_cli_writes_pending_and_can_rerun_with_ref(self):
        a, b = self.root / "a.md", self.root / "b.md"
        a.write_text("<!-- no text -->")
        b.write_text("Measured current")
        target = self.root / "result.json"
        args = [f"quick={a}", f"marker={b}", "--json", str(target), "--out", str(a.with_suffix(".report"))]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(main(args), 2)
        self.assertIn("marker", err.getvalue())
        self.assertIsNone(json.loads(target.read_text())["counts"])
        self.assertEqual(main([*args, "--ref", "marker"]), 0)
        self.assertEqual(json.loads(target.read_text())["reference"], "marker")
        with contextlib.redirect_stderr(err):
            self.assertEqual(main([*args, "--ref", "typo"]), 2)
        self.assertIn("typo", err.getvalue())

    def test_browser_choice_is_revision_checked_and_survives_reopen(self):
        run = self.run_with("quick", "<!-- no text -->", {"marker": "Measured current\n", "docling": " "})
        review = Review(run)
        pending = review.view()
        self.assertEqual(pending["reference_candidates"], ["marker"])
        self.assertEqual(pending["sections"], [])
        self.assertEqual(len(pending["pages"]), 1)
        revision = pending["revision"]
        with self.assertRaisesRegex(ValueError, "reference"):
            review.export(False)
        for action in (dict(action="region", page=1, bbox=[1, 1, 20, 20]),
                       dict(action="choose_reference", engine="docling")):
            with self.assertRaisesRegex(ValueError, "reference"):
                review.act(dict(**action, revision=revision))
        state = review.act(dict(action="choose_reference", engine="marker", revision=revision))
        self.assertEqual(state["engine"], "marker")
        self.assertEqual(state["sections"][0]["status"], "pending")
        self.assertEqual([i["text"] for i in state["sections"][0]["items"]], ["Measured current"])
        with self.assertRaises(Conflict):
            review.act(dict(action="choose_reference", engine="marker", revision=revision))
        reopened = Review(run, reference="marker")
        reopened.act(dict(action="approve", section="s0", revision=state["revision"]))
        self.assertEqual(reopened.export(True), b"Measured current\n")
        self.assertEqual((run / "paper.md").read_text(), "<!-- no text -->")
        with self.assertRaisesRegex(ValueError, "reference"):
            Review(run, reference="quick")

    def test_empty_run_accepts_a_later_external_reading_and_cli_choice(self):
        run = self.run_with("quick", " ")
        other = self.run_with("marker", "Measured current")
        review = Review(run)
        self.assertEqual(review.view()["reference_candidates"], [])
        state = Review(run, alternatives=[other], reference="marker").view()
        self.assertEqual(state["engine"], "marker")
        self.assertEqual(state["candidate_runs"]["marker"], json.loads((other / "run.json").read_text())["run_id"])
        self.assertTrue(Review(run).export(False).strip().endswith(b"Measured current"))

    def test_bundled_reference_uses_its_own_retained_equation_box(self):
        run = self.run_with("quick", "<!-- empty -->", {"mineru": "$$x=2$$"})
        published = run / "paper.alt" / "mineru.md"
        native = published.with_suffix("") / "paper.md"
        native.parent.mkdir()
        native.write_bytes(published.read_bytes())
        box = [111, 213, 414, 519]
        blocks = native.with_suffix(".blocks.json")
        blocks.write_text(json.dumps([dict(type="equation", page_idx=0, bbox=box, text="x=2")]))
        check = self.root / "checks.json"
        check.write_text(json.dumps(dict(pdf_sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
                                         md_sha256=hashlib.sha256(published.read_bytes()).hexdigest(),
                                         content_list_sha256=hashlib.sha256(blocks.read_bytes()).hexdigest(),
                                         items=[dict(markdown_index=0, latex="x=2", status="completed", similarity=0.9)])))
        review = Review(run, reference="mineru", validation=check)
        item = review.view()["sections"][0]["items"][0]
        self.assertEqual(item["locations"][0]["bbox"], box)
        self.assertEqual(item["validation"]["similarity"], 0.9)
        bad = json.loads(check.read_text())
        bad.update(content_list_sha256="different")
        check.write_text(json.dumps(bad))
        with self.assertRaisesRegex(ValueError, "source regions"):
            Review(run, validation=check)

    def colliding_marker_runs(self, blank=False):
        self.prose = ("The instrument measured the green fluorescence peak after the sample reached its target "
                      "temperature and the operator repeated the same measurement under controlled conditions.")
        self.bundled = self.prose.replace("green", "blue")
        self.explicit = self.prose.replace("green", "red")
        self.box1 = [100, 200, 130, 240]
        self.box2 = [700, 800, 730, 840]
        run = self.run_with("quick", "<!-- empty -->" if blank else self.prose,
                            {"marker": self.bundled + "\n\nK"})
        external = self.run_with("marker", self.explicit + "\n\nK")
        for path, box in ((run / "paper.alt/marker.blocks.json", self.box1),
                          (external / "paper.blocks.json", self.box2)):
            path.write_text(json.dumps([dict(type="text", text="K", page_idx=0, bbox=box)]))
        return run, external

    @staticmethod
    def items(state):
        return [i for s in state["sections"] for i in s["items"]]

    def test_explicit_run_supplies_reading_boxes_and_retry_id_after_reload(self):
        run, external = self.colliding_marker_runs()
        review = Review(run, alternatives=[external / "run.json"])
        state = review.view()
        self.assertEqual(state["candidate_runs"]["marker"], external.name)
        main = next(i for i in self.items(state) if i["text"] == self.prose)
        self.assertEqual(main["alternatives"]["marker"], self.explicit)
        extra = next(i for i in self.items(state) if i["text"] == "K")
        self.assertEqual(extra["locations"], [dict(page=1, bbox=self.box2)])
        saved = review.read()
        next(i for i in self.items(saved) if i["id"] == extra["id"])["locations"] = []
        review.save(saved)
        review = Review(run)
        state = review.act(dict(action="retry", section=state["sections"][0]["id"], item=main["id"],
                                revision=state["revision"], reason="Verify the colour."))
        extra = next(i for i in self.items(state) if i["id"] == extra["id"])
        self.assertEqual(extra["locations"], [dict(page=1, bbox=self.box2)])
        entry = next(h for i in self.items(state) for h in i["history"] if h["action"] == "retry result")
        self.assertEqual((entry["candidate"], entry["run_id"]), (self.explicit, external.name))

    def test_empty_reference_chooses_explicit_marker_with_its_sidecar(self):
        run, external = self.colliding_marker_runs(blank=True)
        review = Review(run, alternatives=[external], reference="marker")
        self.assertEqual(review.view()["candidate_runs"]["marker"], external.name)
        self.assertIn(self.explicit.encode(), review.export(False))
        extra = next(i for i in self.items(Review(run).view()) if i["text"] == "K")
        self.assertEqual(extra["locations"], [dict(page=1, bbox=self.box2)])

    def test_opening_a_nonempty_primary_keeps_its_own_text_and_run_id(self):
        run = self.run_with("marker", "Original paper.")
        other = self.run_with("marker", "Second paper.")
        review = Review(run, alternatives=[other])
        self.assertIn(b"Original paper.", review.export(False))
        self.assertEqual(review.view()["candidate_runs"]["marker"], run.name)

    def test_legacy_collision_corrects_provenance_and_preserves_review_decisions(self):
        run, external = self.colliding_marker_runs()
        review = Review(run)
        st = review.view()
        sec = st["sections"][0]["id"]
        main = next(i for i in self.items(st) if i["text"] == self.prose)
        extra = next(i for i in self.items(st) if i["text"] == "K")
        for action, fields in (("retry", dict(item=main["id"], reason="Verify colour.")),
                               ("select", dict(item=main["id"], engine="marker")),
                               ("omit", dict(item=extra["id"])), ("approve", {})):
            st = review.act(dict(action=action, section=sec, revision=st["revision"], **fields))
        original_export = review.export(True)
        st = review.read()
        st.pop("external_sources", None)
        st["alternative_runs"] = [str(external)]
        st["candidate_runs"]["marker"] = external.name
        main = next(i for i in self.items(st) if i["id"] == main["id"])
        history = next(h for h in main["history"] if h["action"] == "retry result")
        history["run_id"] = external.name
        review.save(st)
        review = Review(run)
        updated = review.view()
        self.assertEqual(updated["candidate_runs"]["marker"], run.name)
        self.assertEqual(updated["revision"], st["revision"])
        self.assertEqual(updated["sections"][0]["status"], "approved")
        self.assertEqual(review.export(True), original_export)
        item = next(i for i in self.items(updated) if i["id"] == main["id"])
        self.assertEqual(item["text"], self.bundled)
        event = next(h for h in item["history"] if h["action"] == "retry result")
        self.assertEqual(event["run_id"], run.name)
        self.assertEqual(event["recorded_run_id"], external.name)
        saved = review.path.read_bytes()
        reopened = Review(run)
        self.assertEqual(saved, reopened.path.read_bytes())
        undone = reopened.act(dict(action="undo", revision=updated["revision"]))
        self.assertEqual(undone["sections"][0]["status"], "pending")
        self.assertEqual(undone["candidate_runs"]["marker"], run.name)

    def test_repeated_explicit_engine_uses_last_supplied_run_for_the_reference(self):
        run, first = self.colliding_marker_runs(blank=True)
        second = self.run_with("marker", "Other Marker output.")
        Review(run, alternatives=[first, second, first / "run.json"])
        review = Review(run, reference="marker")
        self.assertIn(self.explicit.encode(), review.export(False))
        self.assertEqual(review.view()["candidate_runs"]["marker"], first.name)
        self.assertEqual(review.view()["reference_reading"]["folder"], str(first))

    def test_explicit_primary_engine_can_replace_a_blank_draft_of_the_same_engine(self):
        run = self.run_with("marker", "<!-- blank -->")
        other = self.run_with("marker", "Recovered figure caption.")
        review = Review(run, alternatives=[other], reference="marker")
        self.assertIn(b"Recovered figure caption.", review.export(False))
        self.assertEqual(review.view()["candidate_runs"]["marker"], other.name)
