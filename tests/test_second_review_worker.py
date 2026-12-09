# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Resource lifecycle regressions from the second independent review."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import isolated_worker as worker
import roundtrip as rt


class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def test_failed_formula_jobs_are_removed_on_exit_and_exception(self):
        def fail(command, job, **kwargs):
            (job / "large.log").write_bytes(b"x" * 4096)
            if self.raising:
                raise worker.WorkerLimitExceeded("job byte budget")
            return subprocess.CompletedProcess(command, 1, "", "bad TeX")

        for self.raising in (False, True):
            with self.subTest(raising=self.raising), patch.object(rt, "run_isolated", side_effect=fail):
                if self.raising:
                    with self.assertRaises(worker.WorkerLimitExceeded):
                        rt.render_latex("x", self.work, "formula")
                else:
                    self.assertIsNone(rt.render_latex("x", self.work, "formula"))
                self.assertEqual(list(self.work.iterdir()), [])

    def test_successful_formula_retains_only_pdf_and_elements_clean_all_jobs(self):
        def compile_formula(command, job, **kwargs):
            (job / "large.log").write_bytes(b"x" * 4096)
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 40), "x")
                doc.save(job / Path(command[-1]).with_suffix(".pdf"))
            return subprocess.CompletedProcess(command, 0, "", "")

        with patch.object(rt, "run_isolated", side_effect=compile_formula):
            output = rt.render_latex("x", self.work, "formula")
            self.assertEqual(list(self.work.iterdir()), [output])
            output.unlink()
            source = self.work / "source.pdf"
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 40), "x")
                doc.save(source)
            blocks = self.work / "blocks.json"
            blocks.write_text(json.dumps([dict(type="equation", text="x", page_idx=0,
                                               bbox=[0, 0, 200, 200])]))
            with patch.object(rt.shutil, "which", return_value="pdflatex"):
                report = rt.check_elements(source, blocks, self.work)
            self.assertEqual(report["status"], "completed", report["error"])
            self.assertEqual(set(self.work.iterdir()), {source, blocks})

    def test_document_job_is_removed_after_success_and_failure(self):
        source, md = self.work / "source.pdf", self.work / "source.md"
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 40), "Measured value 42")
            doc.save(source)
        md.write_text("Measured value 42")

        def compile_document(command, job, **kwargs):
            (job / "big.log").write_bytes(b"x" * 4096)
            if self.raising:
                raise worker.WorkerLimitExceeded("job byte budget")
            shutil.copyfile(source, job / "roundtrip.pdf")
            return subprocess.CompletedProcess(command, 0, "", "")

        for self.raising in (False, True):
            with self.subTest(raising=self.raising), patch.object(rt.shutil, "which", side_effect=lambda n: "/" + n), \
                    patch.object(rt, "run_isolated", side_effect=compile_document):
                report = rt.check_document(source, md, self.work)
            self.assertEqual(report["status"], "failed" if self.raising else "completed")
            self.assertEqual(set(self.work.iterdir()), {source, md})

    def test_budget_scan_errors_are_worker_failures(self):
        with patch.object(worker.os, "scandir", side_effect=PermissionError("unreadable")):
            with self.assertRaises(worker.WorkerLimitExceeded):
                worker._check_job_budget(self.work)

    @unittest.skipUnless(shutil.which("bwrap"), "bubblewrap required")
    def test_timeout_reports_selected_command_without_launcher_or_host_paths(self):
        try:
            with self.assertRaises(subprocess.TimeoutExpired) as error:
                worker.run_isolated(["/bin/sleep", "5"], self.work, timeout=0.25)
        except worker.IsolationUnavailable as exc:
            self.skipTest(str(exc))
        self.assertEqual(error.exception.cmd, ["/bin/sleep", "5"])
        self.assertNotIn("resource", str(error.exception))
        self.assertNotIn(str(self.work), str(error.exception))


if __name__ == "__main__":
    unittest.main()
