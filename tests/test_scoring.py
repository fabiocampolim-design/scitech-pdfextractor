# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Unit tests for tools/latexnorm.py and tools/score.py (no extractor needed)."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from latexnorm import canonical, pretty, similarity, tokens  # noqa: E402
from score import html_table_grid, parse_markdown, score  # noqa: E402


class LatexNormTests(unittest.TestCase):
    def test_spacing_inside_numbers_and_names_is_ignored(self):
        self.assertEqual(canonical(r"E \approx - 0 . 2 \dots 0 . 1 \mathrm { e V }"),
                         canonical(r"E \approx -0.2 \dots 0.1\,\mathrm{eV}"))

    def test_braces_around_single_subscript_are_dropped(self):
        self.assertEqual(canonical(r"a { } _ { n } ^ { \dagger }"), canonical(r"a_n^\dagger"))
        self.assertEqual(canonical(r"\frac { a } { b }"), canonical(r"\frac{a}{b}"))

    def test_tag_and_display_style_are_dropped(self):
        self.assertEqual(canonical(r"\displaystyle E = mc^2 \tag{4}"), canonical(r"E=mc^2"))

    def test_html_entities_are_unescaped(self):
        self.assertEqual(canonical(r"\begin{pmatrix} a &amp; b \end{pmatrix}"),
                         canonical(r"\begin{pmatrix} a & b \end{pmatrix}"))

    def test_left_right_sizing_is_ignored_but_delimiters_kept(self):
        self.assertEqual(canonical(r"\left( x \right)"), canonical(r"(x)"))
        self.assertNotEqual(canonical(r"(x)"), canonical(r"[x]"))

    def test_wrappers_are_stripped(self):
        self.assertEqual(tokens("$$ x + y $$"), tokens(r"\[x+y\]"))
        self.assertEqual(tokens("$x$"), ["x"])

    def test_similarity_orders_right_and_wrong(self):
        truth = r"|\chi\rangle = \sum_{n=1}^{L} ( a_n^\dagger \; b_n^\dagger )"
        right = r"| \chi \rangle = \sum _ { n = 1 } ^ { L } ( a _ { n } ^ { \dagger } \quad b _ { n } ^ { \dagger } )"
        wrong = r"|\chi\rangle = \sum_{n=1}^L (a_n^\dagger - b_n^\dagger)"
        self.assertEqual(similarity(truth, right), 1.0)
        self.assertLess(similarity(truth, wrong), 1.0)
        self.assertGreater(similarity(truth, wrong), 0.8)

    def test_control_words_stay_separated_from_letters(self):
        self.assertNotEqual(canonical(r"\alpha b"), canonical(r"\alphab"))

    def test_pretty_rewrites_tokenised_output(self):
        self.assertEqual(pretty(r"E \approx - 0 . 2 \mathrm { e V }"), r"E \approx - 0 . 2 \mathrm { e V }")
        self.assertEqual(pretty(r"a { } _ { n } ^ { \dagger }"), r"a { } _ { n } ^ { \dagger }")
        self.assertEqual(pretty(r"\frac { a } { b }"), r"\frac{a}{b}")
        self.assertEqual(pretty(r"x _ { n + 1 }"), r"x_{n+1}")
        self.assertEqual(pretty(r"a &amp; b"), r"a&b")
        self.assertEqual(pretty(r"V = 0 . 0 5 0 \mathrm { V } , \psi _ { n } = 0 \tag{2}"),
                         r"V = 0.050 \mathrm{V}, \psi_n = 0 \tag{2}")
        self.assertEqual(pretty(r"- 2 K \cos q \cos \theta \pm \sqrt { 4 K ^ { 2 } }"),
                         r"-2K \cos q \cos \theta \pm \sqrt{4K^2}")

    def test_empty_argument_of_a_control_word_stays_compilable(self):
        # MinerU pads array rows with \mathrm { }; dropping the braces breaks LaTeX
        self.assertEqual(pretty(r"a \\ \mathrm { } \\ b"), r"a \\ \mathrm{} \\ b")
        self.assertEqual(canonical(r"x \mathrm { } y"), canonical("xy"))

    def test_redundant_grouping_braces_are_canonicalised(self):
        self.assertEqual(canonical(r"{ \frac { a } { b } } \psi"), canonical(r"\frac{a}{b}\psi"))
        self.assertNotEqual(canonical(r"\sqrt{ab}"), canonical(r"\sqrt{a}b"))


