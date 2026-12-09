# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Supervisor and terminal signals unwind round-trip job directories."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import isolated_worker as worker  # noqa: E402


@unittest.skipUnless(hasattr(signal, 'SIGHUP'), 'terminal hangup signal')
class RoundtripInterruptTests(unittest.TestCase):
    def test_stop_signals_remove_active_explicit_and_default_work_directories(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, md = root / 'source.pdf', root / 'source.md'
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 40), 'Measured sample count 42')
                doc.save(source)
            md.write_text('Measured sample count 42')
            code = (
                'import pathlib,sys,time\n'
                f'sys.path.insert(0,{str(ROOT / "tools")!r})\n'
                'import roundtrip as rt\n'
                'rt.shutil.which=lambda name: "/bin/true"\n'
                'def compile_document(command, job, **kwargs):\n'
                ' (job/"large.log").write_bytes(b"x"*524288)\n'
                ' (job/"ready").touch()\n'
                ' time.sleep(30)\n'
                'rt.run_isolated=compile_document\n'
                'sys.argv=["roundtrip.py",*sys.argv[1:]]\n'
                'raise SystemExit(rt.main())\n'
            )
            for signum, explicit in ((signal.SIGTERM, False), (signal.SIGHUP, True)):
                with self.subTest(signal=signum, explicit_work=explicit):
                    scratch = root / str(signum)
                    scratch.mkdir()
                    options = ['document', '--pdf', str(source), '--md', str(md)]
                    if explicit:
                        options += ['--work', str(scratch / 'work')]
                    with subprocess.Popen([sys.executable, '-c', code, *options],
                                          env={**os.environ, 'TMPDIR': str(scratch)},
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                        deadline = time.monotonic() + 5
                        while not list(scratch.rglob('ready')):
                            if time.monotonic() >= deadline or process.poll() is not None:
                                process.kill()
                                self.fail(process.communicate())
                            time.sleep(0.01)
                        process.send_signal(signum)
                        stdout, stderr = process.communicate(timeout=5)
                        self.assertEqual(process.returncode, 130, stdout + stderr)
                        self.assertNotIn('Traceback', stderr)
                    self.assertEqual(list(scratch.rglob('large.log')), [])
                    self.assertEqual(list(scratch.glob('pdfx_roundtrip_*')), [])
                    if explicit:
                        self.assertEqual(list((scratch / 'work').iterdir()), [])

    def test_worker_does_not_raise_a_stricter_inherited_process_hard_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            def run(command, job, timeout):
                return subprocess.CompletedProcess(command, 0, "", "")
            with patch("resource.getrlimit", return_value=(64, 64)), \
                    patch.object(worker.shutil, "which", side_effect=lambda name: "/bin/" + Path(name).name), \
                    patch.object(worker, "_run_bounded", side_effect=run):
                result = worker.run_isolated(["/bin/true"], Path(temporary), 1)
            self.assertIn("--nproc=64:64", result.args)


if __name__ == '__main__':
    unittest.main()
