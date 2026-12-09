# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Replay labeled private crops against fingerprinted archived readings.

Known wrong or missing readings pass a regression only when the recorded
diagnostic is reproduced. A passing replay does not certify the extraction.
No papers or labels are bundled with this tool, and no archived code is run.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

import pymupdf

from compare import split_units
from latexnorm import canonical, similarity
from score import norm_text


def json_data(data):
    value = json.loads(data)
    json.dumps(value, ensure_ascii=False).encode("utf-8")
    return value


def checked_input(root, entry):
    if (not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or
            not isinstance(entry.get("sha256"), str) or
            not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
        raise ValueError("An input needs a relative path and SHA-256 fingerprint.")
    relative = Path(entry["path"])
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("An input path escapes the private corpus.")
    path = root / relative
    current = path
    while current != root:
        if current.is_symlink():
            raise ValueError("Private regression inputs cannot be symlinks.")
        current = current.parent
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise ValueError("A private regression input is missing or outside the corpus.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError("Input fingerprint changed: " + entry["path"])
    return data


def line_key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def source_rows(lines, page, box, page_width=1000):
    """Verify printed rows even when PDF links split one row into native lines.

    All contributing pieces must be contained in the inspected crop and share
    a vertical band and a short horizontal gap. This is derived evidence,
    never text inserted in a reading. Coordinates here are per mille.
    """
    crop = pymupdf.Rect(box)
    selected = [line for line in lines if line["page"] == page and line_key(line["text"])
                and crop.contains(pymupdf.Rect(line["bbox"]))]
    rows = []
    for line in sorted(selected, key=lambda item: (sum(item["bbox"][1::2]), item["bbox"][0])):
        rectangle = pymupdf.Rect(line["bbox"])
        matches = []
        for row in rows:
            anchor = list(pymupdf.Rect(row[0]["bbox"]))
            for part in row[1:]:
                anchor = list(pymupdf.Rect(anchor) | pymupdf.Rect(part["bbox"]))
            overlap = min(rectangle.y1, anchor[3]) - max(rectangle.y0, anchor[1])
            if (overlap >= 0.6 * min(rectangle.height, anchor[3] - anchor[1]) and
                    rectangle.x0 >= anchor[2] - 2 and rectangle.x0 - anchor[2] <= page_width * 0.06):
                matches.append(row)
        if len(matches) == 1:
            matches[0].append(line)
        else:
            rows.append([line])
    result = []
    for parts in rows:
        rectangle = pymupdf.Rect(parts[0]["bbox"])
        for part in parts[1:]:
            rectangle |= pymupdf.Rect(part["bbox"])
        result.append(dict(page=page, bbox=list(rectangle),
                           text=" ".join(part["text"] for part in sorted(parts, key=lambda item: item["bbox"][0]))))
    return result


def evaluate_case(root, case):
    row = dict(id=case.get("id", "unknown"), kind=case.get("kind"), status="failed", errors=[], labels=[])
    try:
        files = case.get("files")
        labels = case.get("labels")
        if (not isinstance(files, dict) or not isinstance(labels, list) or not labels or
                any(not isinstance(label, dict) for label in labels)):
            raise ValueError("A case needs fingerprinted files and nonempty labels.")
        data = {key: checked_input(root, entry) for key, entry in files.items()}
        if "pdf" not in data or "crop" not in data:
            raise ValueError("A labeled case needs its source PDF and inspected crop.")
        with pymupdf.open(stream=data["pdf"], filetype="pdf") as doc:
            page, box = case.get("page"), case.get("bbox")
            if (type(page) is not int or not 1 <= page <= len(doc) or
                    not isinstance(box, list) or len(box) != 4 or
                    not all(type(n) in (int, float) and 0 <= n <= 1000 for n in box) or
                    box[0] >= box[2] or box[1] >= box[3]):
                raise ValueError("A labeled crop needs a valid original page and per-mille box.")
            if case["kind"] == "source_lines":
                from review_lines import _source_lines, check_source_lines

                items = json_data(data["items"])
                if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                    raise ValueError("Source readings must be an item list.")
                for item in items:
                    if (not isinstance(item.get("kind"), str) or not isinstance(item.get("text"), str) or
                            not isinstance(item.get("locations"), list) or
                            any(not isinstance(loc, dict) or type(loc.get("page")) is not int or
                                not 1 <= loc["page"] <= len(doc) or not isinstance(loc.get("bbox"), list) or
                                len(loc["bbox"]) != 4 or
                                not all(type(n) in (int, float) and 0 <= n <= 1000 for n in loc["bbox"])
                                for loc in item["locations"])):
                        raise ValueError("Source readings need text and valid original locations.")
                middle = json_data(data["middle"]) if "middle" in data else None
                checks = check_source_lines(doc, items, middle)
                source_lines = source_rows(_source_lines(doc), page, box)
                row["diagnostics"] = checks
                for label in labels:
                    contains = label.get("contains")
                    if (not isinstance(contains, list) or not contains or
                            any(not isinstance(word, str) or not line_key(word) for word in contains)):
                        raise ValueError("A line label needs source words to identify it.")
                    sources = [entry for entry in source_lines
                               if entry["page"] == label.get("page", page) == page and
                               all(line_key(word) in line_key(entry["text"]) for word in contains) and
                               pymupdf.Rect(box).contains(pymupdf.Rect(entry["bbox"]))]
                    if len(sources) != 1:
                        raise ValueError("A line label must identify a unique source line inside its crop.")
                    source = sources[0]
                    covered = any(item["kind"] in ("para", "list") and any(
                        loc["page"] == source["page"] and
                        pymupdf.Rect(loc["bbox"]).contains(pymupdf.Rect(source["bbox"]))
                        for loc in item["locations"]) for item in items)
                    if not covered:
                        raise ValueError("A line label is unchecked: no prose location covers its source row.")
                    matched = [kind for kind in ("missing", "moved") if any(
                        entry["page"] == source["page"] and
                        pymupdf.Rect(entry["bbox"]).intersects(pymupdf.Rect(source["bbox"])) and
                        all(line_key(word) in line_key(entry["text"]) for word in contains)
                        for entry in checks[kind])]
                    observed = matched[0] if len(matched) == 1 else "conflict" if matched else "ok"
                    row["labels"].append(dict(expected=label["verdict"], observed=observed,
                                              contains=contains))
            elif case["kind"] == "table_cells":
                tables = [unit.grid for unit in split_units(data["reading"].decode("utf-8"))
                          if unit.kind == "table"]
                index = case.get("table_index", 1)
                if type(index) is not int or index < 1:
                    raise ValueError("Table index must be one-based.")
                grid = tables[index - 1] if index <= len(tables) else []
                for label in labels:
                    r, c, truth = label.get("row"), label.get("column"), label.get("text")
                    if type(r) is not int or type(c) is not int or min(r, c) < 1 or not isinstance(truth, str):
                        raise ValueError("A table label needs a one-based cell and reference text.")
                    actual = grid[r - 1][c - 1] if r <= len(grid) and c <= len(grid[r - 1]) else None
                    observed = "missing" if actual is None else "ok" if norm_text(actual) == norm_text(truth) else "wrong"
                    row["labels"].append(dict(expected=label["verdict"], observed=observed,
                                              row=r, column=c, reference=truth, actual=actual))
            elif case["kind"] == "formula":
                formulas = [unit.text for unit in split_units(data["reading"].decode("utf-8"))
                            if unit.kind == "display"]
                used = set()
                for label in labels:
                    index, truth = label.get("index", 1), label.get("latex")
                    if type(index) is not int or index < 1 or index in used or not isinstance(truth, str):
                        raise ValueError("A formula label needs a unique one-based index and reference LaTeX.")
                    used.add(index)
                    actual = formulas[index - 1] if index <= len(formulas) else None
                    observed = "missing" if actual is None else "ok" if canonical(actual) == canonical(truth) else "wrong"
                    row["labels"].append(dict(expected=label["verdict"], observed=observed,
                        reference=truth, actual=actual, similarity=similarity(actual, truth) if actual else 0.0))
            else:
                raise ValueError("Unknown private regression kind.")
        for label in row["labels"]:
            if label["expected"] not in ("ok", "wrong", "missing", "moved"):
                raise ValueError("Unknown annotated verdict.")
        if all(label["expected"] == label["observed"] for label in row["labels"]):
            row["status"] = "passed"
        else:
            row["errors"].append("Observed diagnostics differ from the inspected crop labels.")
    except (OSError, ValueError, KeyError, RecursionError, RuntimeError) as exc:
        row["errors"].append(str(exc))
    return row


def check_manifest(path):
    path = Path(path).resolve()
    data = path.read_bytes()
    manifest = json_data(data)
    if (not isinstance(manifest, dict) or manifest.get("schema") != 1 or
            not isinstance(manifest.get("cases"), list) or not manifest["cases"] or
            any(not isinstance(case, dict) or not isinstance(case.get("id"), str) or not case["id"]
                for case in manifest["cases"])):
        raise ValueError("The private manifest needs schema 1 and named cases.")
    ids = [case["id"] for case in manifest["cases"]]
    if len(set(ids)) != len(ids):
        raise ValueError("Private case identifiers must be unique.")
    rows = [evaluate_case(path.parent, case) for case in manifest["cases"]]
    return dict(manifest_sha256=hashlib.sha256(data).hexdigest(),
                annotation=manifest.get("annotation", {}),
                ok=all(row["status"] == "passed" for row in rows), cases=rows)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True, help="private labeled crop manifest")
    parser.add_argument("--out", type=Path, required=True, help="write the diagnostic replay report as JSON")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        report = check_manifest(args.manifest)
    except (OSError, ValueError, RecursionError) as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for case in report["cases"]:
        print(case["id"] + ": " + case["status"])
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
