# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Scientific readings must remain visible even when most text agrees."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from compare import compare, render_report, split_units
from figure_links import image_urls
from score import html_table_grid, norm_cell, parse_markdown, score


CONTEXT = ("The instrument was calibrated before every measurement and the same "
           "procedure was followed for all samples throughout the complete experiment.")


class ScientificComparisonTests(unittest.TestCase):
    def reading(self, left, right):
        report = compare({"a": CONTEXT + "\n\n" + left, "b": CONTEXT + "\n\n" + right}, "a")
        return report, next(s for s in report.spots if s.ref_text == left)

    def test_sentence_loss_and_word_replacement_remain_visible(self):
        text = CONTEXT + " The films degraded rapidly in ambient humidity. " + CONTEXT
        for other in (text.replace("The films degraded rapidly in ambient humidity. ", ""),
                      text.replace("degraded", "improved")):
            report = compare({"a": text, "b": other}, "a")
            self.assertEqual(report.spots[0].verdict, "disagree")
            self.assertIn(other, report.spots[0].per_engine.values())
            self.assertIn("humidity", render_report(report))
            if "improved" in other:
                self.assertIn("improved", render_report(report))

    def test_explicit_negations_are_distinguished(self):
        for a, b in [("none", "one"), ("neither", "either"), ("nothing", "something"),
                     ("nor", "or"), ("didnʼt", "did")]:
            with self.subTest(a=a):
                _, spot = self.reading(CONTEXT + " " + a + " reacted.", CONTEXT + " " + b + " reacted.")
                self.assertEqual(spot.verdict, "disagree")

    def test_moved_changed_reading_is_not_suppressed(self):
        first = "The samples were prepared by spin coating a precursor solution onto cleaned glass substrates at room temperature and annealed afterwards."
        second = "Optical absorption spectra were recorded with a calibrated spectrometer over the visible range for every film in the series."
        reading = "The measured band gap of the annealed film was 1.25 eV, which agrees with earlier reports for films grown under similar conditions."
        report = compare({"a": "\n\n".join([first, second, reading]),
                          "b": "\n\n".join([reading.replace("1.25", "1.52"), first, second])}, "a")
        self.assertIn("1.52", render_report(report))

    def test_short_unmatched_readings_are_reported(self):
        for extra in ("No reaction occurred.", "Yield: 12%.", "## Results"):
            report = compare({"a": CONTEXT, "b": extra + "\n\n" + CONTEXT}, "a")
            self.assertTrue(any(extra.lstrip("# ") == s.ref_text for s in report.spots if s.kind == "extra"))

    def test_bare_power_and_subscript_roles_are_retained(self):
        for left, right in [("10⁻⁶ A", "10-6 A"), ("10<sup>−6</sup> A", "10-6 A"),
                            ("$10^{-6}$ A", "10-6 A")]:
            with self.subTest(left=left):
                _, spot = self.reading(left, right)
                self.assertEqual(spot.verdict, "disagree")
                self.assertTrue(spot.numbers_differ)
        left = "<table><tr><td>H<sub>2</sub>O</td><td>3 cm<sup>-3</sup></td></tr></table>"
        for right in (left.replace("<sub>", "<sup>").replace("</sub>", "</sup>"),
                      left.replace("<sub>", "").replace("</sub>", "")):
            _, spot = self.reading(left, right)
            self.assertEqual(spot.verdict, "disagree")

    def test_table_only_reading_does_not_vote_on_prose(self):
        table = "| A | B | C |\n|---|---|---|\n" + "\n".join("| alpha | beta | gamma |" for _ in range(5))
        report = compare({"a": CONTEXT + "\n\n" + table, "b": table}, "a")
        self.assertEqual(report.structured_only, ["b"])
        self.assertNotIn("b", report.spots[0].per_engine)

    def test_printed_equation_number_does_not_swallow_prose(self):
        units = split_units("$$E=mc^2$$ (1)\n\nMeasured current is 5 mA.\n\n$$F=ma$$")
        self.assertEqual([u.kind for u in units], ["display", "para", "display"])
        self.assertEqual(units[1].text, "Measured current is 5 mA.")
        self.assertEqual(split_units("|ψ⟩ is the ground state")[0].kind, "para")


class SafeScoringTests(unittest.TestCase):
    def test_table_span_errors_are_local_and_expansion_is_bounded(self):
        malformed = html_table_grid('<table><tr><td rowspan="1.0">A</td><td colspan="0">B</td></tr></table>')
        self.assertEqual(malformed, [["A", "B"]])
        self.assertTrue(malformed.diagnostics)
        huge = html_table_grid('<table><tr><td rowspan="3000" colspan="3000">A</td></tr></table>')
        self.assertLessEqual(sum(map(len, huge)), 10000)
        self.assertTrue(huge.diagnostics)
        leading_zeros = html_table_grid('<table><tr><td rowspan="' + '0' * 5000 + '1">A</td></tr></table>')
        self.assertEqual(leading_zeros, [["A"]])
        report = compare({"a": CONTEXT + '\n\n<table><tr><td>A</td></tr></table>',
                          "b": CONTEXT + '\n\n<table><tr><td rowspan="1.0">A</td></tr></table>'}, "a")
        self.assertIn("invalid rowspan", render_report(report))

    def test_cell_units_case_and_separated_digits_are_distinct(self):
        self.assertNotEqual(norm_cell("4 mW"), norm_cell("4 MW"))
        self.assertNotEqual(norm_cell("1 0"), norm_cell("10"))

    def test_headings_and_furniture_use_their_actual_locations(self):
        truth = dict(sections=["Model"], paragraphs=[], formulas=[], tables=[], furniture=["Journal footer"])
        result = score("## Remodeling\n\n<table><tr><td>Journal footer</td></tr></table>", truth)
        self.assertEqual(result["headings"], 0)
        self.assertEqual(result["furniture_leaks"], 1)

    def test_escaped_currency_does_not_make_phantom_math(self):
        self.assertEqual(parse_markdown(r"The kit costs \$5 and the refill \$10 per unit.")["inline"], [])

    def test_image_relocation_respects_attribute_and_markdown_syntax(self):
        move = lambda path: Path("out") / path
        for source, expected in [
            ('<img data-src="wrong.png" src="right.png">', '<img data-src="wrong.png" src="out/right.png">'),
            ('<img src=right.png>', '<img src="out/right.png">'),
            ('![a [nested] label](right.png)', '![a [nested] label](out/right.png)'),
            (r'\` ![plot](right.png) \`', r'\` ![plot](out/right.png) \`')]:
            with self.subTest(source=source):
                self.assertEqual(image_urls(source, move), expected)


if __name__ == "__main__":
    unittest.main()
