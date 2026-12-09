# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Engine registry: which extractors exist, which can run here, how to run
one. The registry is `engines.toml` at the repository root (data, not code;
docs/DESIGN.md 2.7).

    python tools/engines.py                   # list engines with availability
    python tools/engines.py --select all      # what "all" resolves to here
    python tools/engines.py --run 1,3 --pdf paper.pdf --out results/

Selection syntax (the `--engines` flag of pipeline/extract.py uses it):
    0 or empty  the default engine
    1,3         by position in engines.toml (1-based)
    mineru,quick  by key
    all         every engine that is available on this machine

Placeholders in command templates: {python} (the interpreter of the engine's
conda env), {root}, {pdf}, {out}, {stem}, and every key of [paths].
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import tomllib
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "engines.toml"
DEFAULT_TIMEOUT = 3600.0


def inherited_timeout():
    """A managed adapter inherits the selected limit, including custom registries."""
    return validate_timeout(float(os.environ.get("_PDFEXTRACT_TIMEOUT_SECONDS", DEFAULT_TIMEOUT)))


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def validate_timeout(value):
    value = DEFAULT_TIMEOUT if value is None else value
    if not math.isfinite(value) or value <= 0:
        raise ValueError("--timeout must be a finite positive number of seconds")
    return value


def registry_path(path: Path | None = None) -> Path:
    """Resolve the CLI override, environment override, user registry or shipped registry."""
    override = path if path is not None else os.environ.get("PDFEXTRACT_REGISTRY")
    if override:
        return Path(override).expanduser()
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not config_home.is_absolute():
        config_home = Path.home() / ".config"
    local = config_home / "pdfextractor" / "engines.toml"
    return local if os.path.lexists(local) else DEFAULT_REGISTRY


@dataclass
class Engine:
    id: int
    key: str
    name: str
    env: str
    command: list[str]
    output: str
    probe: list[str] = field(default_factory=list)
    sidecar: str | None = None
    default: bool = False
    requires: list[str] = field(default_factory=list)
    ocr: bool = False
    formulas: bool = True        # produces LaTeX for display formulas (False: skipped at those spots)
    gpu_gb: float = 0.0
    gpu_optional_gb: float = 0.0
    licence: str = ""
    notes: str = ""
    benchmark: dict = field(default_factory=dict)
    environment: dict = field(default_factory=dict)   # extra environment variables for the run
    identity_environment: list[str] = field(default_factory=list)


@dataclass
class Registry:
    engines: list[Engine]
    paths: dict
    python_override: dict = field(default_factory=dict)
    _probe_cache: dict = field(default_factory=dict)

    def get(self, ref) -> Engine | None:
        if isinstance(ref, int) or (isinstance(ref, str) and ref.strip().isdigit()):
            n = int(ref)
            return next((e for e in self.engines if e.id == n), None)
        return next((e for e in self.engines if e.key == str(ref).strip()), None)

    @property
    def default(self) -> Engine:
        return next((e for e in self.engines if e.default), self.engines[0])

    def env_python(self, env: str) -> Path:
        if env in self.python_override:
            return Path(self.python_override[env])
        conda_root = Path(os.path.expanduser(self.paths.get("conda_root", "~/miniconda3")))
        base = conda_root / "envs" / env
        return base / ("python.exe" if os.name == "nt" else "bin/python")


