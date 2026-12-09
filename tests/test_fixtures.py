# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Fixture-suite tests.

Always run (no extractor needed):
  * spec.py <-> committed .tex / truth consistency
  * every committed fixture PDF opens, has one page; the scan has no text layer
  * the committed golden Markdown (what MinerU produced on the reference
    machine) scores at or above tests/fixtures/floors.json -- a regression
    floor, not a quality certificate; refresh both with run_fixtures.py

Run only when an extractor is present and PDFX_RUN_EXTRACTOR=1:
  * a fresh extraction of every fixture scores at or above the floors
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FX = ROOT / "tests" / "fixtures"
sys.path.insert(0, str(ROOT / "tools"))
from score import score  # noqa: E402
from postprocess import process  # noqa: E402
from figure_links import image_urls, mineru_asset  # noqa: E402

FLOOR_KEYS = ("text_word_sim", "headings", "accents", "formula_sim", "formula_exact", "table_cells", "table_shape")


def _floors(name="floors.json") -> dict:
    return json.loads((FX / name).read_text(encoding="utf-8"))


def _truth(fid: str) -> dict:
    return json.loads((FX / "truth" / f"{fid}.json").read_text(encoding="utf-8"))


def _assert_floors(tc: unittest.TestCase, fid: str, rep: dict, floors: dict, occurrence_floors: dict) -> None:
    historical = {**rep, **rep["formula_legacy"]}
    for key in FLOOR_KEYS:
        tc.assertGreaterEqual(historical[key], floors[fid][key], f"{fid}: historical floor for {key}")
    tc.assertLessEqual(rep["furniture_leaks"], floors[fid]["furniture_leaks_max"], f"{fid}: furniture leaked")
    for key in ("formula_sim", "formula_exact"):
        tc.assertGreaterEqual(rep[key], occurrence_floors[fid][key], f"{fid}: one-to-one floor for {key}")


