# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""The difficult-set CLI and its HTML renderer must agree on the current readings."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOC = "D5_guantes_farantos_2000"
READING = "The measurements for this sample were repeated several times under controlled conditions and the results appear in the second table below."


class BenchmarkRecordsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.out = self.base / "out"
        self.local = self.base / "local.toml"
        self.local.write_text(f'inputs = "{self.base}"\noutputs = "{self.out}"\n')
        shutil.copyfile(ROOT / "tests/fixtures/pdf/F02_tables.pdf", self.base / f"{DOC}.pdf")
        self.registry = self.base / "registry.toml"
        self.registry.write_text(f'[python]\nfixture = {json.dumps(sys.executable)}\n')
        command = ("import sys; from pathlib import Path; p = Path(sys.argv[1]); "
                   "sys.exit(7) if (p.parent / 'fail').exists() else None; "
                   "p.parent.mkdir(parents=True, exist_ok=True); "
                   "p.write_text(sys.argv[2], encoding='utf-8')")
        with self.registry.open("a") as f:
            for engine, layout in (("quick", "{out}/{stem}.md"), ("marker", "{out}/{stem}/{stem}.md")):
                argv = ["{python}", "-c", command, layout, f"{engine} reading. {READING}"]
                f.write(f'[[engines]]\nkey = "{engine}"\nenv = "fixture"\n'
                        f'default = {str(engine == "quick").lower()}\n'
                        f'output = "{layout}"\ncommand = {json.dumps(argv)}\n')
        self.page = self.out / "review" / f"{DOC}.html"
        self.combined = self.base / "combined.html"
        self.comparison = self.out / "compare" / f"{DOC}.compare.json"

    def cli(self, script, *args, expect=0):
        cmd = [sys.executable, str(ROOT / "bench" / script), "--local", str(self.local), "--only", "D5", *args]
        result = subprocess.run(cmd, cwd=self.base, text=True, capture_output=True)
        self.assertEqual(result.returncode, expect, result.stdout + result.stderr)

    def run_benchmark(self, *args, expect=0):
        report = self.base / "summary.json"
        self.cli("run.py", "--registry", str(self.registry), "--engines", "quick,marker",
                 "--report", str(report), *args, expect=expect)
        return json.loads(report.read_text())["documents"][DOC]

    def review(self):
        self.cli("review.py", "--combined", str(self.combined))

    def test_nested_markdown_is_compared_cached_and_shown_in_full(self):
        result = self.run_benchmark()
        self.assertTrue(result["engines"]["marker"]["ok"])
        self.assertEqual(json.loads(self.comparison.read_text())["engines"], ["quick", "marker"])
        (self.out / "marker" / DOC / "fail").touch()
        (self.out / "marker" / f"{DOC}.md").write_text("obsolete flat copy")
        self.assertEqual(self.run_benchmark(), result)
        self.assertEqual(self.run_benchmark("--compare-only"), result)
        self.review()
        self.assertIn(f"<pre>marker reading. {READING}</pre>", self.page.read_text())
        self.assertNotIn("obsolete flat copy", self.page.read_text())

    def test_home_paths_expand_and_default_report_stays_in_outputs(self):
        self.local.write_text('inputs = "~/inputs"\noutputs = "~/outputs"\n')
        inputs = self.base / "inputs"
        inputs.mkdir()
        shutil.copyfile(ROOT / "tests/fixtures/pdf/F02_tables.pdf", inputs / f"{DOC}.pdf")
        tracked_before = (ROOT / "bench/report.json").read_bytes()
        env = dict(os.environ, HOME=str(self.base))
        command = [sys.executable, str(ROOT / "bench/run.py"), "--registry", str(self.registry),
                   "--engines", "quick,marker", "--local", str(self.local), "--only", "D5"]
        result = subprocess.run(command, env=env, cwd=self.base, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads((self.base / "outputs/report.json").read_text())
        self.assertTrue(report["documents"][DOC]["engines"]["quick"]["ok"])
        self.assertEqual((ROOT / "bench/report.json").read_bytes(), tracked_before)

    def test_shared_output_lock_excludes_another_benchmark_process(self):
        self.out.mkdir()
        setup = f"import sys,fcntl; sys.path.insert(0,{str(ROOT / 'bench')!r}); from run import benchmark_lock; from pathlib import Path\n"
        holder = setup + "with benchmark_lock(Path(sys.argv[1]),fcntl.LOCK_EX):\n print('locked',flush=True)\n sys.stdin.readline()\n"
        contender = setup + "try:\n with benchmark_lock(Path(sys.argv[1]),fcntl.LOCK_EX|fcntl.LOCK_NB): print('acquired')\nexcept BlockingIOError: print('blocked')\n"
        with subprocess.Popen([sys.executable, "-c", holder, str(self.out)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "locked")
                result = subprocess.run([sys.executable, "-c", contender, str(self.out)],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), "blocked")
            finally:
                process.communicate("release\n", timeout=10)
        result = subprocess.run([sys.executable, "-c", contender, str(self.out)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.stdout.strip(), "acquired", result.stderr)

    def test_failed_forced_rerun_retires_comparison_and_review_until_retry(self):
        self.run_benchmark()
        self.review()
        failure = self.out / "quick" / "fail"
        failure.touch()
        result = self.run_benchmark("--force", expect=2)
        self.assertFalse(result["engines"]["quick"]["ok"])
        self.assertTrue((self.out / "quick" / f"{DOC}.md").is_file())
        self.assertIsNone(result["compare"])
        self.assertFalse(self.comparison.exists())
        self.assertFalse(self.comparison.with_suffix(".md").exists())
        self.assertEqual(self.run_benchmark("--compare-only", expect=2), result)
        self.review()
        self.assertFalse(self.page.exists())
        self.assertNotIn(READING, self.combined.read_text())
        self.assertIn("No current comparison", self.combined.read_text())
        failure.unlink()
        self.assertTrue(self.run_benchmark()["engines"]["quick"]["ok"])
        self.review()
        self.assertTrue(self.page.is_file())

    def test_older_records_and_missing_provenance(self):
        self.run_benchmark()
        directory = self.out / "marker"
        record = directory / f"{DOC}.run.json"
        data = json.loads(record.read_text())
        data["md_path"] = rf"D:\old\out\marker\{DOC}\{DOC}.md"
        record.write_text(json.dumps(data))
        result = self.run_benchmark("--compare-only")
        self.assertTrue(result["engines"]["marker"]["ok"])
        record.unlink()
        (directory / f"{DOC}.md").write_text("orphaned older result")
        result = self.run_benchmark("--compare-only", expect=2)
        self.assertFalse(result["engines"]["marker"]["ok"])
        self.assertIn("record", result["engines"]["marker"]["note"].lower())

    def test_review_rejects_stale_comparison_after_record_loss(self):
        self.run_benchmark()
        self.review()
        record = self.out / "quick" / f"{DOC}.run.json"
        data = json.loads(record.read_text())
        data["ok"] = False
        record.write_text(json.dumps(data))
        self.review()
        self.assertFalse(self.page.exists())
        self.assertIn("No current comparison", self.combined.read_text())

    def test_missing_declared_file_cannot_be_replaced_by_a_flat_copy(self):
        self.run_benchmark()
        (self.out / "marker" / DOC / f"{DOC}.md").unlink()
        (self.out / "marker" / f"{DOC}.md").write_text("stale flat copy")
        result = self.run_benchmark("--compare-only", expect=2)
        self.assertFalse(result["engines"]["marker"]["ok"])
        self.assertIsNone(result["compare"])

    def test_record_cannot_borrow_a_native_path_from_another_run_tree(self):
        self.run_benchmark()
        record = self.out / "quick" / f"{DOC}.run.json"
        data = json.loads(record.read_text())
        data["md_path"] = str(self.base / "foreign/out/quick" / f"{DOC}.md")
        record.write_text(json.dumps(data))
        result = self.run_benchmark("--compare-only", expect=2)
        self.assertFalse(result["engines"]["quick"]["ok"])

    def test_sidecar_coordinates_come_only_from_the_recorded_path(self):
        self.registry.write_text(self.registry.read_text().replace('key = "quick"', 'key = "mineru"'))
        report = self.base / "summary.json"
        args = ("--registry", str(self.registry), "--engines", "mineru,marker", "--report", str(report))
        self.cli("run.py", *args)
        directory = self.out / "mineru"
        record = directory / f"{DOC}.run.json"
        data = json.loads(record.read_text())
        blocks = [{"type": "text", "text": f"quick reading. {READING}", "page_idx": 3,
                   "bbox": [101, 105, 793, 218]}]
        (directory / "declared.json").write_text(json.dumps(blocks))
        (directory / f"{DOC}.blocks.json").write_text("obsolete sidecar")
        data["sidecar_path"] = "declared.json"
        record.write_text(json.dumps(data))
        self.cli("run.py", *args, "--compare-only")
        self.assertEqual(json.loads(self.comparison.read_text())["spots"][0]["page"], 3)
        data["sidecar_path"] = None
        record.write_text(json.dumps(data))
        self.cli("run.py", *args, "--compare-only")
        self.assertIsNone(json.loads(self.comparison.read_text())["spots"][0]["page"])

    def test_cached_comparison_preserves_an_existing_review_page(self):
        self.run_benchmark()
        self.review()
        current = self.page.read_bytes()
        self.run_benchmark("--compare-only")
        self.assertTrue(self.page.is_file())
        self.assertEqual(self.page.read_bytes(), current)

    def test_review_requires_a_fresh_comparison_after_a_successful_record_is_replaced(self):
        self.run_benchmark()
        self.review()
        directory = self.out / "quick"
        record = directory / f"{DOC}.run.json"
        data = json.loads(record.read_text())
        (directory / "replacement.md").write_text(f"The replacement reading. {READING}")
        data["md_path"] = "replacement.md"
        record.write_text(json.dumps(data))
        self.review()
        self.assertFalse(self.page.exists())
        self.run_benchmark("--compare-only")
        self.review()
        self.assertIn("The replacement reading.", self.page.read_text())

    def test_failure_still_allows_two_successful_engines_to_be_reviewed(self):
        with self.registry.open("a") as f:
            f.write('[[engines]]\nkey = "docling"\nenv = "fixture"\noutput = "{out}/{stem}.md"\n'
                    'command = ["{python}", "-c", "raise SystemExit(7)"]\n')
        report = self.base / "summary.json"
        self.cli("run.py", "--registry", str(self.registry), "--engines", "docling,quick,marker",
                 "--report", str(report), expect=2)
        doc = json.loads(report.read_text())["documents"][DOC]
        self.assertFalse(doc["engines"]["docling"]["ok"])
        self.assertEqual(doc["reference"], "quick")
        self.assertEqual(json.loads(self.comparison.read_text())["engines"], ["quick", "marker"])
        self.review()
        self.assertIn("<summary>marker", self.page.read_text())
        self.assertIn("<td>docling</td><td>no</td>", self.combined.read_text())
        self.assertIn("<td>excluded</td>", self.combined.read_text())
