# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Run Marker fast mode with private, on-demand local CPU inference services.

Requires Marker 2.0.0 / Surya 0.22.1 and a provisioned model directory. The
registry supplies durable server/model paths; this launcher downloads nothing.
"""
import argparse
import http.client
from contextlib import ExitStack
import math
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

from engines import ArgumentParser, inherited_timeout, validate_timeout, _process_tree, _signal_processes, _kill_process_tree


def build_parser():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--llama-server", required=True, type=Path, help="recorded llama.cpp server executable")
    parser.add_argument("--models", required=True, type=Path, help="provisioned Surya model root (gguf, layout and cache)")
    parser.add_argument("--threads", type=int, default=2, help="CPU threads for layout and llama.cpp (default: 2)")
    parser.add_argument("--startup-timeout", type=float, default=120, help="seconds to wait per service (default: 120)")
    parser.add_argument("--timeout", type=float, default=inherited_timeout(), help="seconds for services and extraction (default: 3600)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="-- followed by marker_single PDF --output_dir DIR and its options")
    return parser


def _free_port():
    with socket.socket() as channel:
        channel.bind(("127.0.0.1", 0))
        return channel.getsockname()[1]


def _owns_listener(process, port):
    """Require a listening socket held by the launched service or its worker."""
    if sys.platform != "linux":
        raise RuntimeError("Marker listener ownership verification requires Linux")
    inodes = set()
    try:
        for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
            fields = line.split()
            address, encoded_port = fields[1].split(":")
            if (fields[3] == "0A" and int(encoded_port, 16) == port
                    and address in ("0100007F", "00000000")):
                inodes.add(fields[9])
        if not inodes:
            return False
        for pid in _process_tree(process.pid):
            for descriptor in Path(f"/proc/{pid}/fd").iterdir():
                try:
                    target = os.readlink(descriptor)
                except OSError:
                    continue
                if target.startswith("socket:[") and target[8:-1] in inodes:
                    return process.poll() is None
    except (OSError, ValueError, IndexError):
        return False
    return False


def _stop(process):
    descendants = _process_tree(process.pid)
    _signal_processes(descendants, signal.SIGTERM)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    _kill_process_tree(process, descendants)


def _output_directory(command):
    for index, argument in enumerate(command):
        if argument == "--output_dir" and index + 1 < len(command):
            return Path(command[index + 1])
        if argument.startswith("--output_dir="):
            return Path(argument.split("=", 1)[1])
    raise ValueError("Marker command requires --output_dir for current-run service logs")


def run(args):
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        raise ValueError("Supply -- followed by the marker_single command")
    validate_timeout(args.timeout)
    if not math.isfinite(args.startup_timeout) or args.startup_timeout <= 0:
        raise ValueError("--startup-timeout must be finite and positive")
    if args.threads < 1:
        raise ValueError("--threads must be positive")
    if not shutil.which(str(args.llama_server)):
        raise ValueError(f"llama.cpp executable is missing or not executable: {args.llama_server}")
    if not shutil.which(command[0]):
        raise ValueError(f"Marker executable is missing or not executable: {command[0]}")
    models = args.models.expanduser().absolute()
    required = [models / "gguf/surya-2.gguf", models / "gguf/surya-2-mmproj.gguf"]
    directories = [models / "layout", models / "layout/order", models / "cache/ocr_error_detection/2025_02_18"]
    for path in required:
        if not path.is_file():
            raise ValueError(f"Required local model file is missing: {path}")
    for path in directories:
        if not path.is_dir():
            raise ValueError(f"Required local model directory is missing: {path}")
    logs = _output_directory(command) / "marker-services"
    logs.mkdir(parents=True, exist_ok=True)
    environment = dict(os.environ)
    defaults = dict(OMP_NUM_THREADS=str(args.threads), MKL_NUM_THREADS=str(args.threads),
                    OPENBLAS_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false", TORCH_DEVICE="cpu",
                    CUDA_VISIBLE_DEVICES="", FAST_LAYOUT_NUM_THREADS=str(args.threads),
                    FAST_DETECTOR_DEVICE="cpu", SURYA_INFERENCE_BACKEND="llamacpp",
                    SURYA_INFERENCE_PARALLEL="1", HF_HUB_OFFLINE="1",
                    TORCH_HOME=str(models / "cache/torch"), XDG_CACHE_HOME=str(models / "cache"),
                    HF_HOME=str(models / "cache/hf"), MODEL_CACHE_DIR=str(models / "cache"))
    for name, value in defaults.items():
        environment.setdefault(name, value)
    # Explicit model arguments define these services; no existing server is attached.
    environment.update(LLAMA_CPP_BINARY=str(args.llama_server),
                       FAST_LAYOUT_MODEL_CHECKPOINT=str(models / "layout"),
                       FAST_ORDER_MODEL_CHECKPOINT=str(models / "layout/order"),
                       OCR_ERROR_MODEL_CHECKPOINT=str(directories[-1]))
    # The services and Marker itself must bypass proxies for their owned URLs.
    for name in ("no_proxy", "NO_PROXY"):
        environment[name] = ",".join(filter(None, (environment.get(name), "127.0.0.1", "localhost")))
    health = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    ports = {}
    url_names = {"layout": "FAST_LAYOUT_SERVER_URL", "ocr_error": "OCR_ERROR_SERVER_URL",
                 "llama": "SURYA_INFERENCE_URL"}
    commands = {
        "layout": [sys.executable, "-m", "surya.fast_layout.server"],
        "ocr_error": [sys.executable, "-m", "surya.ocr_error.server"],
        "llama": [str(args.llama_server), "-m", str(required[0]), "--mmproj", str(required[1]),
                  "-ngl", "0", "--no-mmproj-offload", "--parallel", "1", "--ctx-size", "16384",
                  "--alias", "datalab-to/surya-ocr-2", "--jinja", "--threads", str(args.threads),
                  "--threads-batch", str(args.threads)],
    }
    deadline = time.monotonic() + args.timeout
    services = {}
    # Keep all children in the engine's process group: its timeout kills the
    # launcher and all workers together, even when SIGKILL prevents finally.
    with ExitStack() as stack:
        for name, service_command in commands.items():
            # Pick the next port just before launch; previous services already
            # own theirs. Health alone never proves who owns the new socket.
            ports[name] = _free_port()
            environment[url_names[name]] = f"http://127.0.0.1:{ports[name]}" + ("/v1" if name == "llama" else "")
            log_path = logs / (name + ".log")
            log = stack.enter_context(log_path.open("w", encoding="utf-8"))
            process = subprocess.Popen(service_command + ["--port", str(ports[name]), "--host", "127.0.0.1"],
                                       stdout=log, stderr=subprocess.STDOUT, env=environment)
            services[name] = process
            stack.callback(_stop, process)
            startup_end = min(deadline, time.monotonic() + args.startup_timeout)
            while process.poll() is None and time.monotonic() < startup_end:
                try:
                    if _owns_listener(process, ports[name]):
                        with health.open(f"http://127.0.0.1:{ports[name]}/health", timeout=0.5) as response:
                            if response.status == 200 and _owns_listener(process, ports[name]):
                                break
                except (OSError, urllib.error.URLError, http.client.HTTPException):
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError(f"{name} service exited or timed out; inspect {log_path}")
            print(f"{name} healthy", flush=True)
        if not all(_owns_listener(process, ports[name]) for name, process in services.items()):
            raise RuntimeError("service listener ownership changed before extraction")
        extraction = subprocess.Popen(command, env=environment)
        stack.callback(_stop, extraction)
        while extraction.poll() is None:
            for name, process in services.items():
                if process.poll() is not None:
                    raise RuntimeError(f"{name} service exited during extraction; inspect {logs / (name + '.log')}")
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Marker timed out after {args.timeout} s; inspect {logs}")
            time.sleep(0.1)
        return extraction.returncode


def _interrupted(*_):
    raise KeyboardInterrupt


def main(argv=None):
    args = build_parser().parse_args(argv)
    previous = {sig: signal.signal(sig, _interrupted) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        return run(args)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"marker: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    raise SystemExit(main())