class TableGridTests(unittest.TestCase):
    def test_rowspan_and_colspan_are_expanded(self):
        html = ("<table><tr><td rowspan=2>Sample</td><td colspan=2>Measurement</td><td rowspan=2>Unit</td></tr>"
                "<tr><td>min</td><td>max</td></tr><tr><td>A</td><td>0.12</td><td>0.48</td><td>eV</td></tr></table>")
        self.assertEqual(html_table_grid(html), [
            ["Sample", "Measurement", "Measurement", "Unit"],
            ["Sample", "min", "max", "Unit"],
            ["A", "0.12", "0.48", "eV"]])

    def test_plain_table(self):
        html = "<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>"
        self.assertEqual(html_table_grid(html), [["a", "b"], ["1", "2"]])


class MarkdownParseTests(unittest.TestCase):
    MD = ("# Title\n\nAuthor\n\n## Model\n\nText with $x_1$ and ![](img.jpg) here.\n\n"
          "$$\nE = mc^2 \\tag{1}\n$$\n\n<table><tr><td>a</td><td>b</td></tr></table>\n\nJournal 12, 345 (2026)\n")

    def test_blocks_are_separated(self):
        ex = parse_markdown(self.MD)
        self.assertEqual(ex["headings"], ["Title", "Model"])
        self.assertEqual(ex["display"], ["E = mc^2 \\tag{1}"])
        self.assertEqual(ex["inline"], ["x_1"])
        self.assertEqual(ex["tables"], [[["a", "b"]]])
        self.assertEqual(ex["images"], 1)
        self.assertNotIn("<table", ex["body"])
        self.assertIn("Text with", ex["body"])

    def test_pipe_and_html_tables_keep_source_order_and_cell_boundaries(self):
        md = ("Text above.\n\nA | B\n:--- | ---:\n" + r"left\|right | $x_1$" + "\n\n"
              "<table><tr><td>second</td></tr></table>\n\n"
              "| C | D |\n| --- | --- |\n| third |  |\n\nText below.")
        ex = parse_markdown(md)
        self.assertEqual(ex["tables"], [[["A", "B"], ["left|right", "$x_1$"]],
                                        [["second"]], [["C", "D"], ["third", ""]]])
        self.assertEqual(ex["body"], "Text above. Text below.")
        self.assertEqual(ex["inline"], [])

    def test_code_and_prose_with_pipes_are_not_scored_as_tables(self):
        examples = "a | b\n--- | ---\n1 | 2"
        md = ("~~~md\n" + examples + "\n~~~\n\n    " + examples.replace("\n", "\n    ")
              + "\n\nA | B in prose\nNo delimiter here.\n\nA | B\n|---|\n")
        self.assertEqual(parse_markdown(md)["tables"], [])

    def test_display_formula_inside_an_html_table_keeps_its_occurrence(self):
        md = "<table><tr><td>$$a+b$$</td></tr></table>"
        ex = parse_markdown(md)
        self.assertEqual(ex["display"], ["a+b"])
        self.assertEqual(ex["tables"], [[["$$a+b$$"]]])


