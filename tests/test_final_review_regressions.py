# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Independent-review failures at the extraction and scientific-text boundaries."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "pipeline"), str(ROOT / "tools")]
import extract
from book_extract import config_for
from compare import compare, split_units
from engines import Engine, Registry, effective_configuration
from figure_links import image_urls
from pdf_regions import retry_identity
from postprocess import process
from review_document import chunks, collect_assets


CONTEXT = "The instrument was calibrated before every measurement and the same procedure was followed for all samples throughout the complete experiment."


class FinalReviewBoundaryTests(unittest.TestCase):
    def test_numeric_math_units_keep_surrounding_prose_boundaries(self):
        for text, prose in [(r"Energy $2\mathrm{eV}$ at $x = y$.", ["Energy ", " at ", "."]),
                            ("$2 cm$ is $x$", ["", " is ", ""])]:
            with self.subTest(text=text):
                delivered, _ = process(text, None)
                self.assertEqual(delivered.rstrip("\n").split("$")[::2], prose)

    def test_empty_table_script_groups_do_not_abort_comparison(self):
        for table in ("<table><tr><td>x<sup></sup></td></tr></table>",
                      "| a |\n|---|\n| x_{} |"):
            reading = CONTEXT + "\n\n" + table
            report = compare({"a": reading, "b": reading}, "a")
            self.assertEqual(report.spots[-1].verdict, "agree")
            json.dumps(report.as_dict())

    def test_configuration_credentials_are_hashed_in_all_saved_identities(self):
        token = "dummy-private-credential-" + "x" * 300
        engine = Engine(1, "trial", "Trial", "test", ["{python}", "-c", "pass"],
                        "{out}/{stem}.md", environment={"HF_TOKEN": token})
        reg = Registry([engine], {}, {"test": sys.executable})
        settings, first = config_for(argparse.Namespace(keep_raw=False), engine, reg, True)
        _, retry = retry_identity(engine, reg, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")
        for saved in (settings, retry, effective_configuration({"HF_TOKEN": token})):
            self.assertNotIn(token, json.dumps(saved))
        engine.environment["HF_TOKEN"] = "another-credential"
        _, second = config_for(argparse.Namespace(keep_raw=False), engine, reg, True)
        self.assertNotEqual(first, second)

    def test_reference_and_composite_images_relocate_every_local_source(self):
        def move(path):
            return Path("relocated") / path
        for text, expected in [
            ("![Plot][p]\n\n[ordinary][p]\n\n[p]: plot.png", "![Plot](relocated/plot.png)\n\n[ordinary][p]\n\n[p]: plot.png"),
            ('<picture><img src="plot.png"></picture>', '<picture><img src="relocated/plot.png"></picture>'),
            ('<img src="plot.png" srcset="plot.png 1x, large.png 2x">',
             '<img src="relocated/plot.png" srcset="relocated/plot.png 1x, relocated/large.png 2x">')]:
            with self.subTest(text=text):
                self.assertEqual(image_urls(text, move), expected)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "plot.png").write_bytes(b"image bytes")
            assets = folder / "assets"
            assets.mkdir()
            reading = collect_assets("![Plot][p]\n\n[p]: plot.png", folder / "paper.md", folder, assets)
            self.assertIn("![Plot](assets/", reading)
            self.assertEqual(len(list(assets.iterdir())), 1)

    def test_numbered_displays_preserve_literal_readings_and_reader_blocks(self):
        original = "$$E=mc^2$$ (1)"
        text = original + "\n\nMeasured current is 5 mA.\n\n$$F=ma$$"
        self.assertEqual([kind for kind, _, _ in chunks(text)], ["display", "para", "display"])
        self.assertEqual(split_units(text)[0].text, original)
        report = compare({"a": CONTEXT + "\n\n" + text, "b": CONTEXT + "\n\n" + text}, "a")
        display = next(s for s in report.spots if s.kind == "display")
        self.assertEqual(display.per_engine, {"a": original, "b": original})

    def test_later_engine_path_errors_keep_prior_success_and_primary_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf = root / "source.pdf"
            pdf.write_bytes(b"source")
            good = Engine(1, "alpha", "Alpha", "test", ["{python}", "-c",
                          "import pathlib,sys;pathlib.Path(sys.argv[1]).write_text('Successful reading.')", "{out}/out.md"],
                          "{out}/out.md")
            bad = Engine(2, "beta", "Beta", "test", ["{python}", "-c", "pass"], "{out}/" + "x" * 256)
            reg = Registry([good, bad], {}, {"test": sys.executable})
            progress = []
            records, _ = extract.run_multi(pdf, root / "out", reg.engines, reg, True,
                                           progress=lambda records, ref: progress.append((len(records), ref)))
            self.assertEqual([record.ok for record in records], [True, False])
            self.assertEqual((root / "out/source.md").read_text(), "Successful reading.")
            self.assertEqual(progress[-1], (2, "alpha"))


if __name__ == "__main__":
    unittest.main()
