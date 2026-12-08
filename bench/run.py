# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Run every selected engine on the difficult set and compare the outputs.

    python bench/run.py                       # --engines all, every document
    python bench/run.py --engines 1,2 --only D4
    python bench/run.py --compare-only        # re-run just the comparison on existing outputs

Reads bench/manifest.toml (the documents, by public identifier and page
range) and bench/local.toml (where the PDFs and outputs live on this
machine; copy local.toml.example). Each <outputs>/<engine>/<id>.run.json
records the outcome, timing and declared Markdown and sidecar paths. The
benchmark compares successful readings in selection order and writes the
comparison under <outputs>/compare/ and counts and timings to report.json.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import datetime as dt
import fcntl
import hashlib
import json
import os
import sys
import tomllib
from pathlib import Path, PureWindowsPath

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
from compare import compare, reference_message, render_report  # noqa: E402
from engines import load_registry, parse_selection, run_engine  # noqa: E402


def load_manifest(path: Path = HERE / "manifest.toml") -> list[dict]:
    return tomllib.loads(path.read_text(encoding="utf-8"))["documents"]


def load_local(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"{path} not found: copy bench/local.toml.example and edit it")
    d = tomllib.loads(path.read_text(encoding="utf-8"))
    return {"inputs": Path(d["inputs"]).expanduser(), "outputs": Path(d["outputs"]).expanduser()}


@contextmanager
def benchmark_lock(outputs: Path, mode: int):
    """Use the shared output directory as the Linux lock, including on read-only archives."""
    fd = os.open(outputs, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, mode)
        yield
    finally:
        os.close(fd)


