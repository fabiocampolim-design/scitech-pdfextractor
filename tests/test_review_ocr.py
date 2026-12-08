# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Explicit OCR retries retain original readings, geometry and durable evidence."""
import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from review_document import new_item, new_section  # noqa: E402
from review_state import Conflict, Review  # noqa: E402


class ForcedOCRTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / "source.pdf"
        with pymupdf.open() as doc:
            for n in range(2):
                page = doc.new_page(width=300, height=200)
                page.insert_text((25, 35), f"Garbled text layer {n + 1}")
                page.draw_rect(pymupdf.Rect(30, 60, 120, 140), color=(1, 0, 0), fill=(1, 0, 0))
            doc.save(self.pdf)
        self.original_pdf = self.pdf.read_bytes()
        self.run = self.root / "run"
        self.run.mkdir()
        (self.run / "source.md").write_text("Original engine reading.")
        (self.run / "run.json").write_text(json.dumps(dict(
            status="succeeded", markdown="source.md", engine="mineru", run_id="original-run",
            source=str(self.pdf), sha256=hashlib.sha256(self.original_pdf).hexdigest())))
        self.worker = self.root / "worker.py"
        self.calls = self.root / "calls.jsonl"
        self.worker.write_text(
            "import json,os,pathlib,sys,pymupdf\n"
            "source,out,calls = map(pathlib.Path,sys.argv[1:])\n"
            "with pymupdf.open(source) as doc:\n"
            " text = [p.get_text() for p in doc]\n"
            " sizes = [list(p.rect) for p in doc]\n"
            "with calls.open('a') as f: f.write(json.dumps(dict(text=text,sizes=sizes))+'\\n')\n"
            "out.mkdir(parents=True,exist_ok=True)\n"
            "(out/'reading.md').write_text(os.environ.get('READING','OCR repaired reading.' if not any(text) else 'Ordinary retry reading.'))\n")
        self.registry = self.root / "engines.toml"
        self.write_registry()
        self.review = Review(self.run, registry=self.registry)
        state = self.review.read()
        first = new_item("i0", "para", "Original engine reading.", "mineru")
        first.update(locations=[dict(page=1, bbox=[0, 0, 600, 800])], position_uncertain=False)
        second = new_item("i1", "para", "Another original passage.", "mineru")
        second.update(locations=[dict(page=2, bbox=[0, 0, 600, 800])], anchor_page=2, position_uncertain=False)
        state["sections"] = [new_section("s0", "First"), new_section("s1", "Second")]
        state["sections"][0]["items"] = [first]
        state["sections"][1]["items"] = [second]
        self.review.save(state)

    def write_registry(self, key="mineru", ocr=True, formulas=True, reading=None):
        command = ["{python}", str(self.worker), "{pdf}", "{out}", str(self.calls)]
        text = (f'[python]\ntrial={json.dumps(sys.executable)}\n[[engines]]\n'
                f'key={json.dumps(key)}\nname={json.dumps("MinerU" if key == "mineru" else key)}\n'
                f'env="trial"\ndefault=true\nocr={str(ocr).lower()}\nformulas={str(formulas).lower()}\n'
                f'command={json.dumps(command)}\noutput="{{out}}/reading.md"\n')
        if reading:
            text += '[engines.environment]\nREADING=' + json.dumps(reading) + "\n"
        self.registry.write_text(text)

    def action(self, action, item="i0", section="s0", **options):
        return self.review.act(dict(action=action, revision=self.review.view()["revision"],
                                    section=section, item=item, **options))

    def call_rows(self):
        return [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def test_forced_retry_preserves_same_engine_and_prior_candidates_until_explicit_selection(self):
        state = self.review.read()
        state["sections"][0]["items"][0]["alternatives"]["quick"] = "Earlier independent reading."
        state["sections"][1]["status"] = "approved"
        self.review.save(state)
        value = self.action("retry", reason="Garbled text layer", force_ocr=True)
        item = value["sections"][0]["items"][0]
        self.assertEqual(item["text"], "Original engine reading.")
        self.assertEqual(item["alternatives"]["mineru"], "Original engine reading.")
        self.assertEqual(item["alternatives"]["quick"], "Earlier independent reading.")
        variants = [key for key in item["alternatives"] if key not in ("mineru", "quick")]
        self.assertEqual(len(variants), 1, item["retry_status"])
        candidate = variants[0]
        self.assertEqual(item["candidate_metadata"][candidate]["engine"], "mineru")
        self.assertIn("forced OCR", item["candidate_metadata"][candidate]["label"])
        selected = self.action("select", engine=candidate)["sections"][0]["items"][0]
        self.assertEqual(selected["engine"], "mineru")
        self.assertEqual(selected["reading_key"], candidate)
        self.assertEqual(selected["text"], "OCR repaired reading.")
        self.assertEqual(selected["history"][-1]["engine"], "mineru")
        self.assertEqual(value["sections"][1]["status"], "approved")
        self.assertEqual(self.pdf.read_bytes(), self.original_pdf)
        self.assertEqual((self.run / "source.md").read_text(), "Original engine reading.")

    def test_raster_evidence_has_no_text_and_retains_source_pixel_geometry(self):
        value = self.action("retry", reason="Read the image", force_ocr=True)
        item = value["sections"][0]["items"][0]
        event = item["history"][-1]
        self.assertTrue(event["extraction"]["force_ocr"])
        evidence = event["extraction"]
        self.assertEqual(evidence["original_pdf_sha256"], hashlib.sha256(self.original_pdf).hexdigest())
        self.assertEqual(evidence["dpi"], 200)
        self.assertEqual(evidence["color_mode"], "rgb")
        cut = self.review.work / event["artifact"] / "region.pdf"
        self.assertEqual(evidence["input_sha256"], hashlib.sha256(cut.read_bytes()).hexdigest())
        with pymupdf.open(cut) as doc:
            self.assertEqual(len(doc), 1)
            self.assertEqual(doc[0].get_text(), "")
            self.assertEqual(list(doc[0].rect), [0, 0, 180, 160])
            pix = pymupdf.Pixmap(doc, doc[0].get_images()[0][0])
            self.assertEqual((pix.width, pix.height), (500, 445))
        transform = evidence["raster"]["pages"][0]
        self.assertEqual(transform["source_page"], 1)
        self.assertEqual(transform["source_to_input"], [1, 0, 0, 1, 0, 0])
        self.assertEqual(item["locations"], [dict(page=1, bbox=[0, 0, 600, 800])])

    def test_repeated_forced_request_reuses_verified_evidence_after_reload(self):
        first = self.action("retry", reason="Read the image", force_ocr=True)
        before = copy.deepcopy(first["sections"][0]["items"][0]["alternatives"])
        self.review = Review(self.run, registry=self.registry)
        second = self.action("retry", reason="Read the image again", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 1)
        self.assertEqual(second["sections"][0]["items"][0]["alternatives"], before)
        self.assertIn("reus", second["sections"][0]["items"][0]["retry_status"].lower())

    def test_non_boolean_force_flag_and_stale_revision_do_not_start_retry(self):
        initial = self.review.view()["revision"]
        with self.assertRaises(ValueError):
            self.action("retry", reason="Read", force_ocr="true")
        self.assertEqual(self.review.view()["revision"], initial)
        with self.assertRaises(Conflict):
            self.review.act(dict(action="retry", section="s0", item="i0", revision=-1,
                                 reason="Read", force_ocr=True))
        self.assertEqual(self.call_rows(), [])

    def test_ordinary_and_forced_inputs_have_distinct_verified_identities(self):
        item = copy.deepcopy(self.review.read()["sections"][0]["items"][0])
        item["engine"] = "quick"
        item["alternatives"] = {"quick": item["text"]}
        ordinary = self.review.next_reading(item, "ordinary")
        forced = self.review.next_reading(item, "forced", force_ocr=True)
        self.assertEqual(ordinary[1], "Ordinary retry reading.")
        self.assertEqual(forced[1], "OCR repaired reading.")
        records = [json.loads((self.review.work / result[3] / "attempt.json").read_text())
                   for result in (ordinary, forced)]
        self.assertNotEqual(records[0]["cache_key"], records[1]["cache_key"])
        self.assertNotEqual(records[0]["input_sha256"], records[1]["input_sha256"])
        self.assertTrue(any(self.call_rows()[0]["text"]))
        self.assertFalse(any(self.call_rows()[1]["text"]))

    def test_version_timeout_keeps_successful_candidate_and_finishes_retry(self):
        original = subprocess.run

        def metadata_timeout(command, *args, **kwargs):
            if any("m.version(sys.argv[1])" in str(arg) for arg in command):
                raise subprocess.TimeoutExpired(command, 10)
            return original(command, *args, **kwargs)

        with patch("review_state.subprocess.run", side_effect=metadata_timeout):
            item = self.action("retry", reason="Read image", force_ocr=True)["sections"][0]["items"][0]
        self.assertIn("OCR repaired reading.", item["alternatives"].values())
        self.assertNotIn("Looking for", item["retry_status"])
        extraction = item["history"][-1]["extraction"]
        self.assertIsNone(extraction["package_version"])
        self.assertIn("timed out", extraction["package_version_error"])

    def test_rotated_native_retry_skips_non_ocr_engine(self):
        with pymupdf.open(self.pdf) as doc:
            doc[0].set_rotation(90)
            updated = doc.tobytes()
        self.review.pdf.write_bytes(updated)
        state = self.review.read()
        state["sha256"] = hashlib.sha256(updated).hexdigest()
        self.review.save(state)
        self.write_registry(key="quick", ocr=False)
        from engines import load_registry
        self.review.registry = load_registry(self.registry)
        result = self.action("retry", reason="Read rotated region")["sections"][0]["items"][0]
        self.assertEqual(self.call_rows(), [])
        self.assertIn("No further suitable engine", result["retry_status"])

    def test_retry_identity_tracks_inherited_mineru_environment_and_default_config(self):
        from pdf_regions import retry_identity
        engine = self.review.registry.get("mineru")
        args = (engine, self.review.registry, "source", [dict(page=1, bbox=[0, 0, 500, 500])], "para")
        with patch.dict(os.environ, {"MINERU_DEVICE_MODE": "cpu", "HOME": str(self.root)}):
            first = retry_identity(*args)[0]
            with patch.dict(os.environ, {"MINERU_DEVICE_MODE": "cuda"}):
                second = retry_identity(*args)[0]
            self.assertNotEqual(first, second)
            (self.root / "mineru.json").write_text('{"models-dir":"first"}')
            third = retry_identity(*args)[0]
            (self.root / "mineru.json").write_text('{"models-dir":"second"}')
            fourth = retry_identity(*args)[0]
            self.assertNotEqual(third, fourth)

    def test_custom_ocr_engine_is_available_but_unsuitable_engines_are_not_run(self):
        for key, ocr, formulas, kind, expected in (
            ("quick", False, True, "para", False),
            ("lens", True, False, "display", False),
            ("lens", True, True, "display", True),
        ):
            with self.subTest(key=key, kind=kind, formulas=formulas):
                self.write_registry(key=key, ocr=ocr, formulas=formulas)
                self.review = Review(self.run, registry=self.registry)
                state = self.review.read()
                state["sections"][0]["items"][0]["kind"] = kind
                self.review.save(state)
                before = len(self.call_rows())
                item = self.action("retry", reason="Read source image", force_ocr=True)["sections"][0]["items"][0]
                self.assertEqual(len(self.call_rows()) - before, int(expected))
                if not expected:
                    self.assertIn("OCR-capable", item["retry_status"])
                else:
                    self.assertEqual(item["history"][-1]["engine"], "lens")

    def test_failed_ocr_retains_its_outcome_without_a_phantom_candidate(self):
        self.worker.write_text(self.worker.read_text() + "\nraise SystemExit(2)\n")
        item = self.action("retry", reason="Read image", force_ocr=True)["sections"][0]["items"][0]
        self.assertEqual(len(self.call_rows()), 1)
        self.assertEqual(item["alternatives"], {"mineru": "Original engine reading."})
        self.assertFalse(item.get("candidate_metadata"))
        self.assertIn("forced OCR", item["retry_status"])
        self.assertFalse(item["history"][-1]["extraction"]["ok"])

    def test_changed_placement_dpi_colour_and_registry_do_not_overwrite_old_ocr_candidates(self):
        self.action("retry", reason="Read image", force_ocr=True)
        self.action("locate", page=1, bbox=[50, 50, 650, 850])
        self.action("retry", reason="New crop", force_ocr=True)
        self.action("retry", reason="Higher resolution", force_ocr=True, raster_dpi=300)
        self.action("retry", reason="Gray input", force_ocr=True, raster_dpi=300, raster_color_mode="gray")
        self.write_registry(reading="Updated engine configuration reading.")
        self.review = Review(self.run, registry=self.registry)
        final = self.action("retry", reason="New configuration", force_ocr=True, raster_dpi=300,
                            raster_color_mode="gray")["sections"][0]["items"][0]
        self.assertEqual(len(self.call_rows()), 5)
        variants = [key for key in final["alternatives"] if key != "mineru"]
        self.assertEqual(len(variants), 5)
        self.assertEqual(final["alternatives"][variants[0]], "OCR repaired reading.")
        self.assertEqual(final["alternatives"][variants[-1]], "Updated engine configuration reading.")
        self.assertEqual(len({m["cache_key"] for m in final["candidate_metadata"].values()}), 5)

    def test_tampered_derived_input_or_candidate_is_not_reused(self):
        self.action("retry", reason="Read image", force_ocr=True)
        for artifact_name in ("region.pdf", "candidate.md", "output/reading.md"):
            item = self.review.view()["sections"][0]["items"][0]
            folder = self.review.work / item["history"][-1]["artifact"]
            (folder / artifact_name).write_bytes(b"tampered retained evidence")
            before = len(self.call_rows())
            self.action("retry", reason="Read image", force_ocr=True)
            self.assertEqual(len(self.call_rows()), before + 1)

    def test_corrupt_packaged_ocr_image_is_repaired_before_another_attempt_can_reuse_it(self):
        self.worker.write_text(self.worker.read_text() +
            "with pymupdf.open(source) as document:\n"
            " image = document[0].get_pixmap()\n"
            " (out/'figure.png').write_bytes(image.tobytes('png'))\n"
            "(out/'reading.md').write_text('![OCR figure](figure.png)')\n")
        first = self.action("retry", reason="Read source image", force_ocr=True)
        event = first["sections"][0]["items"][0]["history"][-1]
        name, expected = next(iter(event["extraction"]["assets"].items()))
        packaged = self.review.assets / name
        original = packaged.read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), expected)
        packaged.write_bytes(b"corrupt packaged image")
        self.action("retry", reason="Read source image", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 2)
        self.assertEqual(packaged.read_bytes(), original)
        self.action("retry", reason="Read source image", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 2)
        outside = self.root / "outside.png"
        outside.write_bytes(b"outside file must stay unchanged")
        packaged.unlink()
        packaged.symlink_to(outside)
        self.action("retry", reason="Read source image", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 3)
        self.assertFalse(packaged.is_symlink())
        self.assertEqual(packaged.read_bytes(), original)
        self.assertEqual(outside.read_bytes(), b"outside file must stay unchanged")

    def test_cache_rejects_previously_blessed_image_bytes_that_disagree_with_the_content_name(self):
        self.worker.write_text(self.worker.read_text() +
            "with pymupdf.open(source) as document:\n"
            " (out/'figure.png').write_bytes(document[0].get_pixmap().tobytes('png'))\n"
            "(out/'reading.md').write_text('![OCR figure](figure.png)')\n")
        first = self.action("retry", reason="Read source image", force_ocr=True)
        event = first["sections"][0]["items"][0]["history"][-1]
        path = self.review.work / event["artifact"] / "attempt.json"
        record = json.loads(path.read_text())
        name = next(iter(record["assets"]))
        (self.review.assets / name).write_bytes(b"old blessed corruption")
        record["assets"][name] = hashlib.sha256(b"old blessed corruption").hexdigest()
        path.write_text(json.dumps(record))
        self.action("retry", reason="Read source image", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 2)

    def test_incomplete_or_malformed_attempt_record_is_rerun(self):
        self.action("retry", reason="Read image", force_ocr=True)
        for corruption in ("missing-selectable", "invalid-json", "wrong-assets"):
            item = self.review.view()["sections"][0]["items"][0]
            path = self.review.work / item["history"][-1]["artifact"] / "attempt.json"
            record = json.loads(path.read_text())
            if corruption == "missing-selectable":
                del record["selectable"]
                path.write_text(json.dumps(record))
            elif corruption == "wrong-assets":
                record["assets"] = []
                path.write_text(json.dumps(record))
            else:
                path.write_text("{")
            before = len(self.call_rows())
            result = self.action("retry", reason="Read image", force_ocr=True)
            self.assertEqual(len(self.call_rows()), before + 1)
            self.assertIn("processed", result["sections"][0]["items"][0]["retry_status"])

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 configuration files")
    def test_unreadable_configuration_disables_retry_cache(self):
        config = self.root / "settings.cfg"
        config.write_text("runtime configuration")
        config.chmod(0)
        self.registry.write_text('[paths]\nsettings=' + json.dumps(str(config)) + "\n" + self.registry.read_text())
        self.review = Review(self.run, registry=self.registry)
        self.action("retry", reason="Read source image", force_ocr=True)
        second = self.action("retry", reason="Read source image", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 2)
        self.assertFalse(second["sections"][0]["items"][0]["history"][-1]["extraction"]["cacheable"])

    def test_raster_transform_matches_actual_input_image_placement_at_fractional_pixels(self):
        self.action("locate", page=1, bbox=[50, 50, 650, 850])
        item = self.action("retry", reason="Read source image", force_ocr=True)["sections"][0]["items"][0]
        event = item["history"][-1]
        raster = event["extraction"]["raster"]["pages"][0]
        source_point = pymupdf.Point(60, 100)
        expected = source_point * pymupdf.Matrix(raster["source_to_input"])
        pixels = source_point * pymupdf.Matrix(raster["source_to_raster"])
        with pymupdf.open(self.review.work / event["artifact"] / "region.pdf") as doc:
            box = doc[0].get_image_rects(doc[0].get_images()[0][0])[0]
        actual = pymupdf.Point(box.x0 + pixels.x * box.width / raster["pixel_width"],
                               box.y0 + pixels.y * box.height / raster["pixel_height"])
        self.assertAlmostEqual(actual.x, expected.x, places=4)
        self.assertAlmostEqual(actual.y, expected.y, places=4)

    def test_retry_and_selection_undo_restore_state_after_reload(self):
        self.action("approve")
        self.action("approve", item="i1", section="s1")
        value = self.action("retry", reason="Read image", force_ocr=True)
        candidate = next(key for key in value["sections"][0]["items"][0]["alternatives"] if key != "mineru")
        self.action("select", engine=candidate)
        self.review = Review(self.run, registry=self.registry)
        original = self.action("undo")["sections"][0]["items"][0]
        self.assertEqual(original["text"], "Original engine reading.")
        self.assertNotIn("reading_key", original)
        restored = self.action("undo")
        item = restored["sections"][0]["items"][0]
        self.assertEqual(item["alternatives"], {"mineru": "Original engine reading."})
        self.assertFalse(item.get("candidate_metadata"))
        self.assertEqual([s["status"] for s in restored["sections"]], ["approved", "approved"])
        self.assertIn("OCR repaired reading.", json.dumps(item["history"]))

    def test_merge_creates_reviewer_reading_and_undo_restores_selected_ocr_provenance(self):
        result = self.action("retry", reason="Read image", force_ocr=True)
        candidate = next(k for k in result["sections"][0]["items"][0]["alternatives"] if k != "mineru")
        selected = self.action("select", engine=candidate)["sections"][0]["items"][0]
        self.action("join")
        merged = self.action("merge", other="i1")["sections"][0]["items"][0]
        self.assertEqual(merged["engine"], "reviewer")
        self.assertNotIn("reading_key", merged)
        self.assertTrue(set(merged.get("candidate_metadata", {})) <=
                        (merged["alternatives"].keys() | merged.get("context_candidates", {}).keys()))
        self.review = Review(self.run, registry=self.registry)
        restored = self.action("undo")["sections"][0]["items"][0]
        self.assertEqual(restored["reading_key"], candidate)
        self.assertEqual(restored["engine"], "mineru")
        self.assertEqual(restored["candidate_metadata"], selected["candidate_metadata"])

    def test_combined_ocr_alternative_keeps_both_crop_provenances_and_undo_restores_them(self):
        state = self.review.read()
        for section in state["sections"]:
            section["items"][0]["numbers_differ"] = ["1", "2"]
        self.review.save(state)
        self.action("retry", reason="Read first image", force_ocr=True)
        left = self.action("select", engine="mineru:ocr:1")["sections"][0]["items"][0]
        self.action("retry", item="i1", section="s1", reason="Read second image", force_ocr=True)
        right = self.action("select", item="i1", section="s1", engine="mineru:ocr:1")["sections"][1]["items"][0]
        self.action("join")
        merged = self.action("merge", other="i1")["sections"][0]["items"][0]
        self.assertNotIn("reading_key", merged)
        metadata = merged["candidate_metadata"]["mineru:ocr:1"]
        self.assertIn("joined", metadata["label"].lower())
        self.assertNotIn("artifact", metadata)
        self.assertNotIn("cache_key", metadata)
        self.assertEqual({p["artifact"] for p in metadata["components"]},
                         {left["candidate_metadata"]["mineru:ocr:1"]["artifact"],
                          right["candidate_metadata"]["mineru:ocr:1"]["artifact"]})
        selected = self.action("select", engine="mineru:ocr:1")["sections"][0]["items"][0]
        self.assertEqual(selected["engine"], "mineru")
        self.action("undo")
        restored = self.action("undo")["sections"][0]["items"]
        self.assertEqual(restored[0]["candidate_metadata"], left["candidate_metadata"])
        self.assertEqual(restored[1]["candidate_metadata"], right["candidate_metadata"])

    def test_superseded_ocr_result_stays_in_history_after_an_edit_during_retry(self):
        execute = self.review.next_reading

        def engine(item, batch, **options):
            result = execute(item, batch, **options)
            self.action("edit", text="Human verified reading.")
            return result

        with patch.object(self.review, "next_reading", engine):
            result = self.action("retry", reason="Read image", force_ocr=True)
        item = result["sections"][0]["items"][0]
        self.assertEqual(item["text"], "Human verified reading.")
        self.assertEqual(item["alternatives"], {"mineru": "Original engine reading."})
        late = result["history"][-1]
        self.assertEqual(late["action"], "superseded retry")
        self.assertEqual(late["candidate"], "OCR repaired reading.")
        self.assertTrue(late["extraction"]["force_ocr"])

    def test_joined_rotated_regions_render_expected_pixels_and_keep_original_coordinates(self):
        from pdf_regions import prepare_regions

        rotated = self.root / "rotated.pdf"
        with pymupdf.open(self.pdf) as doc:
            doc[0].set_rotation(90)
            doc.save(rotated)
        locations = [dict(page=1, bbox=[250, 0, 1000, 600]),
                     dict(page=2, bbox=[100, 200, 500, 800])]
        cut = self.root / "joined.pdf"
        raster, _ = prepare_regions(rotated, cut, locations, force_ocr=True, dpi=144)
        with pymupdf.open(cut) as doc:
            self.assertEqual(len(doc), 2)
            self.assertEqual([p.get_text() for p in doc], ["", ""])
            self.assertEqual([list(p.rect) for p in doc], [[0, 0, 150, 180], [0, 0, 120, 120]])
            image = pymupdf.Pixmap(doc, doc[0].get_images()[0][0])
            self.assertEqual((image.width, image.height), (300, 360))
            # Original (60,100) is displayed as (100,60), then cropped by x=50.
            self.assertEqual(image.pixel(100, 120), (255, 0, 0))
        first = raster["pages"][0]
        self.assertEqual(first["source_page"], 1)
        self.assertEqual(first["source_rotation"], 90)
        transformed = pymupdf.Point(60, 100) * pymupdf.Matrix(first["pdf_to_input"])
        self.assertEqual(list(transformed), [50, 60])
        self.assertEqual(first["requested_regions"], locations[:1])

    def test_table_context_is_rasterized_as_a_full_page_without_changing_requested_box(self):
        table = "| Trial | mA |\n|---|---|\n| A | -2 |\n| B | +3 |"
        self.write_registry(key="docling", reading=table)
        self.review = Review(self.run, registry=self.registry)
        state = self.review.read()
        item = state["sections"][0]["items"][0]
        item.update(kind="table", text=table, alternatives={"mineru": table},
                    locations=[dict(page=1, bbox=[100, 200, 500, 700])])
        self.review.save(state)
        result = self.action("retry", reason="Read table image", force_ocr=True)
        returned = result["sections"][0]["items"][0]
        evidence = returned["history"][-1]["extraction"]
        self.assertEqual(self.call_rows()[0]["sizes"], [[0, 0, 300, 200]])
        self.assertEqual(self.call_rows()[0]["text"], [""])
        self.assertEqual(evidence["input_scope"], "source pages")
        self.assertEqual(evidence["locations"], item["locations"])
        self.assertEqual(evidence["raster"]["pages"][0]["requested_regions"], item["locations"])
        self.assertTrue(any(value == table for key, value in returned["alternatives"].items() if key != "mineru"))

    def test_page_table_cache_includes_the_current_matching_reading(self):
        first = "| Trial | mA |\n|---|---|\n| A | -2 |\n| B | +3 |"
        second = "| Voltage | V |\n|---|---|\n| C | 10 |\n| D | 20 |"
        self.write_registry(key="docling", reading=first + "\n\n" + second)
        self.review = Review(self.run, registry=self.registry)
        state = self.review.read()
        state["sections"][0]["items"][0].update(kind="table", text=first)
        self.review.save(state)
        self.action("retry", reason="Read first table", force_ocr=True)
        self.action("edit", text=second)
        final = self.action("retry", reason="Read other table", force_ocr=True)["sections"][0]["items"][0]
        self.assertEqual(len(self.call_rows()), 2)
        self.assertEqual(final["history"][-1]["candidate"], second)

    def test_section_flag_makes_one_ocr_request_for_all_selected_regions(self):
        state = self.review.read()
        state["sections"][0]["items"].append(state["sections"].pop()["items"][0])
        self.review.save(state)
        result = self.action("retry", item=None, reason="Read section images", force_ocr=True)
        self.assertEqual(len(self.call_rows()), 1)
        self.assertEqual(len(self.call_rows()[0]["sizes"]), 2)
        self.assertEqual(self.call_rows()[0]["text"], ["", ""])
        self.assertTrue(all(i["needs_decision"] for i in result["sections"][0]["items"]))

    def test_section_containing_a_formula_requires_formula_capability(self):
        self.write_registry(key="lens", formulas=False)
        self.review = Review(self.run, registry=self.registry)
        state = self.review.read()
        first = state["sections"][0]["items"][0]
        first["kind"] = "image"
        formula = copy.deepcopy(first)
        formula.update(id="formula", kind="display", text="$$E=mc^2$$")
        state["sections"][0]["items"].append(formula)
        self.review.save(state)
        result = self.action("retry", item=None, reason="Read section images", force_ocr=True)
        self.assertEqual(self.call_rows(), [])
        self.assertTrue(all("OCR-capable" in i["retry_status"] for i in result["sections"][0]["items"]))


if __name__ == "__main__":
    unittest.main()
