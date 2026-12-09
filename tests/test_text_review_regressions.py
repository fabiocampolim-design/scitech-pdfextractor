# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Conservative text cleanup at ambiguous Markdown and scientific boundaries."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from latexnorm import canonical, delivery_format, pretty  # noqa: E402
from postprocess import process  # noqa: E402


class ConservativeAccentTests(unittest.TestCase):
    def test_mineru_escaped_operators_and_opening_grave_remain_reviewable(self):
        for reading in [r"We counted \~N observations.", r"The gap is \~ a few meV wide.",
                        r"The ratio \~e was measured.", r"Use \`a' for the label.",
                        r"A value \^a was printed."]:
            with self.subTest(reading=reading):
                out, report = process(reading + "\n")
                self.assertEqual(out, reading + "\n")
                self.assertEqual(report["accents"], 0)
                self.assertGreater(report["pending_review"], 0)

    def test_apostrophe_prime_and_numeric_contexts_are_retained_with_proposals(self):
        for reading in ["Newton´s law and Fermi´s golden rule apply.",
                        "It´s known that the sample´s response was linear.",
                        "The angle was 30´ east of the axis.",
                        "A rotation of 12´ and 30¨ of arc.", "Coordinates 45°30´ N.",
                        "Use x´ as the primed coordinate."]:
            with self.subTest(reading=reading):
                out, report = process("# Results\n\n" + reading + "\n")
                self.assertEqual(out, "# Results\n\n" + reading + "\n")
                self.assertEqual(report["accents"], 0)
                self.assertGreater(report["pending_review"], 0)
                self.assertTrue(all(item["line"] == 3 for item in report["suggestions"]))


class MarkdownBoundaryTests(unittest.TestCase):
    def test_code_does_not_cross_a_blank_line_between_prose_paragraphs(self):
        source = "Fran¸cois in Gen`eve.\n\nM¨uller uses $2 x$.\n\nLef`evre.\n"
        self.assertEqual(process(source)[0], "François in Genève.\n\nMüller uses $2x$.\n\nLefèvre.\n")

    def test_valid_intraword_and_single_newline_code_remains_literal(self):
        for source in ["Gen`eve M¨uller $2 x$ Lef`evre.\n", "`M¨uller\n$2 x$`\n"]:
            with self.subTest(source=source):
                out, report = process(source)
                self.assertEqual(out, source)
                self.assertEqual(report["accents"], 0)
                self.assertEqual(report["latex"], 0)

    def test_currency_prefixes_and_spaced_prices_leave_following_math_available(self):
        for prose in ["The budget was US$ 5 million and US$ 10 million.",
                      "O custo foi de R$ 5,00 e R$ 10,00 por amostra.",
                      "The fee was $5 per sample (about $ 4 in 2020)."]:
            with self.subTest(prose=prose):
                out, report = process(prose + " Use $2 x$.\n")
                self.assertEqual(out, prose + " Use $2x$.\n")
                self.assertEqual(report["latex"], 1)

    def test_prose_between_dollars_is_proposed_instead_of_collapsed(self):
        source = "Set the shell variables $HOME and $PATH before running.\n"
        out, report = process(source)
        self.assertEqual(out, source)
        self.assertEqual(report["latex"], 0)
        self.assertEqual(report["pending_review"], 1)

    def test_literal_addresses_and_html_destinations_survive_label_cleanup(self):
        for target in ["www.example.org/Mart´inez", "ftp://host/M¨uller", "doi:10.1/Mart´inez",
                       '<video src="clips/Mart´inez.mp4">', '<source src=clips/M¨uller.mp4>',
                       '<link href="styles/Mart´inez.css">']:
            with self.subTest(target=target):
                source = target + " Ask M¨uller.\n"
                self.assertEqual(process(source)[0], target + " Ask Müller.\n")

    def test_unchanged_formulas_do_not_count_as_applied_latex_changes(self):
        source = "We have $x$, $y$ and $z$.\n"
        self.assertEqual(process(source)[1]["latex"], 0)
        cleaned, report = process("The fitted $2 x$ is measured.\n")
        self.assertEqual(report["latex"], 1)
        self.assertEqual(process(cleaned)[1]["latex"], 0)


class FurnitureEvidenceTests(unittest.TestCase):
    def test_page_number_family_does_not_prove_a_unique_body_number_is_furniture(self):
        source = "The number of independent runs was\n7\nfor each sample.\n"
        blocks = [dict(type="page_number", text=str(n), page_idx=n - 1) for n in (7, 8)]
        out, report = process(source, blocks)
        self.assertEqual(out, source)
        self.assertEqual(report["furniture"], 0)

    def test_repeated_header_literals_do_not_prove_matching_body_occurrences(self):
        source = "# Methods\n\nDetails are given in the\nSupplementary Information\nfor all runs.\nSupplementary Information\n"
        blocks = [dict(type="header", text="Supplementary Information", page_idx=n) for n in (0, 1)]
        out, report = process(source, blocks)
        self.assertEqual(out, source)
        self.assertEqual(report["furniture"], 0)
        self.assertEqual({p["line"] for p in report["suggestions"]}, {4, 6})


class LatexIntegrityTests(unittest.TestCase):
    def test_backslash_newline_is_a_control_space_not_a_new_command(self):
        candidate, reason = delivery_format("a \\\nb")
        self.assertEqual(candidate, r"a\ b")
        self.assertIsNone(reason)
        self.assertEqual(pretty("a \\\nb"), r"a\ b")

    def test_text_command_word_spacing_is_significant_in_canonical_form(self):
        for command in ["text", "textrm", "mbox", "textit", "textbf", "textsf", "texttt",
                        "textnormal", "operatorname"]:
            with self.subTest(command=command):
                self.assertNotEqual(canonical("\\" + command + "{m s}"),
                                    canonical("\\" + command + "{ms}"))

    def test_explicit_spacing_between_digits_does_not_join_two_printed_numbers(self):
        for separator in [r"\quad", r"\qquad", r"\;", r"\,", r"\ "]:
            with self.subTest(separator=separator):
                self.assertNotEqual(canonical("1 " + separator + " 2"), canonical("12"))
        self.assertEqual(canonical("1 2"), canonical("12"))

    def test_explicit_spacing_inside_text_arguments_is_not_dropped(self):
        for expression in [r"\text{m\ s}", r"\mbox{m\quad{}s}"]:
            with self.subTest(expression=expression):
                self.assertNotEqual(canonical(expression), canonical(r"\text{ms}" if "text" in expression else r"\mbox{ms}"))

    def test_single_token_script_braces_remain_tex_equivalent(self):
        self.assertEqual(canonical("x _ {1} 2"), canonical("x_12"))


if __name__ == "__main__":
    unittest.main()
