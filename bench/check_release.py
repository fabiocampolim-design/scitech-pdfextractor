# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Check fresh Linux CPU release outputs. Each engine has its own output root.

    python bench/check_release.py inputs/ runs/ -o checks.json

Checks delivery failures and measures the scientific readings against the five
release PDFs. Run with a fresh output root per engine. Multiple runs for the
same input are reported as ambiguous so a prior success cannot mask a failure.
"""
import argparse
import base64
import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from compare import split_units  # noqa: E402
from latexnorm import canonical  # noqa: E402
from score import DISPLAY_RE, norm_text  # noqa: E402

ENGINES = ("mineru", "quick", "docling", "marker")
CASES = ("F01_formulas", "F01_formulas_scan", "F02_tables", "F05_furniture_twocol", "plot_trial")
IMAGE = re.compile(r"""!\[[^\]]*\]\(([^)]+)\)|<img\b[^>]*?\bsrc=["']([^"']+)["']""", re.I)


class EvidenceError(Exception):
    """An input file or saved extraction artifact cannot be checked."""


def read_text(path, label="file"):
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise EvidenceError(f"Cannot read {label} {path.name}: {exc}") from exc


def read_json(path):
    try:
        data = json.loads(read_text(path))
        # JSON permits escaped lone surrogates. They cannot be used as Linux
        # paths or written to the UTF-8 report, including inside attempt notes.
        pending = [data]
        while pending:
            value = pending.pop()
            if isinstance(value, str):
                value.encode("utf-8")
            elif isinstance(value, dict):
                pending.extend(value.keys())
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
        return data
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise EvidenceError(f"Invalid JSON in {path.name}: {exc}") from exc


def validate_record(record):
    """Validate consumed fields before inspecting status-dependent evidence."""
    if not isinstance(record, dict):
        raise EvidenceError("Invalid run.json: expected an object")
    for field in ("run_id", "sha256", "status"):
        if not isinstance(record.get(field), str) or not record[field]:
            raise EvidenceError(f"Invalid run.json {field}: expected a nonempty string")
    if record["status"] not in ("running", "succeeded", "failed", "interrupted"):
        raise EvidenceError("Invalid run.json status")
    for field in ("engine", "review_status", "markdown"):
        if field not in record or (record[field] is not None and
                                   (not isinstance(record[field], str) or not record[field])):
            raise EvidenceError(f"Invalid run.json {field}: expected a string or null")
        if record["status"] == "succeeded" and record[field] is None:
            raise EvidenceError(f"Invalid run.json {field}: required for a succeeded run")
    if not isinstance(record.get("engines"), list):
        raise EvidenceError("Invalid run.json engines: expected an attempts list")
    for n, attempt in enumerate(record["engines"], 1):
        if (not isinstance(attempt, dict) or
                not isinstance(attempt.get("engine"), str) or not attempt["engine"] or
                not isinstance(attempt.get("ok"), bool) or
                not isinstance(attempt.get("note"), str)):
            raise EvidenceError(f"Invalid run.json engines attempt {n}: expected engine, ok and note")


def run_artifact(folder, value, label):
    """A retained artifact must resolve inside this run, including symlinks."""
    relative = Path(value)
    if relative.is_absolute() or "\0" in value:
        raise EvidenceError(f"Invalid {label} path: expected a path within the run")
    path = folder / relative
    try:
        contained = path.resolve().is_relative_to(folder.resolve())
    except (OSError, RuntimeError) as exc:
        raise EvidenceError(f"Invalid {label} path: {exc}") from exc
    if not contained:
        raise EvidenceError(f"Invalid {label} path: escapes the run directory")
    return path


def inspect_image(uri, folder, run_root=None):
    label = "embedded" if uri.startswith("data:image/") else uri
    try:
        if label == "embedded":
            image = base64.b64decode(uri.split(",", 1)[1], validate=True)
        else:
            parsed = urlsplit(uri.strip("<>"))
            if parsed.scheme or parsed.netloc:
                raise EvidenceError("Image must be packaged within the run")
            relative = unquote(parsed.path)
            target = folder / relative
            root = run_root or folder
            if Path(relative).is_absolute() or not target.resolve().is_relative_to(root.resolve()):
                raise EvidenceError("Image must resolve within the run")
            image = target.read_bytes()
        pix = pymupdf.Pixmap(image)
        return dict(image=label, width=pix.width, height=pix.height)
    except (EvidenceError, OSError, ValueError, RuntimeError, IndexError, pymupdf.mupdf.FzErrorBase) as exc:
        return dict(image=label, error=str(exc))


def validate_truth(truth, case):
    if not isinstance(truth, dict):
        raise EvidenceError("Invalid truth: expected an object")
    if case.startswith("F01"):
        formulas = truth.get("formulas")
        if not isinstance(formulas, list) or any(
                not isinstance(f, dict) or not isinstance(f.get("latex"), str)
                or not isinstance(f.get("display"), bool) for f in formulas):
            raise EvidenceError("Invalid truth formulas: expected latex and display fields")
    if case == "F02_tables":
        tables = truth.get("tables")
        if not isinstance(tables, list) or len(tables) < 2 or any(
                not isinstance(t, dict) or not isinstance(t.get("grid"), list) or not t["grid"]
                or any(not isinstance(row, list) or not row or any(not isinstance(c, str) for c in row)
                       for row in t["grid"]) for t in tables):
            raise EvidenceError("Invalid truth tables: expected the known grids including the signed numeric table")


def table_results(text, truth):
    grids = [u.grid for u in split_units(text) if u.kind == "table"]
    results = []
    for n, table in enumerate(truth["tables"]):
        grid = grids[n] if n < len(grids) else []
        expected = table["grid"]
        misses = []
        for i, row in enumerate(expected):
            for j, cell in enumerate(row):
                actual = grid[i][j] if i < len(grid) and j < len(grid[i]) else ""
                if norm_text(cell) != norm_text(actual):
                    misses.append([i+1, j+1, cell, actual])
        total = sum(len(row) for row in expected)
        results.append(dict(correct=total-len(misses), total=total, grid=grid, mismatches=misses))
    return results


def check_case(inputs, runs, engine, case):
    row = dict(engine=engine, case=case, errors=[])
    try:
        check_evidence(inputs, runs, engine, case, row)
    except (EvidenceError, ValueError, RecursionError) as exc:
        row["errors"].append(str(exc))
    return row


def check_evidence(inputs, runs, engine, case, row):
    pdf = inputs / (case + ".pdf")
    try:
        digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    except OSError as exc:
        raise EvidenceError(f"Cannot read input {pdf.name}: {exc}") from exc
    manifests = list((runs / engine / "documents" / digest / "runs").glob("*/run.json"))
    errors = row["errors"]
    row["sha256"] = digest
    if len(manifests) != 1:
        errors.append(f"Expected one run for this input, found {len(manifests)}")
        return row
    path, = manifests
    record = read_json(path)
    validate_record(record)
    row.update(run_id=record["run_id"], status=record["status"], attempts=record["engines"])
    if record["run_id"] != path.parent.name:
        errors.append("Run metadata run_id does not identify its run directory")
    if record["sha256"] != digest:
        errors.append("Run metadata sha256 does not identify the input bytes")
    if record.get("shortcut_error"):
        errors.append("Publication of the output shortcuts failed")
    if record["status"] != "succeeded":
        expected_empty = (engine == "quick" and case == "F01_formulas_scan" and
                          record["status"] == "failed" and record["markdown"] is None and
                          any(r["engine"] == engine and not r["ok"] and "empty Markdown" in r["note"]
                              for r in record["engines"]))
        row["expected_empty"] = expected_empty
        if not expected_empty:
            errors.append("Extraction did not produce a usable draft")
        return row
    if record["engine"] != engine or record["review_status"] != "unreviewed":
        errors.append("Draft has the wrong engine or review_status")
    md = run_artifact(path.parent, record["markdown"], "markdown")
    text = read_text(md, "Markdown")
    if not text.strip():
        errors.append("Missing or empty Markdown")
        return row
    row["bytes"] = len(text.encode("utf-8"))
    images = [inspect_image(m[1] or m[2], md.parent) for m in IMAGE.finditer(text)]
    row["images"] = images
    if any("error" in img for img in images):
        errors.append("An image cannot be opened from the delivered Markdown")
    alternate = run_artifact(path.parent, str(md.parent.relative_to(path.parent) /
                             (case + ".alt") / (engine + ".md")), "alternative Markdown")
    if alternate.exists() or alternate.is_symlink():
        row["alternate_images"] = [inspect_image(m[1] or m[2], alternate.parent, path.parent)
                                   for m in IMAGE.finditer(read_text(alternate))]
        if any("error" in img for img in row["alternate_images"]):
            errors.append("A copied alternative has a broken image link")
    elif record["engines"]:
        errors.append("The registered engine's alternate Markdown is missing")
    if engine == "mineru":
        raw_md = run_artifact(path.parent, str(md.relative_to(path.parent).with_suffix(".raw.md")),
                              "raw Markdown")
        if raw_md.exists() or raw_md.is_symlink():
            row["raw_images"] = [inspect_image(m[1] or m[2], raw_md.parent)
                                 for m in IMAGE.finditer(read_text(raw_md))]
            if any("error" in img for img in row["raw_images"]):
                errors.append("An original MinerU image cannot be opened from the raw Markdown")
        else:
            errors.append("Missing original MinerU Markdown")
    blocks = run_artifact(path.parent, str(md.relative_to(path.parent).with_suffix(".blocks.json")),
                          "blocks")
    if blocks.exists() or blocks.is_symlink():
        block_data = read_json(blocks)
        if (not isinstance(block_data, list) or
                any(not isinstance(b, dict) or
                    (b.get("img_path") is not None and not isinstance(b["img_path"], str))
                    for b in block_data)):
            raise EvidenceError(f"Invalid blocks in {blocks.name}: expected objects with image paths")
        row["block_images"] = [inspect_image(b["img_path"], blocks.parent)
                               for b in block_data if b.get("img_path")]
        if any("error" in img for img in row["block_images"]):
            errors.append("A block points to a missing image")
    elif engine == "mineru":
        errors.append("MinerU block coordinates are missing")
    if case in ("plot_trial", "F05_furniture_twocol") and engine != "quick" and not images:
        errors.append("The known source figure is missing from the Markdown")
    if case != "plot_trial":
        truth = read_json(inputs / (case + ".json"))
        validate_truth(truth, case)
    if case.startswith("F01"):
        expected = [f["latex"] for f in truth["formulas"] if f["display"]]
        observed = [re.sub(r"\\quad\s*\(\d+\)\s*$", "", expr) for expr in DISPLAY_RE.findall(text)]
        row["displays_found"] = len(observed)
        if engine in ("marker", "mineru") and len(observed) != len(expected):
            errors.append("The number of display equations differs from the source")
        row["displays_exact"] = [i+1 for i, (a, b) in enumerate(zip(expected, observed))
                                 if canonical(a) == canonical(b)]
    elif case == "F02_tables":
        row["tables"] = table_results(text, truth)
        if row["tables"][1]["mismatches"]:
            errors.append("The signed numeric table differs from its known grid")
    elif case == "F05_furniture_twocol":
        headings = re.findall(r"^#+\s*\**(\d+)\.?\s+", text, re.M)
        row["section_order"] = [int(n) for n in headings]
    else:
        row["caption"] = "Measured current on two channels" in text
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", type=Path)
    parser.add_argument("runs", type=Path)
    parser.add_argument("-o", "--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [check_case(args.inputs, args.runs, e, case) for e in ENGINES for case in CASES]
    args.out.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
    for row in rows:
        status = "expected empty scan" if row.get("expected_empty") else row.get("status", "missing")
        print(row["engine"], row["case"], "; ".join(row["errors"]) or status)
    return int(any(row["errors"] for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
