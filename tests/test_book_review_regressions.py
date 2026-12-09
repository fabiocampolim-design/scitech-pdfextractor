# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Book delivery tolerates explicit gaps without turning missing content into success."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import argparse

import pymupdf

from tests import test_book_extract as book_harness

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from book_extract import blank_source_part, config_for
from engines import Engine, Registry
from pdf_regions import retry_identity


class BookReviewTests(unittest.TestCase):
    setUp = book_harness.BookExtractionTests.setUp
    write_registry = book_harness.BookExtractionTests.write_registry
    invoke = book_harness.BookExtractionTests.invoke
    records = book_harness.BookExtractionTests.records
    calls = book_harness.BookExtractionTests.calls

    def test_mixed_fallback_note_names_page_producers_and_resume(self):
        book_harness.BookExtractionTests.test_resume_retries_primary_when_a_direct_part_previously_fell_back_to_quick(self)
        initial = json.loads(self.records()[0].read_text())
        self.assertIn("pages 1-2: mineru", initial["note"])
        self.assertIn("pages 3-4: quick", initial["note"])
        self.assertIn("--resume", initial["note"])

    def replace_source(self, blank_pages):
        self.pdf.unlink()
        with pymupdf.open() as doc:
            for number in range(1, 5):
                page = doc.new_page()
                if number not in blank_pages:
                    page.insert_text((40, 40), f"PAGE {number}")
            doc.save(self.pdf)
        script = self.worker.read_text().replace("first = pages[0].split()[-1]",
                                                 "first = pages[0].split()[-1] if pages[0] else 'blank'")
        self.worker.write_text(script +
            "if not any(pages):\n"
            " (out / (pdf.stem+'.md')).write_text('<!-- no content -->')\n"
            " (out / (pdf.stem+'.blocks.json')).write_text('[]')\n")

    def test_placeholders_and_missing_contained_images_are_retained_with_persisted_warnings(self):
        additions = '\n![empty]()\n![fragment](#plot)\n![missing](missing.png)\n<img src="absent.png">\n![ref][absent]\n\n[absent]: missing-ref.png\n'
        self.worker.write_text(self.worker.read_text() +
            f"with (out / (pdf.stem+'.md')).open('a') as f: f.write({additions!r})\n")
        result = self.invoke("--pages", "1-2", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        text = (path.parent / record["markdown"]).read_text()
        for target in ("![empty]()", "![fragment](#plot)", "![missing](missing.png)", '<img src="absent.png">'):
            self.assertIn(target, text)
        self.assertIn("![ref][absent]", text)
        evidence = record["book"]["parts"][0]["engines"]["mineru"]
        checkpoint = json.loads((path.parent / evidence["directory"] / "part.json").read_text())
        self.assertEqual({warning["url"] for warning in checkpoint["warnings"]},
                         {"", "#plot", "missing.png", "absent.png", "missing-ref.png"})
        self.assertIn("image", record["note"])
        result = self.invoke("--pages", "1-2", "--resume", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 1)

    def test_image_escapes_symlinks_and_nonregular_targets_still_fail(self):
        for case, target in (("escape", "../outside.png"), ("directory", "assets"), ("symlink", "link.png")):
            with self.subTest(case=case):
                self.out = self.root / case
                original = self.worker.read_text()
                extra = ""
                if case == "symlink":
                    extra = f"(out / 'link.png').symlink_to({str(self.root / 'outside.png')!r})\n"
                self.worker.write_text(original + extra +
                    f"with (out / (pdf.stem+'.md')).open('a') as f: f.write('\\n![bad]({target})\\n')\n")
                result = self.invoke("--pages", "1-2", engines="mineru")
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertFalse((self.out / "book.md").exists())
                self.worker.write_text(original)

    def test_verified_blank_part_is_checkpointed_and_resumed_beside_nonempty_parts(self):
        self.replace_source({2})
        result = self.invoke("--part-pages", "1", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        blank = record["book"]["parts"][1]["engines"]["mineru"]
        self.assertTrue(blank["ok"])
        self.assertTrue(blank["checkpoint"]["empty"])
        self.assertIn("blank", blank["note"])
        self.assertIn("<!-- PDF pages 2-2 -->", (path.parent / record["markdown"]).read_text())
        result = self.invoke("--part-pages", "1", "--resume", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(len(self.calls()), 3)
        self.assertTrue(all(p["engines"]["mineru"]["reused"]
                            for p in json.loads(self.records()[-1].read_text())["book"]["parts"]))

    def test_empty_reading_of_nonblank_source_never_becomes_a_successful_part(self):
        self.worker.write_text(self.worker.read_text() +
            "if pages == ['PAGE 2']:\n"
            " (out / (pdf.stem+'.md')).write_text('<!-- image -->')\n")
        result = self.invoke("--part-pages", "1", engines="mineru")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        self.assertIsNone(record["markdown"])
        self.assertFalse(record["book"]["parts"][1]["engines"]["mineru"]["ok"])
        self.assertIn("source", record["book"]["parts"][1]["engines"]["mineru"]["note"])

    def test_wholly_blank_book_cannot_publish_markers_as_a_successful_reading(self):
        self.replace_source({1, 2, 3, 4})
        result = self.invoke("--part-pages", "1", engines="mineru")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        self.assertIsNone(record["markdown"])
        self.assertFalse((self.out / "book.md").exists())
        self.assertIn("empty", record["note"])
        self.assertTrue(all(p["engines"]["mineru"]["checkpoint"]["empty"] for p in record["book"]["parts"]))

    def test_placeholder_only_book_cannot_supply_a_usable_reading(self):
        self.worker.write_text(self.worker.read_text() +
            "(out / (pdf.stem+'.md')).write_text('![empty]()\\n![missing][absent]\\n\\n[absent]: missing.png\\n')\n"
            "(out / (pdf.stem+'.blocks.json')).write_text('[]')\n")
        result = self.invoke("--pages", "1-2", engines="mineru")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        self.assertIsNone(record["markdown"])
        self.assertFalse((self.out / "book.md").exists())
        self.assertIn("no usable", record["note"].lower())

    def test_image_syntax_in_math_stays_literal_and_escaped_file_paths_are_packaged(self):
        self.worker.write_text(self.worker.read_text() +
            "(out / 'under_score.png').write_bytes((out / 'assets' / 'plot one.png').read_bytes())\n"
            "with (out / (pdf.stem+'.md')).open('a') as f:\n"
            " f.write('\\n$x ![a](missing.png) y$\\n\\n![plot](under\\\\_score.png)\\n')\n")
        result = self.invoke("--pages", "1-2", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        text = (path.parent / record["markdown"]).read_text()
        self.assertIn("$x ![a](missing.png) y$", text)
        self.assertIn("under_score.png", text)
        self.assertFalse(record["book"]["parts"][0]["engines"]["mineru"]["warnings"])


class DeclaredIdentityTests(unittest.TestCase):
    def test_relative_mineru_config_bytes_invalidate_both_book_and_retry(self):
        engine = Engine(1, "mineru", "MinerU", "test", ["{python}"], "{out}/{stem}.md")
        registry = Registry([engine], {}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "custom.json"
            config.write_text('{"model": "first"}')
            with patch("book_extract.runtime_identity", return_value={}), patch("pdf_regions.runtime_identity", return_value={}), \
                    patch.dict("os.environ", HOME=temporary, MINERU_TOOLS_CONFIG_JSON="custom.json"):
                settings, book_a = config_for(args, engine, registry, True)
                retry_a = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")[0]
                config.write_text('{"model": "second"}')
                book_b = config_for(args, engine, registry, True)[1]
                retry_b = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")[0]
            self.assertIn(str(config), settings["configuration_files"])
            self.assertNotEqual(book_a, book_b)
            self.assertNotEqual(retry_a, retry_b)

    def test_launcher_pymupdf_changes_invalidate_book_and_retry_keys(self):
        engine = Engine(1, "trial", "Trial", "test", ["{python}"], "{out}/{stem}.md")
        registry = Registry([engine], {}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        with patch("book_extract.runtime_identity", return_value={}), patch("pdf_regions.runtime_identity", return_value={}):
            with patch.object(pymupdf, "VersionBind", "first"):
                book_a = config_for(args, engine, registry, True)[1]
                retry_a = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")[0]
            with patch.object(pymupdf, "VersionBind", "second"):
                book_b = config_for(args, engine, registry, True)[1]
                retry_b = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")[0]
        self.assertNotEqual(book_a, book_b)
        self.assertNotEqual(retry_a, retry_b)

    def test_book_and_retry_keys_include_declared_inherited_environment(self):
        engine = Engine(1, "trial", "Trial", "test", ["{python}"], "{out}/{stem}.md")
        engine.identity_environment = ["VENDOR_SPECIAL_MODE"]
        registry = Registry([engine], {}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        with patch("book_extract.runtime_identity", return_value={}), patch("pdf_regions.runtime_identity", return_value={}):
            with patch.dict("os.environ", VENDOR_SPECIAL_MODE="first-secret"):
                book_a = config_for(args, engine, registry, True)[1]
                retry_a, first = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")
            with patch.dict("os.environ", VENDOR_SPECIAL_MODE="second-secret"):
                book_b = config_for(args, engine, registry, True)[1]
                retry_b = retry_identity(engine, registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")[0]
        self.assertNotEqual(book_a, book_b)
        self.assertNotEqual(retry_a, retry_b)
        self.assertNotIn("first-secret", json.dumps(first))


class BlankSourceProofTests(unittest.TestCase):
    def test_shading_only_source_is_not_mistaken_for_a_blank_part(self):
        with tempfile.TemporaryDirectory() as temporary:
            pdf = Path(temporary) / "plate.pdf"
            with pymupdf.open() as doc:
                page = doc.new_page(width=200, height=200)
                shading = doc.get_new_xref()
                doc.update_object(shading, "<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [0 0 200 0] "
                    "/Function << /FunctionType 2 /Domain [0 1] /C0 [0 0 0] /C1 [1 0 0] /N 1 >> "
                    "/Extend [true true] >>")
                resources = int(doc.xref_get_key(page.xref, "Resources")[1].split()[0])
                doc.xref_set_key(resources, "Shading", f"<< /Plate {shading} 0 R >>")
                stream = doc.get_new_xref()
                doc.update_object(stream, "<< >>")
                doc.update_stream(stream, b"/Plate sh")
                page.set_contents(stream)
                doc.save(pdf)
            self.assertFalse(blank_source_part(pdf))


if __name__ == "__main__":
    unittest.main()
