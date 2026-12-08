# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""tools/compare.py: several engines' Markdown for the same PDF are split
into units, aligned to the primary engine's units, and every spot is
classified: agree (all engines), majority (most agree, some falter or are
missing), disagree (no unique strict majority). Critical spots come first."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from compare import split_units, align, compare, critical_first, render_report  # noqa: E402

A = """# Title

## Model

The gap is $E = 0.2\\,\\mathrm{eV}$ at a bias of 0.050 V.

$$
H = -\\sum_n K a_n^\\dagger a_{n+1}
$$

where

$x$ is the position. Prices rose by 5 percent.

<table><tr><td>a</td><td>1</td></tr><tr><td>b</td><td>2</td></tr></table>
"""

# B agrees with A everywhere except the number in the last paragraph
B = A.replace("5 percent", "3 percent")

# C: same content, other spacing in the formula, paragraph split in two, table as pipes
C = """# Title

## Model

The gap is $E = 0 . 2 \\, \\mathrm { e V }$ at a bias of 0.050 V.

$$H = - \\sum _ { n } K a _ { n } ^ { \\dagger } a _ { n + 1 }$$

where

$x$ is the position.

Prices rose by 5 percent.

| a | 1 |
|---|---|
| b | 2 |
"""

# D: formula wrong (lost the dagger), "where" dropped, everything else fine
D = A.replace("a_n^\\dagger", "a_n").replace("\nwhere\n\n", "\n")


class UnitTests(unittest.TestCase):
    def test_units_are_headings_paragraphs_formulas_and_tables(self):
        kinds = [u.kind for u in split_units(A)]
        self.assertEqual(kinds, ["heading", "heading", "para", "display", "para", "para", "table"])

    def test_pipe_table_is_a_table_unit(self):
        self.assertEqual(split_units(C)[-1].kind, "table")


class AlignTests(unittest.TestCase):
    def test_identical_documents_align_one_to_one(self):
        ua = split_units(A)
        groups = align(ua, split_units(A))
        self.assertEqual([(g.ref, g.other) for g in groups], [([i], [i]) for i in range(len(ua))])

    def test_split_paragraph_is_grouped(self):
        ua, uc = split_units(A), split_units(C)
        groups = align(ua, uc)
        # A's 6th unit (para "x is the position. Prices rose...") spans C's two paragraphs
        g = next(g for g in groups if 5 in g.ref)
        self.assertEqual(len(g.other), 2)


