# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Run the extractor over the fixture PDFs and score every result.

    python tests/fixtures/run_fixtures.py                 # extract (MinerU) + score
    python tests/fixtures/run_fixtures.py --score-only    # score saved drafts from --source
    python tests/fixtures/run_fixtures.py --refresh-golden  # verify the whole selection before publishing
    python tests/fixtures/run_fixtures.py --only F03      # subset by id prefix

Writes tests/fixtures/report.json (per fixture metrics) and prints a table.
`golden/` holds the committed Markdown this machine produced, dated in
report.json, so the suite can score without an extractor installed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from run_storage import unique_stamp  # noqa: E402
from score import score  # noqa: E402

PDF, TRUTH, OUT, GOLDEN = HERE / "pdf", HERE / "truth", HERE / "out", HERE / "golden"
GOLDEN_RAW = HERE / "golden_raw"
REPORT = HERE / "report.json"
COLUMNS = ["text_word_sim", "headings", "accents", "furniture_leaks", "formula_sim",
           "formula_exact", "table_cells", "table_shape", "images"]


def extractor_versions() -> dict:
    v = {"python": platform.python_version(), "platform": platform.platform()}
    try:
        import importlib.metadata as m
        for pkg in ("mineru", "pymupdf4llm", "torch"):
            try:
                v[pkg] = m.version(pkg)
            except m.PackageNotFoundError:
                v[pkg] = None
    except Exception:  # pragma: no cover
        pass
    try:
        import torch
        v["cuda"] = bool(torch.cuda.is_available())
    except Exception:
        v["cuda"] = None
    return v


def extract_fixture(pdf: Path, log_dir: Path) -> Path:
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    runs = OUT / "documents" / digest / "runs"
    before = set(runs.glob("*"))
    print(f"extracting {pdf.name} ...", flush=True)
    proc = subprocess.run([sys.executable, str(ROOT / "pipeline" / "extract.py"), str(pdf),
                           "--out", str(OUT), "--log-dir", str(log_dir), "--keep-raw"],
                          capture_output=True, text=True, errors="replace")
    if proc.returncode:
        detail = (proc.stderr.strip() or proc.stdout.strip())[-400:]
        raise ValueError(f"extractor exited {proc.returncode}. {detail}")

    # The hash identifies the PDF and the private audit directory identifies our
    # invocation. Flat shortcuts may still point to an earlier successful run.
    matches = []
    for directory in set(runs.glob("*")) - before:
        record = directory / "run.json"
        if not record.is_file():
            continue
        data = json.loads(record.read_bytes())
        audit = (directory / data["audit_log"]).resolve()
        if audit.parent == log_dir.resolve() and audit.is_file():
            matches.append((directory, data))
    if len(matches) != 1:
        raise ValueError(f"expected one new run for this invocation, found {len(matches)}")
    directory, data = matches[0]
    if (data.get("status") != "succeeded" or data.get("engine") != "mineru"
            or data.get("sha256") != digest or data.get("run_id") != directory.name
            or data.get("source") != str(pdf) or data.get("markdown") != pdf.stem + ".md"):
        raise ValueError("new run record does not confirm a successful MinerU extraction of this PDF")
    return directory


def run_bytes(directory: Path, name: str) -> bytes:
    path = directory / name
    if not path.resolve().is_relative_to(directory):
        raise ValueError(f"{name} points outside the new run")
    return path.read_bytes()


def block_file(directory: Path, name: str) -> tuple[bytes, list]:
    contents = run_bytes(directory, name)
    blocks = json.loads(contents)
    if not isinstance(blocks, list) or not blocks or not all(isinstance(b, dict) for b in blocks):
        raise ValueError(f"{name} must contain a nonempty block list")
    return contents, blocks


def refresh_artifacts(directory: Path, stem: str) -> dict[Path, bytes]:
    directory = directory.resolve()
    files = {}
    for destination, suffix in ((GOLDEN, ".md"), (GOLDEN_RAW, ".raw.md")):
        contents = run_bytes(directory, stem + suffix)
        if not contents.decode("utf-8").strip():
            raise ValueError(f"{stem}{suffix} is empty")
        files[destination / (stem + ".md")] = contents

    name = stem + ".blocks.json"
    delivered, blocks = block_file(directory, name)
    raw_name = stem + ".raw.blocks.json"
    # collect_mineru_output copies the native block file verbatim unless it
    # replaces an images/ prefix with the delivered asset directory.
    rewritten = any(Path(b.get("img_path") or "").parts[:1] == (stem + "_assets",) for b in blocks)
    if rewritten or os.path.lexists(directory / raw_name):
        raw, _ = block_file(directory, raw_name)
    else:
        raw = delivered
    files[GOLDEN / name] = delivered
    files[GOLDEN_RAW / name] = raw
    return files


# A multi-file rename is unavailable. Keep the old files until the report and
# every selected baseline are installed. The directory lock serializes recovery.
PENDING = HERE / ".fixture-refresh-pending"


def restore_publication():
    if not PENDING.exists():
        return
    manifest = PENDING / "manifest.json"
    if manifest.is_file():
        for name, existed in json.loads(manifest.read_bytes()):
            if (PENDING / "new" / name).exists():
                continue  # This staged file never replaced its destination.
            target = HERE / name
            if existed:
                # Retain the backup so an interrupted rollback can itself be retried.
                shutil.copy2(PENDING / "old" / name, PENDING / "restore")
                (PENDING / "restore").replace(target)
            else:
                target.unlink(missing_ok=True)
        manifest.unlink()
    shutil.rmtree(PENDING)


