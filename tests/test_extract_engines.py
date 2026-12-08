# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""pipeline/extract.py --engines: 0/empty = the default engine (today's
behaviour), a list or `all` = several engines, each delivered as its own
Markdown under <stem>.alt/, plus a comparison report with critical spots
first. Exercised with a fake registry whose engines are tiny Python
commands, so no extractor is needed."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "tools"))
import extract  # noqa: E402

FAKE = """
[paths]
conda_root = "{tmp}"

[python]
"fake-env" = {py}

[[engines]]
key = "alpha"
name = "Alpha"
default = true
env = "fake-env"
command = ["{python}", "-c", "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text('# Title' + chr(10)*2 + 'The gap is 0.2 eV at a bias of fifty millivolts, measured on twelve devices over three cooldowns with the same lock-in settings and the same wiring.' + chr(10)*2 + 'where' + chr(10), encoding='utf-8')", "{out}/{stem}.md"]
output = "{out}/{stem}.md"
ocr = true
gpu_gb = 0

[[engines]]
key = "beta"
name = "Beta"
env = "fake-env"
command = ["{python}", "-c", "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text('# Title' + chr(10)*2 + 'The gap is 0.3 eV at a bias of fifty millivolts, measured on twelve devices over three cooldowns with the same lock-in settings and the same wiring.' + chr(10)*2 + 'where' + chr(10), encoding='utf-8')", "{out}/{stem}.md"]
output = "{out}/{stem}.md"
ocr = false
gpu_gb = 0
"""


class EnginesFlagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pdfx_xe_"))
        self.reg = self.tmp / "engines.toml"
        py = repr(sys.executable).replace("'", '"')
        self.reg.write_text(FAKE.replace("{tmp}", self.tmp.as_posix()).replace("{py}", py), encoding="utf-8")
        self.pdf = self.tmp / "paper.pdf"
        self.pdf.write_bytes(b"%PDF-1.4 fake")
        self.out = self.tmp / "out"

    def test_flag_exists_with_default_zero(self):
        args = extract.build_parser().parse_args(["x.pdf"])
        self.assertEqual(args.engines, "0")
        self.assertTrue(hasattr(args, "registry"))

    def test_all_engines_delivers_alternatives_and_a_comparison(self):
        rc = extract.main([str(self.pdf), "--out", str(self.out), "--registry", str(self.reg), "--engines", "all", "--quiet"])
        self.assertEqual(rc, 0)
        primary = (self.out / "paper.md").read_text(encoding="utf-8")
        self.assertIn("0.2 eV", primary)                       # the first selected engine is delivered as <stem>.md
        alt = self.out / "paper.alt" / "beta.md"
        self.assertTrue(alt.exists(), list(self.out.rglob("*")))
        self.assertIn("0.3 eV", alt.read_text(encoding="utf-8"))
        report = (self.out / "paper.compare.md").read_text(encoding="utf-8")
        self.assertIn("engines: alpha, beta", report)
        self.assertIn("DISAGREE", report)                      # 0.2 vs 0.3: numbers differ
        self.assertTrue((self.out / "paper.compare.json").exists())

    def test_selection_by_number_orders_the_reference(self):
        rc = extract.main([str(self.pdf), "--out", str(self.out), "--registry", str(self.reg), "--engines", "2,1", "--quiet"])
        self.assertEqual(rc, 0)
        self.assertIn("0.3 eV", (self.out / "paper.md").read_text(encoding="utf-8"))
        self.assertTrue((self.out / "paper.alt" / "alpha.md").exists())

    def test_audit_log_is_written_after_every_file_not_only_at_the_end(self):
        # a run killed by the system (memory watchdog, 2026-09-04) must leave the
        # lines of the files it had finished, or their timings are lost
        pdf2 = self.tmp / "second.pdf"
        pdf2.write_bytes(b"%PDF-1.4 fake")
        calls = {"n": 0}
        real = extract.run_multi

        def dies_on_second(*a, **kw):
            calls["n"] += 1
            if calls["n"] == 2:
                raise KeyboardInterrupt
            return real(*a, **kw)

        extract.run_multi = dies_on_second
        try:
            with self.assertRaises(KeyboardInterrupt):
                extract.main([str(self.tmp), "--out", str(self.out), "--registry", str(self.reg), "--engines", "all", "--quiet"])
        finally:
            extract.run_multi = real
        logs = list((self.out / "logs").glob("extract-*.log"))
        self.assertEqual(len(logs), 1)
        text = logs[0].read_text(encoding="utf-8")
        self.assertIn("paper.pdf: engine=alpha ok=True", text)
        self.assertNotIn("second.pdf:", text)
        runs = [json.loads(p.read_text()) for p in self.out.glob("documents/*/runs/*/run.json")]
        self.assertCountEqual([run["status"] for run in runs], ["interrupted", "succeeded"])
        self.assertFalse((self.out / "second.md").exists())

    def test_unknown_engine_is_an_error(self):
        rc = extract.main([str(self.pdf), "--out", str(self.out), "--registry", str(self.reg), "--engines", "zeta"])
        self.assertEqual(rc, 1)

    def test_unsupported_options_are_reported_together_before_creating_a_run(self):
        for index, (selection, options, bad) in enumerate([
            ("alpha,beta", ["--raw"], ["--raw"]),
            ("2,1", ["--lang=ch", "--retries", "1"], ["--lang", "--retries"]),
            ("all", ["--fallback", "--no-blocks", "--verbose"], ["--fallback", "--no-blocks", "--verbose"]),
            ("alpha", ["--retries=0", "--keep-raw"], ["--retries", "--keep-raw"]),
            ("alpha,beta", ["--quick", "--raw"], ["--quick", "--raw"]),
        ]):
            with self.subTest(selection=selection, options=options):
                out = self.tmp / f"out-{index}"
                log = self.tmp / f"logs-{index}"
                errors = io.StringIO()
                with contextlib.redirect_stderr(errors):
                    rc = extract.main([str(self.pdf), "--registry", str(self.reg), "--engines", selection,
                                       "--out", str(out), "--log-dir", str(log), "--quiet", *options])
                self.assertEqual(rc, 1, errors.getvalue())
                for flag in bad:
                    self.assertIn(flag, errors.getvalue())
                self.assertFalse(out.exists())
                self.assertFalse(log.exists())

    def test_mineru_reference_still_publishes_its_raw_shortcut_in_a_comparison(self):
        setup = self.reg.read_text().replace('key = "alpha"', 'key = "mineru"', 1)
        native = "pathlib.Path(sys.argv[1]).with_suffix('.raw.md').write_text('native reading'); "
        self.reg.write_text(setup.replace("import sys,pathlib; ", "import sys,pathlib; " + native, 1))
        rc = extract.main([str(self.pdf), "--out", str(self.out), "--registry", str(self.reg),
                           "--engines", "mineru,beta", "--keep-raw", "--quiet"])
        self.assertEqual(rc, 0)
        self.assertEqual((self.out / "paper.raw.md").read_text(), "native reading")
        self.assertTrue((self.out / "paper.compare.json").is_file())


if __name__ == "__main__":
    unittest.main()
