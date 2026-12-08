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
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REGISTRY = ROOT / "engines.toml"


def registry_path(path: Path | None = None) -> Path:
    """Resolve the CLI override, environment override, user registry or shipped registry."""
    override = path if path is not None else os.environ.get("PDFEXTRACT_REGISTRY")
    if override:
        return Path(override).expanduser()
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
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
    engines = []
    for i, e in enumerate(data.get("engines", []), 1):
        engines.append(Engine(
            id=i, key=e["key"], name=e.get("name", e["key"]), env=e["env"],
            command=list(e["command"]), output=e["output"], probe=list(e.get("probe", [])),
            sidecar=e.get("sidecar"), default=bool(e.get("default", False)),
            requires=list(e.get("requires", [])), ocr=bool(e.get("ocr", False)),
            formulas=bool(e.get("formulas", True)),
            gpu_gb=float(e.get("gpu_gb", 0)), gpu_optional_gb=float(e.get("gpu_optional_gb", 0)),
            licence=e.get("licence", ""), notes=e.get("notes", ""), benchmark=dict(e.get("benchmark", {})),
            environment={k: str(v) for k, v in e.get("environment", {}).items()}))
    if not engines:
        raise ValueError(f"{path}: no [[engines]] entries")
    if sum(1 for e in engines if e.default) != 1:
        raise ValueError(f"{path}: exactly one engine must have default = true")
    # [python] table: env name -> interpreter, for envs that are not under conda_root
    override = {k: os.path.expanduser(v) for k, v in data.get("python", {}).items()}
    override.update(python_override or {})
    return Registry(engines, dict(data.get("paths", {})), override)


def render_template(template: str, values: dict) -> str:
    out = template
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v))
    return out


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


def availability(engine: Engine, reg: Registry) -> tuple[bool, str]:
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
    if engine.probe:
        if engine.key not in reg._probe_cache:
            values = _values(engine, reg)
            cmd = [render_template(c, values) for c in engine.probe]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=120,
                                      env=_engine_environment(engine, values))
                reg._probe_cache[engine.key] = (proc.returncode == 0, (proc.stderr or "").strip().splitlines()[-1:] or [""])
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


def _run_command(cmd: list[str], log, env: dict, timeout: float | None) -> int:
    if timeout is None or sys.platform != "linux":
        return subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, timeout=timeout).returncode
    # Place the launcher and its backend workers in their own process group.
    # Keep the launcher as our child until the whole group has been signalled.
    with subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True) as proc:
        try:
            return proc.wait(timeout=timeout)
        except BaseException:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise


def run_engine(engine: Engine, pdf: Path, out_dir: Path, reg: Registry, timeout: float | None = None,
               log_path: Path | None = None) -> RunResult:
    """Run one engine on one PDF; the engine's Markdown ends at its `output`
    template path. stdout/stderr go to log_path (default <out>/<stem>.<key>.log)."""
    ok, why = availability(engine, reg)
    if not ok:
        return RunResult(engine.key, False, 0.0, None, f"unavailable: {why}")
    pdf, out_dir = Path(pdf), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vals = _values(engine, reg, pdf, out_dir)
    cmd = [render_template(c, vals) for c in engine.command]
    md_path = Path(render_template(engine.output, vals))
    sidecar = Path(render_template(engine.sidecar, vals)) if engine.sidecar else None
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
    if rc == 0 and md_path.is_file():
        if _file_version(md_path) == previous_md:
            return RunResult(engine.key, False, elapsed, None, "existing Markdown was not updated", None, cmd, tail)
        with md_path.open(encoding="utf-8") as markdown:
            if not any(line.strip() for line in markdown):
                return RunResult(engine.key, False, elapsed, md_path, "empty Markdown", None, cmd, tail)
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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", type=Path, help="override the configured engine registry")
    ap.add_argument("--select", help="resolve a selection (0, 1,3, keys, all) and print it")
    ap.add_argument("--run", help="run these engines (selection syntax) on --pdf into --out")
    ap.add_argument("--pdf", type=Path)
    ap.add_argument("--out", type=Path, default=Path("extracted"))
    ap.add_argument("--timeout", type=float, help="seconds per engine run")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    reg = load_registry(args.registry)
    if args.run:
        if not args.pdf:
            print("error: --run needs --pdf", file=sys.stderr)
            return 1
        results = []
        for e in parse_selection(args.run, reg):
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
