# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from review_state import Review, Conflict


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run = Path(self.tmp.name) / "run"
        self.run.mkdir()
        self.pdf = self.run.parent / "sample.pdf"
        with pymupdf.open() as doc:
            for _ in range(2):
                page = doc.new_page()
                page.insert_text((50, 55), "Original source")
            doc.save(self.pdf)
        self.source = (
            "# Counts\n\nSigned value is $-2$.\n\nUnlocated note.\n\n## Diagram\n\n![chart](figure.png)\n"
        )
        with pymupdf.open(self.pdf) as d:
            (self.run / "figure.png").write_bytes(d[0].get_pixmap().tobytes("png"))
        (self.run / "sample.md").write_text(self.source)
        self.record = dict(
            status="succeeded",
            markdown="sample.md",
            engine="mineru",
            run_id="run-A",
            sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
            source=str(self.pdf),
        )
        (self.run / "run.json").write_text(json.dumps(self.record))
        blocks = [
            dict(type=t, text=s, page_idx=p, bbox=[10, 20 + i * 100, 500, 80 + i * 100])
            for i, (t, s, p) in enumerate(
                [
                    ("text", "Counts", 0),
                    ("text", "Signed value is $-2$.", 0),
                    ("text", "Diagram", 1),
                    ("image", "", 1),
                ]
            )
        ]
        blocks[-1]["img_path"] = "figure.png"
        (self.run / "sample.blocks.json").write_text(json.dumps(blocks))
        self.r = Review(self.run)

    def action(self, name, section=None, item=None, **kwargs):
        return self.r.act(
            dict(action=name, section=section, item=item, revision=self.r.view()["revision"], **kwargs)
        )

    def test_undo_follows_edit_and_cross_section_move_after_reload(self):
        self.action("approve", "s0")
        self.action("approve", "s1")
        original = self.r.export(True)
        self.action("edit", "s1", "i3", text="## Corrected diagram")
        moved = self.action("move_item", "s1", "i3", direction="up")
        self.assertEqual(moved.get("last_undo"), dict(action="move_item", section="s1", item="i3"))
        with self.assertRaises(Conflict):
            self.r.act(dict(action="undo", revision=moved["revision"] - 1))
        self.r = Review(self.run)
        restored = self.action("undo", "s0", "i0")
        self.assertEqual([s["status"] for s in restored["sections"]], ["approved", "pending"])
        self.assertEqual(restored["sections"][1]["items"][0]["text"], "## Corrected diagram")
        self.assertEqual(restored["last_undo"], dict(action="edit", section="s1", item="i3"))
        restored = self.action("undo")
        self.assertEqual(self.r.export(True), original)
        self.assertEqual(restored["last_undo"], dict(action="approve", section="s1", item=None))
        self.assertIn("edit", [entry["action"] for entry in restored["history"]])
        self.assertIn("undo", [entry["action"] for entry in restored["history"]])
        item_history = restored["sections"][1]["items"][0]["history"]
        self.assertTrue(
            any(e.get("action") == "undo" and e.get("text") == "## Corrected diagram" for e in item_history)
        )

    def test_undo_removing_an_added_region_preserves_its_reviewer_history(self):
        added = self.action("region", "s0", page=1, bbox=[20, 40, 100, 200])
        gap = added["sections"][0]["items"][-1]["id"]
        self.action("edit", "s0", gap, text="Recorded from the source.")
        self.action("undo")
        removed = self.action("undo")
        self.assertNotIn(gap, [i["id"] for s in removed["sections"] for i in s["items"]])
        self.assertIn("Recorded from the source.", json.dumps(removed["history"]))

    def test_undo_restores_excerpt_and_section_decisions_in_reverse_order(self):
        # A pending cleanup, alternative and source gap exercise the three different
        # kinds of decisions. Histories are append-only through the entire sequence.
        state = self.r.read()
        item = state["sections"][0]["items"][1]
        item["cleanup"] = [dict(original="Signed", proposed="Recorded")]
        item["alternatives"]["quick"] = "A different measurement."
        self.r.save(state)
        snapshots = []

        def decisions(model):
            return [
                {
                    **section,
                    "items": [
                        {k: v for k, v in excerpt.items() if k != "history"} for excerpt in section["items"]
                    ],
                }
                for section in model["sections"]
            ], model["last_deleted"]

        def change(action, sec, excerpt=None, **fields):
            snapshots.append((action, decisions(self.r.view())))
            return self.action(action, sec, excerpt, **fields)

        change("approve", "s0")
        change("cleanup", "s0", "i1", index=0)
        change("select", "s0", "i1", engine="quick")
        change("describe", "s1", "i4", text="Two branches meet.")
        box = dict(page=2, bbox=[100, 200, 300, 400])
        missing = change("region", "s1", "i4", **box)
        gap = missing["sections"][1]["items"][-1]["id"]
        change("omit", "s1", gap)
        change("region", "s1", gap, append=True, page=1, bbox=[20, 40, 100, 200])
        change("locate", "s1", gap, target_section="s0", **box)
        change("delete_item", "s0", gap)
        change("move", "s1", direction="up")
        change("join", "s1")
        change("restore_item", "s1", gap)
        change("defer", "s1")
        change("reopen", "s1")
        split = change("split", "s1", gap)
        sec = split["sections"][-1]["id"]
        # Merging across the boundary consumes the entire following section.
        before = split["sections"][0]["items"][-1]["id"]
        change("merge", "s1", before, other=gap)
        self.assertNotIn(sec, [s["id"] for s in self.r.view()["sections"]])
        for action, expected in reversed(snapshots):
            with self.subTest(action=action):
                self.assertEqual((self.r.view().get("last_undo") or {}).get("action"), action)
                self.assertEqual(decisions(self.action("undo")), expected)
        self.assertIsNone(self.r.view()["last_undo"])
        revision = self.r.view()["revision"]
        with self.assertRaises(ValueError):
            self.action("undo")
        self.assertEqual(self.r.view()["revision"], revision)

    def test_first_source_region_can_be_undone_with_no_section_selected(self):
        st = self.r.read()
        st["sections"] = []
        self.r.save(st)
        v = self.action("region", page=1, bbox=[20, 40, 100, 200])
        added = v["sections"][0]["items"][0]["id"]
        self.assertEqual(v.get("last_undo"), dict(action="region", section="s0", item=added))
        self.assertEqual(self.action("undo")["sections"], [])

    def test_legacy_delete_is_only_offered_when_it_was_the_last_decision(self):
        self.action("delete_item", "s0", "i1")
        st = self.r.read()
        legacy = {
            k: v
            for k, v in st.items()
            if k
            in (
                "title",
                "sha256",
                "run_id",
                "engine",
                "pages",
                "sections",
                "source_suffix",
                "revision",
                "history",
                "attempts",
                "alternative_runs",
                "candidate_runs",
                "deleted_items",
            )
        }
        self.r.save(legacy)
        self.assertEqual(self.r.view().get("last_undo"), dict(action="delete_item", section="s0", item="i1"))
        self.assertEqual(self.action("undo")["sections"][0]["items"][1]["id"], "i1")
        legacy["revision"] += 1
        legacy["history"].append(
            dict(action="edit", section="s0", item="i0", revision=legacy["revision"] - 1)
        )
        self.r.save(legacy)
        self.assertIsNone(self.r.view()["last_undo"])
        with self.assertRaises(ValueError):
            self.action("undo")
        self.assertEqual(self.action("restore_item", "s0", "i1")["sections"][0]["items"][1]["id"], "i1")

    def test_older_reader_saving_an_edit_starts_a_new_undo_history(self):
        self.action("edit", "s0", "i1", text="First correction.")
        st = self.r.read()
        # A reader running pre-upgrade code keeps unknown JSON fields when it saves.
        st["sections"][0]["items"][1]["text"] = "Saved in the other reader."
        st["history"].append(dict(action="edit", section="s0", item="i1", revision=st["revision"]))
        st["revision"] += 1
        self.r.save(st)
        self.assertIsNone(self.r.view()["last_undo"])
        with self.assertRaises(ValueError):
            self.action("undo")
        self.action("edit", "s0", "i1", text="One more correction.")
        undone = self.action("undo")
        self.assertEqual(undone["sections"][0]["items"][1]["text"], "Saved in the other reader.")
        self.assertIsNone(undone["last_undo"])

    def test_retry_undo_after_work_elsewhere_restores_flags_approval_and_alternatives(self):
        self.action("approve", "s0")

        def engine(item, batch):
            self.action("edit", "s1", "i3", text="## Later change")
            return "quick", "An independent measurement.", "Candidate ready.", None

        with patch.object(self.r, "next_reading", engine):
            v = self.action("retry", "s0", "i1", reason="Verify value")
        self.assertEqual((v.get("last_undo") or {}).get("action"), "edit")
        v = self.action("undo")
        item = v["sections"][0]["items"][1]
        self.assertEqual(item["alternatives"]["quick"], "An independent measurement.")
        self.assertTrue(item["needs_decision"])
        self.assertEqual(v["last_undo"], dict(action="retry", section="s0", item="i1"))
        v = self.action("undo")
        item = v["sections"][0]["items"][1]
        self.assertNotIn("quick", item["alternatives"])
        self.assertFalse(item.get("needs_decision"))
        self.assertEqual(v["sections"][0]["status"], "approved")
        self.assertEqual(item["attempted"], [])
        self.assertIn("An independent measurement.", json.dumps(item["history"]))

    def test_undo_inflight_retry_keeps_late_candidate_in_audit(self):
        def engine(item, batch):
            self.assertEqual((self.r.view().get("last_undo") or {}).get("action"), "retry")
            self.action("undo")
            self.action("edit", "s0", item["id"], text="Verified reading.")
            return "quick", "Late candidate.", "Candidate ready.", None

        with patch.object(self.r, "next_reading", engine):
            v = self.action("retry", "s0", "i1", reason="Verify value")
        item = v["sections"][0]["items"][1]
        self.assertEqual(item["text"], "Verified reading.")
        self.assertFalse(item["needs_decision"])
        self.assertNotIn("quick", item["alternatives"])
        self.assertEqual(v["history"][-1]["candidate"], "Late candidate.")
        self.assertEqual(v["last_undo"]["action"], "edit")

    def test_undo_delete_during_retry_cannot_revive_the_cancelled_job(self):
        def engine(item, batch):
            v = self.action("delete_item", "s0", item["id"])
            self.assertEqual((v.get("last_undo") or {}).get("action"), "delete_item")
            self.action("undo")
            return "quick", "Superseded candidate.", "Candidate ready.", None

        with patch.object(self.r, "next_reading", engine):
            v = self.action("retry", "s0", "i1", reason="Verify value")
        item = v["sections"][0]["items"][1]
        self.assertNotIn("quick", item["alternatives"])
        self.assertTrue(item["needs_decision"])
        self.assertNotIn("Looking for", item["retry_status"])
        self.assertEqual(v["history"][-1]["candidate"], "Superseded candidate.")

    def test_uncertain_text_stays_after_preceding_item_and_has_no_invented_box(self):
        v = self.r.view()
        self.assertEqual(len(v["pages"]), 2)
        a, b = v["sections"]
        self.assertEqual(
            [x["text"] for x in a["items"]], ["# Counts", "Signed value is $-2$.", "Unlocated note."]
        )
        self.assertTrue(a["items"][-1]["position_uncertain"])
        self.assertEqual(a["items"][-1]["anchor_page"], 1)
        self.assertFalse(a["items"][-1]["locations"])
        self.assertEqual(b["items"][-1]["locations"][0]["page"], 2)
        self.assertIn("/asset/", b["items"][-1]["preview"])

    def test_approved_descriptions_persist_and_export_has_portable_figures(self):
        a, b = self.r.view()["sections"]
        img = b["items"][-1]["id"]
        self.action("describe", b["id"], img, text="Two measured currents cross.")
        with self.assertRaises(ValueError):
            self.r.export(True)
        for s in (a, b):
            self.action("approve", s["id"])
        self.r = Review(self.run)
        md = self.r.export(True).decode()
        self.assertEqual(md.count("Two measured currents cross."), 1)
        self.assertIn("Signed value is $-2$.", md)
        with zipfile.ZipFile(io.BytesIO(self.r.export(True, True))) as z:
            self.assertEqual(sum(n.startswith("assets/") for n in z.namelist()), 1)
        self.assertEqual((self.run / "sample.md").read_text(), self.source)
        self.action("edit", b["id"], img, text="Corrected figure")
        with self.assertRaises(Conflict):
            self.r.act(dict(action="approve", section=b["id"], revision=0))
        with self.assertRaises(ValueError):
            self.r.export(True)

    def test_edit_figure_text_and_description_in_one_reversible_save(self):
        sec = self.r.view()["sections"][-1]
        img = sec["items"][-1]
        old = "Original annotation."
        self.action("describe", sec["id"], img["id"], text=old)
        new_text = img["text"].replace("chart", "current")
        saved = self.action("edit", sec["id"], img["id"], text=new_text, description="New annotation.")
        figure = saved["sections"][-1]["items"][-1]
        self.assertEqual((figure["text"], figure["description"]), (new_text, "New annotation."))
        self.assertEqual(saved["last_undo"]["action"], "edit")
        self.r = Review(self.run)
        self.assertIn(b"New annotation.", self.r.export(False))
        restored = self.action("undo")["sections"][-1]["items"][-1]
        self.assertEqual((restored["text"], restored["engine"], restored["description"]),
                         (img["text"], img["engine"], old))
        with self.assertRaises(ValueError):
            self.action("edit", sec["id"], img["id"], text=" ", description="Invalid partial save.")
        self.assertNotIn(b"Invalid partial save.", self.r.export(False))

    def test_edit_allows_just_a_description_for_a_marked_figure(self):
        added = self.action("region", "s0", kind="image", page=1, bbox=[40, 50, 300, 220])
        item = added["sections"][0]["items"][-1]
        self.action("edit", "s0", item["id"], text="", description="Two peaks.")
        self.assertIn(b"Two peaks.", self.r.export(False))
        cleared = self.action("edit", "s0", item["id"], text="", description="")
        self.assertTrue(cleared["sections"][0]["items"][-1]["needs_decision"])

    def test_join_across_pages_keeps_all_items_and_draft_pages(self):
        a, b = self.r.view()["sections"]
        v = self.action("join", a["id"])
        self.assertEqual(len(v["sections"]), 1)
        draft = self.r.export(False).decode()
        self.assertIn("Needs review", draft)
        self.assertIn("1, 2", draft)
        self.assertEqual(draft.count("Unlocated note."), 1)
        v = self.action("split", a["id"], b["items"][0]["id"])
        self.assertEqual(len(v["sections"]), 2)

    def test_move_item_changes_one_position_and_keeps_its_pdf_evidence(self):
        a, b = self.r.view()["sections"]
        self.action("approve", a["id"])
        self.action("approve", b["id"])
        v = self.action("move_item", b["id"], "i3", direction="up")
        self.assertEqual([s["id"] for s in v["sections"]], [a["id"], b["id"]])
        self.assertEqual(
            [[i["id"] for i in s["items"]] for s in v["sections"]], [["i0", "i1", "i3", "i2"], ["i4"]]
        )
        self.assertEqual([s["status"] for s in v["sections"]], ["pending", "pending"])
        self.assertEqual(v["sections"][0]["items"][2]["locations"], b["items"][0]["locations"])
        with self.assertRaises(Conflict):
            self.r.act(dict(action="delete_item", section=a["id"], item="i3", revision=v["revision"] - 1))
        for item, direction in (("i0", "up"), ("i4", "down"), ("i0", "sideways")):
            with self.subTest(item=item, direction=direction), self.assertRaises(ValueError):
                self.action("move_item", b["id"] if item == "i4" else a["id"], item, direction=direction)
        self.assertEqual(self.r.view()["revision"], v["revision"])
        self.action("move_item", a["id"], "i3", direction="down")
        self.action("move_item", a["id"], "i3", direction="down")
        self.r = Review(self.run)
        for s in (a, b):
            self.action("approve", s["id"])
        self.assertTrue(self.r.export(True).decode().rstrip().endswith("## Diagram"))

    def test_move_item_skips_empty_section_and_preserves_section_order(self):
        a, b = self.r.view()["sections"]
        v = self.action("split", a["id"], "i2")
        middle = v["sections"][1]["id"]
        self.action("delete_item", middle, "i2")
        v = self.action("move_item", a["id"], "i1", direction="down")
        self.assertEqual([s["id"] for s in v["sections"]], [a["id"], middle, b["id"]])
        self.assertEqual(
            [[i["id"] for i in s["items"]] for s in v["sections"]], [["i0"], [], ["i3", "i1", "i4"]]
        )

    def test_delete_item_and_restore_across_empty_sections_after_reopening(self):
        a, b = self.r.view()["sections"]
        self.assertIsNone(self.r.view()["last_deleted"])
        missing = self.action("region", b["id"], kind="table", page=2, bbox=[100, 480, 600, 800])
        gap = missing["sections"][1]["items"][-1]
        self.action("describe", b["id"], "i4", text="Reviewer figure note.")
        self.action("delete_item", b["id"], gap["id"])
        self.action("approve", b["id"])
        v = self.action("delete_item", b["id"], "i4")
        self.assertEqual(v["sections"][1]["status"], "pending")
        self.assertNotIn("Reviewer figure note.", json.dumps(v))
        self.assertEqual(v["last_deleted"], {"id": "i4", "section": b["id"]})
        self.action("delete_item", b["id"], "i3")
        self.r = Review(self.run)
        self.assertEqual(self.r.view()["sections"][1]["items"], [])
        self.assertNotIn("## Diagram", self.r.export(False).decode())
        self.assertNotIn("Source pages \n", self.r.export(False).decode())
        for s in (a, b):
            self.action("approve", s["id"])
        with zipfile.ZipFile(io.BytesIO(self.r.export(True, True))) as z:
            self.assertEqual(z.namelist(), ["reviewed.md"])
            self.assertNotIn(b"Reviewer figure note.", z.read("reviewed.md"))
        with self.assertRaises(ValueError):
            self.action("restore_item", a["id"], "i4")
        self.action("restore_item", b["id"], "i3")
        restored = self.action("restore_item", a["id"], "i4")
        self.assertEqual(restored["sections"][1]["status"], "pending")
        self.assertEqual(restored["sections"][1]["items"][1]["description"], "Reviewer figure note.")
        self.assertEqual(restored["sections"][1]["items"][1]["locations"], b["items"][1]["locations"])
        self.assertIn("Reviewer figure note.", self.r.export(False).decode())
        restored = self.action("restore_item", a["id"], gap["id"])
        self.assertTrue(restored["sections"][1]["items"][-1]["needs_decision"])
        self.assertIsNone(restored["last_deleted"])
        with self.assertRaises(ValueError):
            self.action("approve", b["id"])
        with self.assertRaises(ValueError):
            self.action("restore_item", a["id"], gap["id"])
        self.assertEqual((self.run / "sample.md").read_text(), self.source)

    def test_restore_preserves_optional_candidate_and_its_place_after_join(self):
        self.r.work.rename(self.run / "initial-review")
        folder = self.run / "sample.alt"
        folder.mkdir()
        (folder / "other.md").write_text(
            self.source.replace("(figure.png)", "(../figure.png)") + "\nUnique extra paragraph.\n"
        )
        self.r = Review(self.run)
        a, b = self.r.view()["sections"]
        extra = next(i for i in b["items"] if i.get("optional"))
        self.action("delete_item", b["id"], extra["id"])
        self.action("join", a["id"])
        self.action("approve", a["id"])
        restored = self.action("restore_item", a["id"], extra["id"])
        item = restored["sections"][0]["items"][-1]
        self.assertEqual(item["id"], extra["id"])
        self.assertEqual(item["alternatives"], extra["alternatives"])
        self.assertTrue(item["optional"])
        self.assertFalse(item["included"])
        with self.assertRaises(ValueError):
            self.action("approve", a["id"])

    def test_restore_after_joining_two_emptied_sections_keeps_original_order(self):
        a, b = self.r.view()["sections"]
        for sec in (b, a):
            for item in sec["items"]:
                self.action("delete_item", sec["id"], item["id"])
        self.action("join", a["id"])
        for item in ("i2", "i1", "i0", "i4", "i3"):
            v = self.action("restore_item", a["id"], item)
        self.assertEqual([i["id"] for i in v["sections"][0]["items"]], ["i0", "i1", "i2", "i3", "i4"])
        self.assertIsNone(v["last_deleted"])

    def test_export_separates_paragraphs_that_become_neighbors(self):
        self.r.work.rename(self.run / "initial-review")
        (self.run / "sample.md").write_bytes(b"First paragraph.\r\n# Counts\r\nSecond paragraph.\r\n")
        blocks = [
            dict(type="text", text=text, page_idx=page, bbox=[20, y, 500, y + 50])
            for text, page, y in [
                ("First paragraph.", 0, 20),
                ("Counts", 0, 100),
                ("Second paragraph.", 1, 20),
            ]
        ]
        (self.run / "sample.blocks.json").write_text(json.dumps(blocks))
        self.r = Review(self.run)
        self.action("join", "s0")
        self.action("delete_item", "s0", "i1")
        self.action("approve", "s0")
        self.assertEqual(self.r.export(True), b"First paragraph.\r\n\r\nSecond paragraph.\r\n")
        self.action("restore_item", "s0", "i1")
        self.action("approve", "s0")
        self.assertEqual(self.r.export(True), (self.run / "sample.md").read_bytes())

    def test_restoring_during_retry_keeps_returned_candidate_in_history(self):
        def return_after_restore(item, batch):
            self.action("delete_item", "s0", item["id"])
            self.action("restore_item", "s1", item["id"])
            return "quick", "Independent reading.", "Candidate ready.", None

        with patch.object(self.r, "next_reading", return_after_restore):
            result = self.action("retry", "s0", "i1", reason="Unclear reading")
        restored = result["sections"][0]["items"][1]
        self.assertTrue(restored["needs_decision"])
        self.assertNotIn("quick", restored["alternatives"])
        self.assertNotIn("Looking for", restored["retry_status"])
        self.assertEqual(result["history"][-1]["candidate"], "Independent reading.")

    def test_source_replacement_cannot_attach_to_old_decisions(self):
        other = self.run.parent / "other.pdf"
        other.write_bytes(b"wrong PDF")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            Review(self.run, pdf=other)

    def test_retry_returns_a_separate_candidate_and_requires_explicit_acceptance(self):
        script = self.run.parent / "read_crop.py"
        script.write_text(
            "import sys,pymupdf\nfrom pathlib import Path\n"
            "with pymupdf.open(sys.argv[1]) as d: assert len(d)==1 and d[0].rect.height<200\n"
            "Path(sys.argv[2]).write_text('Independent reading is $+2$.')\n"
        )
        registry = self.run.parent / "r.toml"
        registry.write_text(
            f"[python]\nqa={json.dumps(sys.executable)}\n[[engines]]\n"
            'key="quick"\nenv="qa"\ndefault=true\n'
            f'command=["{{python}}",{json.dumps(str(script))},"{{pdf}}","{{out}}/candidate.md"]\n'
            'output="{out}/candidate.md"\n'
        )
        self.r = Review(self.run, registry=registry)
        sec = self.r.view()["sections"][0]
        item = sec["items"][1]
        v = self.action("retry", sec["id"], item["id"], reason="Wrong sign")
        updated = v["sections"][0]["items"][1]
        self.assertEqual(updated["text"], "Signed value is $-2$.")
        self.assertEqual(updated["alternatives"]["quick"], "Independent reading is $+2$.")
        self.assertTrue(updated["needs_decision"])
        with self.assertRaises(ValueError):
            self.action("approve", sec["id"])
        v = self.action("select", sec["id"], item["id"], engine="quick")
        self.assertIn("Independent reading", v["sections"][0]["items"][1]["text"])
        self.assertEqual(v["sections"][0]["items"][0]["text"], "# Counts")

    def test_caller_cannot_mix_different_papers_in_one_review(self):
        bad = self.run.parent / "different"
        bad.mkdir()
        (bad / "run.json").write_text(json.dumps({**self.record, "sha256": "000", "engine": "other"}))
        with self.assertRaises(ValueError):
            Review(self.run, alternatives=[bad])

    def test_http_reader_serves_the_source_page_and_rejects_cross_site_edits(self):
        from threading import Thread
        from urllib.request import urlopen, Request
        from urllib.error import HTTPError

        sys.path.insert(0, str(ROOT / "pipeline"))
        from review import make_server

        srv = make_server(self.r, 0)
        th = Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = "http://127.0.0.1:" + str(srv.server_port)
            with urlopen(url + "/api/review") as r:
                self.assertEqual(json.load(r)["title"], "Counts")
            with urlopen(url + "/page/2.png") as r:
                self.assertTrue(r.read().startswith(b"\x89PNG"))
            with urlopen(url + "/source.pdf") as r:
                self.assertEqual(r.read(), self.pdf.read_bytes())
            req = Request(
                url + "/api/action",
                json.dumps(dict(action="approve", section="s0", revision=0)).encode(),
                headers={"Origin": "https://elsewhere.invalid", "Content-Type": "application/json"},
            )
            with self.assertRaises(HTTPError) as err:
                urlopen(req)
            self.assertEqual(err.exception.code, 403)
            self.assertEqual(self.r.view()["revision"], 0)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join()

    def test_one_section_flag_calls_one_engine_and_leaves_unplaced_text_for_review(self):
        marker = self.run.parent / "calls"
        script = self.run.parent / "engine.py"
        script.write_text(
            "from pathlib import Path\nimport sys\nwith Path(sys.argv[2]).open('a') as f: f.write('call\\n')\n"
            "Path(sys.argv[1]).write_text('# Counts\\n\\nSigned value is $+2$.')\n"
        )
        registry = self.run.parent / "batch.toml"
        registry.write_text(
            f"[python]\nqa={json.dumps(sys.executable)}\n[[engines]]\n"
            'key="quick"\nenv="qa"\ndefault=true\n'
            f'command=["{{python}}",{json.dumps(str(script))},"{{out}}/candidate.md",{json.dumps(str(marker))}]\n'
            'output="{out}/candidate.md"\n'
        )
        self.r = Review(self.run, registry=registry)
        sec = self.r.view()["sections"][0]
        v = self.action("retry", sec["id"], reason="Check section")
        self.assertEqual(marker.read_text().splitlines(), ["call"])
        self.assertEqual(v["sections"][0]["items"][1]["alternatives"]["quick"], "Signed value is $+2$.")
        self.assertEqual(v["sections"][0]["items"][2]["text"], "Unlocated note.")

    def test_description_exports_after_the_printed_caption(self):
        sec = self.r.view()["sections"][1]
        image = sec["items"][1]
        self.action("region", sec["id"], image["id"], kind="para", page=2, bbox=[40, 400, 600, 470])
        new = self.r.view()["sections"][1]["items"][-1]
        self.action("edit", sec["id"], new["id"], text="Figure 1. Measured currents.")
        self.action("describe", sec["id"], image["id"], text="Both series cross zero.")
        md = self.r.export(False).decode()
        self.assertLess(md.index("Figure 1. Measured currents."), md.index("Both series cross zero."))

    def test_merged_pipe_table_repeats_no_header_and_keeps_identical_data_rows(self):
        sec = self.r.view()["sections"][0]
        one, two = sec["items"][1:3]
        first = "| Trial | mA |\n|---|---|\n| A | 2 |"
        second = "| Trial | mA |\n|---|---|\n| A | 2 |\n| B | 3 |"
        for it, text in [(one, first), (two, second)]:
            self.action("edit", sec["id"], it["id"], text=text)
        v = self.action("merge", sec["id"], one["id"], other=two["id"])
        merged = v["sections"][0]["items"][1]["text"]
        self.assertEqual(merged.count("| Trial | mA |"), 1)
        self.assertEqual(merged.count("| A | 2 |"), 2)
        self.assertIn("| B | 3 |", merged)

    def test_validation_for_another_pdf_cannot_approve_same_markdown(self):
        report = self.run.parent / "checks.json"
        report.write_text(
            json.dumps(
                dict(md_sha256=hashlib.sha256(self.source.encode()).hexdigest(), pdf_sha256="other", items=[])
            )
        )
        with self.assertRaisesRegex(ValueError, "source PDF"):
            Review(self.run, validation=report)

    def test_validation_rejects_a_different_map_of_source_regions(self):
        report = self.run.parent / "checks.json"
        checks = dict(
            md_sha256=hashlib.sha256(self.source.encode()).hexdigest(),
            pdf_sha256=self.record["sha256"],
            content_list_sha256=hashlib.sha256(b"[]").hexdigest(),
            items=[],
        )
        report.write_text(json.dumps(checks))
        with self.assertRaisesRegex(ValueError, "source regions"):
            Review(self.run, validation=report)
        blocks = self.run / "sample.blocks.json"
        checks["content_list_sha256"] = hashlib.sha256(blocks.read_bytes()).hexdigest()
        report.write_text(json.dumps(checks))
        Review(self.run, validation=report)

    def test_page_engine_returns_only_the_identified_table_and_withholds_a_tie(self):
        from review_state import matching_tables

        wanted = "| Scheme | Long |\n|---|---|\n| Baseline | -1.8e7 |\n| Node-aware | -9.5e6 |"
        wrong = "| Sample | Width |\n|---|---|\n| A | 2.0 |\n| B | 3.0 |"
        page = "Adjacent prose.\n\n" + wrong + "\n\nOther prose.\n\n" + wanted
        self.assertEqual(
            matching_tables(page, ["Scheme Long Baseline −1.8e7 Node-aware −9.5e6"], wanted), wanted
        )
        self.assertIsNone(matching_tables(page + "\n\n" + wanted, ["Scheme Long Baseline −1.8e7"], wanted))

    def test_failed_primary_runs_one_fallback_and_reopening_reuses_its_result(self):
        run = self.run.parent / "failed"
        run.mkdir()
        rec = {
            **self.record,
            "status": "failed",
            "engine": None,
            "markdown": None,
            "engines": [dict(engine="mineru", ok=False, note="empty Markdown")],
        }
        (run / "run.json").write_text(json.dumps(rec))
        script = self.run.parent / "fallback.py"
        script.write_text(
            "import sys\nfrom pathlib import Path\nPath(sys.argv[1]).write_text('# Retrieved by Quick\\n')\n"
        )
        registry = self.run.parent / "fallback.toml"
        registry.write_text(
            f'[python]\nqa={json.dumps(sys.executable)}\n[[engines]]\nkey="quick"\n'
            f'default=true\nenv="qa"\ncommand=["{{python}}",{json.dumps(str(script))},"{{out}}/source.md"]\n'
            'output="{out}/source.md"\n'
        )
        external = self.run.parent / "earlier-quick"
        external.mkdir()
        (external / "run.json").write_text(json.dumps({**self.record, "engine": "quick", "run_id": "external-quick"}))
        (external / "sample.md").write_text("Earlier Quick reading.")
        review = Review(run, registry=registry, alternatives=[external])
        model = review.view()
        self.assertEqual(model["engine"], "quick")
        self.assertEqual(model["candidate_runs"]["quick"], rec["run_id"])
        self.assertNotIn("quick", model["external_sources"])
        self.assertEqual([r["ok"] for r in model["attempts"]], [False, True])
        self.assertTrue(all(s["status"] == "pending" for s in model["sections"]))
        self.assertEqual(Review(run, registry=registry).view(), model)
        self.assertEqual(len(list((review.work / "fallback").iterdir())), 1)
class CropValidationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run = Path(tmp.name)
        pdf = self.run / "formula.pdf"
        with pymupdf.open() as doc:
            doc.new_page()
            doc.new_page()
            doc.save(pdf)
        md = self.run / "formula.md"
        md.write_text("$$x=2$$")
        self.original = dict(page=1, bbox=[110, 220, 330, 440])
        self.blocks = md.with_suffix(".blocks.json")
        self.blocks.write_text(json.dumps([dict(type="equation", text="x=2", page_idx=0, bbox=self.original["bbox"])]))
        sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
        (self.run / "run.json").write_text(json.dumps(dict(sha256=sha, source=str(pdf), markdown=md.name,
                                                          engine="mineru", status="succeeded", run_id="test")))
        self.report = self.run / "checks.json"
        self.check = dict(markdown_index=0, latex="x=2", status="completed", flag=False,
                          compiles=True, similarity=0.9, page=0, bbox_permille=self.original["bbox"])
        self.data = dict(pdf_sha256=sha, md_sha256=hashlib.sha256(md.read_bytes()).hexdigest(),
                         content_list_sha256=hashlib.sha256(self.blocks.read_bytes()).hexdigest(), items=[self.check])
        self.report.write_text(json.dumps(self.data))
        self.r = Review(self.run, validation=self.report)

    def act(self, action, **fields):
        return self.r.act(dict(action=action, section="s0", item="i0", revision=self.r.view()["revision"], **fields))

    def score(self):
        return self.r.view()["sections"][0]["items"][0]["validation"]

    def test_move_append_reimport_and_undo_use_the_checked_crop(self):
        self.act("locate", **self.original)
        self.assertEqual(self.score()["similarity"], 0.9)
        for action, changes in [("locate", dict(page=1, bbox=[111, 220, 330, 440])),
                                ("locate", dict(page=2, bbox=self.original["bbox"])),
                                ("region", dict(append=True, page=2, bbox=[10, 20, 100, 200]))]:
            with self.subTest(action=action, changes=changes):
                self.act(action, **changes)
                self.assertEqual(self.score()["status"], "stale")
                self.assertIsNone(self.score().get("similarity"))
                self.r = Review(self.run, validation=self.report)
                self.assertEqual(self.score()["status"], "stale")
                self.act("undo")
                self.assertEqual(self.score()["similarity"], 0.9)
                self.assertEqual(self.score()["status"], "completed")

    def test_old_report_without_geometry_cannot_reinstate_a_score_after_a_move(self):
        self.act("locate", page=2, bbox=self.original["bbox"])
        # Older releases saved the score without the region on which it was measured.
        state = self.r.read()
        item = state["sections"][0]["items"][0]
        item["validation"] = dict(status="completed", similarity=0.9, flag=False)
        self.r.save(state)
        del self.check["page"], self.check["bbox_permille"]
        self.report.write_text(json.dumps(self.data))
        self.r = Review(self.run)
        self.assertEqual(self.score()["status"], "stale")
        self.r = Review(self.run, validation=self.report)
        self.assertEqual(self.score()["status"], "stale")

    def test_first_import_after_placement_requires_the_actual_checked_region(self):
        self.act("locate", page=2, bbox=self.original["bbox"])
        # A run without a retained sidecar can import a fresh exact-crop report.
        self.blocks.unlink()
        self.check.update(page=1, similarity=0.78)
        self.report.write_text(json.dumps(self.data))
        self.r = Review(self.run, validation=self.report)
        self.assertEqual(self.score()["similarity"], 0.78)
        self.check.update(page=0, similarity=0.9)
        self.report.write_text(json.dumps(self.data))
        self.r = Review(self.run, validation=self.report)
        self.assertEqual(self.score()["similarity"], 0.78)
        self.act("undo")
        self.assertEqual(self.score()["similarity"], 0.9)
