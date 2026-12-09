# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""tools/engines.py: the registry is data (engines.toml); selection by
number, key, 0 (default) or all; availability with a reason; running an
engine through its command template."""
import json
import os
import select
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from engines import (Registry, load_registry, parse_selection,  # noqa: E402
                     availability, run_engine, render_template)

FAKE = """
[paths]
conda_root = "{conda}"
llama_server = ""

[[engines]]
key = "alpha"
name = "Alpha"
default = true
env = "fake-env"
probe = ["{python}", "-c", "import json"]
command = ["{python}", "-c", "import sys,pathlib; pathlib.Path(sys.argv[1]).write_text('# alpha from ' + sys.argv[2], encoding='utf-8')", "{out}/{stem}.md", "{pdf}"]
output = "{out}/{stem}.md"
ocr = true
gpu_gb = 0

[[engines]]
key = "beta"
name = "Beta"
env = "fake-env"
probe = ["{python}", "-c", "import json"]
requires = ["llama_server"]
command = ["{python}", "-c", "pass"]
output = "{out}/{stem}.md"
ocr = false
gpu_gb = 8

[[engines]]
key = "gamma"
name = "Gamma (env missing)"
env = "no-such-env"
probe = ["{python}", "-c", "import json"]
command = ["{python}", "-c", "pass"]
output = "{out}/{stem}.md"
ocr = false
gpu_gb = 0
"""


class RegistryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="pdfx_eng_")
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        sockets = tempfile.TemporaryDirectory(prefix="pxs-", dir="/tmp") if sys.platform == "linux" else temporary
        if sockets is not temporary:
            self.addCleanup(sockets.cleanup)
        self.sockets = Path(sockets.name)
        # a fake conda root whose "fake-env" is the running interpreter
        env_dir = self.tmp / "envs" / "fake-env"
        env_dir.mkdir(parents=True)
        self.fake_python = env_dir / ("python.exe" if os.name == "nt" else "bin/python")
        self.fake_python.parent.mkdir(parents=True, exist_ok=True)
        # a copy of the interpreter is heavy; a launcher script is not portable.
        # engines.py accepts an explicit interpreter override per env instead.
        toml_path = self.tmp / "engines.toml"
        toml_path.write_text(FAKE.replace("{conda}", self.tmp.as_posix()), encoding="utf-8")
        self.reg = load_registry(toml_path, python_override={"fake-env": sys.executable})

    def test_template_values_are_inserted_once(self):
        self.assertEqual(render_template("{pdf}|{out}/{stem}",
                         {"pdf": "x{out}.pdf", "out": "folder", "stem": "x{pdf}"}),
                         "x{out}.pdf|folder/x{pdf}")

    def test_registry_rejects_unsafe_duplicate_or_malformed_entries(self):
        original = (self.tmp / "engines.toml").read_text()
        cases = [original.replace('key = "alpha"', 'key = "../../escape"'),
                 original.replace('key = "beta"', 'key = "alpha"'),
                 original.replace('env = "fake-env"', '', 1),
                 original.replace('command = ["{python}", "-c", "pass"]', 'command = "invalid"', 1),
                 original.replace('ocr = true', 'ocr = "false"', 1)]
        for contents in cases:
            with self.subTest(contents=contents):
                path = self.tmp / "invalid.toml"
                path.write_text(contents)
                with self.assertRaises(ValueError):
                    load_registry(path)

    def test_engine_outputs_must_belong_to_current_engine_directory(self):
        engine = self.reg.get("alpha")
        outside = self.tmp / "outside.md"
        engine.output = str(outside)
        engine.command[-2] = str(outside)
        result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "out", self.reg)
        self.assertFalse(result.ok)
        self.assertIn("outside", result.note)
        self.assertFalse(outside.exists())

    def test_output_symlink_created_by_engine_cannot_import_an_outside_reading(self):
        outside = self.tmp / "outside.md"
        outside.write_text("outside reading")
        engine = self.reg.get("alpha")
        engine.command = ["{python}", "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).symlink_to(sys.argv[2])", "{out}/{stem}.md", str(outside)]
        result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "out", self.reg)
        self.assertFalse(result.ok)
        self.assertIn("outside", result.note)

    def test_engine_cli_reports_registry_and_selection_errors_without_tracebacks(self):
        from engines import main
        import contextlib
        import io
        for flags in (["--registry", str(self.tmp / "missing.toml")],
                      ["--registry", str(self.tmp / "engines.toml"), "--run", "missing", "--pdf", "paper.pdf"]):
            errors = io.StringIO()
            with self.subTest(flags=flags), contextlib.redirect_stderr(errors):
                self.assertEqual(main(flags), 1)
                self.assertNotIn("Traceback", errors.getvalue())

    def test_invalid_utf8_or_comment_only_output_is_an_engine_failure(self):
        engine = self.reg.get("alpha")
        for index, data in enumerate((b"\xff", b" <!-- no reading --> \n")):
            with self.subTest(data=data):
                engine.command = ["{python}", "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(" + repr(data) + ")", "{out}/{stem}.md"]
                result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / str(index), self.reg)
                self.assertFalse(result.ok)
                self.assertIsNotNone(result.md_path)

    def test_relative_xdg_config_home_is_ignored(self):
        with patch.dict(os.environ, XDG_CONFIG_HOME="relative"):
            os.environ.pop("PDFEXTRACT_REGISTRY", None)
            from engines import registry_path
            with patch("engines.Path.home", return_value=self.tmp):
                local = self.tmp / ".config/pdfextractor/engines.toml"
                local.parent.mkdir(parents=True)
                local.touch()
                self.assertEqual(registry_path(), local)

    def test_marker_uses_installed_entry_point_and_configured_server(self):
        fake_python = self.tmp / "bin/python"
        fake_python.parent.mkdir()
        fake_python.symlink_to(sys.executable)
        launcher = fake_python.parent / "marker_single"
        launcher.write_text("#!" + sys.executable + "\n"
                            "import os, sys\nfrom pathlib import Path\n"
                            "stem = Path(sys.argv[1]).stem\n"
                            "out = Path(sys.argv[sys.argv.index('--output_dir')+1]) / stem\n"
                            "out.mkdir()\n(out / (stem + '.md')).write_text(os.environ['LLAMA_CPP_BINARY'])\n")
        launcher.chmod(0o755)
        reg = load_registry(ROOT / "engines.toml", python_override={"pdfx-marker": str(fake_python)})
        reg.paths["llama_server"] = str(self.tmp / "llama-server")
        reg.paths["marker_models"] = str(self.tmp)
        Path(reg.paths["llama_server"]).touch()
        engine = reg.get("marker")
        # Service lifecycle is exercised separately; this checks child executable ownership.
        engine.command = engine.command[engine.command.index("--") + 1:]
        engine.probe = []
        result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "output", reg)
        self.assertTrue(result.ok, result.note)
        self.assertEqual(result.md_path.read_text(), reg.paths["llama_server"])

    def test_real_registry_loads_with_numbered_engines_and_one_default(self):
        reg = load_registry(ROOT / "engines.toml")
        keys = [e.key for e in reg.engines]
        self.assertEqual(keys[:2], ["mineru", "quick"])
        self.assertEqual([e.id for e in reg.engines], list(range(1, len(keys) + 1)))
        self.assertEqual([e.key for e in reg.engines if e.default], ["mineru"])
        for e in reg.engines:
            self.assertIn("{pdf}", " ".join(e.command), e.key)
            self.assertIsInstance(e.ocr, bool)
            self.assertIsInstance(e.formulas, bool)
            self.assertGreaterEqual(e.gpu_gb, 0)
            self.assertTrue(e.benchmark.get("date"), f"{e.key}: benchmark must be dated")

    def test_selection_zero_and_empty_mean_default(self):
        self.assertEqual([e.key for e in parse_selection("0", self.reg)], ["alpha"])
        self.assertEqual([e.key for e in parse_selection("", self.reg)], ["alpha"])
        self.assertEqual([e.key for e in parse_selection(None, self.reg)], ["alpha"])

    def test_selection_by_number_and_key(self):
        self.assertEqual([e.key for e in parse_selection("1,2", self.reg)], ["alpha", "beta"])
        self.assertEqual([e.key for e in parse_selection("beta, alpha", self.reg)], ["beta", "alpha"])
        with self.assertRaises(ValueError):
            parse_selection("9", self.reg)
        with self.assertRaises(ValueError):
            parse_selection("delta", self.reg)

    def test_selection_all_means_every_available_engine(self):
        keys = [e.key for e in parse_selection("all", self.reg)]
        self.assertEqual(keys, ["alpha"])   # beta needs llama_server, gamma's env is missing

    def test_availability_rejects_missing_launcher_even_when_import_probe_passes(self):
        engine = self.reg.get("alpha")
        engine.command[0] = str(self.tmp / "missing-launcher")
        ok, reason = availability(engine, self.reg)
        self.assertFalse(ok)
        self.assertIn("executable", reason)

    def test_availability_checks_static_launcher_paths_after_the_interpreter(self):
        engine = self.reg.get("alpha")
        for argument in ("{root}/pipeline/missing_adapter.py", "{python_bin}/missing_entry_point"):
            with self.subTest(argument=argument):
                engine.command = ["{python}", argument]
                ok, reason = availability(engine, self.reg)
                self.assertFalse(ok)
                self.assertIn("missing", reason)

    def test_inherited_timeout_reaches_custom_adapter_commands(self):
        engine = self.reg.get("alpha")
        code = "import os,pathlib,sys; pathlib.Path(sys.argv[1]).write_text(os.environ['_PDFEXTRACT_TIMEOUT_SECONDS'])"
        engine.command = ["{python}", "-c", code, "{out}/{stem}.md"]
        result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "out", self.reg, timeout=7200)
        self.assertTrue(result.ok, result.note)
        self.assertEqual(float(result.md_path.read_text()), 7200)

    def test_relative_mineru_config_fingerprints_home_file_and_declared_variables(self):
        from engines import effective_configuration
        config = self.tmp / "config.json"
        config.write_text("first")
        environment = {"HOME": str(self.tmp), "MINERU_TOOLS_CONFIG_JSON": "config.json",
                       "NVIDIA_VISIBLE_DEVICES": "all", "LD_LIBRARY_PATH": "/runtime", "LANG": "en_US.UTF-8"}
        first = effective_configuration(environment)
        config.write_text("second")
        second = effective_configuration(environment)
        self.assertNotEqual(first, second)
        for name in ("NVIDIA_VISIBLE_DEVICES", "LD_LIBRARY_PATH", "LANG"):
            self.assertIn(name, second["environment"])

    def test_registry_accepts_and_validates_explicit_identity_environment_names(self):
        path = self.tmp / "identity.toml"
        original = (self.tmp / "engines.toml").read_text()
        path.write_text(original.replace('ocr = true', 'identity_environment = ["CUSTOM_PROVIDER"]\nocr = true', 1))
        self.assertEqual(load_registry(path).get("alpha").identity_environment, ["CUSTOM_PROVIDER"])
        for invalid in ('"CUSTOM_PROVIDER"', '["BAD=NAME"]', '[1]'):
            path.write_text(original.replace('ocr = true', 'identity_environment = ' + invalid + '\nocr = true', 1))
            with self.assertRaises(ValueError):
                load_registry(path)

    def test_availability_reports_a_reason(self):
        ok, why = availability(self.reg.get("alpha"), self.reg)
        self.assertTrue(ok, why)
        ok, why = availability(self.reg.get("beta"), self.reg)
        self.assertFalse(ok)
        self.assertIn("llama_server", why)
        ok, why = availability(self.reg.get("gamma"), self.reg)
        self.assertFalse(ok)
        self.assertIn("no-such-env", why)

    def test_render_template_substitutes_every_placeholder(self):
        s = render_template("{python} {root}/x {pdf} {out}/{stem}.md {llama_server}",
                            {"python": "py", "root": "R", "pdf": "P.pdf", "out": "O", "stem": "P", "llama_server": ""})
        self.assertEqual(s, "py R/x P.pdf O/P.md ")

    def test_run_engine_writes_output_and_records_timing(self):
        pdf = self.tmp / "paper.pdf"
        pdf.write_bytes(b"%PDF-1.4 fake")
        out = self.tmp / "out"
        res = run_engine(self.reg.get("alpha"), pdf, out, self.reg, timeout=60)
        self.assertTrue(res.ok, res.note)
        self.assertEqual(res.md_path, out / "paper.md")
        self.assertIn("from " + str(pdf), res.md_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(res.elapsed, 0.0)
        rec = json.loads(json.dumps(res.as_dict()))
        self.assertEqual(rec["engine"], "alpha")

    @unittest.skipUnless(sys.platform == "linux", "Linux engine process groups")
    def test_timeout_stops_worker_spawned_by_engine(self):
        # The worker holds its socket open until it exits. A parent-only
        # timeout leaves that connection live after run_engine returns.
        worker = ("import socket, sys\n"
                  "with socket.socket(socket.AF_UNIX) as channel:\n"
                  "    channel.connect(sys.argv[1])\n"
                  "    channel.sendall(b'R')\n"
                  "    channel.settimeout(10)\n"
                  "    channel.recv(1)\n")
        launcher = "import subprocess, sys; subprocess.run(sys.argv[1:], check=True)"
        engine = self.reg.get("alpha")
        address = str(self.sockets / "worker.sock")
        engine.command = [sys.executable, "-c", launcher, sys.executable, "-c", worker, address]
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(address)
            listener.listen()
            listener.settimeout(2)
            result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "out", self.reg, timeout=1)
            self.assertFalse(result.ok)
            self.assertIn("timeout", result.note)
            with listener.accept()[0] as channel:
                self.assertEqual(channel.recv(1), b"R")
                self.assertTrue(select.select([channel], [], [], 1)[0], "worker alive after timeout")
                self.assertEqual(channel.recv(1), b"")

    @unittest.skipUnless(sys.platform == "linux", "Linux nested engine process groups")
    def test_timeout_stops_workers_launched_by_a_nested_builtin_adapter(self):
        worker = ("import socket,sys\nwith socket.socket(socket.AF_UNIX) as channel:\n"
                  " channel.connect(sys.argv[1]); channel.sendall(b'R'); channel.settimeout(10); channel.recv(1)\n")
        adapter = "from engines import _run_command; import os,sys; _run_command(sys.argv[1:],sys.stdout,dict(os.environ),10)"
        engine = self.reg.get("alpha")
        engine.environment["PYTHONPATH"] = str(ROOT / "tools")
        address = str(self.sockets / "nested.sock")
        engine.command = [sys.executable, "-c", adapter, sys.executable, "-c", worker, address]
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(address)
            listener.listen()
            listener.settimeout(2)
            result = run_engine(engine, self.tmp / "paper.pdf", self.tmp / "out", self.reg, timeout=1)
            self.assertFalse(result.ok)
            with listener.accept()[0] as channel:
                self.assertEqual(channel.recv(1), b"R")
                ended = bool(select.select([channel], [], [], 1)[0])
                if not ended:
                    channel.sendall(b"release worker")
                self.assertTrue(ended, "nested adapter left a worker alive after timeout")
                self.assertEqual(channel.recv(1), b"")

    @unittest.skipUnless(sys.platform == "linux", "Linux probe process groups")
    def test_probe_timeout_stops_child_workers_and_returns_promptly(self):
        engine = self.reg.get("alpha")
        address = str(self.sockets / "probe.sock")
        worker = ("import socket,sys\nwith socket.socket(socket.AF_UNIX) as channel:\n"
                  " channel.connect(sys.argv[1]); channel.sendall(b'R'); channel.settimeout(10); channel.recv(1)\n")
        launcher = "import subprocess,sys; subprocess.run(sys.argv[1:])"
        engine.probe = [sys.executable, "-c", launcher, sys.executable, "-c", worker, address]
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(address)
            listener.listen()
            listener.settimeout(2)
            result = availability(engine, self.reg, timeout=0.2)
            self.assertFalse(result[0])
            with listener.accept()[0] as channel:
                self.assertEqual(channel.recv(1), b"R")
                ended = bool(select.select([channel], [], [], 1)[0])
                if not ended:
                    channel.sendall(b"release worker")
                self.assertTrue(ended, "probe left a worker alive")
                self.assertEqual(channel.recv(1), b"")

    def test_process_without_output_cannot_claim_an_existing_markdown(self):
        engine = self.reg.get("alpha")
        pdf, out = self.tmp / "paper.pdf", self.tmp / "out"
        pdf.write_bytes(b"%PDF-1.4")
        self.assertTrue(run_engine(engine, pdf, out, self.reg).ok)
        engine.command = [sys.executable, "-c", "pass"]
        result = run_engine(engine, pdf, out, self.reg)
        self.assertFalse(result.ok)
        self.assertIn("existing", result.note)
        self.assertTrue((out / "paper.md").is_file())

    def test_run_engine_refuses_unavailable_engine(self):
        res = run_engine(self.reg.get("beta"), self.tmp / "x.pdf", self.tmp / "o", self.reg)
        self.assertFalse(res.ok)
        self.assertIn("llama_server", res.note)


class EnvironmentTableTests(unittest.TestCase):
    def test_engine_environment_variables_reach_the_command(self):
        # Docling's layout stage tries torch.compile and needs MSVC on Windows;
        # the registry entry sets TORCH_COMPILE_DISABLE=1 for that engine only.
        temporary = tempfile.TemporaryDirectory(prefix="pdfx_env_")
        self.addCleanup(temporary.cleanup)
        tmp = Path(temporary.name)
        py = repr(sys.executable).replace("'", '"')
        toml_path = tmp / "engines.toml"
        toml_path.write_text(
            FAKE.replace("{conda}", tmp.as_posix())
            + '\n[python]\n"fake-env" = ' + py
            + '\n[[engines]]\nkey = "envy"\nname = "Envy"\nenv = "fake-env"\n'
            + 'command = ["{python}", "-c", "import os,sys,pathlib; pathlib.Path(sys.argv[1]).write_text(os.environ.get(\'PDFX_FAKE_VAR\', \'unset\'))", "{out}/{stem}.md"]\n'
            + 'output = "{out}/{stem}.md"\n[engines.environment]\nPDFX_FAKE_VAR = "one"\n', encoding="utf-8")
        reg = load_registry(toml_path)
        self.assertEqual(reg.get("envy").environment, {"PDFX_FAKE_VAR": "one"})
        pdf = tmp / "p.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        res = run_engine(reg.get("envy"), pdf, tmp / "o", reg, timeout=60)
        self.assertTrue(res.ok, res.note)
        self.assertEqual(res.md_path.read_text(encoding="utf-8"), "one")


class PythonTableTests(unittest.TestCase):
    def test_python_table_overrides_the_env_interpreter(self):
        temporary = tempfile.TemporaryDirectory(prefix="pdfx_py_")
        self.addCleanup(temporary.cleanup)
        tmp = Path(temporary.name)
        toml_path = tmp / "engines.toml"
        py = repr(sys.executable).replace("'", '"')
        toml_path.write_text(FAKE.replace("{conda}", tmp.as_posix()) + f'\n[python]\n"fake-env" = {py}\n', encoding="utf-8")
        reg = load_registry(toml_path)
        self.assertEqual(reg.env_python("fake-env"), Path(sys.executable))
        self.assertTrue(availability(reg.get("alpha"), reg)[0])


class RegistryShapeTests(unittest.TestCase):
    def test_registry_is_iterable_and_indexable(self):
        reg = load_registry(ROOT / "engines.toml")
        self.assertIsInstance(reg, Registry)
        self.assertEqual(reg.get(1).key, "mineru")
        self.assertEqual(reg.get("mineru").id, 1)
        self.assertIsNone(reg.get("nope"))


if __name__ == "__main__":
    unittest.main()
