# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Source-preserving segmentation, PDF reading order and conservative placement."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from review_document import build_document, chunks
from review_state import Review


requires_glyph_outlines = unittest.skipUnless(
    getattr(pymupdf, "TEXT_ACCURATE_BBOXES", 0), "PyMuPDF with glyph outline boxes required"
)


class ReaderAlignmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "paper.pdf"
        self.md = self.root / "paper.md"
        self.assets = self.root / "assets"
        self.assets.mkdir()

    def build(self, text, pages, blocks=None, alternate=None):
        self.md.write_bytes(text.encode())
        with pymupdf.open() as pdf:
            for rows in pages:
                page = pdf.new_page(width=600, height=800)
                for x, y, line in rows:
                    page.insert_text((x, y), line)
            pdf.save(self.pdf)
        if blocks is not None:
            self.md.with_suffix(".blocks.json").write_text(json.dumps(blocks))
        readings = {"engine": (self.md, self.root)}
        if alternate:
            alt = self.root / "alt.md"
            alt.write_text(alternate)
            readings["other"] = alt, self.root
        return build_document(
            {"engine": "engine", "sha256": "sample", "run_id": "trial"},
            self.pdf,
            self.md,
            readings,
            self.assets,
        )

    @staticmethod
    def items(doc):
        return [i for s in doc["sections"] for i in s["items"]]

    def test_preserves_source_delimiters_comments_code_and_list_continuations(self):
        text = (
            "\r\n\r\n# Title\r\n<!-- a comment\r\n\r\n# hidden heading\r\n-->\r\n\r\n"
            "1. A list entry\r\n\r\n   Second paragraph of the entry.\r\n"
            "2. Another entry\r\n\r\n~~~py\r\n\r\n# example\r\n~~~\r\n"
            "$$\r\nx=2\r\n$$\r\n\r\n\r\n"
        )
        doc = self.build(text, [[(40, 40, "Title")]])
        items = self.items(doc)
        self.assertEqual([i["kind"] for i in items], ["heading", "comment", "list", "code", "display"])
        reconstructed = "".join(i["source_separator"] + i["text"] for i in items) + doc["source_suffix"]
        self.assertEqual(reconstructed, text)

    def test_source_geometry_locates_columns_without_reordering_delivered_reading(self):
        titles = ["Column one begins", "Column one continues", "Column two begins", "Column two continues"]
        positions = [
            (320, 140, titles[2]),
            (320, 260, titles[3]),
            (45, 140, titles[0]),
            (45, 260, titles[1]),
            (205, 60, "Document spanning title"),
        ]
        text = "# Document spanning title\n\n## Column two begins\n\nColumn two continues\n\nMystery.\n\n"
        text += "## Column one begins\n\nColumn one continues"
        doc = self.build(text, [positions])
        items = self.items(doc)
        self.assertEqual(
            [i["text"] for i in items],
            [
                "# Document spanning title",
                "## " + titles[2],
                titles[3],
                "Mystery.",
                "## " + titles[0],
                titles[1],
            ],
        )
        self.assertTrue(items[3]["position_uncertain"])
        self.assertFalse(items[3]["locations"])
        self.assertGreater(items[1]["locations"][0]["bbox"][0], items[4]["locations"][0]["bbox"][0])

    def test_caption_alone_never_accounts_for_the_image_it_describes(self):
        block = dict(
            type="image",
            page_idx=0,
            bbox=[100, 100, 400, 300],
            img_path="images/figure.jpg",
            image_caption=["Figure 1. Measured values."],
        )
        doc = self.build("Figure 1. Measured values.", [[(40, 420, "Figure 1. Measured values.")]], [block])
        items = self.items(doc)
        (gap,) = [i for i in items if i.get("source_gap")]
        self.assertEqual((gap["kind"], gap["text"], gap["included"]), ("image", "", False))
        self.assertEqual(gap["locations"][0]["bbox"], block["bbox"])
        (caption,) = [i for i in items if not i.get("source_gap")]
        self.assertGreater(caption["locations"][0]["bbox"][1], block["bbox"][3])

    def test_whole_unplaced_page_has_a_reviewable_gap_without_inventing_text(self):
        doc = self.build("Identified first page.", [[(40, 40, "Identified first page.")], []])
        (gap,) = [i for i in self.items(doc) if i.get("source_gap")]
        self.assertEqual(gap["anchor_page"], 2)
        self.assertTrue(gap["needs_decision"])
        self.assertFalse(gap["included"])
        self.assertEqual(gap["text"], "")

    def test_fenced_text_is_never_aligned_as_headings_or_equations(self):
        body = "~~~md\n# Fake heading\n$$not an extracted equation$$\n~~~"
        doc = self.build("# Fake heading\n\n$$not an extracted equation$$", [[]], alternate=body)
        items = self.items(doc)
        self.assertFalse(any("other" in i["alternatives"] for i in items if not i.get("optional")))
        code = [i for i in items if i["text"] == body]
        self.assertEqual(len(code), 1)
        self.assertTrue(code[0]["optional"])

    def test_short_equation_appears_on_the_same_excerpt_as_its_numeric_disagreement(self):
        first, second, third = "$$F=a+b+c+d+1$$", "$$F=a+b+c+d+t+2$$", "$$F=a+b+c+d+t+3$$"
        doc = self.build(first + "\n\n" + second, [[]], alternate=third)
        left, right = [i for i in self.items(doc) if i["kind"] == "display" and not i.get("optional")]
        self.assertEqual(set(right["numbers_differ"]), {"+2", "+3"})
        self.assertNotIn("other", left["alternatives"])
        self.assertEqual(right["alternatives"].get("other"), third)

    def test_ambiguous_short_equation_is_available_as_a_separate_reading(self):
        eq = "$$E=mc^2$$"
        doc = self.build(eq + "\n\n" + eq, [[]], alternate=eq)
        items = [i for i in self.items(doc) if i["kind"] == "display"]
        self.assertFalse(any("other" in i["alternatives"] for i in items if not i.get("optional")))
        self.assertEqual([i["text"] for i in items if i.get("optional")], [eq])

    def test_short_single_row_table_appears_beside_the_reference_grid(self):
        primary = "<table><tr><td>Sample A</td><td>5 mA</td></tr></table>"
        alternate = "| Sample A | 6 mA |"
        doc = self.build(primary, [[]], alternate=alternate)
        table, = [i for i in self.items(doc) if i["kind"] == "table" and not i.get("optional")]
        self.assertEqual(set(table["numbers_differ"]), {"5", "6"})
        self.assertEqual(table["alternatives"].get("other"), alternate)

    def test_bare_pipe_table_alternative_cannot_replace_the_preceding_paragraph(self):
        prose = "The calibration followed the procedure in the appendix."
        table = "Sample | Current\n--- | ---\nA | 5 mA"
        alternate = table.replace("5 mA", "6 mA")
        doc = self.build(prose + "\n" + table, [[]], alternate=alternate)
        primary = [i for i in self.items(doc) if not i.get("optional")]
        self.assertEqual([(i["kind"], i["text"]) for i in primary], [("para", prose), ("table", table)])
        self.assertNotIn("other", primary[0]["alternatives"])
        self.assertEqual(primary[1]["alternatives"]["other"], alternate)

    def test_indented_code_preserves_an_internal_blank_line(self):
        code = "    # a code sample\n\n    $$not a formula$$"
        self.assertEqual(list(chunks(code)), [("code", code, 1)])

    def test_unique_caption_connects_a_collapsed_alternative_table(self):
        text = "Table 1: Timings by channel.\n\n|Channel|Time|\n|---|---|\n|A|13|\n|B|24|"
        alt = "|Corrupted|Grid|\n|---|---|\n|AB|1324|\n\nTable 1: Timings by channel."
        doc = self.build(text, [[(50, 40, "Table 1: Timings by channel.")]], alternate=alt)
        items = self.items(doc)
        (table,) = [i for i in items if i["kind"] == "table"]
        self.assertEqual(table["alternatives"].get("other"), alt.split("\n\n")[0])
        self.assertFalse(table.get("optional"))

    def test_matching_list_lines_do_not_generate_duplicate_missing_blocks(self):
        text = "- First entry\n\n- Second entry"
        rows = [(40, 40, "First entry"), (40, 80, "Second entry")]
        blocks = [
            dict(type="text", page_idx=0, bbox=[60, 30 + i * 60, 250, 70 + i * 60], text="• " + t)
            for i, (_, _, t) in enumerate(rows)
        ]
        doc = self.build(text, [rows], blocks, alternate="• First entry\n• Second entry")
        items = self.items(doc)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["kind"], "list")
        self.assertIn("other", items[0]["alternatives"])

    def test_semantically_empty_engine_markers_do_not_require_gap_decisions(self):
        doc = self.build(
            "# Primary title",
            [[(20, 50, "Primary title")]],
            alternate=("{0}----------------------\n\n<!-- formula-not-decoded -->\n\n# Primary title"),
        )
        self.assertFalse(any(i.get("optional") for i in self.items(doc)))
        self.assertEqual(doc["title"], "Primary title")

    def test_staggered_equations_and_short_headings_in_one_column_stay_in_order(self):
        rows = [
            (410, 70, "First equation"),
            (40, 130, "First heading"),
            (410, 190, "Second equation"),
            (40, 250, "Second heading"),
        ]
        text = "\n\n".join("## " + t if "heading" in t else t for _, _, t in rows)
        doc = self.build(text, [rows])
        self.assertEqual([i["text"] for i in self.items(doc)], text.split("\n\n"))

    def test_extra_with_source_text_is_shown_on_its_actual_page(self):
        doc = self.build(
            "# Report\n\nPrimary conclusion.",
            [
                [(30, 40, "Report"), (30, 160, "Primary conclusion.")],
                [(40, 100, "Independent observation.")],
            ],
            alternate="Independent observation.\n\n# Report\n\nPrimary conclusion.",
        )
        (item,) = [i for i in self.items(doc) if i.get("verdict") == "extra"]
        self.assertEqual(item["text"], "Independent observation.")
        self.assertEqual(item["anchor_page"], 2)
        self.assertFalse(item["position_uncertain"])
        self.assertEqual(item["locations"][0]["page"], 2)
        self.assertFalse(any(i.get("source_gap") for i in self.items(doc)))

    def short_excerpts(self):
        before = "The first measurement begins here."
        after = "This completes the first measurement."
        next_before = "The second measurement starts here."
        next_after = "Here are the final observations."
        primary = "\n\n".join((before, after, next_before, next_after))
        alternative = "\n\n".join((before, "X", after, next_before, "X", next_after))
        pages = [
            [(30, 50, before), (40, 100, "X"), (90, 100, "X"), (30, 160, after)],
            [(30, 50, next_before), (140, 100, "X"), (30, 160, next_after)],
        ]
        return self.build(primary, pages, alternate=alternative)

    @requires_glyph_outlines
    def test_repeated_short_excerpt_requires_one_literal_pdf_glyph_between_its_prose_anchors(self):
        doc = self.short_excerpts()
        first, second = sorted((i for i in self.items(doc) if i.get("optional")), key=lambda i: i["id"])
        self.assertFalse(first["locations"])
        self.assertTrue(first["position_uncertain"])
        self.assertEqual(second["anchor_page"], 2)
        self.assertFalse(second["position_uncertain"])
        (loc,) = second["locations"]
        self.assertEqual((loc["page"], loc["method"]), (2, "pdf_text_context"))
        self.assertAlmostEqual(loc["bbox"][0], 233, delta=1)
        self.assertLess(loc["bbox"][2] - loc["bbox"][0], 16)

    @requires_glyph_outlines
    def test_highlight_tracks_ink_instead_of_the_full_font_line_height(self):
        state = self.short_excerpts()
        (loc,) = next(i["locations"] for i in self.items(state) if i["id"] == "xother-4")
        with pymupdf.open(self.pdf) as pdf:
            page = pdf[1]
            raster = page.get_pixmap(
                matrix=pymupdf.Matrix(4, 4),
                clip=pymupdf.Rect(130, 75, 165, 115),
                colorspace=pymupdf.csGRAY,
                alpha=False,
            )
            ys, xs = np.nonzero(
                np.frombuffer(raster.samples, dtype="uint8").reshape(raster.height, raster.width) < 128
            )
            ink = [
                (raster.x + xs.min()) / 4,
                (raster.y + ys.min()) / 4,
                (raster.x + xs.max() + 1) / 4,
                (raster.y + ys.max() + 1) / 4,
            ]
            size = (page.rect.width, page.rect.height) * 2
        for value, original, dimension in zip(loc["bbox"], ink, size):
            self.assertAlmostEqual(value * dimension / 1000, original, delta=1)

    def test_missing_outline_support_does_not_offer_estimated_glyph_boxes(self):
        with patch.object(pymupdf, "TEXT_ACCURATE_BBOXES", 0, create=True):
            state = self.short_excerpts()
        self.assertTrue(all(not i["locations"] for i in self.items(state) if i.get("optional")))

    def test_unique_literal_page_number_in_its_own_pdf_block_needs_no_prose_anchor(self):
        doc = self.build(
            "Measurements", [[(40, 60, "Measurements"), (410, 740, "2637")]], alternate="Measurements\n\n2637"
        )
        extra = next(i for i in self.items(doc) if i.get("optional"))
        self.assertEqual([l["page"] for l in extra["locations"]], [1])
        self.assertGreater(extra["locations"][0]["bbox"][1], 890)

    def margin_excerpts(self, primary=False):
        bodies = ["The initial observations were recorded here.", "A second set of observations follows."]
        pages = [
            [
                (40, 30, "EXAMPLE JOURNAL"),
                (430, 30, "June 2026"),
                (50, 130, str(number)),
                (40, 210, body),
                (50, 770, str(number)),
                (310, 770, "Issue 23 of the journal"),
            ]
            for body, number in zip(bodies, (23, 24))
        ]
        source = "\n\n".join(
            part
            for body, number in zip(bodies, (23, 24))
            for part in ("EXAMPLE JOURNAL", "June 2026", body, str(number), "Issue 23 of the journal")
        )
        return self.build(
            source if primary else "\n\n".join(bodies), pages, alternate=None if primary else source
        )

    def test_margin_lines_use_their_own_pdf_box_and_page_in_each_engine(self):
        for primary in (False, True):
            with self.subTest(primary=primary):
                items = self.items(self.margin_excerpts(primary))
                prefix = "i" if primary else "xother-"
                expected = [
                    (0, 1, 65, 20, 250, 45),
                    (1, 1, 715, 20, 820, 45),
                    (3, 1, 80, 940, 110, 970),
                    (4, 1, 515, 940, 725, 970),
                    (5, 2, 65, 20, 250, 45),
                    (6, 2, 715, 20, 820, 45),
                    (8, 2, 80, 940, 110, 970),
                    (9, 2, 515, 940, 725, 970),
                ]
                for index, page, x0, y0, x1, y1 in expected:
                    item = next(i for i in items if i["id"] == prefix + str(index))
                    with self.subTest(item=item["id"]):
                        self.assertEqual([loc["page"] for loc in item["locations"]], [page])
                        left, top, right, bottom = item["locations"][0]["bbox"]
                        self.assertTrue(
                            x0 <= left < right <= x1 and y0 <= top < bottom <= y1, item["locations"]
                        )
                        self.assertEqual((item["anchor_page"], item["position_uncertain"]), (page, False))

    def test_unproven_margin_occurrences_stay_unlocated(self):
        first, second = "The observations began here.", "The measurements continued here."
        doc = self.build(
            first + "\n\n" + second,
            [[(50, 30, "Journal heading"), (50, 200, first), (50, 350, second), (50, 770, "12")]],
            alternate="Journal heading\n\nJournal heading\n\n" + first + "\n\n12\n\n" + second,
        )
        extras = [i for i in self.items(doc) if i.get("verdict") == "extra"]
        self.assertEqual(len(extras), 3)
        self.assertTrue(all(i["position_uncertain"] and not i["locations"] for i in extras))

    def test_alternative_on_a_scan_uses_recorded_running_matter_and_original_page_context(self):
        bodies = ["The first page contains these observations.", "The second page discusses other results."]
        primary = "\n\n".join(bodies)
        blocks = [
            dict(type=kind, text=text, page_idx=page, bbox=box)
            for page, body in enumerate(bodies)
            for kind, text, box in (
                ("header", "Repeated scan header", [30, 20, 390, 47]),
                ("text", body, [30, 300, 700, 350]),
                ("footer", "Repeated footer", [400, 918, 660, 940]),
                ("page_number", str(page + 1), [870, 920, 890, 942]),
            )
        ]
        # The OCR sidecar reports two identical headers on page two.
        blocks.append(dict(type="header", text="Repeated scan header", page_idx=1, bbox=[600, 20, 950, 47]))
        source = "\n\n".join(
            text
            for page, body in enumerate(bodies)
            for text in ("Repeated scan header", body, "Repeated footer", str(page + 1))
        )
        items = self.items(self.build(primary, [[], []], blocks, alternate=source))
        by_id = {i["id"]: i for i in items}
        self.assertEqual(by_id["xother-0"]["locations"], [dict(page=1, bbox=[30, 20, 390, 47])])
        self.assertFalse(by_id["xother-4"]["locations"])
        self.assertEqual(by_id["xother-6"]["locations"], [dict(page=2, bbox=[400, 918, 660, 940])])
        self.assertEqual(by_id["xother-7"]["locations"], [dict(page=2, bbox=[870, 920, 890, 942])])
        self.assertFalse(any(i.get("source_gap") for i in items))

    def test_scan_page_number_can_be_located_without_body_text(self):
        blocks = [dict(type="page_number", text="17", page_idx=1, bbox=[490, 930, 510, 950])]
        state = self.build("17", [[], []], blocks)
        number = next(i for i in self.items(state) if i["id"] == "i0")
        self.assertEqual(number["locations"], [dict(page=2, bbox=[490, 930, 510, 950])])
        blocks.append(dict(type="text", text="17", page_idx=0, bbox=[440, 300, 470, 325]))
        for alternate in (None, "17"):
            state = self.build(
                "Unplaced primary" if alternate else "17", [[], []], blocks, alternate=alternate
            )
            number = next(i for i in self.items(state) if i["text"] == "17")
            self.assertFalse(number["locations"])

    def test_unique_native_footer_keeps_its_whole_block_evidence_without_an_engine_cue(self):
        state = self.build("Unplaced primary", [[(300, 770, "1357")]], alternate="1357")
        number = next(i for i in self.items(state) if i["text"] == "1357")
        self.assertEqual([loc["page"] for loc in number["locations"]], [1])

    def test_resume_and_restore_keep_edited_margin_source_location_and_saved_order(self):
        state = self.margin_excerpts()
        folder = self.root / "paper.alt"
        folder.mkdir()
        self.root.joinpath("alt.md").rename(folder / "other.md")
        record = dict(
            engine="engine",
            run_id="trial",
            sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
            status="succeeded",
            source=str(self.pdf),
            markdown=self.md.name,
        )
        self.root.joinpath("run.json").write_text(json.dumps(record))
        state.update(
            sha256=record["sha256"], revision=7, candidate_runs={"other": "trial", "engine": "trial"}
        )
        items = self.items(state)
        header = next(i for i in items if i["id"] == "xother-5")
        number = next(i for i in items if i["id"] == "xother-3")
        header.update(text="Edited journal title", engine="reviewer", resolved=True)
        for i in (number, header):
            i.update(locations=[], position_uncertain=True, anchor_page=1)
        section = state["sections"][0]
        section.update(items=[header, *[i for i in items if i not in (header, number)]], status="approved")
        state.update(
            sections=[section],
            deleted_items=[
                dict(item=number, section=section["id"], index=1, previous=header["id"], following=None)
            ],
        )
        path = self.root / "review/state.json"
        path.parent.mkdir()
        path.write_text(json.dumps(state))
        original = path.read_bytes()
        review = Review(self.root)
        view = review.view()
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(view["revision"], 7)
        self.assertEqual(view["sections"][0]["status"], "approved")
        self.assertEqual([i["id"] for i in self.items(view)], [i["id"] for i in section["items"]])
        first = self.items(view)[0]
        self.assertEqual(
            (first["text"], first["engine"], first["resolved"]), ("Edited journal title", "reviewer", True)
        )
        self.assertEqual([loc["page"] for loc in first["locations"]], [2])
        restored = review.act(
            dict(action="restore_item", section=section["id"], item=number["id"], revision=7)
        )
        number = next(i for i in self.items(restored) if i["id"] == number["id"])
        self.assertEqual([loc["page"] for loc in number["locations"]], [1])
        self.assertGreater(number["locations"][0]["bbox"][1], 940)

    @requires_glyph_outlines
    def test_short_excerpt_survives_an_inserted_pdf_glyph_inside_its_following_prose(self):
        start = "This unique first equation starts here."
        end = "An expression with additional terms follows."
        doc = self.build(
            start + "\n\n" + end,
            [
                [(30, 50, start), (40, 95, "Z"), (30, 150, "An expression Pwith additional terms follows.")],
                [(40, 95, "Z")],
            ],
            alternate=start + "\n\nZ\n\n" + end,
        )
        extra = next(i for i in self.items(doc) if i.get("optional"))
        self.assertEqual([l["page"] for l in extra["locations"]], [1])

    def test_two_alternative_occurrences_cannot_claim_the_same_pdf_glyph(self):
        start, end = "The measurement starts here.", "The measurement ends here."
        (self.root / "alt.blocks.json").write_text(
            json.dumps([dict(type="text", page_idx=0, bbox=[65, 104, 80, 123], text="X")])
        )
        doc = self.build(
            start + "\n\n" + end,
            [[(30, 50, start), (40, 95, "X"), (30, 150, end)]],
            alternate=start + "\n\nX\n\nX\n\n" + end,
        )
        self.assertEqual([i["locations"] for i in self.items(doc) if i.get("optional")], [[], []])

    def test_saved_extra_can_use_a_unique_literal_in_its_own_engine_sidecar(self):
        state = self.build("Measurements", [[]], alternate="Measurements\n\n∂")
        alternative = self.root / "retained"
        alternative.mkdir()
        (self.root / "alt.md").rename(alternative / "alt.md")
        (alternative / "alt.blocks.json").write_text(
            json.dumps([dict(type="text", text="∂", page_idx=0, bbox=[200, 300, 210, 330])])
        )
        rec = dict(
            run_id="primary",
            status="succeeded",
            sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
            source=str(self.pdf),
            engine="engine",
            markdown=self.md.name,
        )
        (self.root / "run.json").write_text(json.dumps(rec))
        (alternative / "run.json").write_text(
            json.dumps({**rec, "run_id": "other-run", "engine": "other", "markdown": "alt.md"})
        )
        state.update(
            run_id="primary",
            sha256=rec["sha256"],
            alternative_runs=[str(alternative)],
            candidate_runs={"other": "other-run"},
        )
        saved = self.root / "review/state.json"
        saved.parent.mkdir()
        saved.write_text(json.dumps(state))
        view = Review(self.root).view()
        extra = next(i for i in self.items(view) if i["text"] == "∂")
        self.assertEqual(extra["locations"], [dict(page=1, bbox=[200, 300, 210, 330])])
        self.assertEqual(json.loads(saved.read_bytes()), state)

    @requires_glyph_outlines
    def test_resume_supplements_missing_boxes_without_rewriting_or_reordering_saved_decisions(self):
        state = self.short_excerpts()
        self.root.joinpath("paper.alt").mkdir()
        self.root.joinpath("alt.md").rename(self.root / "paper.alt/other.md")
        record = dict(
            engine="engine",
            run_id="trial",
            sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest(),
            status="succeeded",
            source=str(self.pdf),
            markdown=self.md.name,
        )
        self.root.joinpath("run.json").write_text(json.dumps(record))
        state.update(sha256=record["sha256"], revision=9, candidate_runs={"other": "trial"})
        state["sections"].reverse()
        for section in state["sections"]:
            section["status"] = "approved"
        extra = next(i for i in self.items(state) if i["id"] == "xother-4")
        extra.update(locations=[], anchor_page=1, position_uncertain=True, included=False, resolved=True)
        saved = self.root / "review/state.json"
        saved.parent.mkdir()
        saved.write_text(json.dumps(state))
        original = saved.read_bytes()
        review = Review(self.root)
        view = review.view()
        self.assertEqual(view["revision"], 9)
        self.assertEqual(
            [(s["id"], s["status"]) for s in view["sections"]],
            [(s["id"], "approved") for s in state["sections"]],
        )
        found = next(i for i in self.items(view) if i["id"] == extra["id"])
        self.assertEqual([(l["page"], l["method"]) for l in found["locations"]], [(2, "pdf_text_context")])
        self.assertFalse(found["included"])
        self.assertTrue(found["resolved"])
        self.assertEqual(saved.read_bytes(), original)
        extra.update(text="Revised text", engine="reviewer")
        saved.write_text(json.dumps(state))
        revised = next(i for i in self.items(review.view()) if i["id"] == extra["id"])
        self.assertEqual(revised["text"], "Revised text")
        self.assertFalse(revised["locations"])

        # An unavailable optional engine output cannot prevent reopening the review.
        broken = self.root / "broken-alternative"
        broken.mkdir()
        (broken / "run.json").write_text("{")
        state["alternative_runs"] = [str(self.root / "moved-alternative"), str(broken)]
        saved.write_text(json.dumps(state))
        original = saved.read_bytes()
        reopened = Review(self.root).view()
        self.assertEqual(reopened["revision"], 9)
        self.assertEqual([s["status"] for s in reopened["sections"]], ["approved", "approved"])
        self.assertEqual(saved.read_bytes(), original)

    def test_unmatched_native_prose_inside_a_partially_extracted_page_is_visible(self):
        text = (
            "All observed channels stayed stable throughout the complete experiment "
            "and none showed an additional response during recovery."
        )
        doc = self.build(
            "# Measurements", [[(40, 80, "Measurements"), (40, 160, text[:68]), (40, 176, text[68:])]]
        )
        gaps = [i for i in self.items(doc) if i.get("source_gap")]
        self.assertTrue(gaps)
        self.assertTrue(all(i["locations"][0]["page"] == 1 and not i["text"] for i in gaps))

    def test_many_to_one_alternative_is_inspectable_without_duplicating_the_passage(self):
        first = "We measured sodium ions in the initial phase."
        second = "We measured calcium ions during the second trial."
        doc = self.build(
            first + "\n\n" + second, [[(30, 40, first), (30, 80, second)]], alternate=first + " " + second
        )
        items = self.items(doc)
        self.assertEqual(len(items), 2)
        self.assertTrue(all("other" not in i["alternatives"] for i in items))
        self.assertTrue(all(i["context_candidates"]["other"] == first + " " + second for i in items))

    def test_title_and_pacs_metadata_do_not_group_four_pages_into_one_section(self):
        text = "# Scientific report\n\n## PACS numbers: 10.20\n\n"
        rows = [[(40, 40, "Scientific report"), (40, 80, "PACS numbers: 10.20")]]
        for n in range(1, 5):
            body = f"Passage uniquely located on page number {n}."
            text += body + "\n\n"
            if n > 1:
                rows.append([])
            rows[-1].append((40, 160, body))
        doc = self.build(text, rows)
        self.assertEqual(doc["title"], "Scientific report")
        self.assertEqual([s["title"] for s in doc["sections"]], ["Page 1", "Page 2", "Page 3", "Page 4"])
