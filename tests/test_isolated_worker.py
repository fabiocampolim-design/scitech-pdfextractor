# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Boundary tests for the round-trip subprocess worker."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
try:
    import isolated_worker as worker
except ImportError:
    worker = None


class WorkerFixture(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(worker, "an isolated worker must replace direct host execution")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = self.root / "job"
        self.job.mkdir()


class WorkerContractTests(WorkerFixture):
    def test_missing_isolation_does_not_launch_a_host_process(self):
        with mock.patch.object(worker.shutil, "which", return_value=None), \
                mock.patch.object(worker.subprocess, "run") as run:
            with self.assertRaisesRegex(worker.IsolationUnavailable, "bubblewrap"):
                worker.run_isolated(["/usr/bin/true"], self.job, timeout=5)
        run.assert_not_called()

    def test_rejected_namespace_is_unavailable_without_a_second_launch(self):
        failed = subprocess.CompletedProcess([], 1, "", "bwrap: Creating new namespace failed")
        with mock.patch.object(worker.shutil, "which", side_effect=lambda name: "/usr/bin/bwrap"
                               if name == "bwrap" else name), \
                mock.patch.object(worker.subprocess, "run", return_value=failed) as run:
            with self.assertRaisesRegex(worker.IsolationUnavailable, "namespace"):
                worker.run_isolated(["/usr/bin/true"], self.job, timeout=5)
        self.assertEqual(run.call_count, 1)

    def test_private_symlink_cannot_redirect_worker_preparation(self):
        private = self.root / "private"
        private.mkdir()
        for name in (".home", "tmp"):
            with self.subTest(directory=name):
                link = self.job / name
                link.symlink_to(private, target_is_directory=True)
                with mock.patch.object(worker.shutil, "which", return_value="/usr/bin/bwrap"):
                    with self.assertRaisesRegex(worker.IsolationUnavailable, "Unsafe worker directory"):
                        worker.run_isolated(["/usr/bin/true"], self.job, timeout=5)
                link.unlink()
        self.assertEqual(list(private.iterdir()), [])


@unittest.skipUnless(shutil.which("bwrap") and Path("/usr/bin/python3").exists(),
                     "Linux bubblewrap and system Python needed")
class WorkerBoundaryTests(WorkerFixture):
    def run_script(self, script, timeout=5):
        (self.job / "probe.py").write_text(script, encoding="utf-8")
        try:
            return worker.run_isolated(["/usr/bin/python3", "probe.py"], self.job, timeout=timeout)
        except worker.IsolationUnavailable as exc:
            self.skipTest(str(exc))

    def test_host_files_environment_network_and_writes_are_isolated(self):
        secret = self.root / "private.txt"
        secret.write_text("private host contents")
        (self.job / "escape").symlink_to(secret)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            script = f"""import json, os, pathlib, socket
result = {{}}
for name, path in [('host', {str(secret)!r}), ('symlink', '/job/escape'),
                   ('passwd', '/etc/passwd'), ('host_home', {str(Path.home())!r})]:
    result[name] = pathlib.Path(path).exists()
result['secret_env'] = os.environ.get('PDFX_TEST_SECRET')
result['root_readonly'] = bool(os.statvfs('/').f_flag & os.ST_RDONLY)
result['runtime_readonly'] = bool(os.statvfs('/usr').f_flag & os.ST_RDONLY)
result['cwd'] = os.getcwd()
pathlib.Path('created.txt').write_text('job output')
try:
    pathlib.Path('/outside.txt').write_text('forbidden')
    result['outside_write'] = True
except OSError:
    result['outside_write'] = False
try:
    socket.create_connection(('127.0.0.1', {port}), timeout=0.25).close()
    result['host_network'] = True
except OSError:
    result['host_network'] = False
print(json.dumps(result))
"""
            with mock.patch.dict(os.environ, {"PDFX_TEST_SECRET": "must not leak"}):
                result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        view = json.loads(result.stdout)
        self.assertEqual(view, {"host": False, "symlink": False, "passwd": False,
                                "host_home": False, "secret_env": None,
                                "root_readonly": True, "runtime_readonly": True,
                                "cwd": "/job", "outside_write": False, "host_network": False})
        self.assertEqual((self.job / "created.txt").read_text(), "job output")
        self.assertEqual(secret.read_text(), "private host contents")

    def test_only_the_selected_external_executable_is_exposed(self):
        executable = self.root / "converter"
        executable.write_text('#!/bin/sh\ntest ! -e "$0.secret"\n')
        executable.chmod(0o755)
        executable.with_name("converter.secret").write_text("hidden sibling")
        try:
            result = worker.run_isolated([str(executable)], self.job, timeout=5)
        except worker.IsolationUnavailable as exc:
            self.skipTest(str(exc))
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_system_executable_retains_its_runtime_location(self):
        result = self.run_script("import sys\nprint(sys.executable)\n")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "/usr/bin/python3")

    @unittest.skipUnless(shutil.which("xelatex"), "xelatex needed")
    def test_tex_can_compile_in_its_job_temporary_directory_with_restrictive_file_policy(self):
        script = r'''import json, os, pathlib, subprocess, tempfile
folder = pathlib.Path(tempfile.mkdtemp(prefix='tex-check-'))
source = folder / 'input.tex'
source.write_text(r'\documentclass{article}\begin{document}Temporary file $x=7$.\end{document}')
result = subprocess.run(['xelatex', '-no-shell-escape', '-interaction=nonstopmode',
                         '-halt-on-error', '-output-directory=' + str(folder), str(source)],
                        capture_output=True, text=True)
print(json.dumps({'returncode': result.returncode, 'log': result.stdout + result.stderr,
                  'pdf': (folder / 'input.pdf').is_file(), 'temporary': str(folder),
                  'read_policy': os.environ['openin_any'],
                  'write_policy': os.environ['openout_any']}))
'''
        result = self.run_script(script, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        view = json.loads(result.stdout)
        self.assertEqual(view['returncode'], 0, view['log'])
        self.assertTrue(view['pdf'])
        self.assertTrue(Path(view['temporary']).is_relative_to('/job'))
        self.assertEqual((view['read_policy'], view['write_policy']), ('p', 'p'))

    def test_deadline_terminates_the_worker(self):
        script = """import subprocess, sys, time
subprocess.Popen([sys.executable, '-c',
                  "import pathlib,time; time.sleep(0.6); pathlib.Path('late.txt').write_text('escaped')"])
time.sleep(30)
"""
        with self.assertRaises(subprocess.TimeoutExpired):
            self.run_script(script, timeout=0.2)
        time.sleep(0.8)
        self.assertFalse((self.job / "late.txt").exists(), "a descendant survived the worker deadline")

    def test_successful_exit_also_terminates_descendants_before_artifact_checks(self):
        script = """import subprocess, sys
subprocess.Popen([sys.executable, '-c',
                  "import pathlib,time; time.sleep(0.6); pathlib.Path('late.txt').write_text('escaped')"],
                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
"""
        result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        time.sleep(0.8)
        self.assertFalse((self.job / "late.txt").exists(), "a descendant survived a completed worker")


if __name__ == "__main__":
    unittest.main()