def load_registry(path: Path | None = None, python_override: dict | None = None) -> Registry:
    path = registry_path(path)
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    for table in ("paths", "python"):
        if not isinstance(data.get(table, {}), dict) or any(
                not isinstance(value, str) for value in data.get(table, {}).values()):
            raise ValueError(f"{path}: [{table}] must contain string values")
    if not isinstance(data.get("engines", []), list):
        raise ValueError(f"{path}: engines must use [[engines]] entries")
    engines = []
    keys = set()
    for i, e in enumerate(data.get("engines", []), 1):
        label = f"{path}: engine {i}"
        if not isinstance(e, dict):
            raise ValueError(f"{label} must be a table")
        for name in ("key", "env", "output"):
            if not isinstance(e.get(name), str) or not e[name].strip():
                raise ValueError(f"{label}: {name} must be a nonempty string")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", e["key"]) or e["key"].lower() == "all":
            raise ValueError(f"{label}: invalid engine key {e['key']!r}")
        if e["key"] in keys:
            raise ValueError(f"{label}: duplicate engine key {e['key']!r}")
        keys.add(e["key"])
        for name in ("command", "probe", "requires", "identity_environment"):
            value = e.get(name, [])
            if (not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value)
                    or (name == "command" and not value)):
                raise ValueError(f"{label}: {name} must be an array of nonempty strings")
        if any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name)
               for name in e.get("identity_environment", [])):
            raise ValueError(f"{label}: identity_environment must contain environment variable names")
        for name in ("default", "ocr", "formulas"):
            if name in e and type(e[name]) is not bool:
                raise ValueError(f"{label}: {name} must be a boolean")
        for name in ("name", "licence", "notes", "sidecar"):
            if name in e and not isinstance(e[name], str):
                raise ValueError(f"{label}: {name} must be a string")
        for name in ("gpu_gb", "gpu_optional_gb"):
            value = e.get(name, 0)
            if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{label}: {name} must be a finite nonnegative number")
        if not isinstance(e.get("benchmark", {}), dict):
            raise ValueError(f"{label}: benchmark must be a table")
        environment = e.get("environment", {})
        if not isinstance(environment, dict) or any(
                not key or "=" in key or "\0" in key or type(value) not in (str, int, float, bool)
                or "\0" in str(value) for key, value in environment.items()):
            raise ValueError(f"{label}: environment must contain scalar environment values")
        engines.append(Engine(
            id=i, key=e["key"], name=e.get("name", e["key"]), env=e["env"],
            command=list(e["command"]), output=e["output"], probe=list(e.get("probe", [])),
            sidecar=e.get("sidecar"), default=bool(e.get("default", False)),
            requires=list(e.get("requires", [])), ocr=bool(e.get("ocr", False)),
            formulas=bool(e.get("formulas", True)),
            gpu_gb=float(e.get("gpu_gb", 0)), gpu_optional_gb=float(e.get("gpu_optional_gb", 0)),
            licence=e.get("licence", ""), notes=e.get("notes", ""), benchmark=dict(e.get("benchmark", {})),
            environment={k: str(v) for k, v in e.get("environment", {}).items()},
            identity_environment=list(e.get("identity_environment", []))))
    if not engines:
        raise ValueError(f"{path}: no [[engines]] entries")
    if sum(1 for e in engines if e.default) != 1:
        raise ValueError(f"{path}: exactly one engine must have default = true")
    # [python] table: env name -> interpreter, for envs that are not under conda_root
    override = {k: os.path.expanduser(v) for k, v in data.get("python", {}).items()}
    override.update(python_override or {})
    return Registry(engines, dict(data.get("paths", {})), override)


def render_template(template: str, values: dict) -> str:
    return re.sub(r"\{([^{}]+)\}", lambda match: str(values.get(match[1], match[0])), template)


def has_markdown_content(text: str) -> bool:
    """Comments alone are extraction metadata, rather than a usable reading."""
    return bool(re.sub(r"<!--.*?-->", "", text, flags=re.S).strip())


def _values(engine: Engine, reg: Registry, pdf: Path | None = None, out: Path | None = None) -> dict:
    vals = {k: (os.path.expanduser(v) if isinstance(v, str) else v) for k, v in reg.paths.items()}
    python = reg.env_python(engine.env)
    vals.update({"python": str(python), "python_bin": str(python.parent), "root": str(ROOT)})
    if pdf is not None:
        vals.update({"pdf": str(pdf), "stem": Path(pdf).stem})
    if out is not None:
        vals["out"] = str(out)
    return vals


