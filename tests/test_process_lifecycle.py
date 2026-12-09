# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Real child processes exercise timeout, session and signal cleanup."""
import json
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from engines import Engine, Registry, run_engine  # noqa: E402


@unittest.skipUnless(sys.platform == 'linux', 'Linux process cleanup')
class ProcessLifecycleTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.pdf = self.root / 'paper.pdf'
        self.pdf.write_bytes(b'test source')
        self.engine = Engine(1, 'test', 'Test', 'test', [], '{out}/{stem}.md')
        self.registry = Registry([self.engine], {}, {'test': sys.executable})
        self.engine.environment['PYTHONPATH'] = str(ROOT / 'tools')

    def test_nested_timeout_keeps_launcher_alive_to_report_and_retry(self):
        code = (
            'import os,pathlib,subprocess,sys\nfrom engines import _run_command\n'
            'for attempt in range(3):\n'
            ' try: _run_command([sys.executable,"-c","import time; time.sleep(10)"],sys.stdout,dict(os.environ),0.1)\n'
            ' except subprocess.TimeoutExpired: print("timed out",flush=True)\n'
            'pathlib.Path(sys.argv[1]).write_text("Retried all three attempts.")\n'
        )
        self.engine.command = [sys.executable, '-c', code, '{out}/{stem}.md']
        result = run_engine(self.engine, self.pdf, self.root / 'out', self.registry, timeout=5)
        self.assertTrue(result.ok, result.note)
        self.assertEqual((self.root / 'out/paper.test.log').read_text().count('timed out'), 3)

    def test_nested_retries_each_receive_the_configured_attempt_budget(self):
        code = (
            'import os,pathlib,subprocess,sys\nfrom engines import _run_command\n'
            'for attempt in range(3):\n'
            ' try: _run_command([sys.executable,"-c","import time; time.sleep(10)"],sys.stdout,dict(os.environ),0.2)\n'
            ' except subprocess.TimeoutExpired: print("timed out",flush=True)\n'
            'pathlib.Path(sys.argv[1]).write_text("Retried all three attempts.")\n'
        )
        self.engine.command = [sys.executable, '-c', code, '{out}/{stem}.md']
        result = run_engine(self.engine, self.pdf, self.root / 'out', self.registry, timeout=0.2)
        self.assertTrue(result.ok, result.note)

    def test_builtin_mineru_adapter_reports_each_timeout_and_cleans_attempt_directories(self):
        binary = self.root / "bin"
        binary.mkdir()
        python = binary / "python"
        python.symlink_to(sys.executable)
        calls = self.root / "mineru-calls"
        mineru = binary / "mineru"
        mineru.write_text(f"#!{sys.executable}\n" +
                          "import pathlib,time\n" +
                          f"with pathlib.Path({str(calls)!r}).open('a') as log: log.write('attempt\\n')\n" +
                          "time.sleep(10)\n")
        mineru.chmod(0o755)
        self.registry.python_override["test"] = str(python)
        self.engine.command = ["{python}", str(ROOT / "pipeline/engine_adapter.py"), "mineru", "{pdf}", "{out}", "--retries", "2"]
        result = run_engine(self.engine, self.pdf, self.root / "out", self.registry, timeout=0.2)
        self.assertFalse(result.ok)
        self.assertEqual(calls.read_text().splitlines(), ["attempt", "attempt", "attempt"])
        self.assertIn("timeout after 0.2", result.note)
        self.assertEqual(list((self.root / "out").glob(".mineru-*")), [])

    def test_quick_adapter_forwards_a_limit_above_its_old_default(self):
        (self.root / "pymupdf4llm.py").write_text(
            "import os\ndef to_markdown(path):\n"
            " assert float(os.environ['_PDFEXTRACT_TIMEOUT_SECONDS']) == 7200\n"
            " return 'A complete reading with the selected timeout.'\n")
        self.engine.environment["PYTHONPATH"] = str(self.root)
        self.engine.command = ["{python}", str(ROOT / "pipeline/engine_adapter.py"), "quick", "{pdf}", "{out}"]
        result = run_engine(self.engine, self.pdf, self.root / "out", self.registry, timeout=7200)
        self.assertTrue(result.ok, result.note)
        self.assertIn("selected timeout", result.md_path.read_text())

    def test_timeout_stops_a_descendant_that_started_an_independent_session(self):
        address = 'pdfx-detached-' + uuid.uuid4().hex
        worker = 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(chr(0)+sys.argv[1]); s.sendall(b"R"); s.recv(1)'
        launcher = 'import subprocess,sys,time; subprocess.Popen(sys.argv[1:],start_new_session=True); time.sleep(20)'
        self.engine.command = [sys.executable, '-c', launcher, sys.executable, '-c', worker, address]
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind('\0'+address)
            listener.listen()
            listener.settimeout(3)
            result = run_engine(self.engine, self.pdf, self.root / 'out', self.registry, timeout=0.5)
            self.assertFalse(result.ok)
            with listener.accept()[0] as channel:
                self.assertEqual(channel.recv(1), b'R')
                ended = bool(select.select([channel], [], [], 1)[0])
                if not ended:
                    channel.sendall(b'release')
                self.assertTrue(ended, 'detached worker survived attempt timeout')
                self.assertEqual(channel.recv(1), b'')

    def test_termination_and_hangup_record_interruption_and_stop_engine_tree(self):
        for signum in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum):
                out = self.root / str(signum)
                ready = self.root / ('ready-' + str(signum))
                address = 'pdfx-signal-' + uuid.uuid4().hex
                worker = 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(chr(0)+sys.argv[1]); s.sendall(b"R"); s.recv(1)'
                code = 'import pathlib,subprocess,sys,time; subprocess.Popen(sys.argv[2:],start_new_session=True); pathlib.Path(sys.argv[1]).touch(); time.sleep(20)'
                command = [sys.executable, '-c', code, str(ready), sys.executable, '-c', worker, address]
                reg = self.root / ('registry-' + str(signum) + '.toml')
                reg.write_text('[python]\ntest = ' + json.dumps(sys.executable) + '\n[[engines]]\nkey="test"\nenv="test"\ndefault=true\ncommand=' + json.dumps(command) + '\noutput="{out}/{stem}.md"\n')
                with socket.socket(socket.AF_UNIX) as listener:
                    listener.bind('\0'+address)
                    listener.listen()
                    listener.settimeout(10)
                    proc = subprocess.Popen([sys.executable, str(ROOT / 'pipeline/extract.py'), str(self.pdf), '--out', str(out), '--registry', str(reg), '--engines', 'test', '--quiet'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    self.addCleanup(lambda p=proc: p.poll() is None and p.kill())
                    with listener.accept()[0] as channel:
                        self.assertEqual(channel.recv(1), b'R')
                        proc.send_signal(signum)
                        stdout, stderr = proc.communicate(timeout=5)
                        ended = bool(select.select([channel], [], [], 1)[0])
                        if not ended:
                            channel.sendall(b'release')
                        self.assertTrue(ended, stdout + stderr)
                        self.assertEqual(channel.recv(1), b'')
                    record, = out.glob('documents/*/runs/*/run.json')
                    self.assertEqual(json.loads(record.read_text())['status'], 'interrupted')
                    self.assertNotIn('Traceback', stderr)
                    log, = (out / 'logs').glob('*.log')
                    self.assertIn('outcome: interrupted', log.read_text())
