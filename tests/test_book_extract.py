# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Page parts are new drafts with verified, portable extraction evidence."""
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
CLI = ROOT / "pipeline" / "extract.py"


class BookExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / "book.pdf"
        self.out = self.root / "out"
        self.control = self.root / "control"
        self.control.mkdir()
        with pymupdf.open() as doc:
            for n in range(1, 5):
                doc.new_page().insert_text((40, 40), f"PAGE {n}")
            doc.save(self.pdf)
        self.worker = self.root / "worker.py"
        self.worker.write_text(
            "import base64, json, os, pathlib, signal, sys\n"
            "import pymupdf\n"
            "pdf, out, key, control, version = sys.argv[1:]\n"
            "pdf, out, control = map(pathlib.Path, (pdf, out, control))\n"
            "with pymupdf.open(pdf) as doc: pages = [p.get_text().strip() for p in doc]\n"
            "first = pages[0].split()[-1]\n"
            "with (control / 'calls.jsonl').open('a') as f: f.write(json.dumps([key, pages])+'\\n')\n"
            "if (control / (key+'-'+first+'.interrupt')).exists():\n"
            " os.kill(os.getppid(), signal.SIGINT); sys.exit(2)\n"
            "if (control / (key+'-'+first+'.fail')).exists(): sys.exit(2)\n"
            "out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'assets').mkdir()\n"
            "(out / 'assets' / 'plot one.png').write_bytes(base64.b64decode(\n"
            " 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAFUlEQVR4nGP8//8/AwMDEwMDA4ICADkbAwP+wj6MAAAAAElFTkSuQmCC'))\n"
            "text = '\\n\\n'.join(p+' '+key+' '+('A scientific measurement with a signed value. '*8) for p in pages)\n"
            "text += '\\n\\n![plot](<assets/plot one.png>)\\n'\n"
            "(out / (pdf.stem+'.md')).write_text(text)\n"
            "(out / (pdf.stem+'.raw.md')).write_text(text)\n"
            "blocks = [dict(type='text',page_idx=n,bbox=[50,50,500,100],text=p) for n,p in enumerate(pages)]\n"
            "blocks.append(dict(type='image',page_idx=0,bbox=[50,200,500,500],img_path='assets/plot one.png'))\n"
            "for suffix in ('.blocks.json','.raw.blocks.json'):\n"
            " (out / (pdf.stem+suffix)).write_text(json.dumps(blocks))\n"
        )
        self.registry = self.root / "engines.toml"
        self.write_registry()

    def write_registry(self, version="first", interpreter=None, environment=None):
        text = f'[python]\ntrial = {json.dumps(interpreter or sys.executable)}\n'
        for key in ("mineru", "other"):
            command = ["{python}", str(self.worker), "{pdf}", "{out}", key, str(self.control), version]
            text += (f'[[engines]]\nkey = "{key}"\nenv = "trial"\n'
                     f'default = {str(key == "mineru").lower()}\n'
                     f'command = {json.dumps(command)}\noutput = "{{out}}/{{stem}}.md"\n'
                     'sidecar = "{out}/{stem}.blocks.json"\n')
            if environment:
                text += "[engines.environment]\n" + "".join(
                    f"{name} = {json.dumps(value)}\n" for name, value in environment.items())
        self.registry.write_text(text)

    def invoke(self, *flags, pdf=None, engines="all", env=None):
        return subprocess.run(
            [sys.executable, str(CLI), str(pdf or self.pdf), "--out", str(self.out),
             "--registry", str(self.registry), "--engines", engines, "--quiet", *flags],
            capture_output=True, text=True, timeout=30, env={**os.environ, **(env or {})},
        )

    def records(self, pdf=None):
        digest = hashlib.sha256((pdf or self.pdf).read_bytes()).hexdigest()
        return sorted((self.out / "documents" / digest / "runs").glob("*/run.json"))

    def calls(self):
        path = self.control / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_invalid_page_options_create_neither_outputs_nor_custom_logs(self):
        logs = self.root / "logs"
        for flags in (("--pages", "0-2"), ("--pages", "3-2"), ("--pages", "1-5"),
                      ("--pages", "two"), ("--part-pages", "0"), ("--part-pages", "-1"),
                      ("--resume",), ("--pages", "1-2", "--raw")):
            with self.subTest(flags=flags):
                result = self.invoke(*flags, "--log-dir", str(logs))
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.out.exists())
                self.assertFalse(logs.exists())
        self.assertNotEqual(self.invoke("--pages", "1-2", pdf=self.root).returncode, 0)
        self.assertFalse(self.out.exists())

    def test_selected_parts_keep_full_input_identity_order_geometry_and_local_images(self):
        result = self.invoke("--pages", "2-4", "--part-pages", "2", "--keep-raw")
        self.assertEqual(result.returncode, 0, result.stderr)
        path, = self.records()
        record = json.loads(path.read_text())
        self.assertEqual(record["sha256"], hashlib.sha256(self.pdf.read_bytes()).hexdigest())
        self.assertEqual(record["source"], str(self.pdf))
        self.assertEqual(record["page_ranges"], [[2, 3], [4, 4]])
        self.assertEqual(record["review_status"], "unreviewed")
        md = path.parent / record["markdown"]
        text = md.read_text()
        self.assertLess(text.index("PAGE 2"), text.index("PAGE 3"))
        self.assertLess(text.index("PAGE 3"), text.index("PAGE 4"))
        self.assertNotIn("PAGE 1", text)
        self.assertIn("PDF pages 2-3", text)
        blocks = json.loads(md.with_suffix(".blocks.json").read_text())
        self.assertEqual([b["page_idx"] for b in blocks if b["type"] == "text"], [1, 2, 3])
        for block in blocks:
            if block.get("img_path"):
                image = md.parent / block["img_path"]
                self.assertTrue(image.is_file(), image)
                self.assertTrue(image.resolve().is_relative_to(path.parent.resolve()))
        self.assertFalse(md.with_suffix(".raw.md").exists())
        cleanup = json.loads((self.out / "book.cleanup.json").read_text())
        self.assertTrue((self.out / cleanup["source_markdown"]).is_file())
        first = record["book"]["parts"][0]["engines"]["mineru"]
        self.assertEqual(first["producer_run_id"], record["run_id"])
        raw_blocks = path.parent / first["directory"] / "part.raw.blocks.json"
        self.assertEqual(json.loads(raw_blocks.read_text())[0]["page_idx"], 0)
        self.assertTrue((path.parent / first["directory"] / "part.raw.md").is_file())

    def test_cleanup_from_each_part_reaches_the_assembled_reader(self):
        self.worker.write_text(self.worker.read_text() +
            "\nmd = out / (pdf.stem+'.md')\n"
            "md.write_text('Ambiguous ˜N count.\\n\\n'+md.read_text())\n"
            "(out / (pdf.stem+'.raw.md')).write_text(md.read_text())\n"
            "(out / (pdf.stem+'.cleanup.json')).write_text(json.dumps(dict(\n"
            " source_markdown=pdf.stem+'.raw.md',suggestions=[dict(line=1,original='˜N',\n"
            " proposed='Ñ',reason='Ambiguous spacing accent.')])))\n")
        result = self.invoke("--pages", "1-2", "--part-pages", "1", engines="mineru")
        self.assertEqual(result.returncode, 0, result.stderr)
        path, = self.records()
        sys.path.insert(0, str(ROOT / "tools"))
        from review_state import Review
        review = Review(path.parent)
        readings = [item for section in review.read()["sections"] for item in section["items"]
                    if item["text"] == "Ambiguous ˜N count."]
        self.assertEqual(len(readings), 2)
        self.assertEqual([len(item["cleanup"]) for item in readings], [1, 1])
        self.assertNotEqual(readings[0]["cleanup"][0]["source_markdown"],
                            readings[1]["cleanup"][0]["source_markdown"])

    def test_resume_copies_verified_evidence_into_a_distinct_unreviewed_run(self):
        self.assertEqual(self.invoke("--part-pages", "2").returncode, 0)
        original, = self.records()
        old = json.loads(original.read_text())
        review = original.parent / "review"
        review.mkdir()
        (review / "reviewed.md").write_text("Human correction")
        renamed = self.root / "renamed.pdf"
        renamed.write_bytes(self.pdf.read_bytes())
        result = self.invoke("--part-pages", "2", "--resume", pdf=renamed)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 4)
        latest = self.records()[-1]
        new = json.loads(latest.read_text())
        self.assertNotEqual(old["run_id"], new["run_id"])
        self.assertEqual(new["markdown"], "renamed.md")
        self.assertFalse((latest.parent / "review").exists())
        self.assertEqual((review / "reviewed.md").read_text(), "Human correction")
        for part in new["book"]["parts"]:
            for evidence in part["engines"].values():
                self.assertTrue(evidence["reused"])
                self.assertEqual(evidence["producer_run_id"], old["run_id"])
                self.assertTrue((latest.parent / evidence["directory"]).is_dir())
        # The copied run must remain usable after its source history is moved away.
        original.parent.rename(self.root / "old-run")
        text = (latest.parent / new["markdown"]).read_text()
        sys.path.insert(0, str(ROOT / "tools"))
        from review_figures import definitions, images
        from urllib.parse import unquote
        for image in images(text, definitions([text])):
            self.assertTrue((latest.parent / unquote(image.url)).is_file())

    def test_resume_is_explicit_and_pdf_registry_interpreter_and_range_settings_invalidate_it(self):
        for change in ("no-resume", "pdf", "registry", "interpreter", "range"):
            with self.subTest(change=change):
                self.out = self.root / change
                self.write_registry()
                before = len(self.calls())
                self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
                flags = ["--pages", "1-2", "--resume"]
                if change == "no-resume":
                    flags.remove("--resume")
                elif change == "pdf":
                    with pymupdf.open(self.pdf) as doc:
                        doc.set_metadata({"subject": "changed bytes"})
                        changed = self.root / "changed.pdf"
                        doc.save(changed)
                    self.pdf = changed
                elif change == "registry":
                    self.write_registry("changed engine command")
                elif change == "interpreter":
                    self.write_registry(interpreter=str(Path(sys.executable).parent / ".." / "bin" / "python"))
                else:
                    flags[1] = "2-3"
                result = self.invoke(*flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(self.calls()) - before, 4)

    def test_engine_script_update_at_the_same_command_path_invalidates_resume(self):
        self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
        self.worker.write_text(self.worker.read_text() + "\n# Updated extraction code\n")
        self.assertEqual(self.invoke("--pages", "1-2", "--resume").returncode, 0)
        self.assertEqual(len(self.calls()), 4)

    def test_installed_dependency_changes_in_engine_environment_invalidate_resume(self):
        metadata = self.root / "trial_dependency-1.0.dist-info"
        metadata.mkdir()
        package = metadata / "METADATA"
        package.write_text("Name: trial-dependency\nVersion: 1.0\n")
        self.write_registry(environment={"PYTHONPATH": str(self.root)})
        self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
        package.write_text("Name: trial-dependency\nVersion: 1.1\n")
        self.assertEqual(self.invoke("--pages", "1-2", "--resume").returncode, 0)
        self.assertEqual(len(self.calls()), 4)

    def test_incomplete_checkpoint_metadata_cannot_discard_a_retained_sidecar(self):
        self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
        original, = self.records()
        record = json.loads(original.read_text())
        evidence = record["book"]["parts"][0]["engines"]["mineru"]
        manifest = original.parent / evidence["directory"] / "part.json"
        incomplete = json.loads(manifest.read_text())
        del incomplete["sidecar"]
        manifest.write_text(json.dumps(incomplete))
        result = self.invoke("--pages", "1-2", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 3)

    def test_malformed_block_page_indexes_fail_that_engine_before_checkpointing(self):
        self.worker.write_text(self.worker.read_text() +
            "if key == 'mineru':\n"
            " broken = out / (pdf.stem+'.blocks.json')\n"
            " blocks[0]['page_idx'] = None\n"
            " broken.write_text(json.dumps(blocks))\n")
        result = self.invoke("--pages", "2-3")
        self.assertEqual(result.returncode, 0, result.stderr)
        record_path, = self.records()
        record = json.loads(record_path.read_text())
        self.assertEqual(record["engine"], "other")
        failed = record["book"]["parts"][0]["engines"]["mineru"]
        self.assertFalse(failed["ok"])
        self.assertIn("page_idx", failed["note"])
        self.assertFalse((record_path.parent / failed["directory"] / "part.json").exists())

    @unittest.skipIf(os.geteuid() == 0, "root can read mode-000 artifacts")
    def test_unreadable_cached_artifact_is_rerun(self):
        self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
        original, = self.records()
        record = json.loads(original.read_text())
        evidence = record["book"]["parts"][0]["engines"]["mineru"]
        (original.parent / evidence["directory"] / "part.md").chmod(0)
        result = self.invoke("--pages", "1-2", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 3)

    def test_interrupted_staging_copy_is_not_a_completed_part(self):
        self.assertEqual(self.invoke("--pages", "1-2").returncode, 0)
        original, = self.records()
        record = json.loads(original.read_text())
        evidence = record["book"]["parts"][0]["engines"]["mineru"]
        folder = original.parent / evidence["directory"]
        partial = folder.parent / ".reuse-interrupted" / "engine"
        partial.mkdir(parents=True)
        (partial / "part.json").write_bytes((folder / "part.json").read_bytes())
        (partial / "part.md").write_bytes((folder / "part.md").read_bytes())
        (folder / "part.json").unlink()
        result = self.invoke("--pages", "1-2", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 3)
        new_path = self.records()[-1]
        new = json.loads(new_path.read_text())
        produced = new["book"]["parts"][0]["engines"]["mineru"]
        self.assertEqual(produced["producer_run_id"], new["run_id"])
        self.assertTrue((new_path.parent / produced["directory"] / "assets" / "plot one.png").is_file())

    def test_direct_settings_and_native_links_remain_part_local(self):
        binary_dir = self.root / "bin"
        binary_dir.mkdir()
        mineru = binary_dir / "mineru"
        mineru.write_text(f"#!{sys.executable}\n" +
            "import json, pathlib, subprocess, sys\n"
            "pdf = pathlib.Path(sys.argv[sys.argv.index('-p')+1])\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('-o')+1]) / pdf.stem / 'auto'\n" +
            f"subprocess.run([sys.executable,{str(self.worker)!r},str(pdf),str(out),'mineru',{str(self.control)!r},'native'],check=True)\n" +
            "(out / 'assets').rename(out / 'images')\n"
            "md = out / (pdf.stem+'.md')\n"
            "md.write_text(md.read_text().replace('assets/','images/'))\n"
            "blocks = out / (pdf.stem+'.blocks.json')\n"
            "(out / (pdf.stem+'_content_list.json')).write_text(blocks.read_text().replace('assets/','images/'))\n")
        mineru.chmod(0o755)
        env = {"PATH": str(binary_dir) + os.pathsep + os.environ["PATH"]}
        first = self.invoke("--pages", "1-2", "--lang", "ch", "--keep-raw", engines="0", env=env)
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.invoke("--pages", "1-2", "--lang", "ch", "--keep-raw", "--resume", engines="0", env=env)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(len(self.calls()), 1)
        third = self.invoke("--pages", "1-2", "--lang", "en", "--keep-raw", "--resume", engines="0", env=env)
        self.assertEqual(third.returncode, 0, third.stderr)
        self.assertEqual(len(self.calls()), 2)
        record_path = self.records()[-1]
        record = json.loads(record_path.read_text())
        folder = record_path.parent / record["book"]["parts"][0]["engines"]["direct"]["directory"]
        self.assertFalse(any(p.is_symlink() for p in folder.rglob("*")))
        raw = (folder / "part.raw.md").read_text()
        self.assertIn("images/plot one.png", raw)
        self.assertTrue((folder / "images" / "plot one.png").is_file())
        self.assertEqual(json.loads((folder / "part.raw.blocks.json").read_text())[-1]["img_path"],
                         "images/plot one.png")

    def test_resume_retries_primary_when_a_direct_part_previously_fell_back_to_quick(self):
        binary_dir = self.root / "fallback-bin"
        binary_dir.mkdir()
        mineru = binary_dir / "mineru"
        mineru.write_text(f"#!{sys.executable}\n" +
            "import pathlib,subprocess,sys\n"
            "pdf = pathlib.Path(sys.argv[sys.argv.index('-p')+1])\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('-o')+1]) / pdf.stem / 'auto'\n" +
            f"subprocess.run([sys.executable,{str(self.worker)!r},str(pdf),str(out),'mineru',{str(self.control)!r},'native'],check=True)\n" +
            "(out / 'assets').rename(out / 'images')\n"
            "md = out / (pdf.stem+'.md')\n"
            "md.write_text(md.read_text().replace('assets/', 'images/'))\n"
            "(out / (pdf.stem+'_content_list.json')).write_text((out / (pdf.stem+'.blocks.json')).read_text().replace('assets/', 'images/'))\n")
        mineru.chmod(0o755)
        quick_stub = self.root / "pymupdf4llm.py"
        quick_stub.write_text("import pymupdf\ndef to_markdown(pdf):\n    with pymupdf.open(pdf) as doc:\n        return '\\n\\n'.join(page.get_text() for page in doc)\n")
        env = {"PATH": str(binary_dir) + os.pathsep + os.environ["PATH"], "PYTHONPATH": str(self.root)}
        failure = self.control / "mineru-3.fail"
        failure.touch()
        flags = ["--part-pages", "2", "--fallback", "--retries", "0"]
        first = self.invoke(*flags, engines="0", env=env)
        self.assertEqual(first.returncode, 2, first.stderr)
        self.assertEqual(len(self.calls()), 2)
        initial = json.loads(self.records()[0].read_text())
        fallback = initial["book"]["parts"][1]["engines"]["direct"]
        self.assertTrue(fallback["ok"], fallback["note"])
        self.assertEqual(fallback["engine"], "quick")
        failure.unlink()
        second = self.invoke(*flags, "--resume", engines="0", env=env)
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(len(self.calls()), 3)
        latest = json.loads(self.records()[-1].read_text())
        self.assertEqual(latest["engine"], "mineru")
        self.assertFalse(latest["book"]["parts"][1]["engines"]["direct"]["reused"])

    def test_changed_missing_and_symlinked_part_evidence_is_rerun(self):
        for change in ("markdown", "blocks", "asset", "missing", "symlink", "directory-link", "part-link", "run-link", "checkpoint"):
            with self.subTest(change=change):
                self.out = self.root / change
                before = len(self.calls())
                self.assertEqual(self.invoke("--part-pages", "2").returncode, 0)
                original, = self.records()
                record = json.loads(original.read_text())
                evidence = record["book"]["parts"][0]["engines"]["mineru"]
                folder = original.parent / evidence["directory"]
                md = folder / "part.md"
                if change == "markdown":
                    md.write_text("Changed extraction")
                elif change == "blocks":
                    (folder / "part.blocks.json").write_text("[]")
                elif change == "asset":
                    (folder / "assets" / "plot one.png").write_bytes(b"changed image")
                elif change == "missing":
                    md.unlink()
                elif change == "symlink":
                    outside = self.root / "outside.md"
                    outside.write_bytes(md.read_bytes())
                    md.unlink()
                    md.symlink_to(outside)
                elif change == "directory-link":
                    outside = self.root / "outside-engine"
                    folder.rename(outside)
                    folder.symlink_to(outside, target_is_directory=True)
                elif change in ("part-link", "run-link"):
                    linked = folder.parent if change == "part-link" else original.parent
                    outside = self.root / (change + "-outside")
                    linked.rename(outside)
                    linked.symlink_to(outside, target_is_directory=True)
                else:
                    (folder / "part.json").write_text("{")
                result = self.invoke("--part-pages", "2", "--resume")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(self.calls()) - before,
                                 6 if change == "part-link" else 8 if change == "run-link" else 5)
                latest = json.loads(self.records()[-1].read_text())
                self.assertFalse(latest["book"]["parts"][0]["engines"]["mineru"]["reused"])

    def test_interrupted_run_keeps_completed_parts_available_for_resume(self):
        interrupt = self.control / "mineru-3.interrupt"
        interrupt.touch()
        result = self.invoke("--part-pages", "2")
        self.assertNotEqual(result.returncode, 0)
        original, = self.records()
        record = json.loads(original.read_text())
        self.assertEqual(record["status"], "interrupted")
        self.assertIsNone(record["markdown"])
        self.assertFalse((self.out / "book.md").exists())
        self.assertEqual(len(self.calls()), 3)
        interrupt.unlink()
        result = self.invoke("--part-pages", "2", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 5)
        latest = json.loads(self.records()[-1].read_text())
        self.assertTrue(latest["book"]["parts"][0]["engines"]["mineru"]["reused"])

    def test_incomplete_engine_has_no_combined_alternative_and_recovers_on_resume(self):
        failure = self.control / "mineru-3.fail"
        failure.touch()
        result = self.invoke("--part-pages", "2")
        self.assertEqual(result.returncode, 0, result.stderr)
        original, = self.records()
        record = json.loads(original.read_text())
        self.assertEqual(record["engine"], "other")
        self.assertFalse((original.parent / "book.alt" / "mineru.md").exists())
        self.assertTrue((original.parent / "book.alt" / "other.md").is_file())
        self.assertFalse((original.parent / "book.compare.json").exists())
        self.assertFalse(record["book"]["parts"][1]["engines"]["mineru"]["ok"])
        failure.unlink()
        result = self.invoke("--part-pages", "2", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.calls()), 5)
        latest = self.records()[-1]
        self.assertEqual(json.loads(latest.read_text())["engine"], "mineru")
        self.assertTrue((latest.parent / "book.compare.json").is_file())

    def test_disjoint_engine_successes_never_publish_a_partial_book(self):
        (self.control / "mineru-3.fail").touch()
        (self.control / "other-1.fail").touch()
        result = self.invoke("--part-pages", "2")
        self.assertEqual(result.returncode, 2, result.stderr)
        original, = self.records()
        record = json.loads(original.read_text())
        self.assertEqual(record["status"], "failed")
        self.assertIsNone(record["markdown"])
        self.assertFalse((original.parent / "book.md").exists())
        self.assertFalse((self.out / "book.md").exists())
        self.assertEqual(len(list(original.parent.glob("parts/*/*/part.json"))), 2)

    def test_failed_comparison_diagnostic_keeps_completed_book_and_engine_metadata(self):
        sys.path.insert(0, str(ROOT / "pipeline"))
        import extract
        with patch("compare.compare", side_effect=ValueError("broken comparison")):
            result = extract.main([str(self.pdf), "--out", str(self.out), "--registry", str(self.registry),
                                   "--engines", "all", "--pages", "1-2", "--quiet"])
        self.assertEqual(result, 0)
        record_path, = self.records()
        record = json.loads(record_path.read_text())
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual(record["engine"], "mineru")
        self.assertEqual(len(record["engines"]), 2)
        self.assertIn("comparison unavailable", record["note"])
        self.assertTrue((record_path.parent / record["markdown"]).is_file())

    def test_reference_and_html_images_keep_all_local_destinations_portable(self):
        self.worker.write_text(self.worker.read_text() +
            "with (out / (pdf.stem+'.md')).open('a') as f:\n"
            " f.write('\\n![reference][plot]\\n\\n[plot]: <assets/plot one.png>\\n')\n"
            " f.write('<picture><source srcset=\"assets/plot%20one.png 1x, assets/plot%20one.png 2x\">'\n"
            "         '<img src=\"assets/plot%20one.png\" alt=\"plot\"></picture>\\n')\n")
        result = self.invoke("--pages", "2-3")
        self.assertEqual(result.returncode, 0, result.stderr)
        record_path, = self.records()
        record = json.loads(record_path.read_text())
        text = (record_path.parent / record["markdown"]).read_text()
        self.assertIn("srcset=", text)
        self.assertIn("<picture>", text)
        from urllib.parse import unquote
        sys.path.insert(0, str(ROOT / "tools"))
        from review_figures import definitions, images
        for image in images(text, definitions([text])):
            for url in (image.url, *image.other_sources):
                self.assertTrue((record_path.parent / unquote(url)).is_file(), url)

    def test_output_root_markdown_shortcut_has_portable_image_destinations(self):
        result = self.invoke("--pages", "2-3")
        self.assertEqual(result.returncode, 0, result.stderr)
        shortcut = self.out / "book.md"
        text = shortcut.read_text()
        sys.path.insert(0, str(ROOT / "tools"))
        from review_figures import definitions, images
        from urllib.parse import unquote
        for image in images(text, definitions([text])):
            self.assertTrue((self.out / unquote(image.url)).is_file(), image.url)
        blocks = json.loads((self.out / "book.blocks.json").read_text())
        for block in blocks:
            if block.get("img_path"):
                self.assertTrue((self.out / block["img_path"]).is_file())

    def test_relative_output_root_can_package_images(self):
        result = subprocess.run(
            [sys.executable, str(CLI), str(self.pdf), "--registry", str(self.registry),
             "--engines", "all", "--pages", "2-3", "--out", "relative", "--quiet"],
            cwd=self.root, capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "relative" / "book.md").is_file())


if __name__ == "__main__":
    unittest.main()