def write_json(path: Path, data: dict) -> bool:
    """Publish complete JSON and indicate whether a derived page needs refreshing."""
    contents = (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    if path.is_file() and path.read_bytes() == contents:
        return False
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(contents)
    tmp.replace(path)
    return True


def recorded_file(directory: Path, value: str | None) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    # New records use paths relative to the engine directory. Older runs
    # stored paths from the launch directory or absolute Linux/Windows paths.
    directory = directory.absolute()
    path = Path(value)
    windows = PureWindowsPath(value)
    if windows.is_absolute():
        # Match the output/engine directory pair on a restored Windows tree.
        parts = windows.parts
        for index in range(len(parts) - 2, 0, -1):
            if parts[index:index + 2] == (directory.parent.name, directory.name):
                path = Path(*parts[index + 2:])
                break
        else:
            return None
    if ".." in path.parts:
        return None
    if not path.is_absolute():
        legacy = path.absolute()
        path = legacy if legacy.is_relative_to(directory) and legacy.is_file() else directory / path
    return path if path.is_relative_to(directory) and path.is_file() else None


@dataclass
class BenchmarkResult:
    markdown: Path | None = None
    sidecar: Path | None = None
    elapsed: float | None = None
    note: str = ""
    fingerprint: str = ""

    def summary(self) -> dict:
        return {"ok": self.markdown is not None, "elapsed": self.elapsed, "note": self.note}


def read_result(record: Path) -> BenchmarkResult:
    try:
        raw = record.read_bytes()
        data = json.loads(raw)
    except FileNotFoundError:
        return BenchmarkResult(note="No benchmark run record")
    except ValueError:
        return BenchmarkResult(note="Unreadable benchmark run record")
    if not isinstance(data, dict) or data.get("engine", record.parent.name) != record.parent.name:
        return BenchmarkResult(note="Invalid benchmark run record")
    result = BenchmarkResult(elapsed=data.get("elapsed"), note=data.get("note", ""))
    if data.get("ok") is True:
        result.markdown = recorded_file(record.parent, data.get("md_path"))
        if result.markdown is None:
            result.note = "Recorded Markdown is missing"
        else:
            result.fingerprint = hashlib.sha256(raw).hexdigest()
            result.sidecar = recorded_file(record.parent, data.get("sidecar_path"))
    elif not result.note:
        result.note = "No successful engine result"
    return result


def discard_comparison(outputs: Path, stem: str):
    for extension in ("md", "json"):
        (outputs / "compare" / f"{stem}.compare.{extension}").unlink(missing_ok=True)
    (outputs / "review" / f"{stem}.html").unlink(missing_ok=True)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engines", default="all", help="selection: 0, 1,3, keys, all (default all)")
    ap.add_argument("--only", help="document id prefix (e.g. D4)")
    ap.add_argument("--timeout", type=float, default=3600, help="seconds per engine per document (default 3600)")
    ap.add_argument("--compare-only", action="store_true", help="compare saved readings from successful run records")
    ap.add_argument("--force", action="store_true", help="run engines again even when a successful reading exists")
    ap.add_argument("--local", type=Path, default=HERE / "local.toml", help="local paths file")
    ap.add_argument("--registry", type=Path, help="override the configured engine registry")
    ap.add_argument("--report", type=Path, help="optional additional report copy (default: <outputs>/report.json)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    local = load_local(args.local)
    reg = load_registry(args.registry)
    try:
        engines = parse_selection(args.engines, reg)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    docs = [d for d in load_manifest() if not args.only or d["id"].startswith(args.only)]
    if not docs:
        print("error: no document matches --only", file=sys.stderr)
        return 1
    outputs = local["outputs"]
    outputs.mkdir(parents=True, exist_ok=True)
    with benchmark_lock(outputs, fcntl.LOCK_EX):
        return run_benchmark(args, local, reg, docs, engines)


def run_benchmark(args, local, reg, docs, engines) -> int:
    outputs = local["outputs"].resolve()
    (outputs / "compare").mkdir(exist_ok=True)
    failed = not engines
    print(f"engines: {', '.join(f'{e.id}={e.key}' for e in engines)}; documents: {len(docs)}")
    report = {"generated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
              "engines": [e.key for e in engines], "documents": {}}
    for d in docs:
        pdf = local["inputs"] / f"{d['id']}.pdf"
        if not pdf.is_file():
            discard_comparison(outputs, d["id"])
            failed = True
            print(f"{d['id']}: PDF missing at {pdf}")
            report["documents"][d["id"]] = {"error": "pdf missing"}
            continue
        entry = {"title": d["title"], "kind": d["kind"], "engines": {}}
        mds, fingerprints, sidecar = {}, {}, None
        for e in engines:
            edir = outputs / e.key
            edir.mkdir(parents=True, exist_ok=True)
            run_json = edir / f"{d['id']}.run.json"
            result = read_result(run_json)
            if not args.compare_only and (args.force or result.markdown is None):
                discard_comparison(outputs, d["id"])
                write_json(run_json, {"engine": e.key, "ok": False, "note": "Engine run has not finished"})
                print(f"{d['id']}: [{e.id}] {e.key} ...", end=" ", flush=True)
                r = run_engine(e, pdf.resolve(), edir, reg, args.timeout, log_path=edir / f"{d['id']}.{e.key}.log")
                data = r.as_dict()
                for field, path in (("md_path", r.md_path), ("sidecar_path", r.sidecar_path)):
                    if path is not None:
                        data[field] = os.path.relpath(path, edir)
                write_json(run_json, data)
                result = read_result(run_json)
                print(("ok" if result.markdown else "FAILED") + f" in {r.elapsed:.0f}s"
                      + (f" ({result.note})" if result.note else ""))
            entry["engines"][e.key] = result.summary()
            if result.markdown is None:
                failed = True
                if args.compare_only:
                    print(f"{d['id']}: {e.key}: {result.note}")
                continue
            fingerprints[e.key] = result.fingerprint
            mds[e.key] = result.markdown.read_text(encoding="utf-8")
            if len(mds) == 1 and e.key == "mineru" and result.sidecar:
                sidecar = json.loads(result.sidecar.read_text(encoding="utf-8"))
        if len(mds) >= 2:
            ref = next(iter(mds))
            skip = {e.key: {"display"} for e in engines if not e.formulas}
            rep = compare(mds, ref, sidecar if ref == "mineru" else None, skip)
            (outputs / "compare" / f"{d['id']}.compare.md").write_text(render_report(rep, d["title"]), encoding="utf-8", newline="\n")
            compare_json = outputs / "compare" / f"{d['id']}.compare.json"
            changed = write_json(compare_json, {**rep.as_dict(), "benchmark_records": fingerprints})
            if changed:
                (outputs / "review" / f"{d['id']}.html").unlink(missing_ok=True)
            entry["reference"] = ref
            entry["compare"] = rep.counts
            if rep.reference_candidates is not None:
                entry.update(status="reference_required", reference_candidates=rep.reference_candidates)
                print(f"{d['id']}: {reference_message(ref, rep.reference_candidates)}")
            else:
                print(f"{d['id']}: compare ref={ref} {rep.counts}")
        else:
            discard_comparison(outputs, d["id"])
            entry["compare"] = None
            print(f"{d['id']}: {len(mds)} engine output(s), nothing to compare")
        report["documents"][d["id"]] = entry
    if args.report:
        write_json(args.report, report)
    write_json(outputs / "report.json", report)
    print(f"report -> {args.report or outputs / 'report.json'}")
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
