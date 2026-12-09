# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""The packaged Marker launcher owns and cleans up its local CPU services."""
import json
import os
from pathlib import Path
import socket
import signal
import threading
import time
from unittest.mock import patch
import http.server
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from engines import Engine, Registry, load_registry, run_engine  # noqa: E402


class MarkerServiceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / "out"
        self.out.mkdir()
        self.models = self.root / "models"
        for directory in ("gguf", "layout/order", "cache/ocr_error_detection/2025_02_18"):
            (self.models / directory).mkdir(parents=True)
        for filename in ("surya-2.gguf", "surya-2-mmproj.gguf"):
            (self.models / "gguf" / filename).write_bytes(b"test model")
        self.events = self.root / "events.jsonl"
        server = (
            "import http.server,json,os,pathlib,sys\n"
            "port = int(sys.argv[sys.argv.index('--port')+1])\n"
            "host = sys.argv[sys.argv.index('--host')+1]\n"
            "class Handler(http.server.BaseHTTPRequestHandler):\n"
            " def do_GET(self): self.send_response(200); self.end_headers(); self.wfile.write(b'{}')\n"
            " def log_message(self,*args): pass\n"
            "with http.server.HTTPServer((host,port),Handler) as server:\n"
            " with pathlib.Path(os.environ['TEST_SERVICE_EVENTS']).open('a') as log:\n"
            "  log.write(json.dumps(dict(pid=os.getpid(),port=port))+'\\n')\n"
            " server.serve_forever()\n"
        )
        for name in ("fast_layout", "ocr_error"):
            folder = self.root / "surya" / name
            folder.mkdir(parents=True)
            (folder / "server.py").write_text(server)
        self.llama = self.root / "llama-server"
        self.llama.write_text(f"#!{sys.executable}\n" + server)
        self.llama.chmod(0o755)
        self.marker = self.root / "marker_single"
        self.marker.write_text(
            f"#!{sys.executable}\n"
            "import json,os,pathlib,sys,urllib.request\n"
            "for key in ('FAST_LAYOUT_SERVER_URL','OCR_ERROR_SERVER_URL','SURYA_INFERENCE_URL'):\n"
            " with urllib.request.urlopen(os.environ[key].removesuffix('/v1')+'/health') as response:\n"
            "  assert response.status == 200\n"
            "out = pathlib.Path(sys.argv[sys.argv.index('--output_dir')+1])\n"
            "pdf = pathlib.Path(sys.argv[1]); destination = out / pdf.stem\n"
            "destination.mkdir(); (destination / (pdf.stem+'.md')).write_text('A complete reading.')\n"
        )
        self.marker.chmod(0o755)
        self.pdf = self.root / "paper.pdf"
        self.pdf.write_bytes(b"test source")
        self.environment = {**os.environ, "PYTHONPATH": str(self.root),
                            "TEST_SERVICE_EVENTS": str(self.events)}

    def command(self):
        return [sys.executable, str(ROOT / "tools/marker_service.py"),
                "--llama-server", str(self.llama), "--models", str(self.models),
                "--startup-timeout", "2", "--", str(self.marker), str(self.pdf),
                "--output_dir", str(self.out)]

    def assert_services_stopped(self):
        events = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertTrue(events)
        for event in events:
            with socket.socket() as connection:
                connection.settimeout(0.5)
                self.assertNotEqual(connection.connect_ex(("127.0.0.1", event["port"])), 0)

    def test_starts_all_required_services_and_stops_them_after_markdown_is_written(self):
        result = subprocess.run(self.command(), env=self.environment, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.out / "paper/paper.md").read_text(), "A complete reading.")
        self.assertEqual(len(self.events.read_text().splitlines()), 3)
        self.assert_services_stopped()
        self.assertEqual(len(list((self.out / "marker-services").glob("*.log"))), 3)

    def test_shipped_registry_runs_the_packaged_service_with_its_recorded_paths(self):
        binary = self.root / "bin"
        binary.mkdir()
        python = binary / "python"
        python.symlink_to(sys.executable)
        (binary / "marker_single").symlink_to(self.marker)
        registry = load_registry(ROOT / "engines.toml", python_override={"pdfx-marker": str(python)})
        registry.paths.update(llama_server=str(self.llama), marker_models=str(self.models))
        engine = registry.get("marker")
        engine.probe = []
        engine.environment.update({key: self.environment[key] for key in ("PYTHONPATH", "TEST_SERVICE_EVENTS")})
        result = run_engine(engine, self.pdf, self.out, registry, timeout=10)
        self.assertTrue(result.ok, result.note)
        self.assertEqual(result.md_path.read_text(), "A complete reading.")
        self.assertEqual(len(self.events.read_text().splitlines()), 3)
        self.assert_services_stopped()

    def test_failed_service_stops_already_started_services_and_reports_log_path(self):
        self.llama.write_text(f"#!{sys.executable}\nraise SystemExit(7)\n")
        result = subprocess.run(self.command(), env=self.environment, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("llama", result.stderr)
        self.assertIn("marker-services", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assert_services_stopped()

    def test_engine_timeout_stops_the_wrapper_and_all_three_services(self):
        self.marker.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
        engine = Engine(1, "marker", "Marker", "test", self.command(), "{out}/paper/paper.md",
                        environment={key: self.environment[key] for key in ("PYTHONPATH", "TEST_SERVICE_EVENTS")})
        registry = Registry([engine], {}, {"test": sys.executable})
        result = run_engine(engine, self.pdf, self.out, registry, timeout=2)
        self.assertFalse(result.ok)
        self.assertIn("timeout", result.note)
        self.assertEqual(len(self.events.read_text().splitlines()), 3)
        self.assert_services_stopped()

    def test_local_services_work_when_remote_http_proxy_is_configured(self):
        environment = {**self.environment, "http_proxy": "http://127.0.0.1:9", "HTTP_PROXY": "http://127.0.0.1:9",
                       "no_proxy": "", "NO_PROXY": ""}
        result = subprocess.run(self.command(), env=environment, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assert_services_stopped()

    def test_non_http_health_response_reports_failure_without_traceback(self):
        server = self.root / "surya/fast_layout/server.py"
        server.write_text("import socket,sys,time\n"
                          "port=int(sys.argv[sys.argv.index('--port')+1])\n"
                          "with socket.socket() as listener:\n"
                          " listener.bind(('127.0.0.1',port)); listener.listen()\n"
                          " while True:\n"
                          "  channel,_=listener.accept(); channel.sendall(b'SSH-2.0-not-http\\r\\n'); channel.close()\n")
        result = subprocess.run(self.command(), env=self.environment, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("layout", result.stderr)

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "terminal hangup")
    def test_standalone_hangup_stops_services_and_extraction(self):
        self.marker.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
        with subprocess.Popen(self.command(), env=self.environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True) as process:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if self.events.exists() and len(self.events.read_text().splitlines()) == 3:
                    break
                if process.poll() is not None:
                    self.fail(process.communicate())
                time.sleep(0.02)
            else:
                process.kill()
                self.fail("services did not start")
            process.send_signal(signal.SIGHUP)
            stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 130, stdout + stderr)
        self.assert_services_stopped()

    @unittest.skipUnless(sys.platform == "linux", "Linux descendant cleanup")
    def test_standalone_cleanup_stops_detached_service_workers(self):
        address = str(self.root / "worker-port")
        worker = "import signal,socket,pathlib,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); s=socket.socket(); s.bind(('127.0.0.1',0)); s.listen(); pathlib.Path(" + repr(address) + ").write_text(str(s.getsockname()[1])); time.sleep(20)"
        server = self.root / "surya/fast_layout/server.py"
        server.write_text("import subprocess,sys\nsubprocess.Popen([sys.executable,'-c'," + repr(worker) + "],start_new_session=True)\n" + server.read_text())
        result = subprocess.run(self.command(), env=self.environment, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with socket.socket() as connection:
            connection.settimeout(0.5)
            self.assertNotEqual(connection.connect_ex(("127.0.0.1", int(Path(address).read_text()))), 0,
                                "standalone launcher left a detached service worker alive")

    @unittest.skipUnless(sys.platform == "linux", "Linux listener ownership")
    def test_foreign_healthy_listener_cannot_receive_page_content(self):
        import marker_service
        requests = []
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.end_headers()
            def log_message(self, *args):
                pass
        with http.server.HTTPServer(("127.0.0.1", 0), Handler) as foreign:
            thread = threading.Thread(target=foreign.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(foreign.shutdown)
            original = marker_service._free_port
            calls = 0
            def choose_port():
                nonlocal calls
                calls += 1
                return foreign.server_port if calls == 3 else original()
            self.llama.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(10)\n")
            args = marker_service.build_parser().parse_args(self.command()[2:])
            with patch.dict(os.environ, self.environment), patch.object(marker_service, "_free_port", side_effect=choose_port):
                with self.assertRaises(RuntimeError):
                    marker_service.run(args)
            self.assertFalse((self.out / "paper/paper.md").exists(), "extraction accepted a foreign service")
            foreign.shutdown()
            thread.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
