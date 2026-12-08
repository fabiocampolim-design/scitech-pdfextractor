# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""A strict documentation build must not conceal renderer failures."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class ManualBuildTests(unittest.TestCase):
    def run_build(self, mode, strict=True):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        pandoc = root / "pandoc"
        pandoc.write_text(f"#!{sys.executable}\n" +
                         "import sys, pathlib\n"
                         "target=pathlib.Path(sys.argv[sys.argv.index('-o')+1])\n"
                         f"mode={mode!r}\n"
                         "if mode=='html-fail' and target.suffix=='.html':\n"
                         " print('deliberate HTML conversion failure', file=sys.stderr); sys.exit(7)\n"
                         "target.write_text('generated')\n"
                         "if target.suffix=='.pdf': print('Missing character: unknown glyph', file=sys.stderr)\n")
        pandoc.chmod(0o755)
        engine = root / "xelatex"
        engine.write_text("#!/bin/sh\nexit 0\n")
        engine.chmod(0o755)
        command = [sys.executable, str(ROOT / "docs/build_manual.py"), "--outdir", str(root / "out")]
        if strict:
            command.append("--strict")
        return subprocess.run(command, env={**os.environ, "PATH": str(root)},
                              capture_output=True, text=True, timeout=30)

    def test_strict_missing_glyphs_fail(self):
        result = self.run_build("missing-glyph")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("glyph", result.stdout)

    def test_pandoc_failure_is_a_clear_build_error(self):
        result = self.run_build("html-fail")
        self.assertEqual(result.returncode, 1)
        self.assertIn("deliberate HTML conversion failure", result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
