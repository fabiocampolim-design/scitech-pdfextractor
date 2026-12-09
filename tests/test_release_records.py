# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Damaged saved evidence is reported without losing the release matrix."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bench"))
sys.path.insert(0, str(ROOT / "tools"))
import check_release  # noqa: E402
from run_storage import start_run  # noqa: E402


class ReleaseRecordTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.runs = self.root / "runs"

    def saved_run(self, engine="quick", case="plot_trial"):
        pdf = self.inputs / (case + ".pdf")
        pdf.write_bytes(case.encode())
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        folder = self.runs / engine / "documents" / digest / "runs" / "test-run"
        folder.mkdir(parents=True, exist_ok=True)
        md = case + ".md"
        (folder / md).write_text("A readable draft.", encoding="utf-8")
        alt = folder / (case + ".alt")
        alt.mkdir(exist_ok=True)
        (alt / (engine + ".md")).write_text("A readable alternative.", encoding="utf-8")
        record = dict(run_id="test-run", sha256=digest, status="succeeded",
                      engine=engine, review_status="unreviewed", markdown=md,
                      engines=[dict(engine=engine, ok=True, note="")])
        path = folder / "run.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        return path, record

    def check(self, engine="quick", case="plot_trial"):
        return check_release.check_case(self.inputs, self.runs, engine, case)

    def test_early_failure_and_interrupt_keep_an_empty_attempt_list(self):
        pdf = self.inputs / "source.pdf"
        pdf.write_bytes(b"input snapshot")
        for failure in (RuntimeError("engine setup failed"), KeyboardInterrupt()):
            with self.subTest(failure=type(failure).__name__):
                with self.assertRaises(type(failure)):
                    with start_run(pdf, self.runs, self.root / "audit.log") as run:
                        raise failure
                record = json.loads((run.directory / "run.json").read_text())
                self.assertEqual(record.get("engines"), [])
                self.assertEqual(record["status"],
                                 "interrupted" if isinstance(failure, KeyboardInterrupt) else "failed")

    def test_invalid_record_json_and_root_types_are_case_errors(self):
        path, _ = self.saved_run()
        for content in ("{", "[]", "null", '"record"', "42", b"\xff"):
            with self.subTest(content=content):
                path.write_bytes(content if isinstance(content, bytes) else content.encode())
                row = self.check()
                self.assertTrue(row["errors"])
                self.assertIn("run.json", " ".join(row["errors"]))

    def test_excessively_nested_json_is_a_case_error(self):
        path, _ = self.saved_run()
        path.write_text("[" * 2000 + "0" + "]" * 2000)
        self.assertTrue(self.check()["errors"])

    def test_oversized_json_integer_is_a_case_error(self):
        path, _ = self.saved_run()
        path.write_text('{"integer":' + "9" * 5000 + '}')
        self.assertTrue(self.check()["errors"])

    def test_oversized_heading_integer_is_a_case_error(self):
        path, _ = self.saved_run(case="F05_furniture_twocol")
        (path.parent / "F05_furniture_twocol.md").write_text("# " + "9" * 5000 + " Section\n")
        (self.inputs / "F05_furniture_twocol.json").write_text("{}")
        self.assertTrue(self.check(case="F05_furniture_twocol")["errors"])

    def test_unpaired_surrogates_cannot_abort_the_matrix_or_its_json_output(self):
        path, record = self.saved_run()
        for field in ("run_id", "sha256", "status", "engine", "review_status", "markdown"):
            with self.subTest(field=field):
                path.write_text(json.dumps({**record, field: "bad\ud800.md"}))
                row = self.check()
                self.assertTrue(row["errors"])
                json.dumps(row, ensure_ascii=False).encode("utf-8")
        for field in ("engine", "note"):
            with self.subTest(attempt_field=field):
                attempt = {**record["engines"][0], field: "bad\ud800"}
                path.write_text(json.dumps({**record, "engines": [attempt]}))
                row = self.check()
                self.assertTrue(row["errors"])
                json.dumps(row, ensure_ascii=False).encode("utf-8")

    def test_missing_or_wrong_typed_record_fields_are_case_errors(self):
        path, record = self.saved_run()
        for field, wrong_values in {
            "run_id": [None, 1, ""], "status": [None, [], "unknown"],
            "sha256": [None, 1], "engine": [None, []],
            "review_status": [None, {}], "markdown": [None, [], ""],
            "engines": [None, {}, "quick"],
        }.items():
            for missing, value in [(True, None), *[(False, v) for v in wrong_values]]:
                with self.subTest(field=field, missing=missing, value=value):
                    changed = dict(record)
                    if missing:
                        del changed[field]
                    else:
                        changed[field] = value
                    path.write_text(json.dumps(changed), encoding="utf-8")
                    self.assertIn(field, " ".join(self.check()["errors"]))

    def test_invalid_attempt_entries_are_case_errors(self):
        path, record = self.saved_run()
        for attempt in (None, [], "quick", {}, {"engine": "quick"},
                        {"engine": 3, "ok": False, "note": "empty Markdown"},
                        {"engine": "quick", "ok": "false", "note": "empty Markdown"},
                        {"engine": "quick", "ok": False, "note": None}):
            with self.subTest(attempt=attempt):
                path.write_text(json.dumps({**record, "engines": [attempt]}))
                self.assertIn("engines", " ".join(self.check()["errors"]))

    def test_markdown_path_must_belong_to_the_run(self):
        path, record = self.saved_run()
        external = self.root / "other.md"
        external.write_text("A previous successful draft.")
        (path.parent / "linked.md").symlink_to(external)
        for md in (str(external), "../other.md", "linked.md", "bad\0name.md"):
            with self.subTest(markdown=md):
                path.write_text(json.dumps({**record, "markdown": md}))
                self.assertIn("markdown", " ".join(self.check()["errors"]).lower())

    def test_missing_empty_and_unreadable_markdown_are_case_errors(self):
        path, _ = self.saved_run()
        md = path.parent / "plot_trial.md"
        for content in (None, b" \n", b"\xff"):
            with self.subTest(content=content):
                if content is None:
                    md.unlink()
                else:
                    md.write_bytes(content)
                self.assertIn("markdown", " ".join(self.check()["errors"]).lower())
        md.unlink()
        md.mkdir()
        self.assertTrue(self.check()["errors"])

    def test_malformed_blocks_and_image_paths_are_case_errors(self):
        path, _ = self.saved_run()
        blocks = path.parent / "plot_trial.blocks.json"
        for content in ("{", "{}", "[null]", '[{"img_path": 5}]',
                        '[{"img_path": "bad\\u0000image.png"}]'):
            with self.subTest(content=content):
                blocks.write_text(content)
                row = self.check()
                self.assertTrue(row["errors"])
                self.assertIn("block", " ".join(row["errors"]).lower())

    def test_unreadable_alternative_is_a_case_error(self):
        path, _ = self.saved_run()
        (path.parent / "plot_trial.alt" / "quick.md").write_bytes(b"\xff")
        self.assertTrue(self.check()["errors"])

    def test_corrupt_images_are_case_errors_and_do_not_escape_the_run(self):
        path, _ = self.saved_run()
        image = path.parent / "broken.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\ntruncated")
        (path.parent / "plot_trial.md").write_text("![plot](broken.png)")
        self.assertTrue(self.check()["errors"])
        external = self.root / "private.png"
        external.write_bytes(b"private data")
        for target in (str(external), "../../../../../private.png"):
            result = check_release.inspect_image(target, path.parent)
            self.assertIn("within the run", result["error"])

    def test_malformed_truth_is_a_case_error(self):
        self.saved_run(case="F02_tables")
        truth = self.inputs / "F02_tables.json"
        for content in ({}, {"tables": []}, {"tables": [{"grid": []}]},
                        {"tables": [{"grid": "wrong"}] * 2}):
            truth.write_text(json.dumps(content))
            self.assertIn("truth", " ".join(self.check(case="F02_tables")["errors"]).lower())
        self.saved_run(case="F01_formulas")
        (self.inputs / "F01_formulas.json").write_text('{}')
        self.assertIn("truth", " ".join(self.check(case="F01_formulas")["errors"]).lower())

    def test_expected_empty_scan_needs_valid_failure_evidence(self):
        path, record = self.saved_run(case="F01_formulas_scan")
        failed = {**record, "status": "failed", "markdown": None, "engine": None,
                  "review_status": None,
                  "engines": [{"engine": "quick", "ok": False, "note": "empty Markdown"}]}
        path.write_text(json.dumps(failed))
        row = self.check(case="F01_formulas_scan")
        self.assertTrue(row["expected_empty"])
        self.assertEqual(row["errors"], [])
        for attempts in ([], [{"engine": "quick", "ok": True, "note": "empty Markdown"}],
                         [{"engine": "quick", "ok": False, "note": "engine crashed"}]):
            with self.subTest(attempts=attempts):
                path.write_text(json.dumps({**failed, "engines": attempts}))
                self.assertTrue(self.check(case="F01_formulas_scan")["errors"])

    def test_cli_finishes_all_twenty_cases_after_a_damaged_record(self):
        damaged, _ = self.saved_run(engine="mineru", case="F01_formulas")
        damaged.write_text("{")
        self.saved_run()  # A later healthy case must still be measured.
        for case in check_release.CASES:
            (self.inputs / (case + ".pdf")).touch(exist_ok=True)
        out = self.root / "checks.json"
        result = subprocess.run(
            [sys.executable, str(ROOT / "bench" / "check_release.py"),
             str(self.inputs), str(self.runs), "--out", str(out)],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        rows = json.loads(out.read_text())
        self.assertEqual(len(rows), 20)
        self.assertTrue(rows[0]["errors"])
        healthy = next(r for r in rows if r["engine"] == "quick" and r["case"] == "plot_trial")
        self.assertEqual(healthy["errors"], [])
        self.assertEqual(healthy["bytes"], 17)

    def test_programming_errors_are_not_disguised_as_bad_records(self):
        self.saved_run(case="F02_tables")
        (self.inputs / "F02_tables.json").write_text('{"tables": [{"grid": [["A"]]}, {"grid": [["B"]]}]}')
        with patch.object(check_release, "table_results", side_effect=TypeError("internal bug")):
            with self.assertRaisesRegex(TypeError, "internal bug"):
                self.check(case="F02_tables")


if __name__ == "__main__":
    unittest.main()
