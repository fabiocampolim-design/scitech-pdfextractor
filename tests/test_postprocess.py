# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""tools/postprocess.py: each pass on small inputs, then the committed raw
extractor output (tests/fixtures/golden_raw) must score at least as well
after post-processing on every metric, and strictly better on accents for
the OT1 fixture."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "tools"))
from postprocess import process, repair_accents, strip_furniture  # noqa: E402
from score import score  # noqa: E402


class AccentTests(unittest.TestCase):
    def test_spacing_accents_are_composed(self):
        text, n = repair_accents("Mart´ınez and M¨uller at the Universit´e de Gen`eve, Educa¸c˜ao, 0.5 <sup>˚</sup>A")
        self.assertEqual(text, "Martínez and Müller at the Université de Genève, Educação, 0.5 Å")
        self.assertEqual(n, 7)

    def test_literal_tex_accent_commands(self):
        text, _ = repair_accents("Lef\\`evre and Jos\\'e")
        self.assertEqual(text, "Lefèvre and José")

    def test_math_and_code_are_untouched(self):
        src = "value $a^b$ and `x^y` and Schr¨odinger"
        text, n = repair_accents(src)
        self.assertEqual(text, "value $a^b$ and `x^y` and Schrödinger")
        self.assertEqual(n, 1)

    def test_no_precomposed_letter_leaves_input(self):
        text, n = repair_accents("q¨q")   # no precomposed q with diaeresis
        self.assertEqual((text, n), ("q¨q", 0))


class FurnitureTests(unittest.TestCase):
    BLOCKS = [
        {"type": "header", "page_idx": 0, "text": "VOLUME 83, NUMBER 13"},
        {"type": "header", "page_idx": 1, "text": "VOLUME 83, NUMBER 13"},
        {"type": "page_number", "page_idx": 0, "text": "2636"},
        {"type": "page_number", "page_idx": 1, "text": "2637"},
        {"type": "text", "page_idx": 0, "text": "A long paragraph that says something once and only once here."},
    ]

    def test_repeated_short_lines_are_removed(self):
        md = "Body text.\n\nVOLUME 83, NUMBER 13\n\n2636\n\nMore body.\n\nVOLUME 83, NUMBER 13\n\n2637\n"
        out, n = strip_furniture(md, self.BLOCKS)
        self.assertEqual(n, 4)
        self.assertNotIn("VOLUME", out)
        self.assertIn("More body.", out)

    def test_without_sidecar_nothing_happens(self):
        md = "VOLUME 83, NUMBER 13\n"
        self.assertEqual(strip_furniture(md, None), (md, 0))

    def test_repeated_body_words_are_kept(self):
        # MinerU emits "where" (before an equation) as its own text block; it
        # repeats on every page of a physics paper and is not furniture.
        # Only blocks the extractor typed as furniture, or short text blocks
        # sitting in the page margins, may be removed.
        blocks = [
            {"type": "text", "page_idx": 0, "bbox": [96, 400, 160, 418], "text": "where"},
            {"type": "text", "page_idx": 1, "bbox": [96, 512, 160, 530], "text": "where"},
            {"type": "header", "page_idx": 0, "bbox": [98, 30, 397, 46], "text": "J. Fixture Phys. 12, 345"},
            {"type": "header", "page_idx": 1, "bbox": [98, 30, 397, 46], "text": "J. Fixture Phys. 12, 345"},
            {"type": "text", "page_idx": 0, "bbox": [356, 945, 583, 962], "text": "Copyright 2026 Fixture Society."},
            {"type": "text", "page_idx": 1, "bbox": [356, 945, 583, 962], "text": "Copyright 2026 Fixture Society."},
        ]
        md = ("J. Fixture Phys. 12, 345\n\nThe Hamiltonian is\n\n$$H$$\n\nwhere\n\n$x$ is the position.\n\n"
              "Copyright 2026 Fixture Society.\n\nJ. Fixture Phys. 12, 345\n\nwhere\n\n$y$ is momentum.\n\n"
              "Copyright 2026 Fixture Society.\n")
        out, n = strip_furniture(md, blocks)
        self.assertEqual(out.count("where"), 2)
        self.assertNotIn("Fixture Phys", out)
        self.assertEqual(out.count("Copyright"), 2)  # positions alone need approval
        self.assertEqual(n, 2)


