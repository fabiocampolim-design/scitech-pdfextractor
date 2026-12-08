# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""MinerU native JSON survives temporary extraction and registered publication."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import extract


class NativeEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.pdf = self.root / "paper.pdf"
        self.pdf.write_bytes(b"source")
        self.out = self.root / "out"
        self.out.mkdir()
        self.native = {"middle": b'{"pdf_info": []}\n', "model": b'[{"page_info": {"page_no": 0}}]\n'}

    def native_output(self, pdf, folder, *args):
        directory = folder / pdf.stem / "auto"
        directory.mkdir(parents=True)
        (directory / (pdf.stem + ".md")).write_text("The delivered scientific reading.")
        for kind, contents in self.native.items():
            (directory / f"{pdf.stem}_{kind}.json").write_bytes(contents)
        return True, ""

    def test_native_json_is_retained_byte_for_byte_after_temporary_output_is_removed(self):
        for keep_blocks in (False, True):
            with self.subTest(keep_blocks=keep_blocks), patch.object(extract, "run_mineru_once", self.native_output):
                result = extract.run_mineru(self.pdf, self.out, "en", 0, keep_blocks=keep_blocks)
                self.assertTrue(result.ok)
                self.assertFalse(list(self.out.glob(".mineru-*")))
                for kind, contents in self.native.items():
                    self.assertEqual((self.out / f"paper.{kind}.json").read_bytes(), contents)

    def test_registered_primary_publication_copies_its_matching_native_evidence(self):
        def run(engine, pdf, folder, registry, timeout=3600):
            folder.mkdir(parents=True)
            md = folder / "paper.md"
            md.write_text("The delivered scientific reading.")
            for kind, contents in self.native.items():
                (folder / f"paper.{kind}.json").write_bytes(contents)
            return SimpleNamespace(engine="mineru", ok=True, md_path=md, sidecar_path=None, elapsed=0, note="")

        engine = SimpleNamespace(key="mineru", id=1, formulas=True)
        with patch("engines.run_engine", side_effect=run):
            records, comparison = extract.run_multi(self.pdf, self.out, [engine], None, True)
        self.assertTrue(records[0].ok)
        self.assertIsNone(comparison)
        for kind, contents in self.native.items():
            self.assertEqual((self.out / f"paper.{kind}.json").read_bytes(), contents)

    def test_selftest_rejects_a_different_mineru_on_path(self):
        other = self.root / "unrelated-mineru"
        other.write_text("#!/bin/sh\nexit 0\n")
        other.chmod(0o755)
        with patch.object(extract, "find_mineru_binary", return_value=str(other)), \
                patch.object(extract, "_pkg_version", return_value="3.4.5"), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(extract.selftest(), 1)

    def test_native_evidence_symlink_cannot_import_outside_source_directory(self):
        native = self.root / "native"
        self.native_output(self.pdf, native)
        private = self.root / "private.json"
        private.write_text(json.dumps({"private": True}))
        source = native / "paper" / "auto" / "paper_middle.json"
        source.unlink()
        source.symlink_to(private)
        self.assertTrue(extract.collect_mineru_output(self.pdf, native, self.out))
        self.assertFalse((self.out / "paper.middle.json").exists())
        self.assertEqual((self.out / "paper.model.json").read_bytes(), self.native["model"])


if __name__ == "__main__":
    unittest.main()
