# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Regressions from the salvage review and the contract for deferred edits."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.parse import unquote

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "tools"))
from extract import postprocess_output
from postprocess import process

OT1_SOURCE = "Fran¸cois.\n\n"
OT1_DELIVERED = "François.\n\n"


class CleanupReviewTests(unittest.TestCase):
    def test_spacing_tilde_readings_stay_literal_and_have_line_numbered_accent_choices(self):
        for text, original, proposed in [
            ("We counted ˜N observations.", "˜N", "Ñ"),
            ("The estimate is ˜ n.", "˜ n", "ñ"),
            ("The relation was x˜n.", "˜n", "ñ"),
            ("Use x˜Ne for this run.", "˜N", "Ñ"),
            ("The bound is O(<sup>˜</sup>n).", "<sup>˜</sup>n", "ñ"),
        ]:
            with self.subTest(text=text):
                source = "# Results\n\n" + text + "\n"
                cleaned, report = process(source)
                self.assertEqual(cleaned, source)
                self.assertEqual((report["accents"], report["pending_review"]), (0, 1))
                suggestion, = report["suggestions"]
                self.assertEqual((suggestion["line"], suggestion["original"], suggestion["proposed"]),
                                 (3, original, proposed))

    def test_word_internal_tildes_and_protected_text_keep_their_existing_treatment(self):
        protected = "Math $˜N$, code `˜N`, [plot](fig/˜N.png), and ˜5 samples.\n"
        source = r"Educa¸c˜ao in S˜ao Paulo with Pe˜na and \~n." + "\n" + protected
        cleaned, report = process(source)
        self.assertEqual(cleaned, "Educação in São Paulo with Peña and \\~n.\n" + protected)
        self.assertEqual((report["accents"], report["pending_review"]), (4, 1))
        self.assertEqual(process(source, accents=False)[0], source)

    def test_cleanup_preserves_targets_and_repairs_visible_link_and_image_labels(self):
        cases = [
            "[LABEL](figures/Mart´inez.png)",
            "![LABEL](<plots/Mart´inez (detail).png> \"caption\")",
            "[LABEL](https://example.org/a(b(c)d)/M¨uller?q=$2x$&amp;k=~N#Jos´e)",
            r"![LABEL](plots/a\(b\)/Mart´inez.png)",
            r"![LABEL](plots/panel\ A/Mart´inez.png)",
            '[LABEL][paper]\n\n[paper]:\n  <folder/Mart´inez.pdf> "supplement"',
            '<a href="https://example.org/Mart´inez">LABEL</a>',
            '<img alt="LABEL" src="figures/Mart´inez.png">',
        ]
        for source in cases:
            with self.subTest(source=source):
                cleaned, report = process(OT1_SOURCE + source.replace("LABEL", "Mart´inez") + "\n")
                self.assertEqual(cleaned, OT1_DELIVERED + source.replace("LABEL", "Martínez") + "\n")
                self.assertEqual(report["accents"], 2)
                self.assertEqual(report["pending_review"], 0)
                self.assertEqual(report["latex"], 0)

    def test_autolinks_preserve_the_literal_address_and_following_prose_is_cleaned(self):
        md = "See <https://example.org/Mart´inez> or <Mart´inez@example.org>. Ask M¨uller.\n"
        self.assertEqual(process(md)[0], md.replace("M¨uller", "Müller"))

    def test_plain_web_address_in_a_scientific_reference_is_literal(self):
        md = "See https://example.org/Mart´inez?q=$x$&amp;panel=~N and M¨uller.\n"
        cleaned, report = process(md)
        self.assertEqual(cleaned, md.replace("M¨uller", "Müller"))
        self.assertEqual((report["accents"], report["latex"], report["pending_review"]), (1, 0, 0))

    def test_delivered_image_still_opens_after_label_cleanup(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp)
            asset = run / "paper_assets" / "Mart´inez.png"
            asset.parent.mkdir()
            with pymupdf.open(ROOT / "bench" / "fixtures" / "plot_trial.pdf") as pdf:
                pdf[0].get_pixmap(dpi=36).save(asset)
            original = OT1_SOURCE + "![Mart´inez](images/Mart´inez.png)\n"
            (run / "paper.md").write_text(original)
            postprocess_output(Path("paper.pdf"), run, keep_raw=True)
            self.assertEqual((run / "paper.raw.md").read_text(), original)
            delivered = (run / "paper.md").read_text().removeprefix(OT1_DELIVERED).strip()
            self.assertTrue(delivered.startswith("![Martínez]("))
            destination = unquote(delivered.split("](", 1)[1][:-1])
            self.assertEqual((run / destination).read_bytes(), asset.read_bytes())

    def test_link_syntax_inside_math_and_stray_brackets_do_not_hide_prose(self):
        source = OT1_SOURCE + "The function $f([a](x)) = 2 x$ occurs before the stray ](Mart´inez).\n"
        self.assertEqual(process(source)[0], source.replace("2 x", "2x").replace("Mart´inez", "Martínez")
                         .replace("Fran¸cois", "François"))

    def test_matching_link_headers_require_occurrence_evidence_before_removal(self):
        header = "[Laboratory](Mart´inez)"
        md = header + "\nMain text.\n" + header + "\n"
        blocks = [{"text": header, "type": "header", "page_idx": page} for page in (0, 1)]
        cleaned, report = process(md, blocks)
        self.assertEqual(cleaned, md)
        self.assertEqual(report["furniture"], 0)
        self.assertEqual([p["line"] for p in report["suggestions"]], [1, 3])

    def test_author_and_running_headers_share_a_name(self):
        name = "WILLIAM SHOCKLEY"
        rows = [{"type": role, "page_idx": page, "text": name}
                for role, page in [("text", 0), ("header", 1), ("header", 3)]]
        for repeated in (False, True):
            md = "# Title\n\n" + name + "\n\nBody.\n"
            if repeated:
                md += name + "\nNext.\n" + name + "\nEnd.\n"
            out, _ = process(md, rows)
            self.assertEqual(out.count(name), 3 if repeated else 1)
            self.assertTrue(out.startswith("# Title\n\n" + name))

    def test_a_page_number_cannot_erase_math_code_heading_or_other_numbers(self):
        rows = [{"type": "page_number", "text": str(n), "page_idx": n} for n in (41, 42)]
        md = "# 42\n\n$$\n42\n$$\n\n```\n42\n```\n\n100\n\n41\n\n42\n"
        out, _ = process(md, rows)
        self.assertIn("# 42\n", out)
        self.assertIn("$$\n42\n$$", out)
        self.assertIn("```\n42\n```", out)
        self.assertIn("100\n", out)
        self.assertTrue(out.endswith("41\n\n42\n"))

    def test_units_text_commands_and_empty_arguments_stay_as_read(self):
        expressions = [r"5\,\text{m s}", r"\text{a {b c}} = q", r"\mbox{low field}",
                       r"3\,\mathrm{m s}", r"\frac{a}{}x", r"\custom{two words}"]
        for expression in expressions:
            with self.subTest(expression=expression):
                source = f"Read this.\n\n${expression}$\n"
                out, record = process(source)
                self.assertEqual(out, source)
                suggestion, = record["suggestions"]
                self.assertEqual(suggestion["original"], f"${expression}$")
                self.assertNotEqual(suggestion["proposed"], suggestion["original"])
                self.assertEqual(suggestion["line"], 3)

    def test_code_and_scientific_symbols_survive_all_passes(self):
        source = ("A sample at 20 °C; ~N trials. Smith's note.\n"
                  "    Mart´ınez said $x$\n"
                  "``Lef\\`evre`` and a table <table><tr><td>42</td></tr></table>.\n"
                  "~~~tex\n$5\\,\\text{m s}$\n~~~\n")
        cleaned, rep = process(source)
        self.assertEqual(cleaned, source)
        self.assertEqual({change["original"] for change in rep["suggestions"]}, {"~N"})

    def test_uncertain_removal_and_units_are_saved_with_the_run(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            original = "Approximation\n\n$5\\,\\text{m s}$\n"
            (folder / "paper.md").write_text(original)
            rows = [{"type":"text", "text":"Approximation", "page_idx":i} for i in (0,1)]
            (folder / "paper.blocks.json").write_text(json.dumps(rows))
            counts = postprocess_output(Path("paper.pdf"), folder, keep_raw=True)
            self.assertEqual((folder / "paper.md").read_text(), original)
            proposals = json.loads((folder / "paper.cleanup.json").read_text())["suggestions"]
            self.assertEqual(len(proposals), counts["pending_review"])
            self.assertEqual({p["line"] for p in proposals}, {1, 3})
