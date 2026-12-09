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
                mock.patch.object(worker.subprocess, "Popen") as run:
            with self.assertRaisesRegex(worker.IsolationUnavailable, "bubblewrap"):
                worker.run_isolated(["/usr/bin/true"], self.job, timeout=5)
        run.assert_not_called()

    def test_rejected_namespace_is_unavailable_without_launching_the_selected_tool(self):
        rejected = self.root / "bwrap"
        rejected.write_text("#!/bin/sh\necho 'bwrap: Creating new namespace failed' >&2\nexit 1\n")
        rejected.chmod(0o755)
        marker = self.root / "unsafe-launch"
        selected = self.root / "selected-tool"
        selected.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        selected.chmod(0o755)
        prlimit = shutil.which("prlimit")
        with mock.patch.object(worker.shutil, "which", side_effect=lambda name: str(rejected)
                               if name == "bwrap" else prlimit if name == "prlimit" else name):
            with self.assertRaisesRegex(worker.IsolationUnavailable, "namespace"):
                worker.run_isolated([str(selected)], self.job, timeout=5)
        self.assertFalse(marker.exists())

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

    def test_stdout_and_stderr_share_a_bounded_capture_budget(self):
        script = "import os\nos.write(1, b'a' * 3000)\nos.write(2, b'b' * 3000)\n"
        with mock.patch.object(worker, "MAX_OUTPUT_BYTES", 4096, create=True):
            with self.assertRaisesRegex(RuntimeError, "output.*budget"):
                self.run_script(script)

    def test_total_job_budget_counts_multiple_individually_small_files(self):
        script = "import pathlib\nfor name in ['one', 'two']:\n pathlib.Path(name).write_bytes(b'x' * 24576)\n"
        with mock.patch.object(worker, "MAX_JOB_BYTES", 32768, create=True):
            with self.assertRaisesRegex(RuntimeError, "job.*budget"):
                self.run_script(script)

    def test_child_inherits_address_space_file_and_cpu_limits(self):
        script = "import json,resource\nprint(json.dumps([resource.getrlimit(k)[1] for k in [resource.RLIMIT_AS, resource.RLIMIT_FSIZE, resource.RLIMIT_CPU]]))\n"
        with mock.patch.object(worker, "MAX_ADDRESS_SPACE", 134217728, create=True), \
                mock.patch.object(worker, "MAX_FILE_BYTES", 32768, create=True), \
                mock.patch.object(worker, "MAX_CPU_SECONDS", 2, create=True):
            result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [134217728, 32768, 2])

    def test_process_count_limit_is_applied_inside_namespace(self):
        script = "import json,resource,subprocess\nchildren=[]\ntry:\n for i in range(40): children.append(subprocess.Popen(['/bin/sleep','3']))\nexcept OSError:\n pass\nprint(json.dumps([resource.getrlimit(resource.RLIMIT_NPROC)[1],len(children)]))\nfor child in children: child.terminate(); child.wait()\n"
        with mock.patch.object(worker, "MAX_PROCESSES", 8):
            result = self.run_script(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        ceiling, children = json.loads(result.stdout)
        self.assertEqual(ceiling, 8)
        self.assertLess(children, 8)

    def test_exec_does_not_inherit_ignored_file_size_signal(self):
        try:
            result = worker.run_isolated(["/bin/sh", "-c", "grep SigIgn /proc/$$/status"], self.job, timeout=5)
        except worker.IsolationUnavailable as exc:
            self.skipTest(str(exc))
        self.assertEqual(result.returncode, 0, result.stderr)
        ignored = int(result.stdout.split()[-1], 16)
        import signal
        self.assertFalse(ignored & (1 << (signal.SIGXFSZ - 1)))


if __name__ == "__main__":
    unittest.main()
