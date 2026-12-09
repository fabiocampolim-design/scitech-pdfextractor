# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Build an ordered review document from the actual delivered Markdown and PDF."""

import base64
import hashlib
import json
import math
import re
import unicodedata
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from pathlib import Path
from urllib.parse import unquote, urlsplit, urlunsplit

import pymupdf

import review_figures
import review_lines
from compare import Unit, align, compare, display_close, pipe_table_header, split_units
from figure_links import image_urls
from latexnorm import pretty, strip_wrappers


FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
LIST = re.compile(r"^ {0,3}(?:[-*+•]|\d{1,9}[.)])\s+")
START = re.compile(r"^ {0,3}(?:#{1,6}\s|<!--|\$\$|\\\[|!\[|<(?:img|picture|table)\b|\||\x60{3,}|~{3,})", re.I)
INDENT = re.compile(r"^(?: {4}|\t)")


def lf_lines(text):
    """Retain exact LF/CRLF bytes without treating PDF control marks as lines."""
    parts = text.split("\n")
    return [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def chunks(md):
    """Emit the exact source of each block, including its internal whitespace."""
    lines = lf_lines(md)
    i = 0
    while i < len(lines):
        if not lines[i].strip():
            i += 1
            continue
        start = i
        s = lines[i].strip()
        fence = FENCE.match(lines[i])
        i += 1
        if INDENT.match(lines[start]) or LIST.match(lines[start]):
            kind = "code" if INDENT.match(lines[start]) else "list"
            while i < len(lines):
                next_line = i
                while next_line < len(lines) and not lines[next_line].strip():
                    next_line += 1
                if next_line == len(lines):
                    break
                line = lines[next_line]
                if kind == "code" and not INDENT.match(line):
                    break
                if kind == "list" and not (
                    LIST.match(line)
                    or line.startswith((" ", "\t"))
                    or next_line == i
                    and not START.match(line)
                ):
                    break
                i = next_line + 1
        elif fence:
            kind = "code"
            closing = re.compile(r"^ {0,3}" + re.escape(fence[1][0]) + "{" + str(len(fence[1])) + r",}\s*$")
            while i < len(lines):
                i += 1
                if closing.fullmatch(lines[i - 1]):
                    break
        elif s.startswith("<!--"):
            kind = "comment"
            while "-->" not in lines[i - 1] and i < len(lines):
                i += 1
        elif s.startswith(("$$", r"\[")):
            kind = "display"
            close = "$$" if s.startswith("$$") else r"\]"
            if display_close(s, close, 2) is None:
                while i < len(lines):
                    i += 1
                    if display_close(lines[i - 1], close) is not None:
                        break
        elif re.match(r"^<table\b", s, re.I):
            kind = "table"
            while "</table>" not in lines[i - 1].lower() and i < len(lines):
                i += 1
        elif re.match(r"^<picture\b", s, re.I):
            kind = "image"
            while not re.search(r"</picture\s*>", lines[i - 1], re.I) and i < len(lines) and lines[i].strip():
                i += 1
        elif (s.startswith("|") and "|" in s[1:].removesuffix("|")) or (i < len(lines) and pipe_table_header(s, lines[i])):
            kind = "table"
            while i < len(lines) and "|" in lines[i]:
                i += 1
        elif re.fullmatch(r"\{\d+\}-{8,}", s):
            kind = "page_marker"
        elif re.match(r"^#{1,6}\s+", s):
            kind = "heading"
        elif re.match(r"^!\[|^<img\b", s, re.I):
            kind = "image"
        else:
            kind = "para"
            while i < len(lines) and lines[i].strip() and not (START.match(lines[i]) or LIST.match(lines[i])):
                if i + 1 < len(lines) and pipe_table_header(lines[i], lines[i + 1]):
                    break
                i += 1
        yield kind, "".join(lines[start:i]).rstrip("\r\n"), start + 1


IMAGE_DATA = re.compile(r"data:image/(png|jpeg|gif|webp);base64,([A-Za-z0-9+/=]+)", re.I)
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def collect_assets(text, md_path, allowed_root, directory, refs=None):
    """Import only images inside the engine run. URLs in exports remain portable."""

    def store(data, suffix):
        import os
        import stat
        import tempfile

        name = hashlib.sha256(data).hexdigest() + suffix
        target = directory / name
        try:
            descriptor = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            descriptor = None
        if descriptor is not None:
            with os.fdopen(descriptor, "rb") as existing:
                if stat.S_ISREG(os.fstat(existing.fileno()).st_mode) and existing.read() == data:
                    return Path("assets", name)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as output:
            temporary = Path(output.name)
            try:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)
        return Path("assets", name)

    def move(p):
        path = (md_path.parent / p).resolve()
        if path.is_relative_to(allowed_root) and path.is_file() and path.suffix.lower() in IMAGE_EXTS:
            return store(path.read_bytes(), path.suffix.lower())
        return p

    result = image_urls(text, move)
    refs = review_figures.definitions([result]) if refs is None else refs
    for occurrence in reversed(list(review_figures.images(result, refs))):
        data = IMAGE_DATA.fullmatch(occurrence.url)
        if not data:
            try:
                uri = urlsplit(occurrence.url)
                if not uri.scheme and not uri.netloc and uri.path:
                    path = str(move(unquote(uri.path)))
                    if path.startswith("assets/"):
                        address = urlunsplit(("", "", path, uri.query, uri.fragment))
                        result = result[:occurrence.start] + occurrence.with_file(result, address) + result[occurrence.end:]
            except ValueError:
                pass
            continue
        try:
            path = store(base64.b64decode(data[2], validate=True), "." + data[1].lower()).as_posix()
            result = result[:occurrence.start] + occurrence.with_file(result, path) + result[occurrence.end:]
        except ValueError:
            continue
    return result


