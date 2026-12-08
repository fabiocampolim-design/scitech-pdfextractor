# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Exercise MinerU launch ownership from a separate caller through the public CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "pipeline/extract.py"


class MinerULaunchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / "paper.pdf"
        self.pdf.write_text("fixture")
        self.out = self.root / "results"
        self.engine = self.root / "engine" / "bin"
        self.engine.mkdir(parents=True)
        (self.engine / "python").symlink_to(sys.executable)
        caller = self.root / "caller"
        caller.mkdir()
        self.write_mineru(caller, "caller")
        self.write_mineru(self.engine, "registered")
        self.registry = self.root / "config/pdfextractor/engines.toml"
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text(
            f'[python]\nlocal = {json.dumps(str(self.engine / "python"))}\n'
            f'[paths]\nconfig = {json.dumps(str(self.root / "model location.json"))}\n'
            '[[engines]]\nkey = "mineru"\ndefault = true\nenv = "local"\n'
            'command = ["{python}", "{root}/pipeline/engine_adapter.py", "mineru", "{pdf}", "{out}"]\n'
            'output = "{out}/{stem}.md"\nsidecar = "{out}/{stem}.blocks.json"\n'
            '[engines.environment]\nMINERU_TOOLS_CONFIG_JSON = "{config}"\n'
        )
        (self.root / "model location.json").write_text("configured model")
        self.env = {**os.environ, "XDG_CONFIG_HOME": str(self.root / "config"),
                    "PATH": str(caller) + os.pathsep + os.defpath,
                    "MINERU_TOOLS_CONFIG_JSON": str(self.root / "other.json")}
        self.env.pop("PDFEXTRACT_REGISTRY", None)

    def write_mineru(self, folder, label):
        path = folder / "mineru"
        path.write_text(f"#!{sys.executable}\n" + "from pathlib import Path\nimport sys, os\n"
                        "pdf = Path(sys.argv[sys.argv.index('-p') + 1])\n"
                        "out = Path(sys.argv[sys.argv.index('-o') + 1]) / pdf.stem / 'auto'\n"
                        "out.mkdir(parents=True)\n"
                        "config = Path(os.environ['MINERU_TOOLS_CONFIG_JSON'])\n"
                        f"(out / (pdf.stem + '.md')).write_text({label!r} + ' ' + "
                        "(config.read_text() if config.exists() else 'caller settings'))\n"
                        "(out / (pdf.stem + '_content_list.json')).write_text('[]')\n")
        path.chmod(0o755)

    def invoke(self, *flags):
        return subprocess.run([sys.executable, str(CLI), str(self.pdf), "--out", str(self.out),
                               "--quiet", *flags], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=40)

    def test_explicit_key_number_and_all_use_the_registered_executable_and_model(self):
        for selection in ("mineru", "1", "all"):
            with self.subTest(selection=selection):
                res = self.invoke("--engines", selection, "--keep-raw")
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                md = (self.out / "paper.md").resolve()
                self.assertEqual(md.read_text().strip(), "registered configured model")
                run = json.loads((md.parent / "run.json").read_text())
                self.assertEqual([(e["engine"], e["ok"]) for e in run["engines"]], [("mineru", True)])
                self.assertTrue(md.with_suffix(".blocks.json").is_file())
                self.assertTrue((self.out / "paper.raw.md").is_file())
                self.assertFalse(md.with_suffix(".compare.md").exists())

    def test_custom_registered_adapter_can_choose_language_retries_and_sidecar_policy(self):
        mineru = self.engine / "mineru"
        mineru.write_text(mineru.read_text().replace("'registered' + ' '", "sys.argv[sys.argv.index('-l')+1] + ' '"))
        contents = self.registry.read_text().replace('"{pdf}", "{out}"]',
                                                    '"{pdf}", "{out}", "--lang", "en", "--retries", "0", "--no-blocks"]')
        self.registry.write_text(contents)
        result = self.invoke("--engines", "mineru")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        markdown = (self.out / "paper.md").resolve()
        self.assertEqual(markdown.read_text().strip(), "en configured model")
        self.assertFalse(markdown.with_suffix(".blocks.json").exists())

    def test_missing_registered_binary_never_runs_the_callers_mineru(self):
        (self.engine / "mineru").unlink()
        res = self.invoke("--engines", "mineru", "--registry", str(self.registry))
        self.assertNotEqual(res.returncode, 0)
        self.assertFalse((self.out / "paper.md").exists())
        record, = self.out.glob("documents/*/runs/*/run.json")
        failed = json.loads(record.read_text())
        self.assertEqual(failed["status"], "failed")
        self.assertIn(str(self.engine / "mineru"), failed["engines"][0]["note"])

    def test_default_and_zero_keep_direct_mode_and_its_options(self):
        for flags in ([], ["--engines", "0"]):
            res = self.invoke(*flags, "--raw", "--lang", "en")
            self.assertEqual(res.returncode, 0, res.stderr)
            md = (self.out / "paper.md").resolve()
            self.assertEqual(md.read_text(), "caller caller settings")
            self.assertEqual(json.loads((md.parent / "run.json").read_text())["engines"], [])

    def test_explicit_mineru_rejects_direct_only_flags(self):
        res = self.invoke("--engines", "mineru", "--raw")
        self.assertEqual(res.returncode, 1)
        self.assertIn("--raw", res.stderr)
        self.assertFalse(self.out.exists())

    def test_registry_precedence_and_a_missing_override(self):
        self.env["PDFEXTRACT_REGISTRY"] = str(self.root / "absent.toml")
        error = self.invoke("--engines", "mineru")
        self.assertEqual(error.returncode, 1)
        self.assertIn("absent.toml", error.stderr)
        self.assertFalse(self.out.exists())
        ok = self.invoke("--engines", "mineru", "--registry", str(self.registry))
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertEqual((self.out / "paper.md").read_text().strip(), "registered configured model")

    def test_broken_user_registry_link_reports_the_configuration_error(self):
        self.registry.unlink()
        self.registry.symlink_to(self.root / "unmounted-config/engines.toml")
        error = self.invoke("--engines", "mineru")
        self.assertEqual(error.returncode, 1, error.stderr)
        self.assertIn(str(self.registry), error.stderr)
        self.assertFalse(self.out.exists())

    def test_all_probes_and_custom_commands_share_the_registered_environment(self):
        check = ("import os, shutil, sys; from pathlib import Path; "
                 "assert Path(shutil.which('mineru')).parent == Path(sys.executable).parent; "
                 "assert Path(os.environ['MINERU_TOOLS_CONFIG_JSON']).read_text() == 'configured model'")
        registry = self.registry.read_text().replace(
            'command = ["{python}", "{root}/pipeline/engine_adapter.py", "mineru", "{pdf}", "{out}"]',
            "probe = " + json.dumps(["{python}", "-c", check]) + "\ncommand = " +
            json.dumps(["{python}", "-c", check + "; Path(sys.argv[1]).write_text('custom command')",
                        "{out}/{stem}.md"]))
        custom = self.root / "custom.toml"
        custom.write_text(registry)
        self.env["PDFEXTRACT_REGISTRY"] = str(custom)
        res = self.invoke("--engines", "all")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual((self.out / "paper.md").read_text(), "custom command")