def _engine_environment(engine: Engine, values: dict) -> dict:
    configured = {key: render_template(value, values) for key, value in engine.environment.items()}
    path = values["python_bin"] + os.pathsep + os.environ.get("PATH", os.defpath)
    return {**os.environ, "PATH": path, "PYTHONIOENCODING": "utf-8", **configured}


def engine_definition(engine):
    """Persist a registry definition without copying configured credentials."""
    definition = asdict(engine)
    definition["environment"] = {key: hashlib.sha256(value.encode()).hexdigest()
                                 for key, value in engine.environment.items()}
    return definition


def effective_configuration(environment: dict, configured_values=(), extra_names=()) -> dict:
    """Identify inherited settings and config bytes used by an engine.

    Environment values are hashed so credentials in a vendor-prefixed setting
    are never copied into saved provenance. Model directories are not traversed.
    """
    prefixes = ("MINERU_", "CUDA_", "HF_", "HUGGINGFACE_", "TORCH_", "DOCLING_",
                "SURYA_", "MARKER_", "LLAMA_", "OMP_", "MKL_", "OPENBLAS_", "TOKENIZERS_",
                "FAST_LAYOUT_", "FAST_ORDER_", "OCR_ERROR_", "DETECTOR_", "NUMEXPR_",
                "TRANSFORMERS_", "MODELSCOPE_", "NVIDIA_", "PYTORCH_", "LD_", "LC_",
                "OPENAI_", "ANTHROPIC_", "AZURE_", "API_", "GOOGLE_", "GEMINI_")
    names = set(extra_names) | {"HOME", "PATH", "PYTHONPATH", "PYTHONHOME", "CONDA_PREFIX",
                                "VIRTUAL_ENV", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "MODEL_CACHE_DIR",
                                "LANG", "LANGUAGE", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
                                "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"}
    names.update(name for name in environment if name.startswith(prefixes))
    selected = {name: environment.get(name) for name in sorted(names)}
    candidates = [*configured_values, *selected.values()]
    home = environment.get("HOME") or str(Path.home())
    mineru_config_value = environment.get("MINERU_TOOLS_CONFIG_JSON") or "mineru.json"
    mineru_config = Path(home) / mineru_config_value[2:] if mineru_config_value.startswith("~/") else Path(mineru_config_value)
    if not mineru_config.is_absolute():
        mineru_config = Path(home) / mineru_config
    candidates.append(str(mineru_config))
    files = {}
    for value in candidates:
        if not isinstance(value, str) or not value or "\0" in value:
            continue
        path = Path(home) / value[2:] if value.startswith("~/") else Path(value).expanduser()
        try:
            if path.is_file():
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        digest.update(chunk)
                files[str(path)] = digest.hexdigest()
        except (OSError, ValueError):
            files["unreadable:" + hashlib.sha256(str(path).encode()).hexdigest()] = None
    return {"environment": {name: hashlib.sha256(value.encode()).hexdigest() if value is not None else None
                            for name, value in selected.items()}, "configuration_files": files}


def registered_environment_report(engine, registry):
    """Best-effort package metadata from the selected engine's interpreter."""
    report = {"engine": engine.key, "interpreter": str(registry.env_python(engine.env)),
              "python": None, "packages": {}}
    code = ("import importlib.metadata as m,json,platform; packages={}; "
            "names=('mineru','pymupdf4llm','pymupdf','docling','marker-pdf','surya-ocr','torch','numpy'); "
            "installed={d.metadata.get('Name','').lower().replace('_','-'):d.version for d in m.distributions()}; "
            "print(json.dumps({'python':platform.python_version(),'packages':"
            "{name:installed[name] for name in names if name in installed}}))")
    try:
        with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
            rc = _run_command([report["interpreter"], "-c", code], log,
                              _engine_environment(engine, _values(engine, registry)), 10)
            log.seek(0)
            if rc:
                raise ValueError(f"metadata command exited {rc}")
            payload = json.loads(log.read())
            if not isinstance(payload, dict):
                raise ValueError("invalid runtime metadata")
            report.update(payload)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report["note"] = f"runtime metadata unavailable: {exc}"
    return report