class CompareTests(unittest.TestCase):
    def test_all_engines_agree_when_only_spacing_differs(self):
        rep = compare({"mineru": A, "docling": C}, reference="mineru")
        self.assertEqual(rep.counts["disagree"], 0)
        self.assertEqual(rep.counts["majority"], 0)
        self.assertGreaterEqual(rep.counts["agree"], 6)

    def test_number_difference_is_a_critical_disagreement(self):
        rep = compare({"mineru": A, "quick": B}, reference="mineru")
        spots = critical_first(rep)
        self.assertEqual(spots[0].verdict, "disagree")
        self.assertIn("5", spots[0].numbers_differ)
        self.assertIn("3", spots[0].numbers_differ)

    def test_majority_when_one_of_three_falters(self):
        rep = compare({"mineru": A, "docling": C, "marker": D}, reference="mineru")
        formula = next(s for s in rep.spots if s.kind == "display")
        self.assertEqual(formula.verdict, "majority")
        self.assertEqual(formula.faltering, ["marker"])
        where = next(s for s in rep.spots if s.ref_text.strip() == "where")
        self.assertEqual(where.verdict, "majority")
        self.assertEqual(where.per_engine["marker"], None)

    def test_disagree_when_no_two_agree(self):
        rep = compare({"mineru": A, "quick": B, "marker": A.replace("5 percent", "8 percent")}, reference="mineru")
        spot = next(s for s in rep.spots if "percent" in s.ref_text)
        self.assertEqual(spot.verdict, "disagree")

    def test_extra_content_in_another_engine_is_reported(self):
        extra = A + "\nA closing remark only the other engine found.\n"
        rep = compare({"mineru": A, "docling": extra}, reference="mineru")
        self.assertTrue(any(s.kind == "extra" and s.engine == "docling" for s in rep.spots))
        self.assertEqual(critical_first(rep)[0].kind, "extra")

    def test_reference_split_other_joined_is_agreement(self):
        # the reverse of the C case: the reference has two paragraphs where the
        # other engine has one; the verdict is on the group, not the fragment
        rep = compare({"mineru": C, "docling": A}, reference="mineru")
        self.assertEqual(rep.counts["disagree"], 0)
        self.assertEqual(rep.counts["majority"], 0)

    def test_inline_math_rendered_as_plain_text_still_agrees(self):
        a = "Write $E$ as $E_0 + i\\Gamma$ (with $E_0$ and $\\Gamma$ real), and show that if Equation 1.20 is to hold for all $t$, $\\Gamma$ must be zero.\n"
        b = "Write E as E0 + iΓ (with E0 and Γ real), and show that if Equation 1.20 is to hold for all t, Γ must be zero.\n"
        rep = compare({"mineru": a, "docling": b}, reference="mineru")
        self.assertEqual(rep.spots[0].verdict, "agree", rep.spots[0])

    def test_numbers_are_checked_across_aligned_paragraph_fragments(self):
        tail = " The proof follows the argument of the previous chapter step by step, with the boundary terms kept explicit throughout."
        a = "Problem 2.1 Prove the theorems." + tail + "\n\nFor E real see Equation 2.6." + tail + "\n"
        b = "Problem 2.1 Prove the theorems." + tail + " For E real see Equation 2.6." + tail + "\n"
        rep = compare({"mineru": a, "docling": b}, reference="mineru")
        self.assertEqual(rep.counts["disagree"], 0)
        self.assertEqual(rep.counts["agree"], 2)
        c = b.replace("2.6", "2.8")
        rep = compare({"mineru": a, "docling": c}, reference="mineru")
        # both reference paragraphs sit in the one aligned group, so both spots carry the verdict
        self.assertEqual(rep.counts["disagree"], 2)
        self.assertEqual(rep.counts["agree"], 0)
        self.assertEqual(sorted(critical_first(rep)[0].numbers_differ), ["2.6", "2.8"])

    def test_engine_without_formula_support_is_not_blamed_for_missing_formulas(self):
        no_formula = "\n".join(l for l in A.split("\n") if not l.startswith("$$") and "H = " not in l)
        rep = compare({"mineru": A, "docling": no_formula}, reference="mineru",
                      skip_kinds={"docling": {"display"}})
        self.assertEqual(rep.counts["disagree"], 0)
        display = next(s for s in rep.spots if s.kind == "display")
        self.assertEqual(display.verdict, "unchecked")

    def test_spots_are_located_from_the_sidecar_despite_tokenisation_differences(self):
        # the sidecar text is MinerU's raw block (tokenised math, no post-processing);
        # the Markdown unit is the post-processed one; the spot must still get its page
        blocks = [
            {"type": "text", "page_idx": 0, "bbox": [90, 100, 900, 130], "text": "Title"},
            {"type": "text", "page_idx": 2, "bbox": [90, 400, 900, 460],
             "text": "The gap is $E = 0 . 2 \\, \\mathrm { e V }$ at a bias of 0.050 V."},
            {"type": "text", "page_idx": 3, "bbox": [90, 500, 900, 520], "text": "where"},
        ]
        rep = compare({"mineru": A, "docling": C}, reference="mineru", blocks=blocks)
        gap = next(s for s in rep.spots if s.ref_text.startswith("The gap"))
        self.assertEqual((gap.page, gap.bbox), (2, [90, 400, 900, 460]))
        where = next(s for s in rep.spots if s.ref_text == "where")
        self.assertEqual(where.page, 3)

    def test_empty_engine_output_is_reported_not_counted_as_disagreement(self):
        # the text layer of a scan is empty: that is a fact about the engine,
        # not a disagreement at every spot
        rep = compare({"mineru": A, "quick": "", "docling": C}, reference="mineru")
        self.assertEqual(rep.empty, ["quick"])
        self.assertEqual(rep.counts["disagree"], 0)
        self.assertGreaterEqual(rep.counts["agree"], 6)
        self.assertIn("empty: quick", render_report(rep))

    def test_short_formula_votes_only_on_its_matched_display(self):
        formula = r"\[E = mc^2\]"
        ref = A + "\n\n" + formula
        for candidate, verdict in [(formula, "agree"), ("$$E=mc^3$$", "majority")]:
            with self.subTest(candidate=candidate):
                report = compare({"mineru": ref, "full": ref, "fragment": candidate}, "mineru")
                self.assertIn("fragment", report.engines)
                self.assertEqual(report.empty, [])
                spot = next(s for s in report.spots if s.ref_text == formula)
                self.assertEqual(spot.verdict, verdict)
                self.assertEqual(spot.per_engine["fragment"], candidate)
                if verdict == "majority":
                    self.assertEqual(set(spot.numbers_differ), {"2", "3"})
                for other in report.spots:
                    if other is not spot:
                        self.assertEqual(other.verdict, "agree")
                        self.assertNotIn("fragment", other.faltering)

    def test_short_tables_cross_formats_and_flag_the_changed_cell(self):
        grid = "| Sample | Current |\n|---|---|\n| A | 5 mA |"
        alt = "<table><tr><th>Sample</th><th>Current</th></tr><tr><td>A</td><td>6 mA</td></tr></table>"
        for ref, candidate in [(grid, alt), (alt, grid), (alt, "Sample | Current\n--- | ---\nA | 5 mA")]:
            with self.subTest(candidate=candidate):
                report = compare({"paper": ref, "fragment": candidate}, "paper")
                table, = [s for s in report.spots if s.kind == "table"]
                self.assertEqual(table.verdict, "disagree")
                self.assertEqual(set(table.numbers_differ), {"5", "6"})
                self.assertEqual(table.per_engine["fragment"], candidate)
                self.assertIn("fragment", render_report(report))

    def test_short_alternate_can_add_a_table_without_voting_on_prose(self):
        ref = "The instrument was calibrated before the experiment and operated within the specified range for every measurement recorded in this series."
        table = "| A | B |\n|---|---|\n| 1 | 2 |"
        candidate = "A stray caption from the page\n\n" + table
        report = compare({"paper": ref, "fragment": candidate}, "paper")
        self.assertEqual([(s.kind, s.verdict) for s in report.spots], [("para", "unchecked"), ("extra", "extra")])
        self.assertEqual(report.spots[-1].per_engine, {"fragment": table})

    def test_short_noise_and_unsupported_structure_stay_out_of_verdicts(self):
        for candidate in ["", "Three stray OCR words", "![plot](plot.png)", "$$\n$$", "$$x=5",
                          r"\[x=5", "<table></table>", "<table><tr><td></td></tr></table>",
                          "|---|---|", "|  |   |", "| scattered words", "~~~latex\n$$x=5$$\n~~~",
                          "    $$x=5$$", "<!-- $$x=5$$ -->"]:
            with self.subTest(candidate=candidate):
                report = compare({"paper": A, "fragment": candidate}, "paper")
                self.assertEqual(report.empty, ["fragment"])
        report = compare({"paper": A, "fragment": "$$x=5$$"}, "paper", skip_kinds={"fragment": {"display"}})
        self.assertEqual(report.empty, ["fragment"])

    def test_short_mixed_reading_respects_engine_capabilities_at_each_spot(self):
        table = "| Quantity | Value |\n|---|---|\n| Current | 5 mA |"
        text = "$$E=mc^2$$\n\n" + table
        report = compare({"paper": text, "docling": text}, "paper", skip_kinds={"docling": {"display"}})
        self.assertEqual(report.as_dict()["structured_only"], ["docling"])
        self.assertEqual([(s.kind, s.verdict) for s in report.spots], [("display", "unchecked"), ("table", "agree")])

    def test_prose_word_count_boundary_is_preserved(self):
        words = " ".join(["observation"] * 19)
        for text, engines in [(words, ["paper"]), (words + " complete", ["paper", "other"])]:
            with self.subTest(engines=engines):
                report = compare({"paper": text, "other": text}, "paper")
                self.assertEqual(report.engines, engines)
                self.assertNotIn("structured_only", report.as_dict())

    def test_single_short_formula_prefers_an_exact_later_occurrence(self):
        first, second = "$$E=mc^2$$", "$$E=mc^3$$"
        report = compare({"paper": first + "\n\n" + second, "fragment": second}, "paper")
        self.assertEqual([(s.ref_text, s.verdict) for s in report.spots], [(first, "unchecked"), (second, "agree")])

    def test_fragment_cannot_corroborate_a_literal_example_in_the_reference(self):
        eq = "$$E=mc^2$$"
        report = compare({"paper": "~~~md\n" + eq + "\n~~~\n\n" + eq, "fragment": eq}, "paper")
        shown = [s.verdict for s in report.spots if s.kind == "display"]
        self.assertEqual(shown, ["unchecked", "agree"])

    def test_lone_reading_with_two_equally_good_locations_is_reviewed_as_an_extra(self):
        eq = "$$E=mc^2$$"
        report = compare({"paper": eq + "\n\n" + eq, "fragment": eq}, "paper")
        self.assertEqual([s.verdict for s in report.spots], ["unchecked", "unchecked", "extra"])

    def test_trivial_and_repeated_extras_are_not_reported(self):
        # a stray symbol from a figure, and page furniture the reference removed
        # on purpose, are not "content the reference lacks"
        other = ("VOLUME 83, NUMBER 13\n\n" + A + "\nX\n\nVOLUME 83, NUMBER 13\n\n"
                 "of placing these factors on the upper and lower horizontal bonds, generalizing the Hamiltonian to\n")
        rep = compare({"mineru": A, "quick": other}, reference="mineru")
        extras = [s for s in rep.spots if s.kind == "extra"]
        self.assertEqual(len(extras), 1, [s.ref_text for s in extras])
        self.assertIn("horizontal bonds", extras[0].ref_text)
        self.assertEqual(rep.counts["extra"], 1)

    def test_paragraph_split_across_a_page_break_with_furniture_between_is_one_group(self):
        para = ("Now apply a perpendicular magnetic field. This induces phases when a particle hops around closed loops. "
                "The details are gauge dependent; I adopt the convention of placing these factors on the upper and lower "
                "horizontal bonds, generalizing the Hamiltonian to the following form with twenty more words of context here.")
        ref = "# Title\n\n" + para + "\n"
        head, tail = para.split(" and lower ")
        other = "# Title\n\n" + head + "\n\nPHYSICAL REVIEW LETTERS\n\nand lower " + tail + "\n"
        rep = compare({"mineru": ref, "quick": other}, reference="mineru")
        self.assertEqual(rep.counts["disagree"], 0, [s.as_dict() for s in rep.spots])
        # An unmatched short line remains visible: a text-only comparator
        # cannot prove that it is running furniture rather than content.
        self.assertEqual(rep.counts["extra"], 1)
        self.assertEqual(rep.counts["agree"], 2)

    def test_extra_whose_text_the_reference_has_elsewhere_is_not_an_omission(self):
        # another engine's reading order moved a caption; the reference has it, just elsewhere
        cap = "FIG. 3. A zero energy state bound to the lattice end of the finite ladder."
        ref = "# Title\n\n" + A.split("\n\n", 1)[1] + "\n" + cap + "\n"
        other = "# Title\n\n" + cap + "\n\n" + A.split("\n\n", 1)[1]
        rep = compare({"mineru": ref, "docling": other}, reference="mineru")
        self.assertEqual(rep.counts["extra"], 0, [s.ref_text for s in rep.spots if s.kind == "extra"])

    def test_footnote_marker_glued_to_a_word_is_not_a_missing_number(self):
        tail = " with the usual acknowledgements to the funding agencies and the computing centre that supported this work."
        ref = "1 Department of Chemical Engineering and Materials Science" + tail + "\n"
        other = "1Department of Chemical Engineering and Materials Science" + tail + "\n"
        rep = compare({"mineru": ref, "docling": other}, reference="mineru")
        self.assertEqual(rep.spots[0].verdict, "agree", rep.spots[0].numbers_differ)

    def test_unit_no_other_engine_produced_is_alone_not_disagree(self):
        # two engines lost a whole table: nobody contradicts the reference, they
        # simply have nothing there -- a different finding from a disagreement
        no_table = A.split("<table>")[0]
        rep = compare({"mineru": A, "quick": no_table, "docling": no_table}, reference="mineru")
        table = next(s for s in rep.spots if s.kind == "table")
        self.assertEqual(table.verdict, "alone")
        self.assertEqual(rep.counts["alone"], 1)
        self.assertEqual(rep.counts["disagree"], 0)
        self.assertIn("ALONE", render_report(rep))

    def test_tables_match_across_cell_spacing_and_math_notation(self):
        html_t = ("Preceding paragraph with enough words to count as usable text for the comparison of this document here.\n\n"
                  "<table><tr><td>Symbol</td><td>Definition</td></tr>"
                  "<tr><td>Rows(r)</td><td>Rows of linear system stored on rank r</td></tr>"
                  "<tr><td> $B_{\\mathrm{inj}}$ </td><td>injection bandwidth</td></tr></table>\n")
        pipe_t = ("Preceding paragraph with enough words to count as usable text for the comparison of this document here.\n\n"
                  "| Symbol | Definition |\n|---|---|\n| Rows ( r ) | Rows of linear system stored on rank r |\n"
                  "| B inj | injection bandwidth |\n")
        rep = compare({"mineru": html_t, "docling": pipe_t}, reference="mineru")
        table = next(s for s in rep.spots if s.kind == "table")
        self.assertEqual(table.verdict, "agree", table.as_dict())
        self.assertEqual(rep.counts["extra"], 0)

    def test_flattened_exponent_without_a_printed_power_needs_review(self):
        tail = " compared with the reference devices measured under the same conditions in the earlier study of the group."
        a = "A trap concentration of $(1.5 \\pm 1.4) \\times 10^{21}\\,\\mathrm{cm}^{-3}$ was found" + tail + "\n"
        b = "A trap concentration of ( 1.5 ± 1.4 ) × 10 21 cm -3 was found" + tail + "\n"
        rep = compare({"mineru": a, "docling": b}, reference="mineru")
        self.assertEqual(rep.spots[0].verdict, "disagree")
        self.assertTrue(rep.spots[0].numbers_differ)

    def test_greek_letter_read_as_cjk_in_a_table_is_a_disagreement(self):
        # two wrong cells in a hundred pass a 90 % cell match; a CJK character
        # where the others have a Greek letter never does (OCR class error)
        rows = "".join(f"<tr><td>{c}</td><td>{i}</td><td>{i * 2}</td><td>0</td></tr>" for i, c in enumerate("ABCDEFGHIJ"))
        good = "Header words to make the document long enough to be compared by the tool in this test case here.\n\n<table><tr><td>AZ</td><td>Θ</td><td>Ξ</td><td>Π</td></tr>" + rows + "</table>\n"
        bad = good.replace("<td>Ξ</td><td>Π</td>", "<td>三</td><td>Ⅱ</td>")
        rep = compare({"mineru": bad, "quick": good}, reference="mineru")
        table = next(s for s in rep.spots if s.kind == "table")
        self.assertEqual(table.verdict, "disagree", table.as_dict())

    def test_report_renders_critical_spots_first(self):
        # three different numbers -> disagree; marker's formula -> majority
        rep = compare({"mineru": A, "quick": B, "marker": D.replace("5 percent", "8 percent")}, reference="mineru")
        text = render_report(rep)
        self.assertLess(text.index("DISAGREE"), text.index("MAJORITY"))
        self.assertIn("quick", text)
        self.assertIn("engines: mineru, quick, marker", text)


