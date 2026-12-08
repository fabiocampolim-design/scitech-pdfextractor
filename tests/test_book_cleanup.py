# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Book assembly keeps source proposals and only proven cross-part furniture."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from book_cleanup import write_book_cleanup  # noqa: E402


class BookCleanupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.destination = self.root / "book.md"

    def part(self, page, text, proposal=None):
        folder = self.root / "parts" / str(page)
        folder.mkdir(parents=True)
        source = folder / "part.md"
        source.write_text(text)
        source.with_suffix(".raw.md").write_text(text)
        if proposal:
            source.with_suffix(".cleanup.json").write_text(json.dumps(dict(
                source_markdown="part.raw.md", suggestions=[proposal])))
        return f"<!-- PDF pages {page}-{page} -->\n\n{text.rstrip()}", source

    def test_repeated_proposals_keep_their_part_and_raw_line_after_footer_removal(self):
        proposal = dict(line=1, original="˜N", proposed="Ñ", reason="Ambiguous spacing accent.")
        fragments = [self.part(1, "First ˜N reading.\n\nRUNNING FOOTER\n", proposal),
                     self.part(2, "Second ˜N reading.\n\nRUNNING FOOTER\n", proposal)]
        originals = [source.with_suffix(".raw.md").read_bytes() for _, source in fragments]
        blocks = [dict(type="footer", page_idx=page, bbox=[50, 950, 900, 980],
                       text="RUNNING FOOTER") for page in (0, 1)]
        write_book_cleanup(self.destination, fragments, blocks)
        text = self.destination.read_text()
        self.assertNotIn("RUNNING FOOTER", text)
        self.assertIn("First ˜N reading.", text)
        self.assertIn("Second ˜N reading.", text)
        report = json.loads(self.destination.with_suffix(".cleanup.json").read_text())
        self.assertEqual([s["line"] for s in report["suggestions"]], [1, 1])
        self.assertEqual([s["delivered_line"] for s in report["suggestions"]], [3, 8])
        self.assertEqual([s["source_markdown"] for s in report["suggestions"]],
                         ["parts/1/part.raw.md", "parts/2/part.raw.md"])
        for old, (_, source) in zip(originals, fragments):
            self.assertEqual(source.with_suffix(".raw.md").read_bytes(), old)
        self.assertEqual(self.destination.with_suffix(".assembled.md").read_text().count("RUNNING FOOTER"), 2)

    def test_repeated_body_text_is_retained_and_unproven_footer_is_retained(self):
        fragments = [self.part(1, "where\n\nA lone footer\n"), self.part(2, "where\n")]
        blocks = [dict(type="text", page_idx=page, bbox=[50, 450, 900, 480], text="where")
                  for page in (0, 1)]
        blocks.append(dict(type="footer", page_idx=0, bbox=[50, 950, 900, 980], text="A lone footer"))
        write_book_cleanup(self.destination, fragments, blocks)
        self.assertEqual(self.destination.read_text().count("where"), 2)
        self.assertIn("A lone footer", self.destination.read_text())

    def test_multiline_formula_proposal_keeps_its_raw_line_and_delivered_span(self):
        from postprocess import process

        reading = "$$\nE = \\text{ a b }\n$$\n"
        delivered, report = process(reading, None)
        self.assertEqual(report["pending_review"], 1)
        fragment = self.part(2, delivered, report["suggestions"][0])
        write_book_cleanup(self.destination, [fragment], None)
        proposals = json.loads(self.destination.with_suffix(".cleanup.json").read_text())["suggestions"]
        self.assertEqual(len(proposals), 1)
        self.assertEqual(proposals[0]["original"], "$$\nE = \\text{ a b }\n$$")
        self.assertEqual(proposals[0]["line"], 1)
        self.assertEqual(proposals[0]["delivered_range"], [3, 5])
        self.assertIn("\\text{ a b }", self.destination.read_text())


if __name__ == "__main__":
    unittest.main()
