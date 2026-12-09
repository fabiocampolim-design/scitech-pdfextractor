# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Private crop labels replay against verified data without shipping papers."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from private_regressions import check_manifest  # noqa: E402


class PrivateRegressionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pdf = self.root / "source.pdf"
        with pymupdf.open() as document:
            page = document.new_page(width=600, height=800)
            for y, text in [(100, "Ada Moreno and Iris Kim"), (120, "Bruno Costa and Cora Singh"),
                            (140, "Dara Patel and Elias Wolf"), (400, "Bruno Costa and Cora Singh")]:
                page.insert_text((60, y), text)
            document.save(self.pdf)
            page.get_pixmap().save(self.root / "crop.png")
        self.manifest = self.root / "manifest.json"

    def file(self, name, text=None):
        path = self.root / name
        if text is not None:
            path.write_text(text, encoding="utf-8")
        return dict(path=name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def case(self, id_, kind, reading=None, labels=()):
        files = dict(pdf=self.file("source.pdf"), crop=self.file("crop.png"))
        if reading is not None:
            files["reading"] = self.file(id_ + ".md", reading)
        return dict(id=id_, kind=kind, files=files, page=1, bbox=[50, 50, 900, 900], labels=list(labels))

    def write(self, cases):
        self.manifest.write_text(json.dumps(dict(schema=1,
            annotation=dict(author="test agent", human_approved=False), cases=cases)))

    def test_source_local_labels_detect_loss_despite_repeated_names_elsewhere(self):
        case = self.case("byline", "source_lines", labels=[
            dict(page=1, contains=["Bruno Costa", "Cora Singh"], verdict="missing"),
            dict(page=1, contains=["Ada Moreno"], verdict="ok"),
        ])
        case["bbox"] = [50, 50, 900, 250]
        items = [dict(kind="para", text="Ada Moreno and Iris Kim. Dara Patel and Elias Wolf.",
                      locations=[dict(page=1, bbox=[70, 90, 800, 200])]),
                 dict(kind="para", text="Bruno Costa and Cora Singh",
                      locations=[dict(page=1, bbox=[70, 470, 800, 530])])]
        case["files"]["items"] = self.file("items.json", json.dumps(items))
        self.write([case])
        report = check_manifest(self.manifest)
        self.assertTrue(report["ok"], report)
        self.assertEqual([label["observed"] for label in report["cases"][0]["labels"]], ["missing", "ok"])

    def test_ok_line_label_requires_a_unique_source_line_inside_crop(self):
        for contains, box in ((["Absent source words"], [50, 50, 900, 250]),
                              (["Ada Moreno"], [800, 800, 900, 900]),
                              (["Bruno Costa"], [50, 50, 900, 900])):
            with self.subTest(contains=contains, box=box):
                case = self.case("line", "source_lines", labels=[dict(contains=contains, verdict="ok")])
                case["bbox"] = box
                case["files"]["items"] = self.file("items.json", "[]")
                self.write([case])
                report = check_manifest(self.manifest)
                self.assertFalse(report["ok"], report)
                self.assertIn("unique source line", " ".join(report["cases"][0]["errors"]))

    def test_visual_row_can_be_encoded_as_separate_native_line_pieces(self):
        with pymupdf.open() as document:
            page = document.new_page(width=600, height=800)
            page.insert_text((60, 100), "Ada Moreno")
            page.insert_text((125, 100), "Iris Kim")
            page.insert_text((60, 120), "Bruno Costa")
            document.save(self.pdf)
            page.get_pixmap().save(self.root / "crop.png")
        case = self.case("split-row", "source_lines", labels=[
            dict(contains=["Ada Moreno", "Iris Kim"], verdict="ok")])
        case["bbox"] = [50, 50, 950, 250]
        items = [dict(kind="para", text="Ada Moreno and Iris Kim", locations=[
            dict(page=1, bbox=[50, 50, 950, 250])])]
        case["files"]["items"] = self.file("items.json", json.dumps(items))
        self.write([case])
        report = check_manifest(self.manifest)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["cases"][0]["labels"][0]["observed"], "ok")
        case["labels"] = [dict(contains=["Ada Moreno", "Bruno Costa"], verdict="ok")]
        self.write([case])
        report = check_manifest(self.manifest)
        self.assertFalse(report["ok"], "Words on different printed rows cannot prove a line label")
        self.assertIn("unique source line", " ".join(report["cases"][0]["errors"]))

    def test_separate_columns_never_prove_one_unique_row(self):
        for right in ("Omega sigma right column", "Alpha beta left column"):
            with self.subTest(right=right):
                with pymupdf.open() as document:
                    page = document.new_page(width=600, height=800)
                    page.insert_text((40, 100), "Alpha beta left column")
                    page.insert_text((330, 100), right)
                    document.save(self.pdf)
                words = ["Alpha", "Omega"] if right.startswith("Omega") else ["Alpha beta"]
                case = self.case("columns", "source_lines", labels=[dict(contains=words, verdict="ok")])
                items = [dict(kind="para", text="Alpha beta left column. " + right,
                              locations=[dict(page=1, bbox=[0, 0, 1000, 1000])])]
                case["files"]["items"] = self.file("items.json", json.dumps(items))
                self.write([case])
                self.assertFalse(check_manifest(self.manifest)["ok"])

    def test_ok_label_cannot_pass_when_no_item_covers_its_source(self):
        for locations in ([], [dict(page=1, bbox=[800, 800, 900, 900])]):
            with self.subTest(locations=locations):
                case = self.case("unlocated", "source_lines", labels=[dict(contains=["Ada Moreno"], verdict="ok")])
                case["files"]["items"] = self.file("items.json", json.dumps([
                    dict(kind="para", text="Ada Moreno and Iris Kim", locations=locations)]))
                self.write([case])
                report = check_manifest(self.manifest)
                self.assertFalse(report["ok"], report)

    def test_table_and_formula_known_errors_are_reported_as_expected_errors(self):
        table = self.case("table", "table_cells", "| A | B |\n|---|---|\n|one| -2|\n", [
            dict(row=2, column=1, text="one", verdict="ok"),
            dict(row=2, column=2, text="+2", verdict="wrong"),
            dict(row=3, column=1, text="absent", verdict="missing"),
        ])
        formula = self.case("matrix", "formula", r"$$\binom{0}{1}$$", [
            dict(latex=r"\begin{pmatrix}0&1\\1&0\end{pmatrix}", verdict="wrong"),
        ])
        self.write([table, formula])
        report = check_manifest(self.manifest)
        self.assertTrue(report["ok"], report)
        self.assertEqual([label["observed"] for label in report["cases"][0]["labels"]],
                         ["ok", "wrong", "missing"])
        self.assertEqual(report["cases"][1]["labels"][0]["observed"], "wrong")
        self.assertFalse(report["annotation"]["human_approved"])

    def test_changed_input_is_a_case_error_and_later_cases_still_run(self):
        a = self.case("first", "formula", "$$x=1$$", [dict(latex="x=1", verdict="ok")])
        b = self.case("second", "formula", "$$y=2$$", [dict(latex="y=2", verdict="ok")])
        self.write([a, b])
        (self.root / "first.md").write_text("$$x=99$$")
        report = check_manifest(self.manifest)
        self.assertFalse(report["ok"])
        self.assertIn("fingerprint", " ".join(report["cases"][0]["errors"]))
        self.assertEqual(report["cases"][1]["status"], "passed")

    def test_symlinked_input_is_rejected_even_when_its_bytes_match(self):
        case = self.case("matrix", "formula", "$$x=1$$", [dict(latex="x=1", verdict="ok")])
        original = self.root / "matrix.md"
        target = self.root / "retained.md"
        original.rename(target)
        original.symlink_to(target)
        self.write([case])
        report = check_manifest(self.manifest)
        self.assertFalse(report["ok"])
        self.assertIn("symlink", " ".join(report["cases"][0]["errors"]))

    def test_cli_reports_unexpected_verdict_with_nonzero_status(self):
        case = self.case("matrix", "formula", "$$x=1$$", [dict(latex="x=2", verdict="ok")])
        self.write([case])
        output = self.root / "result.json"
        result = subprocess.run([sys.executable, str(ROOT / "tools/private_regressions.py"),
            "--manifest", str(self.manifest), "--out", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(json.loads(output.read_text())["ok"])


if __name__ == "__main__":
    unittest.main()