def publish(files: dict[Path, bytes]):
    PENDING.mkdir(mode=0o700)
    try:
        manifest = []
        for target, contents in files.items():
            name = target.relative_to(HERE)
            target.parent.mkdir(exist_ok=True)
            existing = target.exists()
            manifest.append((str(name), existing))
            if existing:
                backup = PENDING / "old" / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, backup)
            staged = PENDING / "new" / name
            staged.parent.mkdir(parents=True, exist_ok=True)
            staged.write_bytes(contents)
        # Only a complete manifest allows replacement. Removing it commits the batch.
        pending_manifest = PENDING / "manifest.tmp"
        pending_manifest.write_text(json.dumps(manifest))
        pending_manifest.replace(PENDING / "manifest.json")
        for target in files:
            (PENDING / "new" / target.relative_to(HERE)).replace(target)
        (PENDING / "manifest.json").unlink()
    finally:
        restore_publication()


def run(args, pdfs) -> int:
    src_dir = GOLDEN if args.score_only and args.source == "golden" else OUT
    log_dir = OUT / "logs" / unique_stamp()
    if not args.score_only:
        log_dir.mkdir(parents=True)
    previous = json.loads(REPORT.read_bytes()) if REPORT.is_file() else {}
    legacy = {key: previous[key] for key in ("generated", "source", "versions") if key in previous}
    current = dict(generated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                   source=str(src_dir.relative_to(ROOT)), versions=extractor_versions())
    # The legacy summary describes the producer of archived readings. A rescore
    # has its own runtime, and partial refreshes identify each changed producer.
    report = {**(legacy if args.score_only or args.only else current),
              "fixtures": {}, "fixtures_raw": {}, "provenance": dict(previous.get("provenance", {})),
              "scoring": {**current, "fixtures": [pdf.stem for pdf in pdfs], "artifacts": {}}}
    for stem in previous.get("fixtures", {}):
        report["provenance"].setdefault(stem, dict(legacy))
    if args.only:
        for key in ("fixtures", "fixtures_raw"):
            report[key] = dict(previous.get(key, {}))
        report["updated_fixtures"] = [pdf.stem for pdf in pdfs]
    changes = {}
    print(f"\n{'fixture':22} " + " ".join(f"{c[:11]:>11}" for c in COLUMNS))
    for pdf in pdfs:
        stem = pdf.stem
        try:
            truth = json.loads((TRUTH / (stem + ".json")).read_bytes())
            directory = src_dir if args.score_only else extract_fixture(pdf, log_dir)
            if args.refresh_golden:
                artifacts = refresh_artifacts(directory, stem)
                md = artifacts[GOLDEN / (stem + ".md")].decode("utf-8")
                raw = artifacts[GOLDEN_RAW / (stem + ".md")].decode("utf-8")
                changes.update(artifacts)
            else:
                md = (directory / (stem + ".md")).read_bytes().decode("utf-8")
                raw_path = GOLDEN_RAW / (stem + ".md") if src_dir == GOLDEN else directory / (stem + ".raw.md")
                raw = raw_path.read_bytes().decode("utf-8") if raw_path.is_file() else None
            rep = score(md, truth)
            report["fixtures"][stem] = rep
            report["fixtures_raw"].pop(stem, None)
            if raw is not None:
                report["fixtures_raw"][stem] = score(raw, truth)
            hashes = dict(markdown_sha256=hashlib.sha256(md.encode("utf-8")).hexdigest(),
                          truth_sha256=hashlib.sha256((TRUTH / (stem + ".json")).read_bytes()).hexdigest())
            if raw is not None:
                hashes["raw_markdown_sha256"] = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            report["scoring"]["artifacts"][stem] = hashes
            if not args.score_only:
                record_bytes = (directory / "run.json").read_bytes()
                record = json.loads(record_bytes)
                report["provenance"][stem] = {
                    **current, "run_id": record["run_id"], "sha256": record["sha256"],
                    "engine": record["engine"], "record_sha256": hashlib.sha256(record_bytes).hexdigest(),
                    "artifacts": hashes,
                }
            print(f"{stem:22} " + " ".join(f"{rep[c]:>11}" for c in COLUMNS))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{pdf.name}: {exc}") from exc
    changes[REPORT] = (json.dumps(report, indent=1) + "\n").encode("utf-8")
    publish(changes)
    print(f"\nreport -> {REPORT.relative_to(ROOT)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--score-only", action="store_true")
    mode.add_argument("--refresh-golden", action="store_true")
    ap.add_argument("--only", default="", help="fixture id prefix")
    ap.add_argument("--source", choices=["out", "golden"], default="out",
                    help="which Markdown to score with --score-only (default: out)")
    args = ap.parse_args()
    fd = os.open(HERE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        restore_publication()
        stems = {p.stem for p in PDF.glob("*.pdf")}
        stems.update(p.stem for p in TRUTH.glob("*.json"))
        if args.refresh_golden:
            for directory in (GOLDEN, GOLDEN_RAW):
                stems.update(p.stem for p in directory.glob("*.md"))
        pdfs = [PDF / (stem + ".pdf") for stem in sorted(stems) if stem.startswith(args.only)]
        if not pdfs:
            ap.error(f"no fixture PDFs match {args.only!r}")
        return run(args, pdfs)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"fixture run failed: {exc}", file=sys.stderr)
        return 2
    finally:
        os.close(fd)


if __name__ == "__main__":
    raise SystemExit(main())
