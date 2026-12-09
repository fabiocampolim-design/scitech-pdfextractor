# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Class regressions from the second text-core review."""
from pathlib import Path
import subprocess
import json
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'tests' / 'fixtures')]
from compare import compare, split_units  # noqa: E402
from figure_links import image_urls, mineru_asset  # noqa: E402
from latexnorm import canonical, pretty  # noqa: E402
from postprocess import process  # noqa: E402
from score import score  # noqa: E402
from build_fixtures import render  # noqa: E402
from spec import FIXTURES  # noqa: E402

PAD = ' The remaining text of this paragraph is identical in both readings and certainly long enough to align reliably for every comparison performed here.'


class SecondTextReviewTests(unittest.TestCase):
    def verdict(self, left, right):
        return compare({'a': left + PAD, 'b': right + PAD}, 'a').spots[0]

    def test_ambiguous_accent_classes_stay_literal_even_with_ot1_evidence(self):
        readings = [
            'We´re sure you´re right; I´m done; we´ll see.',
            'Y´all and y´all; ma´am and Ma´am; d´you know.',
            'O´Neill and O´Connor; rock´n´roll.',
            'L´analyse de l´eau; qu´il y a; dell´acqua.',
            'the x´y plane and f´g product; A´a',
            r'\*\*Newton\*\*´s law; (Fermi)´s rule; $x$´s value.',
            r'On L\`eau du lac and O\`Neill.',
            'Newton´sche Mechanik; the ´alpha´ phase and ¨open¨ form.',
            r'Explicit-looking don\'t and it\'s are still contractions.',
        ]
        for evidence in ['', 'Mart´ınez and Fran¸cois.\n\n']:
            for reading in readings:
                with self.subTest(evidence=evidence, reading=reading):
                    out, report = process(evidence + reading + '\n')
                    self.assertTrue(out.endswith(reading + '\n'), out)
                    self.assertGreater(report['pending_review'], 0)

    def test_all_standalone_scientific_spacing_marks_remain_proposals(self):
        for evidence in ['', 'Mart´ınez and Fran¸cois.\n\n']:
            for mark, lower, upper in [('´', 'e', 'E'), ('`', 'a', 'A'), ('¨', 'a', 'A'),
                                       ('˜', 'n', 'N'), ('ˆ', 'h', 'H'), ('¸', 'c', 'C'),
                                       ('ˇ', 's', 'S'), ('˚', 'a', 'A'), ('¯', 'e', 'E'),
                                       ('˘', 'a', 'A'), ('˙', 'x', 'E'), ('˝', 'o', 'O')]:
                for base in (lower, upper):
                    reading = f'The quantity {mark}{base} was recorded.'
                    with self.subTest(evidence=evidence, mark=mark, base=base):
                        out, report = process(evidence + reading + '\n')
                        self.assertTrue(out.endswith(reading + '\n'), out)
                        self.assertGreater(report['pending_review'], 0)

    def test_nonacute_uppercase_bases_and_short_prime_contexts_are_ambiguous(self):
        for evidence in ['', 'Mart´ınez and Fran¸cois.\n\n']:
            for reading in ['The operator x˙y is defined.', 'The expression Ω¨o is printed.',
                            'The operator x¯yz is defined.', 'The label q¨A is printed.']:
                with self.subTest(evidence=evidence, reading=reading):
                    out, report = process(evidence + reading + '\n')
                    self.assertTrue(out.endswith(reading + '\n'), out)
                    self.assertGreater(report['pending_review'], 0)

    def test_initial_nonacute_accents_need_ot1_and_a_lowercase_word_continuation(self):
        reading = 'Dr. ˇsimek attended.'
        out, report = process(reading + '\n')
        self.assertEqual(out, reading + '\n')
        self.assertGreater(report['pending_review'], 0)
        evidence = 'Mart´ınez and Fran¸cois.\n\n'
        self.assertTrue(process(evidence + reading + '\n')[0].endswith('Dr. šimek attended.\n'))
        self.assertEqual(process('Use <sup>˚</sup>A as printed.\n')[0], 'Use Å as printed.\n')
        self.assertEqual(process('M¨uller and fa¸cade.\n')[0], 'Müller and façade.\n')

    def test_spacing_acute_and_grave_need_independent_encoding_evidence(self):
        for source in ['Universit´e', r'Lef\`evre', 'Gen`eve']:
            with self.subTest(source=source):
                out, report = process(source + '\n')
                self.assertEqual(out, source + '\n')
                self.assertEqual(report['accents'], 0)
                self.assertGreater(report['pending_review'], 0)

    def test_every_fixture_retains_its_delivered_reading_from_native_raw(self):
        fx = ROOT / 'tests' / 'fixtures'
        for path in sorted((fx / 'golden_raw').glob('*.md')):
            with self.subTest(fixture=path.stem):
                blocks = json.loads(path.with_suffix('.blocks.json').read_text())
                out, _ = process(path.read_text(), blocks)
                out = image_urls(out, lambda image: mineru_asset(image, path.stem))
                self.assertEqual(out, (fx / 'golden' / path.name).read_text())

    def test_scientific_letter_case_is_significant_without_an_adjacent_number(self):
        for left, right in [('meV', 'MeV'), ('mSv', 'MSv'), ('Co', 'CO'), ('A', 'a'), ('pH', 'PH')]:
            with self.subTest(left=left):
                self.assertEqual(self.verdict('We measured ' + left + ' for each sample.',
                                              'We measured ' + right + ' for each sample.').verdict, 'disagree')

    def test_explicit_unit_separators_survive_canonicalization_and_scoring(self):
        for separator in [r'\,', r'\;', r'\ ', '~']:
            with self.subTest(separator=separator):
                left, right = r'5\,\mathrm{m' + separator + r's^{-1}}', r'5\,\mathrm{ms^{-1}}'
                self.assertNotEqual(canonical(left), canonical(right))
                self.assertEqual(self.verdict('Speed $' + left + '$.', 'Speed $' + right + '$.').verdict, 'disagree')
                self.assertLess(score('$$' + right + '$$', {'paragraphs': [], 'sections': [], 'tables': [], 'formulas': [{'latex': left, 'display': True}]})['formula_exact'], 1)

    def test_delivery_keeps_script_group_before_following_letter_or_digit(self):
        for source, expected in [('x ^ { 2 } 3', 'x^{2}3'), ('10 ^ { 3 } 0', '10^{3}0'),
                                 (r'\alpha _ { 1 } 2', r'\alpha_{1}2'), ('x _ { n } y', 'x_{n}y')]:
            with self.subTest(source=source):
                self.assertEqual(pretty(source), expected)
        self.assertEqual(canonical('x_{1}2'), canonical('x_12'))

    def test_both_currency_directions_preserve_words_and_following_math(self):
        for prices in ['Costs 5$ and 10$ per unit.', 'Costs 5$ or 10$ per unit.',
                       'Costs $5 and the refill $10 per unit.']:
            with self.subTest(prices=prices):
                self.assertEqual(process(prices + ' Use $x _ { 1 }$.\n')[0], prices + ' Use $x_1$.\n')
                escaped = prices.replace('$', r'\$')
                spot = self.verdict(prices, escaped)
                self.assertEqual(spot.verdict, 'agree')
                self.assertEqual(spot.numbers_differ, [])

    def test_harmless_visible_typography_agrees_without_numeric_conflicts(self):
        pairs = [('The coefficient is significant.', 'The coeﬃcient is signiﬁcant.'),
                 ('The partitionings are listed.', 'The <u>partitionings</u> are listed.'),
                 ('The partitionings are listed.', '<span id="page-2-0"></span>The partitionings are listed.'),
                 ('A & B were below 5 < 10.', 'A &amp; B were below 5 &lt; 10.'),
                 ('The range was 5–10 K.', 'The range was 5-10 K.'),
                 ('The length was 5 µm.', 'The length was 5 μm.')]
        for left, right in pairs:
            with self.subTest(left=left):
                spot = self.verdict(left, right)
                self.assertEqual(spot.verdict, 'agree')
                self.assertEqual(spot.numbers_differ, [])
        for left, right in [(r'x\le y', r'x\leq y'), (r'x\to y', r'x\rightarrow y'), ("x'", r'x^{\prime}')]:
            with self.subTest(left=left):
                self.assertEqual(canonical(left), canonical(right))

    def test_html_scripts_retain_roles_and_match_explicit_tex_scripts(self):
        for left, right in [('x<sup>2</sup>', 'x<sub>2</sub>'),
                            ('x<sup>2</sup>', 'x2')]:
            with self.subTest(left=left, right=right):
                self.assertEqual(self.verdict('The value is ' + left + '.', 'The value is ' + right + '.').verdict, 'disagree')
        for left, right in [(r'Water (H<sub>2</sub>O)', r'Water ($\mathrm{H_2O}$)'),
                            (r'This was shown earlier<sup>12</sup>', r'This was shown earlier $^{12}$')]:
            with self.subTest(left=left):
                self.assertEqual(self.verdict(left, right).verdict, 'agree')

    def test_typography_normalization_keeps_scientific_angle_and_alphabet_content(self):
        for left, right in [('The order x<y>z applies.', 'The order xz applies.'),
                            ('The domain ℝ is used.', 'The domain R is used.')]:
            with self.subTest(left=left):
                self.assertEqual(self.verdict(left, right).verdict, 'disagree')

    def test_absolute_value_and_norm_sentences_are_prose(self):
        for text in ['|x| < 1 holds here', '||x|| is the norm', '|ψ⟩ is the state']:
            with self.subTest(text=text):
                self.assertEqual(split_units(text)[0].kind, 'para')

    def test_literal_math_and_double_quotes_do_not_hide_real_images(self):
        source = "Use ``quotes'' here ![](images/a.jpg) and `x` there"
        self.assertIn('paper_assets/a.jpg', image_urls(source, lambda p: mineru_asset(p, 'paper')))
        for source in [r'$x ![a](b) y$', r'$$x ![a](b) y$$', r'\(x ![a](b) y\)']:
            with self.subTest(source=source):
                self.assertEqual(image_urls(source, lambda p: Path('moved') / p), source)

    def test_markdown_escaped_punctuation_destinations_resolve_before_rebasing(self):
        for source, target in [(r'![a](images/a\_b.jpg)', 'paper_assets/a_b.jpg'),
                               (r'![a](images/../images/a.jpg)', 'paper_assets/a.jpg'),
                               (r'![a](./images/a.jpg)', 'paper_assets/a.jpg')]:
            with self.subTest(source=source):
                self.assertEqual(image_urls(source, lambda p: mineru_asset(p, 'paper')), f'![a]({target})')

    def test_fixture_truth_derives_all_printed_accents(self):
        for fx in FIXTURES:
            if fx['id'].startswith('F03'):
                truth = render(fx)[1]
                self.assertIn('Educação', truth['accented_words'])
                self.assertFalse(any('\\' in word for word in truth['accented_words']))

    def test_prime_alias_does_not_reinterpret_text_punctuation(self):
        self.assertNotEqual(canonical(r"\text{don't}"), canonical(r"\text{don^{\prime}t}"))
        self.assertNotEqual(canonical(r"\mathrm{ft'}"), canonical(r"\mathrm{ft^{\prime}}"))

    def test_grouping_before_a_script_keeps_the_script_scope(self):
        self.assertNotEqual(canonical('{a+b}^2'), canonical('a+b^2'))
        self.assertNotEqual(canonical('{xy}_1'), canonical('xy_1'))

    def test_nested_formula_normalization_is_bounded_and_keeps_content(self):
        script = "import sys;sys.path.insert(0,'tools');from latexnorm import canonical;" \
                 "assert canonical('{'*8000+'x'+'}'*8000)=='x';" \
                 "assert canonical('\\\\frac{'*8000+'x').endswith('x')"
        subprocess.run([sys.executable, '-c', script], cwd=ROOT, timeout=3, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)


if __name__ == '__main__':
    unittest.main()
