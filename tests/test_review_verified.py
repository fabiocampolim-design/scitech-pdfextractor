# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Regressions for independently verified reader and crop failures."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from review_document import new_item
from review_state import Conflict, Review
from pdf_regions import prepare_regions


class VerifiedReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "run"
        self.run.mkdir()
        self.pdf = self.root / "paper.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page(width=600, height=800)
            page.insert_text((40, 100), "Alpha paragraph opens the left column here.")
            page.insert_text((40, 420), "Bravo paragraph continues the left column.")
            page.insert_text((330, 100), "Charlie paragraph fills the right column.")
            doc.save(self.pdf)
            (self.run / "plot.png").write_bytes(page.get_pixmap().tobytes("png"))
        self.paragraphs = ["Alpha paragraph opens the left column here.",
                           "Bravo paragraph continues the left column.",
                           "Charlie paragraph fills the right column."]
        (self.run / "run.json").write_text(json.dumps(dict(status="succeeded", engine="mineru",
            markdown="paper.md", run_id="verified-reader", source=str(self.pdf),
            sha256=hashlib.sha256(self.pdf.read_bytes()).hexdigest())))

    def review(self, source=None, blocks=None):
        (self.run / "paper.md").write_text(source or "\n\n".join(self.paragraphs) + "\n")
        if blocks is not None:
            (self.run / "paper.blocks.json").write_text(json.dumps(blocks))
        self.r = Review(self.run, registry=ROOT / "engines.toml")
        state = self.r.read()
        for section in state["sections"]:
            section["items"] = [i for i in section["items"] if not i.get("source_gap")]
        self.r.save(state)
        return self.r

    def act(self, action, item=None, **kw):
        section = self.r.view()["sections"][0]
        return self.r.act(dict(action=action, item=item, section=section["id"],
                               revision=self.r.view()["revision"], **kw))

    def test_unbalanced_columns_preserve_delivered_primary_order(self):
        boxes = [[60, 100, 480, 480], [60, 500, 480, 900], [520, 100, 940, 900]]
        blocks = [dict(type="text", text=text, page_idx=0, bbox=box)
                  for text, box in zip(self.paragraphs, boxes)]
        self.review(blocks=blocks)
        items = [i["text"] for s in self.r.view()["sections"] for i in s["items"] if not i.get("optional")]
        self.assertEqual(items, self.paragraphs)
        draft = self.r.export(False).decode()
        self.assertLess(draft.index(self.paragraphs[1]), draft.index(self.paragraphs[2]))

    def test_edited_code_and_comment_use_current_image_syntax_for_export_checks(self):
        for original, target in (("```py\nprint(1)\n```", "i0"), ("# Paper\n\n<!-- old comment -->", "i1")):
            with self.subTest(original=original):
                self.review(original)
                value = self.act("edit", target, text="![Plot](assets/absent.png)")
                edited = next(i for s in value["sections"] for i in s["items"] if i["id"] == target)
                self.assertTrue(edited["figure_issues"])
                self.act("approve")
                with self.assertRaisesRegex(ValueError, "missing figure"):
                    self.r.export(True, True)
                # Each subcase gets a fresh saved review.
                (self.r.work / "state.json").unlink(missing_ok=True)

    def test_lf_cleanup_location_is_not_shifted_by_other_unicode_line_separators(self):
        source = "# Paper\r\n\r\nA\fB\fC\r\n\r\nFirst ˜N\r\n\r\nSecond ˜N\r\n"
        (self.run / "paper.cleanup.json").write_text(json.dumps(dict(suggestions=[
            dict(original="˜N", proposed="Ñ", reason="Check accent", line=7, delivered_line=7)])))
        (self.run / "paper.md").write_bytes(source.encode())
        review = Review(self.run, registry=ROOT / "engines.toml")
        items = [i for s in review.view()["sections"] for i in s["items"]]
        self.assertTrue(next(i for i in items if i["text"] == "Second ˜N")["cleanup"])
        self.assertFalse(next(i for i in items if i["text"] == "First ˜N")["cleanup"])
        self.assertTrue(review.export(False).decode().endswith(source))

    def test_merge_of_omitted_optional_keeps_included_primary_and_requires_choice(self):
        self.review()
        state = self.r.read()
        extra = new_item("optional", "para", "Unmatched alternative.", "quick")
        extra.update(optional=True, included=False, resolved=True)
        state["sections"][0]["items"].insert(0, extra)
        self.r.save(state)
        merged = self.act("merge", "optional", other="i0")["sections"][0]["items"][0]
        self.assertTrue(merged["included"])
        self.assertTrue(merged["needs_decision"])
        with self.assertRaises(ValueError):
            self.act("approve")
        self.act("select", "optional", engine="reviewer")
        self.act("approve")
        self.assertIn(self.paragraphs[0], self.r.export(True).decode())

    def test_merge_cannot_clear_a_flagged_neighbor_decision(self):
        self.review()
        with patch.object(self.r, "next_reading", return_value=(None, None, "No further engine.", None)):
            self.act("retry", "i1", reason="Check source wording")
        merged = self.act("merge", "i0", other="i1")["sections"][0]["items"][0]
        self.assertTrue(merged["needs_decision"])
        self.assertIn("Check source wording", merged["reason"])
        with self.assertRaises(ValueError):
            self.act("approve")

    def test_retry_subprocess_exception_finishes_and_is_persisted(self):
        self.review()
        with patch.object(self.r, "next_reading", side_effect=subprocess.TimeoutExpired("version", 10)):
            value = self.act("retry", "i0", reason="Check source")
        item = value["sections"][0]["items"][0]
        self.assertIn("Retry failed", item["retry_status"])
        self.assertTrue(item["needs_decision"])
        reopened = Review(self.run, registry=ROOT / "engines.toml")
        self.assertNotIn("Looking for", reopened.view()["sections"][0]["items"][0]["retry_status"])

    def test_unexpected_engine_exceptions_finish_the_retry(self):
        self.review()
        for error in (KeyError("engine"), TypeError("invalid result"), AttributeError("runtime")):
            with self.subTest(error=type(error).__name__), patch.object(self.r, "next_reading", side_effect=error):
                value = self.act("retry", "i0", reason="Check source")
            self.assertIn("Retry failed", value["sections"][0]["items"][0]["retry_status"])

    def test_merging_primary_and_optional_does_not_offer_omit_for_joined_primary(self):
        self.review()
        state = self.r.read()
        extra = new_item("extra", "para", "Alternative paragraph.", "quick")
        extra.update(optional=True, included=False, resolved=True)
        state["sections"][0]["items"].insert(0, extra)
        self.r.save(state)
        merged = self.act("merge", "extra", other="i0")["sections"][0]["items"][0]
        self.assertFalse(merged.get("optional"))
        self.assertTrue(merged["needs_decision"])
        with self.assertRaisesRegex(ValueError, "Omission applies"):
            self.act("omit", "extra")

    def test_reviewed_export_returns_bytes_without_writing_files(self):
        self.review()
        self.act("approve")
        before = {p: p.read_bytes() for p in self.r.work.rglob("*") if p.is_file()}
        self.assertIn(self.paragraphs[0].encode(), self.r.export(True))
        self.r.export(True, True)
        self.assertEqual({p: p.read_bytes() for p in self.r.work.rglob("*") if p.is_file()}, before)

    def test_local_reference_image_is_packaged_for_reviewed_download(self):
        self.review("A plot follows.\n\n![plot][f]\n\n[f]: plot.png?quality=1#xywh=0,0,10,10\n")
        self.act("approve")
        with zipfile.ZipFile(io.BytesIO(self.r.export(True, True))) as bundle:
            self.assertTrue(any(name.startswith("assets/") for name in bundle.namelist()))
            self.assertIn(b"![plot](assets/", bundle.read("reviewed.md"))
            self.assertIn(b"?quality=1#xywh=0,0,10,10)", bundle.read("reviewed.md"))

    def test_retry_candidate_asset_collection_uses_its_own_reference_definitions(self):
        from review_document import collect_assets
        self.review()
        candidate = self.run / "candidate.md"
        for source, packaged in (("![plot][p]\n\n[p]: plot.png\n", True),
                                 ("![plot][p]\n\n[p]: https://example.invalid/plot.png\n", False),
                                 ("![unresolved]\n", False)):
            with self.subTest(source=source):
                candidate.write_text(source)
                collected = collect_assets(source, candidate, self.run, self.r.assets)
                if packaged:
                    self.assertIn("![plot](assets/", collected)
                else:
                    self.assertEqual(collected, source)

    def test_legacy_source_correction_preserves_saved_audit_and_approved_text(self):
        self.review()
        self.act("approve")
        bundled = self.run / "paper.alt"
        bundled.mkdir()
        (bundled / "quick.md").write_text("Bundled Quick reading.")
        state = self.r.read()
        state.pop("external_sources", None)
        state["alternative_runs"] = [str(self.root / "external")]
        state["candidate_runs"]["quick"] = "formerly-recorded-external"
        entry = dict(action="retry result", engine="quick", run_id="formerly-recorded-external")
        state["history"].append(entry)
        state["sections"][0]["items"][0]["history"].append(dict(entry))
        self.r.save(state)
        reopened = Review(self.run, registry=ROOT / "engines.toml")
        saved, public = reopened.read(), reopened.view()
        self.assertEqual(saved["corrected_run_ids"], {"quick": "formerly-recorded-external"})
        self.assertEqual(saved["history"][-1]["run_id"], "formerly-recorded-external")
        self.assertEqual(public["history"][-1]["run_id"], "verified-reader")
        self.assertEqual(public["history"][-1]["recorded_run_id"], "formerly-recorded-external")
        self.assertEqual(public["sections"][0]["status"], "approved")
        self.assertEqual(public["sections"][0]["items"][0]["text"], self.paragraphs[0])

    def test_separate_unmatched_backticks_cannot_hide_a_packaged_image_in_zip(self):
        self.review("Use ``quoted'' prose here.\n\n![plot](plot.png)\n\nMore ``quoted'' prose here.\n")
        self.act("approve")
        with zipfile.ZipFile(io.BytesIO(self.r.export(True, True))) as bundle:
            md = bundle.read("reviewed.md").decode()
            asset = next(word.split(")")[0] for word in md.split("(") if word.startswith("assets/"))
            self.assertIn(asset, bundle.namelist())

    def test_remote_list_continuation_image_blocks_reviewed_export(self):
        self.review("- Recorded result\n\n    ![plot](https://example.invalid/plot.png)\n")
        issues = [i for s in self.r.view()["sections"] for i in s["items"] if i["figure_issues"]]
        self.assertTrue(issues)
        self.act("approve")
        with self.assertRaisesRegex(ValueError, "figure"):
            self.r.export(True, True)

    def test_crop_rejects_invalid_locations_before_writing(self):
        for loc in (dict(page=0, bbox=[0, 0, 500, 500]), dict(page=1, bbox=[100, 100, 100, 100])):
            for forced in (False, True):
                target = self.root / (str(loc["page"]) + str(forced) + str(loc["bbox"][0]) + ".pdf")
                with self.subTest(loc=loc, forced=forced), self.assertRaises(ValueError):
                    prepare_regions(self.pdf, target, [loc], force_ocr=forced)
                self.assertFalse(target.exists())

    def test_http_rejects_cross_site_reads_and_foreign_host(self):
        from threading import Thread
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        sys.path.insert(0, str(ROOT / "pipeline"))
        from review import make_server
        self.review()
        server = make_server(self.r, 0)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        with urlopen(url + "/api/review") as response:
            self.assertEqual(response.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
        for path, headers in (("/api/review", {"Host": "elsewhere.invalid"}),
                              ("/source.pdf", {"Sec-Fetch-Site": "cross-site"}),
                              ("/export/reviewed.md", {"Sec-Fetch-Site": "cross-site"}),
                              ("/api/review", {"Sec-Fetch-Site": "same-site"}),
                              ("/api/review", {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate",
                                               "Sec-Fetch-Dest": "document"})):
            with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                urlopen(Request(url + path, headers=headers))
            self.assertEqual(error.exception.code, 403)
        navigation = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
        with urlopen(Request(url + "/", headers=navigation)) as response:
            self.assertEqual(response.status, 200)
        self.assertFalse((self.r.work / "reviewed.md").exists())
        req = dict(action="retry", section=self.r.view()["sections"][0]["id"], item="i0",
                   revision=self.r.view()["revision"], reason="Check source")
        with patch.object(self.r, "next_reading", side_effect=subprocess.TimeoutExpired("version", 10)):
            request = Request(url + "/api/action", data=json.dumps(req).encode(),
                              headers={"Content-Type": "application/json"})
            with urlopen(request) as response:
                saved = json.load(response)
        self.assertIn("Retry failed", saved["sections"][0]["items"][0]["retry_status"])

    def test_native_crop_removes_hidden_text_outside_selected_region(self):
        crop = self.root / "crop.pdf"
        prepare_regions(self.pdf, crop, [dict(page=1, bbox=[0, 0, 500, 250])])
        with pymupdf.open(crop) as doc:
            text = doc[0].get_text(flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP,
                                   clip=pymupdf.INFINITE_RECT())
        self.assertIn("Alpha paragraph", text)
        self.assertNotIn("Bravo paragraph", text)
        self.assertNotIn("Charlie paragraph", text)

    def test_reopening_interrupted_retry_clears_pending_status_without_approving(self):
        self.review()
        state = self.r.read()
        item = state["sections"][0]["items"][0]
        item.update(retry_status="Looking for an independent reading.", needs_decision=True,
                    retry_batch="interrupted")
        self.r.save(state)
        reopened = Review(self.run, registry=ROOT / "engines.toml")
        recovered = reopened.view()["sections"][0]["items"][0]
        self.assertNotIn("Looking for", recovered["retry_status"])
        self.assertTrue(recovered["needs_decision"])
        self.assertEqual(reopened.view()["sections"][0]["status"], "pending")

    def test_retry_recovery_uses_lock_ownership_instead_of_reused_pid(self):
        import fcntl
        self.review()
        state = self.r.read()
        item = state["sections"][0]["items"][0]
        item.update(retry_status="Looking for an independent reading.", needs_decision=True,
                    retry_batch="interrupted", retry_owner=os.getpid())
        self.r.save(state)
        with (self.r.work / "retry.lock").open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            active = Review(self.run, registry=ROOT / "engines.toml")
            self.assertIn("Looking for", active.view()["sections"][0]["items"][0]["retry_status"])
        recovered = Review(self.run, registry=ROOT / "engines.toml")
        item = recovered.view()["sections"][0]["items"][0]
        self.assertIn("interrupted", item["retry_status"])
        self.assertTrue(item["needs_decision"])
        self.assertNotIn("retry_batch", recovered.read()["sections"][0]["items"][0])

    def test_retry_lock_contention_rejects_duplicate_work_but_allows_other_decisions(self):
        self.review()
        worker = ("import fcntl,sys\n"
                  "with open(sys.argv[1], 'a+b') as handle:\n"
                  " fcntl.flock(handle, fcntl.LOCK_EX)\n"
                  " print('locked', flush=True)\n"
                  " sys.stdin.readline()\n")
        with subprocess.Popen([sys.executable, "-c", worker, str(self.r.work / "retry.lock")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "locked")
                before = self.r.view()["revision"]
                with self.assertRaisesRegex(Conflict, "retry in progress"):
                    self.act("retry", "i0", reason="Check source")
                self.assertEqual(self.r.view()["revision"], before)
                self.act("edit", "i1", text="A saved correction while another retry is running.")
                self.assertEqual(self.r.view()["revision"], before + 1)
            finally:
                process.communicate("release\n", timeout=5)


if __name__ == "__main__":
    unittest.main()
