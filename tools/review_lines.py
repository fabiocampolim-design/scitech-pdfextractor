# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Uncertain source-local PDF line warnings; never repairs engine readings."""
from __future__ import annotations

import copy
import json
import math
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

import pymupdf


def _objects(value):
    return [entry for entry in value if isinstance(entry, dict)] if isinstance(value, list) else []


def _tokens(text):
    text = re.sub(r"<[^>]*>", " ", text)
    return re.findall(r"[^\W\d_]+|\d+", unicodedata.normalize("NFKC", text).casefold().replace("\u00ad", ""))


def _box(value):
    if isinstance(value, pymupdf.Rect):
        value = list(value)
    if (not isinstance(value, (list, tuple)) or len(value) != 4 or
            not all(type(n) in (int, float) and math.isfinite(n) for n in value)):
        return None
    rect = pymupdf.Rect(value)
    return rect if not rect.is_empty and not rect.is_infinite else None


def _overlap(first, second):
    a, b = _box(first), _box(second)
    return (a & b).get_area() / a.get_area() if a and b else 0


def _page_box(page, rect):
    rect = pymupdf.Rect(rect) * page.rotation_matrix
    return [round(max(0, min(1000, value * 1000 / size)), 2)
            for value, size in zip(rect, (page.rect.width, page.rect.height) * 2)]


def _native_box(box, native, page):
    rect = _box(box)
    size = native.get("page_size")
    if (not rect or not isinstance(size, list) or len(size) != 2 or
            not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in size)):
        return None
    # Native coordinates normally describe the rendered page. Older producers
    # may give the unrotated visible page (CropBox) or MediaBox instead. Prefer
    # already-rendered dimensions so those coordinates are never rotated twice.
    rendered = [page.rect.width, page.rect.height]
    unrotated = page.rect * page.derotation_matrix
    already_rendered = all(abs(a - b) < 1 for a, b in zip(size, rendered))
    unrotated_size = any(all(abs(a - b) < 1 for a, b in zip(size, dimensions))
                         for dimensions in ((unrotated.width, unrotated.height),
                                            (page.mediabox.width, page.mediabox.height)))
    if page.rotation in (90, 270) and unrotated_size and not already_rendered:
        rect = rect * page.rotation_matrix
        size = rendered
    return [round(max(0, min(1000, v * 1000 / n)), 2) for v, n in zip(rect, size * 2)]


def _coverage(source, observed):
    if not source:
        return 0
    return sum(match.size for match in SequenceMatcher(None, source, observed, autojunk=False).get_matching_blocks()) / len(source)


def _matching_positions(source, observed):
    return {index for match in SequenceMatcher(None, source, observed, autojunk=False).get_matching_blocks()
            for index in range(match.a, match.a + match.size)}


def _native_line_tokens(line):
    return _tokens(" ".join(span["content"] for span in _objects(line.get("spans"))
                           if span.get("type") == "text" and isinstance(span.get("content"), str)))


def _substantial(line):
    words = [token for token in line["tokens"] if token.isalpha() and len(token) > 1]
    return (len(words) >= 3 and sum(map(len, words)) >= 18 and
            sum(c.isalpha() for c in line["text"]) >= 0.5 * len(line["text"]) and
            line["bbox"][3] >= 70 and line["bbox"][1] <= 930)


def _source_lines(doc):
    result = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for page in doc:
        for block in page.get_text("dict", flags=flags)["blocks"]:
            for line in block.get("lines", []):
                text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                if text:
                    result.append(dict(page=page.number + 1, bbox=_page_box(page, line["bbox"]),
                                       text=text, tokens=_tokens(text), source_box=list(line["bbox"])))
    return result


def _physical_rows(group, doc):
    """Join nearby text fragments on one printed row, within one matched item."""
    rows = []
    for _, line in sorted(group, key=lambda pair: (pair[1]["page"], pair[1]["source_box"][1], pair[1]["source_box"][0])):
        current = copy.deepcopy(line)
        if rows and rows[-1]["page"] == line["page"]:
            previous = rows[-1]
            a, b = pymupdf.Rect(previous["source_box"]), pymupdf.Rect(line["source_box"])
            overlap = max(0, min(a.y1, b.y1) - max(a.y0, b.y0))
            if (overlap >= 0.6 * min(a.height, b.height) and b.x0 >= a.x1 - 2 and
                    b.x0 - a.x1 <= doc[line["page"] - 1].mediabox.width * 0.06):
                previous["source_box"] = list(a | b)
                previous["bbox"] = list(pymupdf.Rect(previous["bbox"]) | pymupdf.Rect(line["bbox"]))
                previous["text"] += " " + line["text"]
                previous["tokens"] += line["tokens"]
                continue
        rows.append(current)
    return rows