def preview(text, refs=None):
    return review_figures.preview(text, refs)


def norm(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def prepare_units(md):
    parts = list(chunks(md))
    units, owners = [], []
    for idx, (kind, body, _) in enumerate(parts):
        if kind in ("comment", "code", "page_marker"):
            # Example headings, formulas and pipes inside code are literal source.
            group = [Unit(kind, body, 0, norm=body, words=[body], chars=body)]
        else:
            group = split_units(body)
        for u in group:
            u.index = len(units)
            owners.append(idx)
            units.append(u)
    return parts, units, owners


def reading_order(boxes):
    """Order a page in horizontal bands split by spanning material, then by column."""
    boxes = set(tuple(b) for b in boxes)
    top = lambda b: (b[1], b[0], b[3], b[2])
    if not boxes:
        return []
    # An overlap in the two columns' vertical extents distinguishes columns
    # from a title, centred equations, or a succession of indented paragraphs.
    cuts = []
    for x in range(300, 701, 10):
        left = [b for b in boxes if b[2] <= x]
        right = [b for b in boxes if b[0] >= x]
        if min(len(left), len(right)) < 2:
            continue

        def overlapping(side, across):
            tops = sorted(b[1] for b in across)
            ends = sorted(b[3] for b in across)
            return sum(bisect_left(tops, b[3] - 2) > bisect_right(ends, b[1] + 2) for b in side)

        support = min(overlapping(left, right), overlapping(right, left))
        if support >= 2:
            cuts.append((support, -abs(x - 500), len(left) + len(right), x))
    if not cuts:
        return sorted(boxes, key=top)
    x = max(cuts)[-1]
    crossing = sorted((b for b in boxes if b[0] < x < b[2]), key=top)

    def order(b):
        band = sum(1 for span in crossing if top(span) < top(b))
        col = 2 if b in crossing else int(b[0] >= x)
        return band, col, top(b)

    return sorted(boxes, key=order)


def _source_kind(block):
    return {
        "equation": "display",
        "interline_equation": "display",
        "chart": "image",
        "image": "image",
        "table": "table",
        "text": "para",
        "list": "list",
    }.get(block.get("type"))


def _valid_location(block, n_pages):
    page, box = block.get("page_idx"), block.get("bbox")
    return (
        type(page) is int
        and 0 <= page < n_pages
        and isinstance(box, list)
        and len(box) == 4
        and all(type(v) in (float, int) and 0 <= v <= 1000 for v in box)
        and box[0] < box[2]
        and box[1] < box[3]
    )


def _native_blocks(doc):
    rows = []
    for page in doc:
        entries = []
        for b in page.get_text("blocks"):
            if b[6] != 0:
                continue
            rect = pymupdf.Rect(b[:4]) * page.rotation_matrix
            w, h = page.rect.width, page.rect.height
            box = tuple(max(0, min(1000, round(c * 1000 / n))) for c, n in zip(rect, (w, h, w, h)))
            entries.append((norm(b[4]), box))
        rank = {b: i for i, b in enumerate(reading_order(box for _, box in entries))}
        entries.sort(key=lambda pair: rank[pair[1]])
        for i, (key, box) in enumerate(entries):
            if key:
                rows.append((key, page.number + 1, box))
    return rows


def _native_location(body, rows):
    key = norm(re.sub(r"<[^>]+>", "", body))
    if not key:
        return None
    exact = [(p, b) for txt, p, b in rows if txt == key or (len(key) >= 20 and key in txt)]
    if len(exact) == 1:
        return exact[0]
    if exact or len(key) < 24:
        return None
    # Recognise line wraps, small OCR errors and joins across native blocks.
    # Both ends need to point to the same short span on a single page/column.
    starts = [i for i, (txt, _, _) in enumerate(rows) if key[:16] in txt]
    ends = {i for i, (txt, _, _) in enumerate(rows) if key[-16:] in txt}
    spans = [
        (i, j)
        for i in starts
        for j in range(i, min(len(rows), i + 12))
        if j in ends and rows[i][1] == rows[j][1]
    ]
    if len(spans) != 1:
        return None
    a, b = spans[0]
    seq = rows[a : b + 1]
    if any(abs(box[0] - seq[0][2][0]) > 180 for _, _, box in seq):
        return None
    # Repeated introductory/concluding text does not prove an entire region.
    length = sum(len(txt) for txt, _, _ in seq)
    if not 0.65 <= len(key) / max(1, length) <= 1.4:
        return None
    box = [f(v[k] for _, _, v in seq) for k, f in enumerate((min, min, max, max))]
    return seq[0][1], box


def locations(parts, units, owners, blocks, doc):
    return source_locations(parts, blocks, doc, _native_blocks(doc), margin_lines(doc, [blocks]))[0]


def _locations(parts, blocks, doc, native):
    """Match visual kind as well as text so a caption cannot stand in for its figure."""
    side = defaultdict(set)
    for i, b in enumerate(blocks):
        if not isinstance(b, dict):
            continue
        kind = _source_kind(b)
        if not kind or not _valid_location(b, len(doc)):
            continue
        if kind == "image":
            if b.get("img_path"):
                side[kind, Path(b["img_path"]).name].add(i)
        elif kind == "display":
            side[kind, pretty(strip_wrappers(b.get("text", ""))).strip()].add(i)
        elif kind == "table":
            side[kind, norm(b.get("table_body", ""))].add(i)
        else:
            texts = [b.get("text", ""), *(b.get("list_items") or [])]
            texts.append(" ".join(t for t in texts if isinstance(t, str)))
            for text in texts:
                if isinstance(text, str) and norm(text):
                    side["prose", norm(text)].add(i)
                    if LIST.match(text):
                        side["prose", norm(LIST.sub("", text))].add(i)
    result = []
    for kind, body, _ in parts:
        # A Markdown list may span several sidecar text blocks. A unique
        # match for every entry locates the whole list without inventing gaps.
        if kind == "list":
            lines = [line for line in body.splitlines() if line.strip()]
            matches = [side.get(("prose", norm(LIST.sub("", line))), set()) for line in lines]
            if matches and all(len(hit) == 1 for hit in matches):
                indices = tuple(next(iter(hit)) for hit in matches)
                selected = [blocks[j] for j in indices]
                if len({b["page_idx"] for b in selected}) == 1 and len(set(indices)) == len(indices):
                    box = [f(b["bbox"][k] for b in selected) for k, f in enumerate((min, min, max, max))]
                    result.append((selected[0]["page_idx"] + 1, box, indices))
                    continue
        keys = []
        if kind == "image":
            for image in review_figures.images(body, review_figures.definitions([body])):
                if not image.url.lower().startswith("data:"):
                    keys.append((kind, Path(unquote(urlsplit(image.url).path)).name))
        elif kind == "display":
            keys.append((kind, pretty(strip_wrappers(body)).strip()))
        elif kind in ("para", "list", "heading", "table"):
            keys.append(("table" if kind == "table" else "prose", norm(body)))
        hits = set().union(*(side.get(k, ()) for k in keys))
        if len(hits) == 1:
            j = hits.pop()
            b = blocks[j]
            result.append((b["page_idx"] + 1, b["bbox"], j))
        else:
            loc = _native_location(body, native) if kind in ("para", "heading", "list", "table") else None
            result.append((*loc, None) if loc else None)
    return result


FURNITURE = {"header", "footer", "page_number"}


def _in_margin(box):
    return box[3] <= 100 or box[1] >= 900


def _overlapping_line(first, second):
    a, b = pymupdf.Rect(first), pymupdf.Rect(second)
    return (a & b).get_area() >= 0.5 * min(a.get_area(), b.get_area())


def margin_lines(doc, sidecars):
    """Index printed lines and typed OCR boxes, retaining competing body occurrences."""
    lines = defaultdict(dict)
    margin_keys = set()
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    flags |= getattr(pymupdf, "TEXT_ACCURATE_BBOXES", 0)
    for page in doc:
        for block in page.get_text("dict", flags=flags)["blocks"]:
            for line in block.get("lines", []):
                key = " ".join("".join(s["text"] for s in line["spans"]).split())
                if not key:
                    continue
                box = _page_box(page, pymupdf.Rect(line["bbox"]))
                if box:
                    lines[key][page.number + 1, tuple(box)] = "native" if _in_margin(box) else None
                    if _in_margin(box):
                        margin_keys.add(key)
    for blocks in sidecars:
        for block in blocks:
            if not isinstance(block, dict) or not isinstance(block.get("text"), str):
                continue
            furniture = block.get("type") in FURNITURE
            if not (furniture or block.get("type") == "text") or not _valid_location(block, len(doc)):
                continue
            key = " ".join(block["text"].split())
            if not key:
                continue
            page, box = block["page_idx"] + 1, tuple(block["bbox"])
            if furniture:
                margin_keys.add(key)
            # A sidecar often encloses the same printed line a little more generously.
            # Keep its more precise native box and its explicit furniture classification.
            overlaps = [hit for hit in lines[key] if hit[0] == page and _overlapping_line(box, hit[1])]
            if overlaps:
                if furniture:
                    for hit in overlaps:
                        lines[key][hit] = "sidecar"
            else:
                lines[key][page, box] = "sidecar" if furniture else None
    return {key: lines[key] for key in margin_keys}


def source_locations(parts, blocks, doc, native, lines, reference_blocks=()):
    """Resolve literal margin lines against neighbouring excerpts in the engine's original order."""
    where = _locations(parts, blocks, doc, native)
    reference = _locations(parts, reference_blocks, doc, ()) if reference_blocks else []
    keys = [_identity(kind, body)[1] if kind in ("para", "heading") else "" for kind, body, _ in parts]
    counts = Counter(keys)
    margins = {}
    cues = []
    for i, (key, loc) in enumerate(zip(keys, where)):
        if not loc and reference:
            loc = reference[i]
        hits = lines.get(key, ())
        if hits:
            margins[i] = None
            # An independent, unique line can narrow a block spanning multiple header columns.
            if counts[key] == len(hits) == 1 and (len(key) > 8 or parts[i][0] == "heading"):
                margins[i] = loc = next(iter(hits))
            else:
                continue
        if loc and len(key) >= 8 and counts[key] == 1:
            cues.append((i, loc[0], loc[1]))
    cue_indices = [cue[0] for cue in cues]
    claims = Counter()
    for i in margins:
        if margins[i]:
            continue
        n = bisect_left(cue_indices, i)
        before = cues[n - 1] if n else None
        after = cues[n] if n < len(cues) else None
        candidates = []
        key = keys[i]
        hits = lines[key]
        for (page, box), evidence in hits.items():
            # A sole explicitly classified OCR block can identify even an otherwise empty page.
            recorded_once = evidence == "sidecar" and counts[key] == len(hits) == 1
            if not recorded_once and not any(c and c[1] == page for c in (before, after)):
                continue
            if before and (page, box[3]) < (before[1], before[2][1]):
                continue
            if after and (page, box[1]) > (after[1], after[2][3]):
                continue
            candidates.append((page, box))
        claims.update(candidates)
        if len(candidates) == 1:
            page, box = candidates[0]
            if lines[keys[i]][page, box]:
                margins[i] = (page, box)
    for i, hit in list(margins.items()):
        key = keys[i]
        if not cues and not hit and counts[key] == len(lines[key]) == 1:
            # The existing whole-block matcher can still prove a globally unique
            # literal token without any neighbouring prose.
            del margins[i]
            continue
        if claims[hit] > 1:
            margins[i] = hit = None
        old = where[i]
        if hit:
            # Preserve the identity of a sidecar block already matched on this page.
            block = old[2] if old and old[0] == hit[0] else None
            where[i] = hit[0], list(hit[1]), block
        else:
            # Generic block matching excludes furniture, so its apparent unique body hit
            # is also ambiguous once a printed or recorded margin occurrence is known.
            where[i] = None
    return where, margins


def new_item(id_, kind, text, engine):
    return dict(
        id=id_,
        kind=kind,
        text=text,
        engine=engine,
        locations=[],
        position_uncertain=True,
        anchor_page=1,
        alternatives={engine: text},
        verdict="unchecked",
        description="",
        reason="",
        validation={"status": "unavailable", "error": "No automated check for this reading."},
        history=[],
        cleanup=[],
        attempted=[],
        retry_status="",
    )


def new_section(id_, title):
    return dict(id=id_, title=title, status="pending", items=[])


def json_file(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def _identity(kind, text):
    if kind == "heading":
        text = re.sub(r"^#+\s+", "", text.strip()).strip("* ")
        kind = "para"
    if kind == "list":
        # Only unordered item markers are interchangeable.
        text = re.sub(r"^\s*[-*+•]\s+", "- ", text, flags=re.M)
    return kind, " ".join(text.split()) if kind in ("list", "para") else text


CAPTION = re.compile(r"^[\s*_]*(figure|fig\.?|table|chart)\s+[\dA-Z]+[.:)\-–—]\s+", re.I)
ENGINE_COMMENT = re.compile(r"<!--\s*(?:formula-not-decoded|(?:start|end) of picture text)\s*-->", re.I)


def short_excerpt(item):
    return item["kind"] == "para" and bool(re.fullmatch(r"\S{1,8}", item["text"].strip()))


def _pdf_characters(page, outline_flag):
    """Keep literal glyph boxes and a searchable prose stream in PDF content order."""
    chars, boxes, short_blocks = [], [], set()
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    # A font's line metrics can end midway down its own summation sign.
    # Ask MuPDF to use the painted outline for the vertical extent.
    flags |= outline_flag
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        start = len(chars)
        for line in block.get("lines", []):
            for span in line["spans"]:
                for glyph in span["chars"]:
                    chars.extend(glyph["c"])
                    boxes.extend([glyph["bbox"]] * len(glyph["c"]))
                chars.append(" ")
                boxes.append(None)
        if len(chars) - start <= 16:
            short_blocks.add("".join(chars[start:]).strip())
    words, offsets = [], []
    for i, c in enumerate(chars):
        folded = norm(c)
        words.append(folded)
        offsets.extend([i] * len(folded))
    return "".join(chars), boxes, "".join(words), offsets, short_blocks


def _neighbouring_prose(parts, index, step):
    for at in range(index + step, len(parts) if step > 0 else -1, step):
        kind, body, _ = parts[at]
        if ENGINE_COMMENT.fullmatch(body.strip()) or (
            kind == "para" and re.fullmatch(r"\S{1,8}", body.strip())
        ):
            continue
        if kind in ("para", "heading"):
            key = norm(body)
            if len(key) >= 16:
                key = key[:24] if step > 0 else key[-24:]
                # The export may omit a single interior glyph (e.g. an inline
                # formula). Keep every letter of the cue and both boundaries.
                choices = [key, *(key[:i] + "." + key[i:] for i in range(1, len(key)))]
                return re.compile("|".join(choices))
        break
    return None


def _literal_region(excerpt, source, boxes, start, end, page):
    at = source.find(excerpt, start, end)
    stop = at + len(excerpt)
    if at < 0 or source.find(excerpt, at + 1, end) >= 0:
        return None
    if (at and not source[at - 1].isspace()) or (stop < len(source) and not source[stop].isspace()):
        return None
    rect = pymupdf.Rect(boxes[at])
    for b in boxes[at + 1 : stop]:
        rect |= pymupdf.Rect(b)
    box = _page_box(page, rect)
    return dict(page=page.number + 1, bbox=box) if box else None


def _page_box(page, rect):
    rect = (rect * page.rotation_matrix) & page.rect
    w, h = page.rect.width, page.rect.height
    box = [
        f(c * 1000 / n) for f, c, n in zip((math.floor, math.floor, math.ceil, math.ceil), rect, (w, h, w, h))
    ]
    if not _valid_location(dict(page_idx=page.number, bbox=box), len(page.parent)):
        return None
    return box


def excerpt_locations(doc, engine, markdown, items, sidecar=()):
    """Locate alternative-only tokens from literal PDF glyphs and their engine context."""
    wanted = {i["id"]: i for i in items if short_excerpt(i) and not i["locations"] and i["engine"] == engine}
    if not wanted:
        return {}
    parts = list(chunks(markdown))
    queries = {}
    claims = Counter()
    tokens = {i["text"].strip() for i in wanted.values()}
    counts = Counter(body.strip() for kind, body, _ in parts if kind == "para")
    recorded = defaultdict(list)
    for block in sidecar:
        if (
            isinstance(block, dict)
            and _source_kind(block) == "para"
            and isinstance(block.get("text"), str)
            and _valid_location(block, len(doc))
        ):
            recorded[block["text"].strip()].append(dict(page=block["page_idx"] + 1, bbox=block["bbox"]))
    result = {}
    for index, (kind, body, _) in enumerate(parts):
        token = body.strip()
        if kind != "para" or token not in tokens:
            continue
        query = token, _neighbouring_prose(parts, index, -1), _neighbouring_prose(parts, index, 1)
        claims[query] += 1
        id_ = f"x{engine}-{index}"
        item = wanted.get(id_)
        if item and body == item["text"] == item["alternatives"].get(engine):
            if counts[token] == len(recorded[token]) == 1:
                result[id_] = recorded[token][0]
            else:
                queries[id_] = query
    queries = {id_: q for id_, q in queries.items() if claims[q] == 1}
    if not queries:
        return result
    contextual, whole_blocks, occurrences = defaultdict(list), {}, Counter()
    outline_flag = getattr(pymupdf, "TEXT_ACCURATE_BBOXES", 0)
    for page in doc:
        source, boxes, searchable, offsets, short_blocks = _pdf_characters(page, outline_flag)
        for token in {q[0] for q in queries.values()}:
            occurrences[token] += source.count(token)
            if token in short_blocks:
                whole_blocks[token] = _literal_region(token, source, boxes, 0, len(source), page)
        if not outline_flag:
            continue
        for id_, (token, left, right) in queries.items():
            if left is None or right is None:
                continue
            for before in left.finditer(searchable):
                # Distant or reversed prose in another column cannot bound a short excerpt.
                for after in right.finditer(searchable, before.end(), before.end() + 280):
                    start, end = offsets[before.end() - 1] + 1, offsets[after.start()]
                    loc = _literal_region(token, source, boxes, start, end, page)
                    contextual[id_].append({**loc, "method": "pdf_text_context"} if loc else None)
    for id_, (token, _, _) in queries.items():
        hits = contextual[id_]
        if len(hits) == 1 and hits[0]:
            result[id_] = hits[0]
        elif not hits and counts[token] == occurrences[token] == 1 and whole_blocks.get(token):
            result[id_] = whole_blocks[token]
    return result


def _captions(parts):
    """A unique adjacent printed caption identifies a visual even when its content differs."""
    anchors = defaultdict(set)
    for j, (kind, text, _) in enumerate(parts):
        m = CAPTION.match(text) if kind in ("para", "heading") else None
        if not m:
            continue
        media = "table" if m[1].lower() == "table" else "image"
        neighbours = [i for i in (j - 1, j + 1) if 0 <= i < len(parts) and parts[i][0] == media]
        if len(neighbours) == 1:
            anchors[media, norm(text)].add(neighbours[0])
    return anchors


def _attach_alternatives(engine, alt, allowed, assets, parts, units, owners, items, extras, prepared, fragment_targets):
    other, alt_units, alt_owners = prepared
    refs = review_figures.definitions(txt for _, txt, _ in other)
    texts = [
        txt if kind in ("code", "comment") else collect_assets(txt, alt, allowed, assets, refs)
        for kind, txt, _ in other
    ]
    primary_keys, alt_keys = defaultdict(set), defaultdict(set)
    for i, (kind, _, _) in enumerate(parts):
        primary_keys[_identity(kind, items[i]["text"])].add(i)
    for j, (kind, _, _) in enumerate(other):
        alt_keys[_identity(kind, texts[j])].add(j)
    targets = [set() for _ in other]
    for group in align(units, alt_units):
        for j in {alt_owners[n] for n in group.other}:
            targets[j].update(
                owners[n]
                for n in group.ref
                if parts[owners[n]][0] == other[j][0]
                and other[j][0] not in ("image", "code", "comment", "page_marker")
            )
    # A unique verbatim match also handles an engine's scrambled reading order.
    # Repeated identical passages give context but cannot establish a replacement.
    locked = set()
    for key, js in alt_keys.items():
        refs = primary_keys.get(key)
        if refs:
            for j in js:
                targets[j] = set(refs)
            if len(refs) == 1 and len(js) == 1:
                locked.update(refs)
    exact = {j for key, js in alt_keys.items() if key in primary_keys for j in js}
    captioned = set()
    source_captions = _captions(parts)
    for key, js in _captions(other).items():
        refs = source_captions.get(key, ())
        if len(refs) == len(js) == 1:
            j = next(iter(js))
            targets[j] = set(refs)
            locked.update(refs)
            exact.add(j)
            captioned.add(j)
    # Isolated equations and tables have no surrounding prose anchors. Use the
    # comparison's placement, including an empty target for an ambiguous extra.
    for u, j in zip(alt_units, alt_owners):
        placement = fragment_targets.get(u.text)
        if placement is not None and other[j][0] == u.kind and (placement or j not in captioned):
            targets[j] = placement.copy()
            exact.add(j)
    for j, refs in enumerate(targets):
        if j not in exact:
            refs.difference_update(locked)
    by_ref = defaultdict(list)
    for j, refs in enumerate(targets):
        for i in refs:
            by_ref[i].append(j)
    for i, js in by_ref.items():
        text = "\n\n".join(texts[j] for j in js)
        key = _identity(parts[i][0], items[i]["text"])
        if (
            all(targets[j] == {i} for j in js)
            and js[-1] - js[0] + 1 == len(js)
            and len(alt_keys.get(key, ())) <= 1
        ):
            items[i]["alternatives"][engine] = text
        else:
            items[i].setdefault("context_candidates", {})[engine] = text
    prev = -1
    for j, refs in enumerate(targets):
        if refs:
            prev = max(refs)
        elif other[j][0] != "page_marker" and not ENGINE_COMMENT.fullmatch(texts[j].strip()):
            item = new_item(f"x{engine}-{j}", other[j][0], texts[j], engine)
            item.update(verdict="extra", optional=True, included=False)
            extras[prev].append(item)
            yield item, j


def _gaps(blocks, where, pages, engine):
    used = {j for loc in where if loc for j in (loc[2] if isinstance(loc[2], tuple) else (loc[2],))}
    found_pages = {loc[0] for loc in where if loc}
    for j, b in enumerate(blocks):
        kind = _source_kind(b)
        if j in used or not kind or not _valid_location(b, len(pages)):
            continue
        page, box = b["page_idx"] + 1, b["bbox"]
        found_pages.add(page)
        yield _gap(f"gap-{j}", kind, page, box, engine, "This source region has no uniquely matched reading.")
    for p in pages:
        if p["number"] not in found_pages:
            yield _gap(
                f"gap-page-{p['number']}",
                "para",
                p["number"],
                [0, 0, 1000, 1000],
                engine,
                "No reading could be located on this source page.",
            )


def _native_gaps(parts, extras, doc, engine, where):
    """Surface substantial unmatched native prose on a partly located page."""
    located = defaultdict(list)
    for loc in where:
        if loc:
            located[loc[0]].append(pymupdf.Rect(loc[1]))
    readings = [norm(t) for kind, t, _ in parts if kind in ("heading", "list", "para", "table")]
    readings.extend(norm(i["text"]) for group in extras.values() for i in group if i["kind"] == "para")
    for p, regions in located.items():
        page = doc[p - 1]
        w, h = page.rect.width, page.rect.height
        for j, b in enumerate(page.get_text("blocks")):
            if b[6] != 0 or len(re.findall(r"[^\W\d_]{3,}", b[4])) < 8:
                continue
            rect = pymupdf.Rect(b[:4]) * page.rotation_matrix
            box = [max(0, min(1000, round(c * 1000 / n))) for c, n in zip(rect, (w, h, w, h))]
            source = pymupdf.Rect(box)
            if (
                source.is_empty
                or box[3] < 70
                or box[1] > 930
                or any((source & region).get_area() > 0.5 * source.get_area() for region in regions)
            ):
                continue
            key = norm(b[4])
            if any(key in reading or key[:18] in reading or key[-18:] in reading for reading in readings):
                continue
            yield _gap(
                f"native-gap-{p}-{j}",
                "para",
                p,
                box,
                engine,
                "This source paragraph has no uniquely matched reading.",
            )


FRONT_MATTER = re.compile(
    r"^(?:PACS\b|MSC\b|keywords?\b|DOI\b|abstract\b|received\b|"
    r"accepted\b|authors?\b|affiliations?\b)",
    re.I,
)
SECTION_LABEL = re.compile(
    r"^(?:(?:\d+(?:\.\d+)*|[IVX]+)[.)]?\s|introduction\b|methods?\b|"
    r"results?\b|discussion\b|conclusions?\b|references\b)",
    re.I,
)


def _section_headings(ordered):
    first_page, headings, saw_body = None, set(), False
    for (page, _), item in ordered:
        if item.get("optional"):
            continue
        if item["kind"] != "heading":
            if first_page is not None and item["kind"] in ("para", "list", "table", "display"):
                saw_body = saw_body or len(item["text"].split()) >= 8
            continue
        if first_page is None:
            first_page = page
            continue
        title = item["text"].strip("# *")
        if not FRONT_MATTER.match(title) and (page > first_page or saw_body or SECTION_LABEL.match(title)):
            headings.add(item["id"])
    return headings


def _gap(id_, kind, page, box, engine, reason):
    item = new_item(id_, kind, "", engine)
    item.update(
        source_gap=True,
        optional=True,
        included=False,
        needs_decision=True,
        alternatives={},
        verdict="unchecked",
        reason=reason,
        locations=[dict(page=page, bbox=box)],
        anchor_page=page,
        position_uncertain=False,
    )
    return item


def source_pages(record, page_count):
    """Return the original pages covered by a run, independent of its part size."""
    if "page_ranges" not in record:
        return set(range(1, page_count + 1))
    ranges = record["page_ranges"]
    if (not isinstance(ranges, list) or not ranges or
            any(not isinstance(pair, list) or len(pair) != 2 or
                any(type(n) is not int for n in pair) or
                not 1 <= pair[0] <= pair[1] <= page_count for pair in ranges)):
        raise ValueError("The run has invalid source page ranges.")
    return {n for start, end in ranges for n in range(start, end + 1)}


def build_document(record, pdf, md_path, readings, assets):
    primary = record["engine"]
    origin = md_path.read_bytes().decode("utf-8")
    inputs = {
        primary: origin,
        **{k: p.read_bytes().decode("utf-8") for k, (p, _) in readings.items() if k != primary},
    }
    blocks = json_file(md_path.with_suffix(".blocks.json"), [])
    parts, units, owners = prepare_units(origin)
    refs = review_figures.definitions([origin])
    root = readings[primary][1]
    items = [
        new_item(
            f"i{i}",
            kind,
            txt if kind in ("code", "comment") else collect_assets(txt, md_path, root, assets, refs),
            primary,
        )
        for i, (kind, txt, _) in enumerate(parts)
    ]
    offsets = [0]
    for line in lf_lines(origin):
        offsets.append(offsets[-1] + len(line))
    end = 0
    for item, (_, text, line) in zip(items, parts):
        start = offsets[line - 1]
        item["source_separator"] = origin[end:start]
        end = start + len(text)
    suffix = origin[end:]
    report = (
        compare(inputs, primary, blocks, {"quick": {"display"}, "docling": {"display"}})
        if len(inputs) > 1
        else None
    )
    fragment_targets = {k: defaultdict(set) for k in report.structured_only} if report else {}
    reference_units = split_units(origin) if fragment_targets else []
    # Comments and fenced examples can shift the comparison indices. Pair repeated
    # text in source order only when the two lists have the same occurrence count.
    by_text = defaultdict(list)
    for u in units:
        by_text[(u.kind, u.text)].append(owners[u.index])
    spots_by_text = defaultdict(list)
    for sp in report.spots if report else ():
        if sp.kind == "extra" and sp.engine in fragment_targets:
            fragment_targets[sp.engine][sp.ref_text] = set()
        if reference_units and sp.kind != "extra" and reference_units[sp.index].literal_code:
            continue
        spots_by_text[(sp.kind, sp.ref_text)].append(sp)
    for key, matches in spots_by_text.items():
        ids = by_text.get(key, [])
        if len(ids) != len(matches):
            continue
        for index, sp in zip(ids, matches):
            for k, targets in fragment_targets.items():
                if reading := sp.per_engine.get(k):
                    destinations = targets[reading]
                    if parts[index][0] == sp.kind:
                        destinations.add(index)
            item = items[index]
            previous = item.get("numbers_differ", [])
            if sp.numbers_differ or not previous:
                item["verdict"] = sp.verdict
            item["numbers_differ"] = sorted(set(previous).union(sp.numbers_differ)) if previous else sp.numbers_differ
    pending = json_file(md_path.with_suffix(".cleanup.json"), {}).get("suggestions", [])
    raw_path = md_path.with_suffix(".raw.md")
    raw_lines = raw_path.read_bytes().decode("utf-8").split("\n") if raw_path.is_file() else []
    for proposal in pending:
        original = proposal.get("original", "")
        choices = [i for i, item in enumerate(items) if original and original in item["text"]]
        delivered = proposal.get("delivered_line")
        interval = proposal.get("delivered_range")
        if type(delivered) is int:
            interval = [delivered, delivered]
        if (isinstance(interval, list) and len(interval) == 2 and
                all(type(n) is int for n in interval) and 1 <= interval[0] <= interval[1]):
            choices = [i for i in choices if parts[i][2] <= interval[1] and
                       parts[i][2] + len(parts[i][1].split("\n")) - 1 >= interval[0]]
            if len(choices) == 1 or proposal.get("position_uncertain"):
                for i in choices:
                    items[i]["cleanup"].append(proposal)
                continue
        if len(choices) != 1:
            line = proposal.get("line", 0)
            fragment = raw_lines[line - 1].strip() if 0 < line <= len(raw_lines) else ""
            choices = [i for i in choices if fragment and fragment in items[i]["text"]]
        if len(choices) == 1:
            items[choices[0]]["cleanup"].append(proposal)
    with pymupdf.open(pdf) as doc:
        pages = [dict(number=p.number + 1, width=p.rect.width, height=p.rect.height) for p in doc]
        selected_pages = source_pages(record, len(pages))
        native = [row for row in _native_blocks(doc) if row[1] in selected_pages]
        sidecars = {
            k: json_file(path.with_suffix(".blocks.json"), [])
            for k, (path, _) in readings.items()
            if k != primary
        }
        lines = margin_lines(doc, [blocks, *sidecars.values()])
        lines = {key: {loc: evidence for loc, evidence in hits.items() if loc[0] in selected_pages}
                 for key, hits in lines.items()}
        where, _ = source_locations(parts, blocks, doc, native, lines)
        title = (doc.metadata or {}).get("title") or md_path.stem
        extras = defaultdict(list)
        positioned_extras = []
        for engine, (alt, allowed) in readings.items():
            if engine == primary:
                continue
            prepared = prepare_units(inputs[engine])
            added = list(
                _attach_alternatives(
                    engine, alt, allowed, assets, parts, units, owners, items, extras, prepared,
                    fragment_targets.get(engine, {}),
                )
            )
            sidecar = sidecars[engine]
            extra_where, margins = source_locations(prepared[0], sidecar, doc, native, lines, blocks)
            excerpts = excerpt_locations(doc, engine, inputs[engine], (item for item, _ in added), sidecar)
            for item, index in added:
                loc = extra_where[index]
                if short_excerpt(item) and not margins.get(index):
                    region = excerpts.get(item["id"])
                    if index in margins and region and not region.get("method"):
                        region = None
                else:
                    region = dict(page=loc[0], bbox=loc[1]) if loc else None
                if region:
                    item.update(locations=[region], position_uncertain=False, anchor_page=region["page"])
                    positioned_extras.append((region["page"], region["bbox"], None))
        gaps = list(_gaps(blocks, where + positioned_extras, pages, primary))
        if not blocks:
            gaps.extend(_native_gaps(parts, extras, doc, primary, where + positioned_extras))
        located = [{**item, "locations": [dict(page=loc[0], bbox=loc[1])] if loc else []}
                   for item, loc in zip(items, where)]
        located.extend(dict(kind="furniture" if block.get("type") in FURNITURE else _source_kind(block),
                            text="", locations=[dict(page=block["page_idx"] + 1, bbox=block["bbox"])])
                       for block in blocks if _valid_location(block, len(doc)) and
                       (block.get("type") in FURNITURE or _source_kind(block) in ("display", "table", "image")))
        diagnostic = review_lines.check_source_lines(
            doc, located, review_lines.load_middle(record, md_path, root, primary))
        # Native cross-page evidence removes a gap only for the source line
        # whose text actually survives in its located receiving paragraph.
        gaps = [gap for gap in gaps if not review_lines.moved_region(doc, gap["locations"][0], diagnostic["moved"])]
        for number, line in enumerate(diagnostic["missing"]):
            warning = _gap(f"source-line-{number}", "para", line["page"], line["bbox"], primary,
                           "Uncertain source-line omission inside a matched prose region. "
                           "Compare the PDF before deciding. Source text: " + line["text"])
            warning["source_line"] = line
            gaps.append(warning)
        gaps = [gap for gap in gaps if gap["locations"][0]["page"] in selected_pages]
    boxes = defaultdict(set)
    for loc in where + positioned_extras:
        if loc:
            boxes[loc[0]].add(tuple(loc[1]))
    for gap in gaps:
        loc = gap["locations"][0]
        boxes[loc["page"]].add(tuple(loc["bbox"]))
    ranks = {(p, b): j for p, page_boxes in boxes.items() for j, b in enumerate(reading_order(page_boxes))}
    ordered, anchor = [], (min(selected_pages), -1)

    def append_extra(item, preceding):
        if item["locations"]:
            loc = item["locations"][0]
            preceding = loc["page"], ranks[loc["page"], tuple(loc["bbox"])]
        item["anchor_page"] = preceding[0]
        ordered.append((preceding, item))

    for item in extras[-1]:
        append_extra(item, anchor)
    marker_range = None
    for i, (item, loc) in enumerate(zip(items, where)):
        if primary == "marker" and "book" in record and item["kind"] == "comment":
            match = re.fullmatch(r"<!-- PDF pages (\d+)-(\d+) -->", item["text"].strip())
            if match:
                interval = list(map(int, match.groups()))
                if interval in record.get("page_ranges", []):
                    marker_range = interval
        if loc:
            page, box, _ = loc
            # Geometry locates excerpts, but cannot override the engine's
            # delivered order (unequal columns are inherently ambiguous).
            anchor = max(anchor, (page, ranks[page, tuple(box)]))
            item.update(locations=[dict(page=page, bbox=box)], position_uncertain=False)
        elif item["kind"] == "page_marker" and primary == "marker":
            page = int(re.match(r"\{(\d+)\}", item["text"].strip())[1]) + 1
            if marker_range is not None:
                page += marker_range[0] - 1
            if page in selected_pages and (marker_range is None or marker_range[0] <= page <= marker_range[1]):
                anchor = max(anchor, (page, -1))
        item["anchor_page"] = anchor[0]
        ordered.append((anchor, item))
        for extra in extras[i]:
            append_extra(extra, anchor)
    for item in gaps:
        loc = item["locations"][0]
        ordered.append(((loc["page"], ranks[loc["page"], tuple(loc["bbox"])]), item))
    sections = []
    ordered.sort(key=lambda pair: pair[0])
    headings = _section_headings(ordered)
    first = next(
        (item for _, item in ordered if item["kind"] == "heading" and not item.get("optional")), None
    )
    if first:
        title = re.sub(r"^#+\s+", "", first["text"].strip()).strip("* ")
        if headings:
            headings.add(first["id"])
    last_page = 0
    for (page, _), item in ordered:
        heading = item["id"] in headings
        if not sections or heading or (not headings and page != last_page):
            name = re.sub(r"^#+\s+", "", item["text"]) if heading else f"Page {page}"
            sections.append(new_section(f"s{len(sections)}", name))
        sections[-1]["items"].append(item)
        last_page = page
    return dict(
        title=title,
        sha256=record["sha256"],
        run_id=record["run_id"],
        engine=primary,
        pages=pages,
        sections=sections,
        source_suffix=suffix,
        revision=0,
        history=[],
        attempts=record.get("engines", []),
    )
