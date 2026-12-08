# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Exercise the fixture refresh CLI in a disposable checkout with a controlled extractor."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
IDS = ("F01_formulas", "F02_tables")
EXTRACTOR = """\
# SPDX-License-Identifier: Apache-2.0
import argparse, json, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tools"))
from run_storage import start_run, unique_stamp

parser = argparse.ArgumentParser()
parser.add_argument("pdf", type=Path)
parser.add_argument("--out", type=Path)
parser.add_argument("--log-dir", type=Path)
parser.add_argument("--keep-raw", action="store_true")
args = parser.parse_args()
mode = json.loads((root / "modes.json").read_text()).get(args.pdf.stem, "valid")
if mode == "failed":
    raise SystemExit(7)
if mode == "old only":
    raise SystemExit(0)
logs = args.log_dir or args.out / "logs"
logs.mkdir(exist_ok=True, parents=True)
log = logs / (unique_stamp() + ".log")
log.write_text("fixture test")
with start_run(args.pdf, args.out, log) as run:
    stem = args.pdf.stem
    blocks = [{"type": "text", "text": "delivered block"}]
    raw_blocks = [{"type": "text", "text": "original block"}]
    files = {".md": "new draft " + stem, ".raw.md": "new raw " + stem,
             ".blocks.json": json.dumps(blocks), ".raw.blocks.json": json.dumps(raw_blocks)}
    if mode in ("missing raw blocks", "unchanged blocks"):
        del files[".raw.blocks.json"]
    if mode == "missing raw blocks":
        blocks[0]["img_path"] = stem + "_assets/figure.png"
        files[".blocks.json"] = json.dumps(blocks)
    if mode == "bad blocks":
        files[".blocks.json"] = "[]"
    if mode == "blank raw":
        files[".raw.md"] = "  "
    for suffix, value in files.items():
        (run.directory / (stem + suffix)).write_text(value)
    run.save(status="failed" if mode == "bad status" else "succeeded",
             engine="mineru", markdown=stem + ".md")
    if mode == "wrong hash":
        run.save(sha256="incorrect")
    if mode == "other invocation":
        run.save(audit_log=str(root / "unrelated.log"))
"""

class FixtureRefreshTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.fx = self.root / "tests/fixtures"
        for folder in ("pdf", "truth", "golden", "golden_raw", "out"):
            (self.fx / folder).mkdir(parents=True)
        self.root.joinpath("tools").symlink_to(ROOT / "tools", target_is_directory=True)
        self.root.joinpath("pipeline").mkdir()
        (self.root / "pipeline/extract.py").write_text(EXTRACTOR)
        shutil.copyfile(ROOT / "tests/fixtures/run_fixtures.py", self.fx / "run_fixtures.py")
        self.report = self.fx / "report.json"
        for stem in IDS:
            for folder, ext in (("pdf", ".pdf"), ("truth", ".json")):
                name = stem + ext
                shutil.copyfile(ROOT / "tests/fixtures" / folder / name, self.fx / folder / name)
            for folder in ("golden", "golden_raw"):
                for ext in (".md", ".blocks.json"):
                    (self.fx / folder / (stem + ext)).write_text("original " + folder)
            for ext in (".md", ".raw.md", ".blocks.json", ".raw.blocks.json"):
                (self.fx / "out" / (stem + ext)).write_text("left over from an earlier run")
        self.report.write_text(json.dumps({"fixtures": {s: {"prior": s} for s in IDS},
                                          "fixtures_raw": {s: {"prior_raw": s} for s in IDS}}))

    def invoke(self, *args, modes=None):
        (self.root / "modes.json").write_text(json.dumps(modes or {}))
        return subprocess.run([sys.executable, "-S", str(self.fx / "run_fixtures.py"), *args],
                              capture_output=True, text=True, cwd=self.root)

    def snapshot(self):
        return {p: p.read_bytes() for p in [self.report, *self.fx.glob("golden*/*")]}

    def test_failed_second_extraction_preserves_the_entire_batch_and_scores(self):
        previous = self.snapshot()
        proc = self.invoke("--refresh-golden", modes={IDS[1]: "failed"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(IDS[1], proc.stdout + proc.stderr)
        self.assertEqual(self.snapshot(), previous)

    def test_old_success_cannot_stand_in_for_a_new_run(self):
        proc = self.invoke("--refresh-golden")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        previous = self.snapshot()
        proc = self.invoke("--refresh-golden", modes={IDS[1]: "old only"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.snapshot(), previous)

    def test_withholds_batch_on_invalid_record_or_artifact(self):
        previous = self.snapshot()
        for mode in ("missing raw blocks", "bad blocks", "blank raw", "bad status", "wrong hash", "other invocation"):
            with self.subTest(mode=mode):
                proc = self.invoke("--refresh-golden", modes={IDS[1]: mode})
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(self.snapshot(), previous)

    def test_refresh_uses_all_four_permanent_run_artifacts_and_keeps_other_scores(self):
        before = self.snapshot()
        stem, untouched = IDS
        proc = self.invoke("--refresh-golden", "--only", stem)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual((self.fx / "golden" / (stem + ".md")).read_text(), "new draft " + stem)
        self.assertEqual((self.fx / "golden_raw" / (stem + ".md")).read_text(), "new raw " + stem)
        for folder, text in (("golden", "delivered block"), ("golden_raw", "original block")):
            blocks = json.loads((self.fx / folder / (stem + ".blocks.json")).read_text())
            self.assertEqual(blocks[0]["text"], text)
            for ext in (".md", ".blocks.json"):
                path = self.fx / folder / (untouched + ext)
                self.assertEqual(path.read_bytes(), before[path])
        report = json.loads(self.report.read_text())
        self.assertEqual(report["fixtures"][untouched], {"prior": untouched})
        self.assertEqual(report["fixtures_raw"][untouched], {"prior_raw": untouched})

    def test_score_only_and_empty_selections_cannot_refresh(self):
        previous = self.snapshot()
        for args in (("--score-only",), ("--only", "absent")):
            with self.subTest(args=args):
                proc = self.invoke("--refresh-golden", *args)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(self.snapshot(), previous)

    def test_missing_truth_for_later_fixture_cannot_publish_first_fixture(self):
        (self.fx / "truth" / (IDS[1] + ".json")).unlink()
        previous = self.snapshot()
        proc = self.invoke("--refresh-golden")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.snapshot(), previous)

    def test_missing_pdf_with_selected_ground_truth_preserves_batch(self):
        (self.fx / "pdf" / (IDS[1] + ".pdf")).unlink()
        previous = self.snapshot()
        proc = self.invoke("--refresh-golden")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.snapshot(), previous)

    def test_output_history_may_live_on_a_linked_volume(self):
        out = self.fx / "out"
        external = self.root / "bulk"
        out.rename(external)
        out.symlink_to(external, target_is_directory=True)
        proc = self.invoke("--refresh-golden", "--only", IDS[1])
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual((self.fx / "golden" / (IDS[1] + ".md")).read_text(), "new draft " + IDS[1])

    def test_interrupted_publication_is_rolled_back_before_next_attempt(self):
        previous = self.snapshot()
        (self.root / "modes.json").write_text("{}")
        abrupt_exit = """
import os, runpy, sys
from pathlib import Path
original = os.replace
def interrupt(src, dest, *args, **kwargs):
    original(src, dest, *args, **kwargs)
    if Path(dest) == Path(sys.argv[0]).parent / "golden/F01_formulas.md":
        os._exit(47)
os.replace = interrupt
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        proc = subprocess.run([sys.executable, "-S", "-c", abrupt_exit, str(self.fx / "run_fixtures.py"),
                               "--refresh-golden"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 47, proc.stdout + proc.stderr)
        self.assertNotEqual(self.snapshot(), previous)
        proc = self.invoke("--refresh-golden", modes={IDS[0]: "failed"})
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.snapshot(), previous)
        self.assertFalse((self.fx / ".fixture-refresh-pending").exists())

    def test_full_refresh_detects_a_baselined_fixture_missing_both_inputs(self):
        for folder, extension in (("pdf", ".pdf"), ("truth", ".json")):
            (self.fx / folder / (IDS[1] + extension)).unlink()
        previous = self.snapshot()
        proc = self.invoke("--refresh-golden")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.snapshot(), previous)

    def test_concurrent_partial_refreshes_publish_both_scores(self):
        (self.root / "modes.json").write_text("{}")
        cmd = [sys.executable, "-S", str(self.fx / "run_fixtures.py"), "--refresh-golden", "--only"]
        with subprocess.Popen([*cmd, IDS[0]], stdout=subprocess.PIPE, stderr=subprocess.PIPE) as first:
            second = subprocess.run([*cmd, IDS[1]], capture_output=True)
            out, err = first.communicate(timeout=15)
        self.assertEqual(first.returncode, 0, out + err)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        report = json.loads(self.report.read_text())
        for stem in IDS:
            for key in ("fixtures", "fixtures_raw"):
                self.assertEqual(report[key][stem]["id"], stem)
            self.assertEqual((self.fx / "golden" / (stem + ".md")).read_text(), "new draft " + stem)

    def test_native_block_file_serves_both_baselines_when_paths_were_unchanged(self):
        stem = IDS[1]
        proc = self.invoke("--refresh-golden", "--only", stem, modes={stem: "unchanged blocks"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        name = stem + ".blocks.json"
        delivered = (self.fx / "golden" / name).read_bytes()
        self.assertEqual(json.loads(delivered)[0]["text"], "delivered block")
        self.assertEqual((self.fx / "golden_raw" / name).read_bytes(), delivered)

    def test_score_only_keeps_extraction_metadata_and_records_scoring_runtime_separately(self):
        producer = dict(generated="2001-02-03T04:05Z", source="archived-producer",
                        versions={"mineru": "producer-version", "python": "producer-python"})
        previous = json.loads(self.report.read_text())
        previous.update(producer)
        self.report.write_text(json.dumps(previous))
        for stem in IDS:
            for folder in ("golden", "golden_raw"):
                shutil.copyfile(ROOT / "tests/fixtures" / folder / (stem + ".md"),
                                self.fx / folder / (stem + ".md"))
        reading = self.fx / "golden" / (IDS[0] + ".md")
        reading.write_bytes(reading.read_bytes().replace(b"\n", b"\r\n"))
        proc = self.invoke("--score-only", "--source", "golden")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(self.report.read_text())
        for key, value in producer.items():
            self.assertEqual(report[key], value)
        self.assertEqual(report["scoring"]["source"], "tests/fixtures/golden")
        self.assertIsNone(report["scoring"]["versions"]["mineru"])
        self.assertNotEqual(report["scoring"]["generated"], producer["generated"])
        self.assertEqual(report["scoring"]["artifacts"][IDS[0]]["markdown_sha256"],
                         hashlib.sha256(reading.read_bytes()).hexdigest())
        for stem in IDS:
            self.assertEqual(report["provenance"][stem], producer)

    def test_partial_refresh_records_each_producer_without_reattributing_other_fixtures(self):
        old = dict(generated="2001-02-03T04:05Z", source="archived-producer",
                   versions={"mineru": "producer-version"})
        previous = json.loads(self.report.read_text())
        previous.update(old)
        self.report.write_text(json.dumps(previous))
        stem, untouched = IDS
        proc = self.invoke("--refresh-golden", "--only", stem)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = json.loads(self.report.read_text())
        self.assertEqual(report["provenance"][untouched], old)
        producer = report["provenance"][stem]
        self.assertNotEqual(producer["generated"], old["generated"])
        self.assertEqual(producer["source"], "tests/fixtures/out")
        self.assertIsNone(producer["versions"]["mineru"])
        record = next((self.fx / "out/documents").glob("*/runs/*/run.json"))
        self.assertEqual(producer["run_id"], record.parent.name)
        self.assertEqual(producer["sha256"], json.loads(record.read_text())["sha256"])


class FixtureBuildCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("build_fixtures.py", "spec.py"):
            shutil.copyfile(ROOT / "tests/fixtures" / name, self.root / name)

    def invoke(self, *args):
        return subprocess.run([sys.executable, str(self.root / "build_fixtures.py"), *args],
                              capture_output=True, text=True,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})

    def test_check_detects_derived_scan_truth_drift(self):
        built = self.invoke("--no-tex")
        self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
        truth = self.root / "truth/F01_formulas_scan.json"
        data = json.loads(truth.read_text())
        data.update(scanned=False, title="Changed derived scan truth")
        truth.write_text(json.dumps(data))
        checked = self.invoke("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertIn("F01_formulas_scan.json", checked.stdout)

    def test_check_does_not_create_output_directories(self):
        checked = self.invoke("--check")
        self.assertEqual(checked.returncode, 1, checked.stdout + checked.stderr)
        self.assertEqual({p.name for p in self.root.iterdir()}, {"build_fixtures.py", "spec.py"})