def _native_moves(doc, items, source, middle):
    pages = {p["page_idx"]: p for p in _objects((middle or {}).get("pdf_info"))
             if type(p.get("page_idx")) is int and 0 <= p["page_idx"] < len(doc)}
    source_pages = defaultdict(list)
    for number, line in enumerate(source):
        source_pages[line["page"]].append((number, line))
    receiver_pages = defaultdict(list)
    for number, item in enumerate(items):
        if item.get("kind") in ("para", "list"):
            for loc in item.get("locations", []):
                receiver_pages[loc.get("page")].append((number, item, loc))
    moved = {}
    for index, native in pages.items():
        following = pages.get(index + 1)
        if not following:
            continue
        deleted = [_native_box(block.get("bbox_fs", block.get("bbox")), following, doc[index + 1])
                   for block in _objects(following.get("para_blocks"))
                   if block.get("type") == "text" and block.get("lines_deleted")]
        for block in _objects(native.get("para_blocks")):
            if block.get("type") != "text":
                continue
            receiver = _native_box(block.get("bbox_fs", block.get("bbox")), native, doc[index])
            if not receiver:
                continue
            block_lines = _objects(block.get("lines"))
            if not any(span.get("cross_page") is True for line in block_lines for span in _objects(line.get("spans"))):
                continue
            groups = [_native_line_tokens(line) for line in block_lines]
            all_tokens = [token for group in groups for token in group]
            receiver_matches = {
                i: _matching_positions(all_tokens, _tokens(item.get("text", "")))
                for i, item, loc in receiver_pages[index + 1] if _overlap(receiver, loc.get("bbox")) >= 0.5}
            offset = 0
            for line, tokens in zip(block_lines, groups):
                positions = range(offset, offset + len(tokens))
                offset += len(tokens)
                spans = _objects(line.get("spans"))
                if not any(span.get("cross_page") is True for span in spans):
                    continue
                region = _native_box(line.get("bbox"), following, doc[index + 1])
                if not tokens or not region or not any(_overlap(region, box) >= 0.65 for box in deleted):
                    continue
                readers = [i for i, covered in receiver_matches.items()
                           if sum(n in covered for n in positions) / len(tokens) >= 0.85]
                if not readers:
                    continue
                for number, printed in source_pages[index + 2]:
                    if (printed["page"] == index + 2 and _overlap(printed["bbox"], region) >= 0.65 and
                            _coverage(printed["tokens"], tokens) >= 0.85):
                        moved[number] = dict(page=printed["page"], bbox=printed["bbox"], text=printed["text"],
                                             provenance=dict(kind="mineru_cross_page", receiver_page=index + 1,
                                                             receiver_bbox=receiver, receiver_item=readers[0]))
    return moved


