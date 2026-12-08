# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""The public CLI keeps document histories independent of filenames and retries."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "pipeline" / "extract.py"


class RunStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "outputs"
        self.inputs = self.root / "inputs"
        self.inputs.mkdir()
        self.pdf = self.inputs / "paper.pdf"
        self.pdf.write_bytes(b"first document")
        # Tiny independent processes exercise the normal registry and CLI paths.
        worker = self.root / "worker.py"
        worker.write_text(
            "import pathlib, sys\n"
            "pdf, out, control = map(pathlib.Path, sys.argv[1:4])\n"
            "engine = sys.argv[4]\n"
            "if (control / engine).exists(): sys.exit(0)\n"
            "if (control / (engine + '.empty')).exists():\n"
            "    (out / (pdf.stem + '.md')).write_text(' \t'); sys.exit(0)\n"
            "(out / (pdf.stem + '.md')).write_bytes(pdf.read_bytes())\n"
        )
        self.reg = self.root / "registry.toml"
        registry = f'[python]\ntrial = {json.dumps(sys.executable)}\n'
        for engine in ("first", "second"):
            command = ["{python}", str(worker), "{pdf}", "{out}", str(self.root), engine]
            registry += (
                f'[[engines]]\nkey = "{engine}"\nenv = "trial"\n'
                f'default = {str(engine == "first").lower()}\n'
                f'command = {json.dumps(command)}\noutput = "{{out}}/{{stem}}.md"\n'
            )
        self.reg.write_text(registry)

    def invoke(self, source, engines="all"):
        return subprocess.run(
            [sys.executable, str(CLI), str(source), "--out", str(self.out),
             "--registry", str(self.reg), "--engines", engines, "--quiet"],
            text=True, capture_output=True, timeout=45,
        )

    def runs(self, pdf):
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
        return list((self.out / "documents" / digest / "runs").glob("*/run.json"))

    def test_same_name_different_bytes_and_renamed_identical_copy(self):
        other = self.inputs / "other" / self.pdf.name
        other.parent.mkdir()
        other.write_bytes(b"second document")
        renamed = self.inputs / "copy.pdf"
        renamed.write_bytes(self.pdf.read_bytes())
        result = self.invoke(self.inputs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.runs(other)), 1)
        self.assertEqual(len(self.runs(renamed)), 2)
        for pdf in (other, self.pdf):
            for manifest in self.runs(pdf):
                record = json.loads(manifest.read_text())
                draft = manifest.parent / record["markdown"]
                self.assertEqual(draft.read_bytes(), pdf.read_bytes())
                self.assertEqual(record["review_status"], "unreviewed")
        self.assertFalse((self.out / "paper.md").exists())
        self.assertEqual((self.out / "copy.md").read_bytes(), self.pdf.read_bytes())

    def test_partial_and_failed_reruns_preserve_prior_review_and_evidence(self):
        self.assertEqual(self.invoke(self.pdf).returncode, 0)
        original = self.runs(self.pdf)
        self.assertEqual(len(original), 1)
        reviewed = original[0].parent / "reviewed.md"
        reviewed.write_text("Reviewer correction")
        first_report = original[0].parent / "paper.compare.json"
        comparison = first_report.read_bytes()
        (self.root / "first").touch()  # exit 0 with no new Markdown
        self.assertEqual(self.invoke(self.pdf).returncode, 0)
        second = next(p for p in self.runs(self.pdf) if p not in original)
        record = json.loads(second.read_text())
        self.assertEqual(record["engine"], "second")
        self.assertFalse((second.parent / "paper.compare.json").exists())
        self.assertFalse((self.out / "paper.compare.json").exists())
        (self.root / "second").touch()
        self.assertEqual(self.invoke(self.pdf).returncode, 2)
        manifests = self.runs(self.pdf)
        self.assertEqual(len(manifests), 3)
        failed = next(p for p in manifests if p not in [*original, second])
        record = json.loads(failed.read_text())
        self.assertEqual(record["status"], "failed")
        self.assertIsNone(record["markdown"])
        self.assertEqual((self.out / "paper.md").resolve(), second.parent / "paper.md")
        self.assertEqual(reviewed.read_text(), "Reviewer correction")
        self.assertEqual(first_report.read_bytes(), comparison)

    def test_concurrent_extractions_create_distinct_runs_and_audits(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(self.invoke, [self.pdf, self.pdf]))
        self.assertEqual([r.returncode for r in results], [0, 0])
        records = self.runs(self.pdf)
        self.assertEqual(len(records), 2)
        self.assertEqual(len(list((self.out / "logs").glob("extract-*.log"))), 2)
        for record in records:
            self.assertEqual(json.loads(record.read_text())["status"], "succeeded")
            self.assertEqual((record.parent / "paper.md").read_bytes(), self.pdf.read_bytes())

    def test_existing_flat_output_is_preserved(self):
        self.out.mkdir()
        old = self.out / "paper.md"
        old.write_text("Earlier edited Markdown")
        result = self.invoke(self.pdf)
        self.assertEqual(old.read_text(), "Earlier edited Markdown")
        self.assertIn("paper.md", result.stderr)
        self.assertEqual(result.returncode, 2)
        records = self.runs(self.pdf)
        self.assertEqual(len(records), 1)
        self.assertEqual(json.loads(records[0].read_text())["status"], "succeeded")

    def test_empty_primary_run_uses_other_selected_engine(self):
        (self.root / "first.empty").touch()
        result = self.invoke(self.pdf)
        self.assertEqual(result.returncode, 0, result.stderr)
        record = json.loads(self.runs(self.pdf)[0].read_text())
        self.assertEqual(record["engine"], "second")
        self.assertFalse(record["engines"][0]["ok"])

    def test_batch_does_not_reextract_engine_generated_pdfs(self):
        self.out = self.inputs / "outputs"
        self.assertEqual(self.invoke(self.inputs).returncode, 0)
        generated = self.runs(self.pdf)[0].parent / "engine-copy.pdf"
        generated.write_bytes(b"derived PDF")
        result = self.invoke(self.inputs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.runs(generated), [])

    def test_batch_does_not_reextract_previous_output_roots(self):
        previous = self.inputs / "old-output/documents" / ("a" * 64) / "runs/old/parts/part.pdf"
        previous.parent.mkdir(parents=True)
        previous.write_bytes(b"derived PDF")
        result = self.invoke(self.inputs)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.runs(previous), [])

    def test_invalid_arguments_have_exit_one_without_creating_output(self):
        for flag in ("--no-such-flag", "--retries=bad", "--part-pages=bad"):
            with self.subTest(flag=flag):
                result = subprocess.run([sys.executable, str(CLI), str(self.pdf), "--out", str(self.out), flag],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertFalse(self.out.exists())

    def test_direct_mineru_rerun_without_blocks_keeps_each_draft_complete(self):
        mineru = self.root / "mineru"
        mineru.write_text(f"#!{sys.executable}\n" + (
            "from pathlib import Path\n"
            "import sys\n"
            "name = Path(sys.argv[sys.argv.index('-p') + 1]).stem\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1]) / name / 'auto'\n"
            "out.mkdir(parents=True)\n"
            "(out / (name + '.md')).write_bytes(b'# Conclusion\\r\\n')\n"
            "(out / (name + '_content_list.json')).write_text('[]')\n"
            "(out / 'images').mkdir()\n"
            "(out / 'images' / 'figure.png').write_bytes(b'figure')\n"
        ))
        mineru.chmod(0o755)
        env = {**os.environ, "PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        command = [sys.executable, str(CLI), str(self.pdf), "--out", str(self.out), "--quiet"]
        for flags in (["--keep-raw"], ["--no-blocks"]):
            result = subprocess.run(command + flags, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        older, newer = sorted(self.runs(self.pdf))
        self.assertTrue((older.parent / "paper.blocks.json").is_file())
        self.assertFalse((newer.parent / "paper.blocks.json").exists())
        self.assertFalse((self.out / "paper.blocks.json").exists())
        self.assertFalse((self.out / "paper.raw.md").exists())
        for run in (older, newer):
            self.assertEqual((run.parent / "paper.raw.md").read_bytes(), b"# Conclusion\r\n")
            self.assertEqual((run.parent / "paper_assets/figure.png").read_bytes(), b"figure")

    def test_stock_quick_adapter_uses_the_parent_run(self):
        # Only the library call is substituted. The shipped adapter runs in
        # its configured interpreter and must leave a single document history.
        root = CLI.parents[1]
        (self.root / "pymupdf4llm.py").write_text(
            "from pathlib import Path\ndef to_markdown(path): return Path(path).read_text()\n"
        )
        self.reg.write_text((root / "engines.toml").read_text() +
                            f'\n[python]\npdfextract = {json.dumps(sys.executable)}\n')
        result = subprocess.run(
            [sys.executable, str(CLI), str(self.pdf), "--engines", "quick", "--out", str(self.out),
             "--registry", str(self.reg), "--quiet"],
            env={**os.environ, "PYTHONPATH": str(self.root)}, text=True, capture_output=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.out.rglob("run.json")), self.runs(self.pdf))
        draft = self.runs(self.pdf)[0].parent
        self.assertEqual((draft / "paper.alt/quick/paper.md").read_bytes(), self.pdf.read_bytes())