def availability(engine: Engine, reg: Registry, timeout=120) -> tuple[bool, str]:
    """Can this engine run here? Returns (ok, reason)."""
    py = reg.env_python(engine.env)
    if not py.exists():
        return False, f"environment '{engine.env}' not found ({py})"
    for key in engine.requires:
        val = reg.paths.get(key, "")
        if not val:
            return False, f"[paths].{key} is empty (not recorded)"
        if not Path(os.path.expanduser(val)).exists():
            return False, f"[paths].{key} = {val} does not exist"
    values = _values(engine, reg)
    environment = _engine_environment(engine, values)
    executable = render_template(engine.command[0], values)
    if not shutil.which(executable, path=environment["PATH"]):
        return False, f"command executable not found or not executable: {executable}"
    for argument in engine.command[1:]:
        # Inputs and outputs do not exist at availability time. Static launcher
        # and installed entry-point paths must exist before claiming availability.
        if argument.startswith(("{root}/", "{python_bin}/")) and not any(
                placeholder in argument for placeholder in ("{pdf}", "{out}", "{stem}")):
            path = Path(render_template(argument, values))
            if not path.is_file():
                return False, f"command path is missing: {path}"
            if argument.startswith("{python_bin}/") and not os.access(path, os.X_OK):
                return False, f"command executable is not executable: {path}"
    if engine.probe:
        if engine.key not in reg._probe_cache:
            cmd = [render_template(c, values) for c in engine.probe]
            try:
                with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
                    rc = _run_command(cmd, log, environment, validate_timeout(timeout))
                    log.seek(0)
                    tail = log.read().strip().splitlines()[-1:] or [""]
                reg._probe_cache[engine.key] = (rc == 0, tail)
            except (OSError, subprocess.TimeoutExpired) as e:
                reg._probe_cache[engine.key] = (False, [str(e)])
        ok, tail = reg._probe_cache[engine.key]
        if not ok:
            return False, f"probe failed in '{engine.env}': {tail[0]}"
    return True, "ok"


def parse_selection(spec: str | None, reg: Registry) -> list[Engine]:
    spec = (spec or "").strip()
    if spec in ("", "0"):
        return [reg.default]
    if spec.lower() == "all":
        return [e for e in reg.engines if availability(e, reg)[0]]
    chosen: list[Engine] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part == "0":
            e = reg.default
        else:
            e = reg.get(part)
        if e is None:
            valid = ", ".join(f"{x.id}={x.key}" for x in reg.engines)
            raise ValueError(f"unknown engine '{part}' (valid: 0=default, all, {valid})")
        if e not in chosen:
            chosen.append(e)
    return chosen or [reg.default]


@dataclass
class RunResult:
    engine: str
    ok: bool
    elapsed: float
    md_path: Path | None
    note: str = ""
    sidecar_path: Path | None = None
    command: list[str] = field(default_factory=list)
    log_tail: str = ""

    def as_dict(self) -> dict:
        return {"engine": self.engine, "ok": self.ok, "elapsed": round(self.elapsed, 2),
                "md_path": str(self.md_path) if self.md_path else None,
                "sidecar_path": str(self.sidecar_path) if self.sidecar_path else None,
                "note": self.note, "command": self.command, "log_tail": self.log_tail}