def moved_region(doc, location, moved):
    """A source gap is moved only if every printed line in it is verified."""
    page_number, box = location["page"], location["bbox"]
    evidence = [line for line in moved if line["page"] == page_number]
    if not evidence:
        return False
    page = doc[page_number - 1]
    found = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    for block in page.get_text("dict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span.get("text", "") for span in line.get("spans", []))
            tokens, region = _tokens(text), _page_box(page, line["bbox"])
            if tokens and _overlap(region, box) >= 0.65:
                found.append(any(_overlap(region, move["bbox"]) >= 0.85 and
                                 _coverage(tokens, _tokens(move["text"])) >= 0.85 for move in evidence))
    return bool(found) and all(found)


def check_source_lines(doc, items, middle=None):
    """Return {'missing': [...], 'moved': [...]} without changing any reading.

    Locations use physical 1-based pages and per-mille boxes. Missing lines
    are uncertain diagnostics inside matched prose only. Ordered token matches
    are local to each excerpt, so repeated text elsewhere cannot earn credit.
    Native middle JSON is optional and uses PDF-point boxes plus page_size.
    """
    items = list(items)
    source = _source_lines(doc)
    moved = _native_moves(doc, items, source, middle if isinstance(middle, dict) else None)
    excluded = defaultdict(list)
    for item in items:
        if item.get("kind") in ("display", "table", "image", "heading", "furniture"):
            for loc in item.get("locations", []):
                excluded[loc.get("page")].append(loc.get("bbox"))
    for native in _objects(middle.get("pdf_info") if isinstance(middle, dict) else None):
        index = native.get("page_idx")
        if type(index) is not int or not 0 <= index < len(doc):
            continue
        for block in _objects(native.get("discarded_blocks")):
            if block.get("type") in ("header", "footer", "page_number", "discarded"):
                excluded[index + 1].append(_native_box(block.get("bbox"), native, doc[index]))
        for block in _objects(native.get("para_blocks")):
            if block.get("type") in ("table", "image", "interline_equation", "equation"):
                excluded[index + 1].append(_native_box(block.get("bbox"), native, doc[index]))
    located, matched = defaultdict(list), defaultdict(list)
    for index, item in enumerate(items):
        if item.get("kind") not in ("para", "list") or not item.get("text") or item.get("source_gap"):
            continue
        for loc in item.get("locations", []):
            rect = _box(loc.get("bbox"))
            if rect:
                located[loc.get("page")].append((rect, index))
    for number, line in enumerate(source):
        if number in moved or any(_overlap(line["bbox"], box) >= 0.65 for box in excluded[line["page"]]):
            continue
        candidates = []
        for rect, index in located[line["page"]]:
            if _overlap(line["bbox"], rect) >= 0.65:
                candidates.append((rect.get_area(), index))
        if candidates:
            matched[min(candidates)[1]].append((number, line))
    missing = []
    for index, group in matched.items():
        rows = _physical_rows(group, doc)
        source_tokens = [token for line in rows for token in line["tokens"]]
        observed = _tokens(items[index]["text"])
        covered = _matching_positions(source_tokens, observed)
        offset = 0
        for line in rows:
            count = len(line["tokens"])
            coverage = sum(i in covered for i in range(offset, offset + count)) / count if count else 0
            offset += count
            if coverage < 0.65 and _substantial(line):
                missing.append(dict(page=line["page"], bbox=line["bbox"], text=line["text"],
                                    coverage=round(coverage, 4), provenance=dict(kind="pdf_text_line", item=index)))
    return dict(missing=missing, moved=list(moved.values()))


def _json(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}


def _inside(root, relative):
    if not isinstance(relative, str) or Path(relative).is_absolute():
        return None
    try:
        path = (root / relative).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    return path if path.is_relative_to(root) else None


def load_middle(record, md_path, root, engine):
    """Load only the selected reading's contained native evidence, offsetting parts."""
    if engine != "mineru":
        return None
    root = Path(root).resolve()
    md_path = Path(md_path).resolve()
    if not md_path.is_relative_to(root):
        return None
    manifest = _inside(root, "run.json")
    owner = (_json(manifest) if manifest else {}) or record
    if owner.get("sha256") != record.get("sha256"):
        return None
    book = owner.get("book")
    parts = book.get("parts") if isinstance(book, dict) else None
    if not isinstance(parts, list):
        path = _inside(root, md_path.with_suffix(".middle.json").relative_to(root).as_posix())
        return _json(path) if path else None
    result = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        pages = part.get("pages")
        if (not isinstance(pages, list) or len(pages) != 2 or
                not all(type(n) is int for n in pages) or not 1 <= pages[0] <= pages[1]):
            continue
        engines = part.get("engines")
        for evidence in engines.values() if isinstance(engines, dict) else ():
            if not isinstance(evidence, dict) or evidence.get("engine") != engine or evidence.get("ok") is not True:
                continue
            folder = _inside(root, evidence.get("directory"))
            checkpoint = evidence.get("checkpoint", {})
            markdown = _inside(folder, checkpoint.get("markdown")) if folder and isinstance(checkpoint, dict) else None
            if not markdown:
                continue
            path = _inside(folder, markdown.with_suffix(".middle.json").relative_to(folder).as_posix())
            if path is None:
                continue
            for native in _objects(_json(path).get("pdf_info")):
                if (isinstance(native, dict) and type(native.get("page_idx")) is int and
                        0 <= native["page_idx"] <= pages[1] - pages[0]):
                    native = copy.deepcopy(native)
                    native["page_idx"] += pages[0] - 1
                    result.append(native)
    return {"pdf_info": result} if result else None
