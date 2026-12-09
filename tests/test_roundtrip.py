# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Tests for tools/roundtrip.py.

Always: bbox conversion, ink similarity on synthetic masks (identical > shifted
> different), text/number recall helpers.
When pdflatex is present: the element round trip on the committed F01 golden
sidecar must compile every formula, score the correct ones above the flag
threshold and rank the known-wrong block (equation 2: bra-ket bars lost,
matrix row dropped) lowest.
When pandoc + xelatex are present: the document round trip of the F01 golden
Markdown must compile and recall most words.
"""
import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "tools"))
import roundtrip as rt  # noqa: E402


def _np():
    try:
        import numpy as np
        return np
    except ImportError:  # pragma: no cover
        return None


class GeometryTests(unittest.TestCase):
    def test_permille_bbox_to_points(self):
        self.assertEqual([round(v) for v in rt.bbox_to_points([76, 780, 480, 853], 612, 792)],
                         [47, 618, 294, 676])


class InkSimilarityTests(unittest.TestCase):
    def setUp(self):
        self.np = _np()
        if self.np is None:
            self.skipTest("numpy not installed")

    def _glyphs(self, seed: int, n: int = 6):
        rng = self.np.random.default_rng(seed)
        m = self.np.zeros((40, 200), dtype=self.np.uint8)
        for k in range(n):
            x, y = 10 + k * 30 + rng.integers(0, 4), 8 + rng.integers(0, 6)
            m[y:y + 20, x:x + 12] = 1
            m[y + 5:y + 8, x + 12:x + 24] = 1
        return m

    def test_identical_scores_one(self):
        a = self._glyphs(1)
        score = rt.ink_similarity(a, a.copy())
        self.assertIs(type(score), float)
        self.assertGreaterEqual(score, 0.99)

    def test_shift_is_tolerated_but_missing_ink_is_not(self):
        a = self._glyphs(1)
        shifted = self.np.roll(a, 2, axis=1)          # same ink, moved: crop-to-ink makes it identical
        missing = a.copy()
        missing[:, 100:] = 0                           # last glyphs dropped (a lost matrix row, say)
        different = self._glyphs(7, n=3)
        s_same, s_shift, s_miss, s_diff = (rt.ink_similarity(a, x) for x in (a, shifted, missing, different))
        self.assertGreaterEqual(s_shift, 0.99)
        self.assertGreater(s_same, s_miss)
        self.assertGreater(s_miss, s_diff)
        self.assertLess(s_diff, 0.5)

    def test_empty_mask_scores_zero(self):
        self.assertEqual(rt.ink_similarity(self._glyphs(1), self.np.zeros((10, 10), dtype=self.np.uint8)), 0.0)


class RecallHelperTests(unittest.TestCase):
    def test_numbers_and_words(self):
        self.assertEqual(rt._numbers("E = -0.2 eV at 4.2 K, 6.3e8 messages, ref [12]"), {"-0.2", "4.2", "6.3e8", "12"})
        self.assertEqual(rt._words("The Schrödinger equation is"), {"the", "schrödinger", "equation"})

    def test_comments_do_not_join_dollars_into_a_display_or_change_its_body(self):
        self.assertEqual(rt.display_formulas(r"$<!-- comment -->$"), [])
        self.assertEqual(rt.display_formulas(r"\[x<!--literal-->+1\]"), ["x<!--literal-->+1"])

    def test_escaped_dollars_cannot_close_a_display(self):
        self.assertEqual(rt.display_formulas(r"$$broken\$$"), [""])

    def test_number_occurrences_count_repeats_and_do_not_reuse_observed_values(self):
        self.assertEqual(rt.number_occurrence_metrics("7 7 7 12", "7 12 12 99"), {
            "number_occurrence_recall": 0.5,
            "n_number_occurrences_original": 4,
            "n_number_occurrences_retained": 2,
            "n_number_occurrences_missing": 2,
            "n_number_occurrences_extra": 2,
            "missing_number_occurrences": {"7": 2},
            "extra_number_occurrences": {"12": 1, "99": 1},
        })

    def test_number_occurrences_without_original_numbers_have_no_recall(self):
        metrics = rt.number_occurrence_metrics("empty original", "7 7")
        self.assertIsNone(metrics["number_occurrence_recall"])
        self.assertEqual(metrics["n_number_occurrences_original"], 0)
        self.assertEqual(metrics["n_number_occurrences_extra"], 2)


class ValidationStatusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.pdf = FX / "pdf" / "F01_formulas.pdf"
        self.blocks = FX / "golden" / "F01_formulas.blocks.json"
        self.md = FX / "golden" / "F01_formulas.md"
        for tool in ("bwrap", "prlimit"):
            executable = shutil.which(tool)
            if executable:
                (self.work / tool).symlink_to(executable)

    def cli(self, command, *args):
        report = self.work / "report.json"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "roundtrip.py"), command, "--pdf", str(self.pdf),
             "--out", str(report), "--work", str(self.work / "render"), *map(str, args)],
            env={**os.environ, "PATH": str(self.work)}, capture_output=True, text=True,
        )
        self.assertTrue(report.is_file(), proc.stderr)
        return proc, json.loads(report.read_text())

    def require_isolation(self):
        job = self.work / "probe"
        job.mkdir()
        try:
            rt.run_isolated(["/usr/bin/true"], job, timeout=5)
        except rt.IsolationUnavailable as exc:
            self.skipTest(str(exc))

    def test_missing_tex_reports_no_checks_and_no_positive_verdicts(self):
        proc, report = self.cli("elements", "--content-list", self.blocks)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual((report["status"], report["n_checked"], report["n_unavailable"]),
                         ("unavailable", 0, 6))
        self.assertTrue(all(i["flag"] is None and i["status"] == "unavailable" for i in report["items"]))
        self.assertNotIn(" ok ", proc.stdout.lower())
        self.assertIn("pdflatex", report["error"])

    def test_present_tex_without_isolation_is_unavailable_and_never_runs(self):
        pdflatex = self.work / "pdflatex"
        marker = self.work / "unsafe-launch"
        pdflatex.write_text(f"#!/bin/sh\n/usr/bin/touch {marker}\nexit 1\n")
        pdflatex.chmod(0o755)
        if (self.work / "bwrap").exists():
            (self.work / "bwrap").unlink()
        proc, report = self.cli("elements", "--content-list", self.blocks)
        self.assertEqual((proc.returncode, report["status"], report["n_checked"]), (2, "unavailable", 0))
        self.assertIn("bubblewrap", report["error"])
        self.assertFalse(marker.exists())
        self.assertTrue(all(i["flag"] is None for i in report["items"]))

    def test_present_pandoc_without_isolation_is_unavailable_and_never_runs(self):
        pandoc = self.work / "pandoc"
        marker = self.work / "unsafe-launch"
        pandoc.write_text(f"#!/bin/sh\n/usr/bin/touch {marker}\nexit 1\n")
        pandoc.chmod(0o755)
        (self.work / "xelatex").symlink_to(pandoc)
        if (self.work / "bwrap").exists():
            (self.work / "bwrap").unlink()
        proc, report = self.cli("document", "--md", self.md)
        self.assertEqual((proc.returncode, report["status"], report["compiled"]), (2, "unavailable", False))
        self.assertIn("bubblewrap", report["error"])
        self.assertFalse(marker.exists())

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "pymupdf needed")
    def test_missing_document_checker_and_failed_compile_have_distinct_exit_codes(self):
        proc, report = self.cli("document", "--md", self.md)
        self.assertEqual((proc.returncode, report.get("status")), (2, "unavailable"))
        self.assertIn("pandoc", report["error"])
        pandoc = self.work / "pandoc"
        pandoc.write_text("#!/bin/sh\necho 'invalid formula' >&2\nexit 1\n")
        pandoc.chmod(0o755)
        proc, report = self.cli("document", "--md", self.md)
        self.assertEqual((proc.returncode, report["status"]), (2, "unavailable"))
        self.assertIn("xelatex", report["error"])
        self.require_isolation()
        (self.work / "xelatex").symlink_to(pandoc)
        proc, report = self.cli("document", "--md", self.md)
        self.assertEqual((proc.returncode, report["status"]), (1, "failed"))
        self.assertFalse(report["compiled"])
        self.assertIn("invalid formula", report["error"])

    def test_delivered_f01_equations_match_their_source_blocks_without_tex(self):
        proc, report = self.cli("elements", "--content-list", self.blocks, "--md", self.md)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(report["md_sha256"], hashlib.sha256(self.md.read_bytes()).hexdigest())
        self.assertEqual(report.get("pdf_sha256"), hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(report.get("content_list_sha256"), hashlib.sha256(self.blocks.read_bytes()).hexdigest())
        self.assertEqual([i["markdown_index"] for i in report["items"]], list(range(6)))
        self.assertTrue(all(i["index"] is not None for i in report["items"]))
        self.assertIn(r"H = -\sum_n", report["items"][0]["latex"])

    @unittest.skipUnless(importlib.util.find_spec("pymupdf") and _np() is not None, "pymupdf and numpy needed")
    def test_edited_numbered_equation_renders_delivered_text_and_flags_mismatch(self):
        md = self.work / "edited.md"
        md.write_text(r"$$Z\tag{1}$$")
        import pymupdf
        rendered = self.work / "one-glyph.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 40), "Z")
            doc.save(rendered)

        def render(latex, *args, **kwargs):
            return rendered if latex == r"Z\tag{1}" else None

        with mock.patch.object(rt.shutil, "which", return_value="/pdflatex"), \
                mock.patch.object(rt, "render_latex", side_effect=render):
            report = rt.check_elements(self.pdf, self.blocks, self.work, md=md)
        self.assertEqual(report["n_checked"], 1)
        self.assertEqual(report["n_unavailable"], 5)
        item, = [i for i in report["items"] if i["markdown_index"] is not None]
        self.assertEqual((item["status"], item["flag"], item["compiles"]), ("completed", True, True))
        self.assertIs(item["flag"], True)
        self.assertEqual(report["n_flagged"], 1)
        json.dumps(report, allow_nan=False)
        self.assertLess(item["similarity"], 0.5)
        self.assertTrue(all(i["flag"] is None for i in report["items"] if i["markdown_index"] is None))

    def test_inserted_duplicated_and_removed_formulas_are_never_paired_by_position(self):
        md = self.work / "ambiguous.md"
        md.write_text("$$q$$\n\n$$q$$\n\n$$inserted$$\n\n```\n$$removed$$\n```\n<!-- $$removed$$ -->\n")
        blocks = self.work / "sidecar.json"
        blocks.write_text(json.dumps([{"type": "equation", "page_idx": 0,
                                       "bbox": [10, 10, 40, 40], "text": formula}
                                      for formula in ["q", "removed"]]))
        proc, report = self.cli("elements", "--content-list", blocks, "--md", md)
        self.assertEqual((proc.returncode, report["n_checked"]), (2, 0))
        self.assertEqual(sorted(i["markdown_index"] for i in report["items"] if i["markdown_index"] is not None),
                         [0, 1, 2])
        self.assertTrue(all(i["index"] is None or i["markdown_index"] is None for i in report["items"]))
        self.assertTrue(all(i["flag"] is None for i in report["items"]))

    @unittest.skipUnless(importlib.util.find_spec("pymupdf") and _np() is not None, "pymupdf and numpy needed")
    def test_renderer_failure_persists_failed_result(self):
        self.require_isolation()
        pdflatex = self.work / "pdflatex"
        pdflatex.write_text("#!/bin/sh\nexit 1\n")
        pdflatex.chmod(0o755)
        proc, report = self.cli("elements", "--content-list", self.blocks)
        self.assertEqual((proc.returncode, report.get("status")), (1, "failed"))
        self.assertEqual((report["n_checked"], report["n_not_compiling"]), (0, 6))
        self.assertTrue(all(i["status"] == "failed" and i["flag"] for i in report["items"]))

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "pymupdf needed")
    def test_successful_document_conversion_measures_text_in_regenerated_pdf(self):
        self.require_isolation()
        import pymupdf
        converted = self.work / "converted.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((36, 36), "Schrodinger equation")
            doc.save(converted)
        pandoc = self.work / "pandoc"
        encoded = base64.b64encode(converted.read_bytes()).decode("ascii")
        pandoc.write_text(f"#!/bin/sh\nprintf '%s' '{encoded}' | /usr/bin/base64 -d > \"$3\"\n")
        pandoc.chmod(0o755)
        (self.work / "pandoc.pdf").symlink_to(converted)
        (self.work / "xelatex").symlink_to(pandoc)
        proc, report = self.cli("document", "--md", self.md)
        self.assertEqual((proc.returncode, report["status"], report["compiled"]), (0, "completed", True))
        self.assertGreater(report["word_recall"], 0)
        self.assertLess(report["word_recall"], 1)
        self.assertEqual(report["number_recall"], 0)

    def test_render_latex_runs_in_isolation_and_keeps_the_shell_escape_deadline(self):
        with mock.patch.object(rt, "run_isolated", create=True) as run:
            run.return_value = subprocess.CompletedProcess([], 1, "", "invalid formula")
            self.assertIsNone(rt.render_latex("x", self.work, "formula"))
        run.assert_called_once()
        arguments, job = run.call_args.args[:2]
        self.assertEqual(arguments[0], "pdflatex")
        self.assertIn("-no-shell-escape", arguments)
        self.assertEqual(job.parent, self.work.resolve())
        self.assertEqual(run.call_args.kwargs["timeout"], 60)

    def test_formula_render_never_accepts_a_stale_pdf_from_an_earlier_job(self):
        stale = self.work / "formula.pdf"
        stale.write_bytes(b"previous PDF")
        with mock.patch.object(rt, "run_isolated") as run:
            run.return_value = subprocess.CompletedProcess([], 0, "", "")
            self.assertIsNone(rt.render_latex("x", self.work, "formula"))
        self.assertEqual(stale.read_bytes(), b"previous PDF")
        self.assertNotEqual(run.call_args.args[1], self.work)

    def test_formula_output_symlink_cannot_make_the_host_read_a_private_file(self):
        private = self.work / "private.pdf"
        private.write_bytes(b"private host bytes")

        def compile_formula(command, job, **kwargs):
            (job / "formula.pdf").symlink_to(private)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(rt, "run_isolated", side_effect=compile_formula):
            self.assertIsNone(rt.render_latex("x", self.work, "formula"))

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "pymupdf needed")
    def test_document_output_symlink_is_rejected_before_reading_host_pdf(self):
        def compile_document(command, job, **kwargs):
            (job / "roundtrip.pdf").symlink_to(self.pdf)
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(rt.shutil, "which", side_effect=lambda name: "/" + name), \
                mock.patch.object(rt, "run_isolated", side_effect=compile_document):
            report = rt.check_document(self.pdf, self.md, self.work)
        self.assertEqual((report["status"], report["compiled"]), ("failed", False))
        self.assertIn("regular PDF", report["error"])

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "pymupdf needed")
    def test_document_worker_keeps_original_metrics_fingerprints_and_number_occurrences(self):
        import pymupdf
        source = self.work / "source.pdf"
        md = self.work / "source.md"
        md.write_text("sample 7 12 12 99")
        with pymupdf.open() as doc:
            doc.new_page().insert_text((36, 36), "sample 7 7 7 12")
            doc.save(source)

        def compile_document(command, job, **kwargs):
            self.assertIn("--pdf-engine-opt=-no-shell-escape", command)
            self.assertEqual(kwargs["timeout"], 300)
            self.assertEqual(kwargs["executables"], ["/xelatex"])
            with pymupdf.open() as doc:
                doc.new_page().insert_text((36, 36), "sample 7 12 12 99")
                doc.save(job / "roundtrip.pdf")
            return subprocess.CompletedProcess(command, 0, "", "")

        with mock.patch.object(rt.shutil, "which", side_effect=lambda name: "/" + name), \
                mock.patch.object(rt, "run_isolated", create=True, side_effect=compile_document):
            report = rt.check_document(source, md, self.work)
        self.assertEqual(report["status"], "completed", report["error"])
        self.assertEqual(report["pdf_sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertEqual(report["md_sha256"], hashlib.sha256(md.read_bytes()).hexdigest())
        self.assertEqual((report["number_recall"], report["n_numbers_original"]), (1.0, 2))
        self.assertEqual(report["number_occurrence_recall"], 0.5)
        self.assertEqual(report["n_number_occurrences_missing"], 2)
        self.assertEqual(report["n_number_occurrences_extra"], 2)

    def test_invalid_sidecar_and_unlocated_equation_have_visible_outcomes(self):
        blocks = self.work / "sidecar.json"
        blocks.write_text("{}")
        proc, report = self.cli("elements", "--content-list", blocks)
        self.assertEqual((proc.returncode, report.get("status")), (1, "failed"))
        blocks.write_text(json.dumps([{"type": "equation", "text": "$$x$$"}]))
        proc, report = self.cli("elements", "--content-list", blocks)
        self.assertEqual((proc.returncode, report["n_unavailable"]), (2, 1))
        self.assertIsNone(report["items"][0]["flag"])

    def test_invalid_render_settings_are_rejected_before_input_or_work_creation(self):
        for dpi, threshold in [(-5, 0.5), (1000000, 0.5), (True, 0.5),
                               (150, float("nan")), (150, float("inf")), (150, -1), (150, 2)]:
            with self.subTest(dpi=dpi, threshold=threshold):
                with self.assertRaisesRegex(ValueError, "dpi|threshold"):
                    rt.check_elements(self.work / "missing.pdf", self.work / "missing.json",
                                      self.work / "uncreated", dpi=dpi, threshold=threshold)
        self.assertFalse((self.work / "uncreated").exists())

    def test_cli_rejects_nonfinite_or_out_of_range_settings_without_writes(self):
        for option, value in [("--dpi", "-5"), ("--dpi", "1000000"), ("--threshold", "nan"),
                              ("--threshold", "inf"), ("--threshold", "-1"), ("--threshold", "2")]:
            with self.subTest(option=option, value=value):
                destination = self.work / "invalid-report.json"
                proc = subprocess.run([sys.executable, str(ROOT / "tools" / "roundtrip.py"), "elements",
                                       "--pdf", str(self.pdf), "--content-list", str(self.blocks),
                                       "--out", str(destination), "--work", str(self.work / "uncreated"),
                                       option, value], capture_output=True, text=True,
                                      env={**os.environ, "PATH": str(self.work)})
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn(option[2:], proc.stderr)
                self.assertFalse(destination.exists())
                self.assertFalse((self.work / "uncreated").exists())

    @unittest.skipUnless(importlib.util.find_spec("pymupdf") and _np() is not None, "pymupdf and numpy needed")
    def test_native_render_error_keeps_a_failed_item_and_checks_later_formulas(self):
        import pymupdf
        rendered = self.work / "rendered.pdf"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 40), "Z")
            doc.save(rendered)
        calls = 0

        def render(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise pymupdf.mupdf.FzErrorLimit("bounded synthetic native rendering failure")
            return rendered

        with mock.patch.object(rt.shutil, "which", return_value="/pdflatex"), \
                mock.patch.object(rt, "render_latex", side_effect=render):
            try:
                report = rt.check_elements(self.pdf, self.blocks, self.work)
            except pymupdf.mupdf.FzErrorBase as exc:
                self.fail(f"A native renderer error escaped instead of being saved per item: {exc}")
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["items"][0]["status"], "failed")
        self.assertIn("native rendering failure", report["items"][0]["error"])
        self.assertTrue(report["items"][0]["flag"])
        self.assertEqual(report["n_checked"], 5)
        json.dumps(report, allow_nan=False)


@unittest.skipUnless(shutil.which("pdflatex") and _np() is not None, "pdflatex and numpy needed")
class ElementRoundTripTests(unittest.TestCase):
    def test_f01_golden_ranks_the_broken_equation_lowest(self):
        if importlib.util.find_spec("pymupdf") is None:  # pragma: no cover
            self.skipTest("pymupdf not installed")
        sidecar = FX / "golden" / "F01_formulas.blocks.json"
        self.assertTrue(sidecar.exists(), "commit the F01 sidecar with run_fixtures.py --refresh-golden")
        temporary = tempfile.TemporaryDirectory(prefix="pdfx_rt_")
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)
        rep = rt.check_elements(FX / "pdf" / "F01_formulas.pdf", sidecar, work)
        self.assertEqual(rep["n_checked"], 6)
        self.assertEqual(rep["n_not_compiling"], 0)
        sims = {it["index"]: it["similarity"] for it in rep["items"]}
        broken = min(sims, key=sims.get)
        self.assertIn(r"\left. \chi \right.", rep["items"][[it["index"] for it in rep["items"]].index(broken)]["latex"])
        self.assertLess(sims[broken], 0.5)
        others = [s for i, s in sims.items() if i != broken]
        self.assertGreaterEqual(min(others), 0.5, sims)
        (work / "report.json").write_text(json.dumps(rep), encoding="utf-8")


@unittest.skipUnless(shutil.which("pandoc") and shutil.which("xelatex"), "pandoc and xelatex needed")
class DocumentRoundTripTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("pandoc") and shutil.which("xelatex") and shutil.which("bwrap"),
                         "pandoc, xelatex and bwrap needed")
    def test_reference_and_html_images_are_removed_before_text_roundtrip(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            pdf = work / "source.pdf"
            with pymupdf.open() as source:
                source.new_page().insert_text((40, 40), "Measured value 42")
                source.save(pdf)
            md = work / "reading.md"
            md.write_text('Measured value 42\n\n![plot][fig]\n\n[fig]: missing.png\n\n<img src="also-missing.png">')
            run = rt.run_isolated
            def inspect_input(command, job, **kwargs):
                self.assertNotIn("![plot][fig]", (job / "roundtrip.md").read_text())
                self.assertNotIn("<img", (job / "roundtrip.md").read_text())
                return run(command, job, **kwargs)
            with mock.patch.object(rt, "run_isolated", side_effect=inspect_input):
                report = rt.check_document(pdf, md, work)
            self.assertEqual(report["status"], "completed", report["error"])
            self.assertEqual(report["number_occurrence_recall"], 1)
            self.assertEqual(list(work.glob("document-*")), [])

    def test_f01_golden_compiles_and_recalls_words(self):
        if importlib.util.find_spec("pymupdf") is None:  # pragma: no cover
            self.skipTest("pymupdf not installed")
        temporary = tempfile.TemporaryDirectory(prefix="pdfx_doc_")
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)
        rep = rt.check_document(FX / "pdf" / "F01_formulas.pdf", FX / "golden" / "F01_formulas.md", work)
        self.assertTrue(rep["compiled"], rep["error"])
        self.assertGreaterEqual(rep["word_recall"], 0.9)

    @unittest.skipUnless(importlib.util.find_spec("pymupdf"), "pymupdf needed")
    def test_generated_page_number_does_not_replace_a_missing_scientific_number(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            pdf, md = work / "source.pdf", work / "reading.md"
            with pymupdf.open() as doc:
                doc.new_page().insert_text((45, 45), "Measured sample count was 1 and nothing else apparently")
                doc.save(pdf)
            for title in ("", "% Sample report\n\n", "---\ntitle: Sample report\n---\n\n"):
                with self.subTest(title=title):
                    md.write_text(title + "Measured sample count was and nothing else apparently")
                    report = rt.check_document(pdf, md, work)
                    self.assertTrue(report["compiled"], report["error"])
                    self.assertEqual(report["number_recall"], 0.0)
                    self.assertEqual(report["number_occurrence_recall"], 0.0)
                    self.assertEqual(report["missing_number_occurrences"], {"1": 1})


if __name__ == "__main__":
    unittest.main()