def _file_version(path: Path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _process_tree(pid):
    """Snapshot Linux descendants, including children with independent sessions.

    Start times protect a later cleanup from a PID that has been reused.
    """
    found = {}
    pending = [pid]
    while pending:
        current = pending.pop()
        try:
            status = Path(f"/proc/{current}/stat").read_text().rsplit(")", 1)[1].split()
            found[current] = status[19]
            for thread in Path(f"/proc/{current}/task").iterdir():
                pending.extend(int(child) for child in (thread / "children").read_text().split()
                               if int(child) not in found)
        except (OSError, ValueError, IndexError):
            continue
    return found


def _signal_processes(processes, signum):
    for pid, started in reversed(list(processes.items())):
        try:
            current = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
            if current == started:
                os.kill(pid, signum)
        except (OSError, ValueError, IndexError):
            pass


def _kill_process_tree(proc, observed=None):
    # Freeze the launcher before collecting descendants so it cannot fork
    # another worker between the snapshot and termination. Retain descendants
    # observed before graceful termination even if their parent exited first.
    descendants = dict(observed or _process_tree(proc.pid))
    if proc.pid in descendants:
        _signal_processes({proc.pid: descendants[proc.pid]}, signal.SIGSTOP)
    descendants.update(_process_tree(proc.pid))
    _signal_processes(descendants, signal.SIGKILL)
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    proc.wait()


def _run_command(cmd: list[str], log, env: dict, timeout: float | None) -> int:
    if timeout is None or sys.platform != "linux":
        return subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=timeout).returncode
    # Every nested attempt owns a separate session. Killing a nested timeout
    # must leave its adapter alive to report the failure and perform retries.
    inherited_fd = env.get("_PDFEXTRACT_ATTEMPT_FD")
    if inherited_fd:
        try:
            os.write(int(inherited_fd), b"attempt\n")
        except (OSError, ValueError):
            pass
    reader, writer = os.pipe()
    environment = {**env, "_PDFEXTRACT_TIMEOUT_SECONDS": str(timeout),
                   "_PDFEXTRACT_ATTEMPT_FD": str(writer)}
    try:
        with subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=environment,
                              start_new_session=True, pass_fds=(writer,)) as proc:
            os.close(writer)
            writer = None
            deadline = time.monotonic() + timeout
            try:
                while proc.poll() is None:
                    if select.select([reader], [], [], 0)[0]:
                        messages = os.read(reader, 4096)
                        if messages:
                            # A nested built-in attempt gets a fresh budget;
                            # allow its bounded cleanup and result publication.
                            deadline = time.monotonic() + timeout + 1
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(cmd, timeout)
                    try:
                        return proc.wait(timeout=min(remaining, 0.05))
                    except subprocess.TimeoutExpired:
                        continue
                return proc.returncode
            except BaseException:
                _kill_process_tree(proc)
                raise
    finally:
        os.close(reader)
        if writer is not None:
            os.close(writer)


def run_engine(engine: Engine, pdf: Path, out_dir: Path, reg: Registry, timeout: float | None = DEFAULT_TIMEOUT,
               log_path: Path | None = None) -> RunResult:
    """Keep an engine-local filesystem/configuration failure inside its attempt."""
    timeout = validate_timeout(timeout)
    started = time.time()
    try:
        return _run_engine(engine, pdf, out_dir, reg, timeout, log_path)
    except (OSError, ValueError, RuntimeError) as exc:
        return RunResult(engine.key, False, time.time() - started, None,
                         f"engine attempt failed: {type(exc).__name__}: {exc}")