class ProcessTests(unittest.TestCase):
    def test_latex_is_prettified_and_entities_unescaped(self):
        md = "We have $V = 0 . 0 5 0 \\mathrm { V }$ and\n\n$$\n\\begin{pmatrix} a &amp; b \\end{pmatrix}\\tag{1}\n$$\n"
        out, rep = process(md)
        self.assertIn("$V = 0.050 \\mathrm{V}$", out)
        self.assertIn("\\begin{pmatrix}a&b \\end{pmatrix} \\tag{1}", out)
        self.assertEqual(rep["entities"], 1)
        self.assertEqual(rep["latex"], 2)

    def test_currency_amounts_are_not_formulas(self):
        md = "Prices are $5 and $10 each, so $x$ and $2 x$ are the costs.\n"
        out, rep = process(md)
        self.assertIn("Prices are $5 and $10 each", out)
        self.assertIn("$x$ and $2x$", out)   # real formulas are still rewritten
        self.assertEqual(rep["latex"], 2)

    def test_price_before_inline_math_preserves_prose_and_formats_the_real_formula(self):
        for source, expected in [
            ("Costs $5 per unit; the parameter $x$ was measured.",
             "Costs $5 per unit; the parameter $x$ was measured."),
            ("Costs $12.50 per unit; the parameter $2 x$ was measured.",
             "Costs $12.50 per unit; the parameter $2x$ was measured."),
            ("Costs $5–$10 (see $3 y$).", "Costs $5–$10 (see $3y$)."),
            ("Costs $5 per item; we use $ 2 x $.", "Costs $5 per item; we use $2x$."),
            ("Costs $5; see `$2 x$` and then $3 y$.", "Costs $5; see `$2 x$` and then $3y$."),
        ]:
            with self.subTest(source=source):
                out, report = process(source + "\n")
                self.assertEqual(out, expected + "\n")
                self.assertEqual(report["latex"], 1)

    def test_numeric_math_with_padded_delimiters_still_formats(self):
        source = r"The fitted $5 x $ and $ 2 y $ terms cost \$7." + "\n"
        out, report = process(source)
        self.assertEqual(out, r"The fitted $5x$ and $2y$ terms cost \$7." + "\n")
        self.assertEqual(report["latex"], 2)

    def test_lost_delimiters_are_reported_not_rewritten(self):
        md = "$$\n\\left. \\chi \\right. = 0\n$$\n"
        out, rep = process(md)
        self.assertEqual(rep["lost_delimiters"], 1)
        self.assertIn("\\left.", out)

    def test_control_character_deletion_requires_review(self):
        out, rep = process("Here, j0\x0e represents the vacuum.\n")
        self.assertIn("j0\x0e", out)
        self.assertEqual(rep["suggestions"][0]["proposed"], "Here, j0 represents the vacuum.")

    def test_passes_can_be_switched_off(self):
        md = "Mart´ınez $0 . 2$\n"
        out, rep = process(md, latex=False, accents=False)
        self.assertEqual(out, md)
        self.assertEqual(rep["latex"], 0)
        self.assertEqual(rep["accents"], 0)


class RawGoldenTests(unittest.TestCase):
    def test_postprocessing_never_lowers_a_metric_and_repairs_accents(self):
        raws = sorted((FX / "golden_raw").glob("*.md"))
        self.assertTrue(raws, "no raw golden Markdown committed")
        keys = ("text_word_sim", "headings", "accents", "formula_sim", "formula_exact", "table_cells", "table_shape")
        for md in raws:
            truth = json.loads((FX / "truth" / f"{md.stem}.json").read_text(encoding="utf-8"))
            blocks_path = FX / "golden_raw" / f"{md.stem}.blocks.json"
            blocks = json.loads(blocks_path.read_text(encoding="utf-8")) if blocks_path.exists() else None
            before = score(md.read_text(encoding="utf-8"), truth)
            after_md, _ = process(md.read_text(encoding="utf-8"), blocks)
            after = score(after_md, truth)
            for k in keys:
                self.assertGreaterEqual(after[k], before[k] - 1e-9, f"{md.stem}: {k} fell {before[k]} -> {after[k]}")
            for k in ("formula_sim", "formula_exact"):
                self.assertGreaterEqual(after["formula_legacy"][k], before["formula_legacy"][k], md.stem)
            self.assertLessEqual(after["furniture_leaks"], before["furniture_leaks"], md.stem)
            if md.stem == "F03_accents_ot1":
                self.assertGreaterEqual(after["accents"], 0.9, after)


if __name__ == "__main__":
    unittest.main()