class ScoreTests(unittest.TestCase):
    TRUTH = {
        "id": "T", "sections": ["Model", "Spectrum"],
        "paragraphs": ["Text with $x_1$ here and a value of 0.2 eV.", "Second paragraph about José."],
        "formulas": [{"latex": "x_1", "display": False}, {"latex": "E = mc^2", "display": True, "number": 1}],
        "tables": [{"caption": "c", "grid": [["a", "b"], ["1", "2"]]}],
        "furniture": ["Journal 12, 345 (2026)"], "accented_words": ["José"], "figures": 0,
    }

    def test_perfect_extraction_scores_one(self):
        md = ("# T\n\n## Model\n\nText with $x _ { 1 }$ here and a value of 0.2 eV.\n\n"
              "$$\nE = m c ^ { 2 } \\tag{1}\n$$\n\n## Spectrum\n\nSecond paragraph about José.\n\n"
              "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>2</td></tr></table>\n")
        rep = score(md, self.TRUTH)
        self.assertEqual(rep["text_word_sim"], 1.0)
        self.assertEqual(rep["headings"], 1.0)
        self.assertEqual(rep["accents"], 1.0)
        self.assertEqual(rep["furniture_leaks"], 0)
        self.assertEqual(rep["formula_exact"], 1.0)
        self.assertEqual(rep["table_cells"], 1.0)
        self.assertEqual(rep["table_shape"], 1.0)

    def test_defects_are_measured(self):
        md = ("T\n\nModel\n\nText with $x _ { 2 }$ here and a value of 0.2 eV.\n\nJournal 12, 345 (2026)\n\n"
              "$$\nE = m c ^ { 3 }\n$$\n\nSecond paragraph about Jos´e.\n\n"
              "<table><tr><td>a</td><td>b</td></tr><tr><td>1</td><td>9</td></tr></table>\n")
        rep = score(md, self.TRUTH)
        self.assertEqual(rep["headings"], 0.0)
        self.assertEqual(rep["accents"], 0.0)
        self.assertEqual(rep["furniture_leaks"], 1)
        self.assertEqual(rep["formula_exact"], 0.0)
        self.assertGreater(rep["formula_sim"], 0.5)
        self.assertEqual(rep["table_cells"], 0.75)
        self.assertEqual(rep["table_shape"], 1.0)

    def formula_report(self, md, formulas):
        truth = dict(self.TRUTH, formulas=[{"latex": latex, "display": display} for latex, display in formulas])
        return score(md, truth)

    def table_report(self, expected, observed):
        tables = ["<table><tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr></table>"
                  for row in observed]
        truth = dict(self.TRUTH, tables=[{"grid": [row]} for row in expected])
        return score("\n".join(tables), truth)

    def test_duplicate_tables_each_require_their_own_occurrence(self):
        row = ["temperature", "12"]
        rep = self.table_report([row, row], [row])
        self.assertEqual((rep["table_cells"], rep["table_shape"]), (0.5, 0.5))
        self.assertEqual(rep["table_missing"], [2])
        self.assertEqual(rep["table_extra"], [])
        rep = self.table_report([row], [row, row])
        self.assertEqual(rep["table_extra"], [2])
        self.assertEqual(rep["table_missing"], [])

    def test_table_assignment_maximizes_total_content_over_the_document(self):
        rep = self.table_report([list("abcd"), list("abxy")], [list("abcz"), list("qqcd")])
        self.assertEqual((rep["table_cells"], rep["table_shape"]), (0.5, 1.0))
        self.assertEqual(rep["table_missing"], [])
        self.assertEqual(rep["table_extra"], [])

    def test_grid_shape_breaks_content_ties_and_cannot_match_unrelated_tables(self):
        rep = self.table_report([["a", "b"], ["v"]], [["q"], ["a"], ["a", "z"]])
        self.assertEqual((rep["table_cells"], rep["table_shape"]), (0.25, 0.5))
        self.assertEqual(rep["table_missing"], [2])
        self.assertEqual(rep["table_extra"], [1, 2])

    def test_absent_tables_and_unexpected_tables(self):
        rep = self.table_report([["a"]], [])
        self.assertEqual((rep["table_cells"], rep["table_shape"], rep["table_missing"]), (0, 0, [1]))
        rep = self.table_report([], [["b"]])
        self.assertEqual((rep["table_cells"], rep["table_shape"], rep["table_extra"]), (1, 1, [1]))

    def test_blank_cells_count_only_after_matching_some_content(self):
        rep = self.table_report([["a", ""]], [["b", ""]])
        self.assertEqual((rep["table_cells"], rep["table_missing"], rep["table_extra"]), (0, [1], [1]))
        rep = self.table_report([["a", ""]], [["a", ""]])
        self.assertEqual(rep["table_cells"], 1)

    def test_one_inline_occurrence_cannot_satisfy_two_display_equations(self):
        rep = self.formula_report("Only $x = 2$.", [("x=2", True), ("x=2", True)])
        self.assertEqual(rep["formula_exact"], 0.5)
        self.assertEqual(rep["formula_sim"], 0.5)
        self.assertEqual(rep["formula_per_item"], [1.0, 0.0])
        self.assertEqual(rep["formula_missing"], [2])
        self.assertEqual(rep["formula_extra"], [])
        self.assertEqual(rep["formula_layout_mismatches"],
                         [{"truth_index": 1, "expected": "display", "observed": "inline", "observed_index": 1}])
        self.assertEqual(rep["formula_legacy"], {"formula_exact": 1.0, "formula_sim": 1.0})

    def test_equivalent_occurrences_prefer_their_own_layout(self):
        formulas = [("x_1", False), ("x_{1}", True)]
        rep = self.formula_report(r"$$ x _ { 1 } $$", formulas)
        self.assertEqual(rep["formula_missing"], [1])
        self.assertEqual(rep["formula_layout_mismatches"], [])
        rep = self.formula_report(r"$$x_{1}$$ then $x_1$ and $x_1$.", formulas)
        self.assertEqual(rep["formula_exact"], 1.0)
        self.assertEqual(rep["formula_layout_mismatches"], [])
        self.assertEqual(rep["formula_extra"], [{"layout": "inline", "index": 2}])

    def test_content_and_layout_are_scored_independently_in_both_directions(self):
        rep = self.formula_report("$$ x = 3 $$ and $x = 2$.", [("x=2", True), ("x=3", False)])
        self.assertEqual(rep["formula_exact"], 1.0)
        self.assertEqual(rep["formula_layout_mismatches"], [
            {"truth_index": 1, "expected": "display", "observed": "inline", "observed_index": 1},
            {"truth_index": 2, "expected": "inline", "observed": "display", "observed_index": 1}])

    def test_approximate_matches_maximize_total_similarity_across_occurrences(self):
        # Taking the individually closest pair (x+y, x-y) leaves a 0.2 match.
        # Matching the other way round gives two 0.6 readings.
        rep = self.formula_report("$x-y$ and $x+z-y$.", [("x+y", False), ("x-y+z", False)])
        self.assertEqual(rep["formula_per_item"], [0.6, 0.6])
        self.assertEqual(rep["formula_sim"], 0.6)
        self.assertEqual(rep["formula_exact"], 0.0)
        self.assertEqual(rep["formula_missing"], [])

    def test_exact_match_is_preserved_when_two_partial_readings_would_score_more(self):
        rep = self.formula_report("$abc$ and $bc$.", [("ab", False), ("abc", False)])
        self.assertEqual(rep["formula_exact"], 0.5)
        self.assertEqual(rep["formula_per_item"], [0.0, 1.0])
        self.assertEqual(rep["formula_missing"], [1])

    def test_unspecified_layout_can_still_receive_content_credit(self):
        truth = dict(self.TRUTH, formulas=[{"latex": "y=2"}])
        rep = score("$y=2$", truth)
        self.assertEqual(rep["formula_exact"], 1.0)
        self.assertEqual(rep["formula_layout_mismatches"], [])

    def test_no_matching_tokens_leave_the_expected_and_observed_occurrences_unpaired(self):
        rep = self.formula_report("$y$", [("x", False)])
        self.assertEqual(rep["formula_missing"], [1])
        self.assertEqual(rep["formula_extra"], [{"layout": "inline", "index": 1}])
        self.assertEqual(rep["formula_layout_mismatches"], [])
        self.assertEqual(rep["formula_sim"], 0.0)

    def test_empty_formula_lists_retain_recall_convention(self):
        rep = self.formula_report("$$z$$", [])
        self.assertEqual(rep["formula_sim"], 1.0)
        self.assertEqual(rep["formula_exact"], 1.0)
        self.assertEqual(rep["formula_extra"], [{"layout": "display", "index": 1}])
        rep = self.formula_report("No equations.", [("z", True)])
        self.assertEqual(rep["formula_exact"], 0.0)
        self.assertEqual(rep["formula_per_item"], [0.0])
        self.assertEqual(rep["formula_missing"], [1])

    def test_truth_files_are_well_formed(self):
        for p in (ROOT / "tests" / "fixtures" / "truth").glob("*.json"):
            t = json.loads(p.read_text(encoding="utf-8"))
            for key in ("id", "sections", "paragraphs", "formulas", "tables", "furniture", "accented_words"):
                self.assertIn(key, t, p.name)
            self.assertTrue(t["paragraphs"], p.name)


if __name__ == "__main__":
    unittest.main()