def _run_engine(engine: Engine, pdf: Path, out_dir: Path, reg: Registry, timeout: float,
                log_path: Path | None) -> RunResult:
    """Run one engine on one PDF; the engine's Markdown ends at its `output`
    template path. stdout/stderr go to log_path (default <out>/<stem>.<key>.log)."""
    timeout = validate_timeout(timeout)
    ok, why = availability(engine, reg, timeout=min(timeout, 120))
    if not ok:
        return RunResult(engine.key, False, 0.0, None, f"unavailable: {why}")
    pdf, out_dir = Path(pdf), Path(out_dir)
    vals = _values(engine, reg, pdf, out_dir)
    cmd = [render_template(c, vals) for c in engine.command]
    md_path = Path(render_template(engine.output, vals))
    sidecar = Path(render_template(engine.sidecar, vals)) if engine.sidecar else None
    for artifact in (md_path, sidecar):
        if artifact is not None and not artifact.resolve().is_relative_to(out_dir.resolve()):
            return RunResult(engine.key, False, 0.0, None, f"output outside engine directory: {artifact}")
    out_dir.mkdir(parents=True, exist_ok=True)
    # The low-level CLI and bench callers can reuse an engine directory.
    previous_md = _file_version(md_path)
    previous_sidecar = _file_version(sidecar) if sidecar else None
    log_path = log_path or out_dir / f"{pdf.stem}.{engine.key}.log"
    t0 = time.time()
    note = ""
    try:
        with open(log_path, "w", encoding="utf-8", errors="replace") as log:
            rc = _run_command(cmd, log, _engine_environment(engine, vals), timeout)
    except subprocess.TimeoutExpired:
        rc, note = -1, f"timeout after {timeout} s"
    except OSError as e:
        rc, note = -2, str(e)
    elapsed = time.time() - t0
    tail = ""
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        tail = "\n".join(lines[-5:])
    for artifact in (md_path, sidecar):
        if artifact is not None and not artifact.resolve().is_relative_to(out_dir.resolve()):
            return RunResult(engine.key, False, elapsed, None,
                             f"output outside engine directory: {artifact}", None, cmd, tail)
    if rc == 0 and md_path.is_file():
        if _file_version(md_path) == previous_md:
            return RunResult(engine.key, False, elapsed, None, "existing Markdown was not updated", None, cmd, tail)
        try:
            text = md_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            return RunResult(engine.key, False, elapsed, md_path, f"unreadable Markdown: {exc}", None, cmd, tail)
        if not has_markdown_content(text):
            return RunResult(engine.key, False, elapsed, md_path, "empty or comment-only Markdown", None, cmd, tail)
        fresh_sidecar = None
        if sidecar and sidecar.is_file() and _file_version(sidecar) != previous_sidecar:
            fresh_sidecar = sidecar
        return RunResult(engine.key, True, elapsed, md_path, note, fresh_sidecar, cmd, tail)
    if not note:
        note = f"exit {rc}" + ("" if md_path.exists() else f", no output at {md_path}")
        if rc and tail:
            note += f": {tail.splitlines()[-1][:240]}"
    partial = md_path if md_path.is_file() and _file_version(md_path) != previous_md else None
    return RunResult(engine.key, False, elapsed, partial, note, None, cmd, tail)


def describe(reg: Registry) -> str:
    lines = []
    for e in reg.engines:
        ok, why = availability(e, reg)
        flag = "default" if e.default else ""
        lines.append(f"{e.id}  {e.key:8} {'available' if ok else 'unavailable':11} {flag:8} "
                     f"ocr={'yes' if e.ocr else 'no ':3} gpu={e.gpu_gb:g}GB  {e.name}"
                     + ("" if ok else f"\n      -> {why}"))
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", type=Path, help="override the configured engine registry")
    ap.add_argument("--select", help="resolve a selection (0, 1,3, keys, all) and print it")
    ap.add_argument("--run", help="run these engines (selection syntax) on --pdf into --out")
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--out", type=Path, default=Path("extracted"))
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per engine run (default: 3600)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        validate_timeout(args.timeout)
        reg = load_registry(args.registry)
        selection = parse_selection(args.run, reg) if args.run else None
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    if args.run:
        if not args.pdf:
            print("error: --run needs --pdf", file=sys.stderr)
            return 1
        results = []
        for e in selection:
            print(f"[{e.id}] {e.key} ...", end=" ", flush=True)
            r = run_engine(e, args.pdf, args.out / e.key, reg, args.timeout)
            print(("ok" if r.ok else "FAILED") + f" in {r.elapsed:.0f}s" + (f" ({r.note})" if r.note else ""))
            results.append(r.as_dict())
        print(json.dumps(results, indent=1))
        return 0 if all(r["ok"] for r in results) else 2
    if args.select is not None:
        try:
            print(", ".join(f"{e.id}={e.key}" for e in parse_selection(args.select, reg)))
        except ValueError as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        return 0
    print(describe(reg))
    if shutil.which("nvidia-smi") is None:
        print("(no nvidia-smi on PATH: GPU-only engines cannot run here)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