class ScientificComparisonTests(unittest.TestCase):
    context = ("The following paragraph describes the experiment and the calibration "
               "used to obtain the measurements reported in this study under controlled conditions.")
    fixture_dir = ROOT / "tests" / "fixtures" / "golden"

    def readings(self, *texts):
        documents = {str(i): self.context + "\n\n" + t for i, t in enumerate(texts)}
        return compare(documents, "0")

    def test_real_table_self_comparison_and_swapped_min_max(self):
        f02 = (self.fixture_dir / "F02_tables.md").read_text(encoding="utf-8")
        control = compare({"a": f02, "b": f02}, "a")
        self.assertTrue(all(s.verdict == "agree" and not s.numbers_differ for s in control.spots))
        swapped = f02.replace(">0.12<", ">0.48<").replace(">0.48</td><td rowspan=1 colspan=1>eV",
                                                           ">0.12</td><td rowspan=1 colspan=1>eV")
        table = compare({"a": f02, "b": swapped}, "a").spots[-1]
        self.assertEqual(table.verdict, "disagree")
        self.assertEqual(set(table.numbers_differ), {"0.12", "0.48"})
        self.assertLess(table.sims["b"], 1)

    def test_f01_reversed_gap_and_hamiltonian_signs(self):
        f01 = (self.fixture_dir / "F01_formulas.md").read_text(encoding="utf-8")
        for old, new in [(r"\approx - 0", r"\approx + 0"), (r"H = -\sum", r"H = +\sum")]:
            with self.subTest(old=old):
                rep = compare({"a": f01, "b": f01.replace(old, new)}, "a")
                self.assertEqual(next(s for s in rep.spots if old in s.ref_text).verdict, "disagree")

    def test_missing_and_extra_equations_in_f01(self):
        full = (self.fixture_dir / "F01_formulas.md").read_text(encoding="utf-8")
        equation = next(u.text for u in split_units(full) if r"\tag{2}" in u.text)
        missing = full.replace(equation, "")
        for ref, other, verdict in [(full, missing, "alone"), (missing, full, "extra")]:
            with self.subTest(verdict=verdict):
                rep = compare({"a": ref, "b": other}, "a")
                self.assertEqual([s.ref_text for s in rep.spots if s.verdict == verdict], [equation])

    def test_quantities_are_bound_to_their_local_reading(self):
        stem = "The measured concentrations at the two electrodes were "
        for a, b in [
            ("2K or −2K and ∓2K", "2 K or 22 K and 72 K"),
            ("15 and 30", "30 and 15"),
            ("10 mV and 20 V", "10 V and 20 mV"),
            ("10 mV and 20 V", "10 MV and 20 V"),
            ("10 m/s and 20 V", "10 m/h and 20 V"),
            ("6.3e-8 units", "6.3e+8 units"),
            ("5 mg and 5 mg", "5 mg"),
        ]:
            with self.subTest(a=a, b=b):
                spot = self.readings(stem + a, stem + b).spots[-1]
                self.assertEqual(spot.verdict, "disagree")
                self.assertTrue(spot.numbers_differ)

    def test_local_numeric_error_is_not_exonerated_by_another_paragraph(self):
        later = "\n\nThe earlier measurements had a consistent calibration of 12 mV and 17 mV."
        a = "In the calibration experiment the peak voltage was 12 mV." + later
        b = a.replace("was 12 mV", "was 17 mV")
        spot = self.readings(a, b).spots[1]
        self.assertEqual(spot.verdict, "disagree")
        self.assertTrue(spot.numbers_differ)

    def test_changed_scientific_exponent_reaches_the_critical_report(self):
        stem = "The stable current measured at room temperature throughout the calibration was "
        for left, right in [("5 × 10⁻⁶", "5 × 10⁻⁵"), ("5 × 10⁻¹²", "5 × 10¹²"),
                            ("5 × 10⁶", "5 × 106"), ("5 × 10⁶", "5 × 10")]:
            with self.subTest(left=left, right=right):
                report = self.readings(stem + left + " A.", stem + right + " A.")
                spot = critical_first(report)[0]
                self.assertEqual(spot.verdict, "disagree")
                self.assertTrue(spot.numbers_differ)
                self.assertIn(left, render_report(report))
                self.assertIn(right, render_report(report))

    def test_equivalent_scientific_notation_in_prose_and_table_cells(self):
        for pattern in ["The measured current was {} A.", "| Current |\n|---|\n| {} A |"]:
            for value in ["5 × 10^{-6}", r"$5 \times 10^{-6}$", "5e-6"]:
                with self.subTest(pattern=pattern, value=value):
                    spot = self.readings(pattern.format("5 × 10⁻⁶"), pattern.format(value)).spots[-1]
                    self.assertEqual(spot.verdict, "agree")
                    self.assertFalse(spot.numbers_differ)

    def test_table_reports_the_changed_exponent_as_a_number(self):
        table = "| Current |\n|---|\n| 5 × 10⁻⁶ A |"
        spot = self.readings(table, table.replace("⁻⁶", "⁻⁵")).spots[-1]
        self.assertEqual(spot.verdict, "disagree")
        self.assertTrue(spot.numbers_differ)

    def test_html_superscript_in_a_table_preserves_the_power(self):
        html = "<table><tr><td>Sample current</td><td>2 × 10<sup>−12</sup> A</td></tr></table>"
        pipe = "| Sample current | 2 × 10⁻¹² A |"
        self.assertEqual(self.readings(html, pipe).spots[-1].verdict, "agree")
        for wrong in ["2 × 10⁻²", "2 × 10¹²", "2.0 × 10⁻¹²"]:
            with self.subTest(wrong=wrong):
                spot = self.readings(html, pipe.replace("2 × 10⁻¹²", wrong)).spots[-1]
                self.assertEqual(spot.verdict, "disagree")
                self.assertTrue(spot.numbers_differ)

    def test_numeric_superscript_in_display_math(self):
        self.assertEqual(self.readings("$$10⁻⁶$$", "$$10^{-6}$$").spots[-1].verdict, "agree")
        spot = self.readings("$$10⁻⁶$$", "$$10^{-5}$$").spots[-1]
        self.assertEqual(spot.verdict, "disagree")
        self.assertTrue(spot.numbers_differ)

    def test_added_or_omitted_negation_is_reviewable_in_similar_prose(self):
        stem = "Throughout the final stage of the controlled experiment we found that the sample "
        for positive, negative in [("was soluble", "was not soluble"),
                                   ("showed a response", "showed no response"),
                                   ("reached equilibrium", "never reached equilibrium"),
                                   ("did precipitate", "didn’t precipitate"),
                                   ("can dissolve", "cannot dissolve"),
                                   ("reacted with light", "reacted without light")]:
            for a, b in [(positive, negative), (negative, positive)]:
                with self.subTest(a=a, b=b):
                    left, right = stem + a + ".", stem + b + "."
                    report = self.readings(left, right)
                    spot = critical_first(report)[0]
                    self.assertEqual(spot.verdict, "disagree")
                    self.assertEqual(spot.per_engine, {"0": left, "1": right})
                    self.assertFalse(spot.numbers_differ)

    def test_contraction_and_expanded_negation_remain_equivalent(self):
        sentence = "The instruments confirmed that the material did not dissolve during the entire experiment."
        for contraction in ["didn't", "didn’t"]:
            self.assertEqual(self.readings(sentence, sentence.replace("did not", contraction)).spots[-1].verdict,
                             "agree")

    def test_negation_in_a_minority_reading_surfaces_in_the_report(self):
        sentence = "All samples remained stable throughout the procedure and the final mixture was soluble in water."
        negative = sentence.replace("was soluble", "was not soluble")
        report = self.readings(sentence, sentence, negative)
        self.assertEqual(report.spots[-1].verdict, "majority")
        self.assertIn(negative, render_report(report))

    def test_unchanged_quantities_assigned_to_different_samples(self):
        stem = "Throughout the calibration sequence the instruments recorded a stable response. "
        a = stem + "Sample A required 5 mV while sample B required 7 mV."
        b = stem + "Sample B required 5 mV while sample A required 7 mV."
        spot = self.readings(a, b).spots[-1]
        self.assertEqual(spot.verdict, "disagree")
        self.assertTrue(spot.numbers_differ)

    def test_table_unit_cells_keep_position_and_case(self):
        grid = "| Sample | Quantity | Unit |\n|---|---|---|\n" + "".join(
            f"| row {i} | 10 | {unit} |\n" for i, unit in enumerate(["mV"] * 10 + ["MV"]))
        alternate = grid.replace("| row 0 | 10 | mV", "| row 0 | 10 | MV").replace("| row 10 | 10 | MV",
                                                                                    "| row 10 | 10 | mV")
        self.assertEqual(self.readings(grid, alternate).spots[-1].verdict, "disagree")

    def test_local_operators_survive_flattened_math(self):
        stem = "The expression used to calculate the value of the measured parameter was "
        for a, b in [(r"$E_0 + i\Gamma$", "E0 - iΓ"), ("x − y", "x + y"),
                     ("5 m s", "5 ms"), (r"$5\,\text{m s}$", r"$5\,\text{ms}$")]:
            with self.subTest(a=a, b=b):
                self.assertEqual(self.readings(stem + a, stem + b).spots[-1].verdict, "disagree")

    def test_pipe_grid_preserves_trailing_empty_cells_and_signed_values(self):
        table = "| Field | Other |\n|---|---|\n| ---text ||\n| -- | -- |"
        self.assertEqual(split_units(table)[0].grid, [["Field", "Other"], ["---text", ""], ["--", "--"]])

    def test_table_lookup_stays_positional_when_every_cell_moves(self):
        rep = self.readings("| 0.12 | 0.48 |", "| 0.48 | 0.12 |")
        table = next(s for s in rep.spots if s.kind == "table")
        self.assertEqual(table.verdict, "disagree")
        self.assertEqual(table.sims["1"], 0)

    def test_duplicate_extra_equations_are_visible_individually(self):
        other = A + "\n$$Q=5$$\n\n$$Q=5$$"
        extras = [s.ref_text for s in self.readings(A, other).spots if s.verdict == "extra"]
        self.assertEqual(extras, ["$$Q=5$$"] * 2)

    def test_table_math_keeps_the_role_of_a_script(self):
        a = "| Name | Expression |\n|---|---|\n| Value | $x^2$ |"
        table = self.readings(a, a.replace("^", "_")).spots[-1]
        self.assertEqual(table.verdict, "disagree")

    def test_printed_equation_numbers_are_reviewable(self):
        rep = self.readings(r"$$ a+b=c \tag{2} $$", r"$$ a+b=c \tag{3} $$")
        self.assertEqual(rep.spots[-1].verdict, "disagree")
        self.assertEqual(rep.spots[-1].numbers_differ, ["2", "3"])

    def test_mixed_paragraph_boundaries_still_allow_pairwise_agreement(self):
        for parts in [(A, C, A), (C, A, C)]:
            rep = self.readings(*parts)
            self.assertTrue(all(s.verdict == "agree" for s in rep.spots))

    def test_two_against_two_has_no_faltering_engine_or_majority(self):
        rep = self.readings(A, A, B, B)
        spot = next(s for s in rep.spots if "percent" in s.ref_text)
        self.assertEqual(spot.verdict, "disagree")
        self.assertEqual(spot.faltering, [])

    def test_overlapping_agreement_pairs_do_not_imply_consensus(self):
        stem = "The experimental measurements followed the established procedure for each "
        centre = stem + "XXXXXXXX YYYYYYYY."
        left = stem + "AAAAAAAA YYYYYYYY."
        right = stem + "XXXXXXXX BBBBBBBB."
        for first, second, third in [(centre, left, right), (left, right, centre)]:
            spot = self.readings(first, second, third).spots[-1]
            self.assertEqual(spot.verdict, "disagree")
            self.assertEqual(spot.faltering, [])


if __name__ == "__main__":
    unittest.main()