class FixtureSpecTests(unittest.TestCase):
    def test_installed_agent_skill_matches_repository_when_present(self):
        installed = Path.home() / ".claude/skills/pdf-extract/SKILL.md"
        if not installed.is_file():
            self.skipTest("the optional installed pdf-extract skill is absent")
        self.assertEqual(installed.read_bytes(), (ROOT / "SKILL.md").read_bytes())

    def test_committed_tex_and_truth_match_spec(self):
        proc = subprocess.run([sys.executable, str(FX / "build_fixtures.py"), "--check"],
                              capture_output=True, text=True, errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_every_truth_has_a_pdf_and_floors(self):
        floors = _floors()
        occurrence_floors = _floors("formula_occurrence_floors.json")
        for t in sorted((FX / "truth").glob("*.json")):
            self.assertTrue((FX / "pdf" / f"{t.stem}.pdf").exists(), t.stem)
            self.assertIn(t.stem, floors)
            self.assertIn(t.stem, occurrence_floors)

    def test_pdfs_open_and_scan_has_no_text_layer(self):
        try:
            import pymupdf
        except ImportError:  # pragma: no cover
            self.skipTest("pymupdf not installed")
        for p in sorted((FX / "pdf").glob("*.pdf")):
            doc = pymupdf.open(p)
            self.assertEqual(doc.page_count, 1, p.name)
            text = doc[0].get_text().strip()
            if p.stem.endswith("_scan"):
                self.assertEqual(text, "", "scan fixture must have no text layer")
            else:
                self.assertGreater(len(text), 200, p.name)


class GoldenScoreTests(unittest.TestCase):
    def test_delivered_golden_equals_postprocessed_raw_with_explicit_image_rebasing(self):
        for raw in sorted((FX / "golden_raw").glob("*.md")):
            with self.subTest(fixture=raw.stem):
                blocks = json.loads(raw.with_suffix(".blocks.json").read_text())
                cleaned, _ = process(raw.read_text(encoding="utf-8"), blocks)
                expected = image_urls(cleaned, lambda path: mineru_asset(path, raw.stem))
                self.assertEqual((FX / "golden" / raw.name).read_text(encoding="utf-8"), expected)

    def test_saved_report_equals_recomputed_delivered_and_raw_scores(self):
        report = json.loads((FX / "report.json").read_text())
        for folder, field in (("golden", "fixtures"), ("golden_raw", "fixtures_raw")):
            readings = sorted((FX / folder).glob("*.md"))
            self.assertEqual(set(report[field]), {path.stem for path in readings})
            for reading in readings:
                with self.subTest(folder=folder, fixture=reading.stem):
                    self.assertEqual(report[field][reading.stem],
                                     score(reading.read_text(encoding="utf-8"), _truth(reading.stem)))

    def test_readme_fixture_table_matches_report(self):
        report = json.loads((FX / "report.json").read_text())
        readme = (ROOT / "README.md").read_text()
        table = readme.split("| fixture | text |", 1)[1].split("\n\n", 1)[0]
        rows = [[cell.strip().replace("**", "") for cell in line.strip().strip("|").split("|")]
                for line in table.splitlines()[2:] if line.startswith("|")]
        ids = ["F01_formulas", "F01_formulas_scan", "F02_tables", "F03_accents_ot1",
               "F03b_accents_t1", "F04_greek_table", "F05_furniture_twocol"]
        self.assertEqual(len(rows), len(ids))
        for row, stem in zip(rows, ids):
            delivered, raw = report["fixtures"][stem], report["fixtures_raw"][stem]
            pair = lambda keys: " / ".join(f"{delivered[key]:.2f}" for key in keys)
            text = f"{delivered['text_word_sim']:.2f}"
            if stem == "F03_accents_ot1":
                text = f"{raw['text_word_sim']:.2f} → " + text
                accents = f"{raw['accents']:.2f} → {delivered['accents']:.2f}"
            else:
                accents = f"{delivered['accents']:.2f}" if stem == "F03b_accents_t1" else "–"
            formula = "–" if stem.startswith("F03") else pair(("formula_sim", "formula_exact"))
            tables = pair(("table_cells", "table_shape")) if stem in ("F02_tables", "F04_greek_table") else "–"
            with self.subTest(fixture=stem):
                self.assertEqual(row[1:], [text, f"{delivered['headings']:.2f}", accents,
                                          str(delivered["furniture_leaks"]), formula, tables])

    def test_golden_markdown_meets_floors(self):
        floors = _floors()
        occurrence_floors = _floors("formula_occurrence_floors.json")
        goldens = sorted((FX / "golden").glob("*.md"))
        self.assertTrue(goldens, "no golden Markdown committed")
        for md in goldens:
            rep = score(md.read_text(encoding="utf-8"), _truth(md.stem))
            _assert_floors(self, md.stem, rep, floors, occurrence_floors)

    def test_report_is_dated_and_names_versions(self):
        rep = json.loads((FX / "report.json").read_text(encoding="utf-8"))
        self.assertRegex(rep["generated"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z$")
        self.assertIn("mineru", rep["versions"])
        self.assertIsInstance(rep["versions"]["mineru"], str)
        self.assertRegex(rep["versions"]["mineru"], r"^\d+\.\d+")
        self.assertEqual(set(rep["fixtures"]), {p.stem for p in (FX / "golden").glob("*.md")})


@unittest.skipUnless(os.environ.get("PDFX_RUN_EXTRACTOR") == "1" and shutil.which("mineru"),
                     "set PDFX_RUN_EXTRACTOR=1 with mineru on PATH to re-extract the fixtures")
class LiveExtractionTests(unittest.TestCase):
    def test_fresh_extraction_meets_floors(self):
        out = FX / "out"
        out.mkdir(exist_ok=True)
        floors = _floors()
        occurrence_floors = _floors("formula_occurrence_floors.json")
        for p in sorted((FX / "pdf").glob("*.pdf")):
            proc = subprocess.run([sys.executable, str(ROOT / "pipeline" / "extract.py"), str(p), "--out", str(out)],
                                  capture_output=True, text=True, errors="replace")
            self.assertEqual(proc.returncode, 0, proc.stdout[-500:] + proc.stderr[-500:])
            rep = score((out / f"{p.stem}.md").read_text(encoding="utf-8"), _truth(p.stem))
            _assert_floors(self, p.stem, rep, floors, occurrence_floors)


if __name__ == "__main__":
    unittest.main()
