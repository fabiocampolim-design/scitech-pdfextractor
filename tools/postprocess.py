# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Post-process extractor Markdown into what a reader (or an LLM) should get.

    python tools/postprocess.py paper.md [--blocks paper.blocks.json] [-o out.md]
        [--no-latex] [--no-accents] [--no-furniture] [--no-entities] [--report]

Cleanup uses the raw Markdown and, when available, MinerU's ordered blocks.
Furniture matches and control bytes are retained as review proposals.
Literal scientific content is retained when a proposed edit needs review. Each proposal has its raw
Markdown line number, original reading, proposed replacement and reason.
The extractor saves proposals in <name>.cleanup.json beside the draft.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from latexnorm import delivery_format  # noqa: E402

# spacing accent glyph (as the text layer of an OT1 PDF delivers it) -> combining mark
ACCENT_MARKS = {
    "´": "\u0301", "\u02ca": "\u0301",            # acute
    "`": "\u0300", "\u02cb": "\u0300",            # grave
    "¨": "\u0308",                                # diaeresis
    "˜": "\u0303", "~": "\u0303",                 # tilde
    "ˆ": "\u0302", "^": "\u0302",                 # circumflex
    "¸": "\u0327",                                # cedilla
    "ˇ": "\u030c",                                # caron
    "˚": "\u030a", "°": "\u030a",                 # ring
    "¯": "\u0304",                                # macron
    "˘": "\u0306",                                # breve
    "˙": "\u0307",                                # dot above
    "˝": "\u030b",                                # double acute
}
_ACC_CHARS = "".join(re.escape(c) for c in ACCENT_MARKS)
# accent, optional backslash/space/<sup> noise, then a base letter (dotless i included)
# Match code before math and leave unmatched fences/display delimiters protected.
# Escaped backticks in OT1 words (e.g. Lef\`evre) are prose.
BLOCKS_AND_CODE = (
    r"(?P<fenced>^[ ]{0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^[ ]{0,3}(?P=fence)[`~]*[ \t]*(?=\n|$)|\Z))"
    r"|(?P<indented>^(?:(?: {4}|\t)[^\n]*(?:\n|\Z))+)"
    r"|(?P<code>(?<![\\`])(?P<ticks>`+)(?!`)(?:(?!\n[ \t]*\r?\n).)+?(?<!`)(?P=ticks)(?!`))"
    r"|(?P<table><table\b[^>]*>.*?(?:</table>|\Z))"
    r"|(?P<bracket>\\\[.*?(?:\\\]|\Z)|\\\(.*?(?:\\\)|\Z))"
    r"|(?P<display>(?<!\\)\$\$.*?(?:(?<!\\)\$\$|\Z))")
SPANS = re.compile(
    BLOCKS_AND_CODE + r"|(?P<inline>(?<![\\$])\$(?!\$)(?:\\.|[^$\n\\])+?(?<!\\)\$(?!\$))",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
LINK_MARKUP = re.compile(
    BLOCKS_AND_CODE
    + r"|(?P<definition>^ {0,3}\[(?:\\.|[^\[\]\\\n])+]:[ \t]*(?:\n[ \t]*)?)"
    r"|(?P<link_open>]\([ \t]*(?:\n[ \t]*)?)|\\[\[\]\\]|(?P<label>\[)|(?P<close>])|(?P<blank>\n[ \t]*\n)"
    r"|(?P<autolink><(?:[a-z][a-z0-9+.-]+:[^\s<>]*|[^\s<>@]+@[^\s<>@]+)>"
    r"|\b(?:(?:https?|ftp)://(?:\[[a-f0-9:.]+\])?|www\.|doi:)[^\s<>\[\]\"`]+)"
    r"""|(?P<tag><[a-z][a-z0-9:-]*(?=[\s/>])(?:[^'"><]|"[^"]*"|'[^']*')*>)""",
    SPANS.flags,
)
HTML_ATTRIBUTE = re.compile(r"""\s+([^\s=/'"><]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s'"><]+)))?""")
ANGLE_DESTINATION = re.compile(r"<(?:\\[^\n]|[^\\<>\n])*>")
PRICE_AMOUNT = re.compile(r"\d+(?:[.,]\d+)*")
PROSE_WORD = re.compile(r"(?<![\\A-Za-z])[A-Za-z]{2,}\b")
PROSE_RUN = re.compile(r"(?<![\\A-Za-z])[A-Za-z]{2,}[ \t]+[A-Za-z]{2,}\b")
PADDED_MATH = re.compile(r"[ \t]+[^$\n]+?[ \t]\$(?=$|[\s.,;:!?)}\]])")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LOST_DELIM_RE = re.compile(r"\\left\.\s*[^$]*?\\right\.")
FURNITURE_TYPES = {"header", "footer", "page_number"}
MARGIN_PERMILLE = 120


def _trailing_currency(md, span):
    """Two amounts may put their dollar sign after the printed number."""
    return (bool(span.start() and md[span.start() - 1].isdigit())
            and bool(re.fullmatch(r"\s*[A-Za-z]+(?:\s+[A-Za-z]+)*\s+\d+(?:[.,]\d+)*", span[0][1:-1])))


def _price_before_opener(md, span):
    """Identify a price whose apparent closing dollar starts the next expression."""
    body = span[0][1:-1]
    body = body.lstrip(" \t")
    amount = PRICE_AMOUNT.match(body)
    if not amount:
        return False
    if span.start() and md[span.start() - 1].isalpha():
        return True  # Currency prefixes such as US$ and R$.
    between = body[amount.end():]
    if span.end() == len(md):
        return False
    if not between or between[-1] not in " \t([{`,;:–—-":
        return False
    following = md[span.end()]
    if following.isalnum() or following in "\\([{+-−":
        return True
    # Both delimiters can have spaces in extracted LaTeX. Treat the next
    # dollar as a padded opener only with evidence of prose after the price.
    padded = PADDED_MATH.match(md, span.end())
    if not PROSE_RUN.search(between) or not padded:
        return False
    candidate = padded[0].strip().removesuffix("$").strip()
    return bool(re.search(r"\d|[\\_^=+*/<>-]|\b[A-Za-z]\b", candidate))


def markdown_spans(md, pattern=SPANS, pos=0):
    while match := pattern.search(md, pos):
        if match.lastgroup == "inline" and _trailing_currency(md, match):
            pos = match.end()
            continue
        if match.lastgroup == "inline" and _price_before_opener(md, match):
            # Skip just the price's dollar. Let the scanner see subsequent
            # code, math and other protected spans at their original offsets.
            pos = match.start() + 1
            continue
        yield match
        pos = match.end()


def _destination_end(md, start):
    """Read a Markdown destination, respecting escapes and balanced parentheses."""
    if md.startswith("<", start):
        angle = ANGLE_DESTINATION.match(md, start)
        return angle.end() if angle else start
    depth = 0
    pos = start
    while pos < len(md) and not md[pos].isspace():
        char = md[pos]
        if char == "\\" and pos + 1 < len(md) and md[pos + 1] not in "\r\n":
            pos += 2
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                break
            depth -= 1
        pos += 1
    return pos if depth == 0 else start


def _link_destinations(md):
    """Yield source offsets of addresses, leaving labels and titles available for cleanup."""
    pos = 0
    labels = 0
    while match := LINK_MARKUP.search(md, pos):
        pos = match.end()
        kind = match.lastgroup
        if kind == "label":
            labels += 1
        elif kind == "close":
            labels = max(0, labels - 1)
        elif kind == "blank":
            labels = 0
        elif kind in ("link_open", "definition"):
            if kind == "link_open":
                if not labels:
                    continue
                labels -= 1
            end = _destination_end(md, pos)
            if end > pos:
                yield pos, end
                pos = end
        elif kind == "autolink":
            yield match.span()
        elif kind == "tag":
            for attr in HTML_ATTRIBUTE.finditer(md, match.start(), pos):
                if attr[1].lower() in ("href", "src") and attr.lastindex != 1:
                    yield attr.span(attr.lastindex)


def _cleanup_spans(md):
    # A complete math/code span can contain literal link syntax. Conversely,
    # a dollar inside an actual destination must not pair with a later dollar.
    spans = markdown_spans(md)
    match = next(spans, None)
    for start, end in _link_destinations(md):
        while match and match.end() <= start:
            yield match.lastgroup, match.start(), match.end()
            match = next(spans, None)
        if match and match.start() < start and match.end() >= end:
            continue
        yield "destination", start, end
        if match and match.start() < end:
            spans = markdown_spans(md, pos=end)
            match = next(spans, None)
    while match:
        yield match.lastgroup, match.start(), match.end()
        match = next(spans, None)


def _propose(records, line, original, proposed, reason):
    records.append(dict(line=line, original=original, proposed=proposed, reason=reason))


def _prose(text, line, accents, report, remove, ot1_evidence=False):
    """Repair split accents in prose and defer ambiguous symbols."""
    result = []
    for piece in text.splitlines(keepends=True):
        if line in remove:
            line += piece.count("\n")
            continue
        # A control byte can represent a lost symbol from an old scientific font.
        cleaned, count = CONTROL_RE.subn("", piece)
        if count:
            _propose(report["suggestions"], line, piece.rstrip("\n"), cleaned.rstrip("\n"),
                     "The source font may have encoded a scientific symbol at this position.")
        if accents:
            def compose(m):
                mark, base = m.group(1), m.group(2)
                if mark in "'\"" and not m[0].startswith("\\"):
                    return m[0]
                composed = unicodedata.normalize("NFC", ("i" if base == "ı" else base)
                                                 + ACCENT_MARKS.get(mark, "\u0301" if mark == "'" else "\u0308"))
                if len(composed) != 1:
                    return m[0]
                before = piece[m.start() - 1:m.start()] if m.start() else ""
                gap = piece[m.end(1):m.start(2)].replace("</sup>", "")
                separated = bool(re.search(r"\s", gap))
                inside_word = before.isalpha() and not separated
                prefix = re.search(r"[^\W\d_]+$", piece[:m.start()])
                prefix = prefix[0] if prefix else ""
                suffix = re.match(r"[^\W\d_]*", piece[m.end():])[0]
                # Local apostrophes, elisions, primes and quotation marks stay
                # ambiguous even in a document with genuine OT1 accents.
                elisions = {"l", "d", "j", "n", "c", "s", "t", "m", "qu", "dell", "all", "nell",
                            "dall", "sull", "un", "quest", "o", "i", "y"}
                contraction = (base + suffix).casefold() in {"s", "t", "re", "ve", "ll", "d", "m"}
                quoted = bool(suffix and piece[m.end() + len(suffix):].startswith(mark))
                apostrophe_mark = mark in "´\u02ca`\u02cb'"
                local_ambiguity = (not inside_word or base.isupper() or prefix.casefold() in elisions
                                   or contraction or quoted or (len(prefix) <= 2 and len(base + suffix) <= 2)
                                   or (len(prefix) == 1 and prefix.islower() and base != "ı")
                                   or (apostrophe_mark and base not in "aeiouıAEIOU"))
                explicit = m[0].startswith("\\") and mark in "'\""
                needs_evidence = apostrophe_mark and not explicit and not ot1_evidence
                if separated or before.isdigit() or quoted or (apostrophe_mark and local_ambiguity) or needs_evidence:
                    _propose(report["suggestions"], line, m[0], composed,
                             "The mark may be an apostrophe, prime or separate scientific symbol. Verify the source accent.")
                    return m[0]
                if not apostrophe_mark and not explicit:
                    # A spacing mark before an isolated variable or uppercase
                    # scientific symbol does not prove a missing accent.
                    latin_prefix = bool(re.fullmatch(r"[A-Za-z]+", prefix))
                    intraword = (inside_word and latin_prefix and base.islower()
                                 and (len(prefix) >= 2 or (prefix.isupper() and bool(suffix))))
                    # Raw OT1 can split two consecutive accents in Educação;
                    # the preceding cedilla is part of that same word.
                    if mark == "˜" and re.search(r"[A-Za-z]{2,}¸[cC]$", piece[:m.start()]):
                        intraword = base.islower() and bool(suffix)
                    word_initial = (not prefix and ot1_evidence and base.islower()
                                    and len(suffix) >= 2 and suffix.islower())
                    attached_ring = bool(re.fullmatch(r"<sup>\s*˚\s*</sup>A", m[0]))
                    if not (intraword or word_initial or attached_ring):
                        _propose(report["suggestions"], line, m[0], composed,
                                 "The spacing mark may modify a scientific symbol rather than form an accented word.")
                        return m[0]
                if mark == "˜":
                    # In Pe˜na and Educa¸c˜ao the base and the following letter
                    # continue a word. A standalone ˜N can mean approximately N.
                    word_continues = base.islower() and piece[m.end():m.end() + 1].islower()
                    if not (inside_word and word_continues):
                        _propose(report["suggestions"], line, m[0], composed,
                                 "The tilde may indicate approximation. Check the source before applying the accent.")
                        return m[0]
                ambiguous = mark in "°^~" or (mark == "`" and not inside_word)
                if ambiguous:
                    _propose(report["suggestions"], line, m[0], composed,
                             "The mark can denote a unit, operator or accent.")
                    return m[0]
                report["accents"] += 1
                return composed
            piece = PROSE_ACCENT.sub(compose, piece)
        result.append(piece)
        line += piece.count("\n")
    return "".join(result)


PROSE_ACCENT = re.compile(r"(?:<sup>\s*)?\\?([" + _ACC_CHARS + r"'\"])(?:\s*</sup>)?\s?([A-Za-zı])")


def repair_accents(text: str) -> tuple[str, int]:
    # Expose the same prose-only pass to callers of the original helper.
    out, rep = _clean_spans(text, latex=False, accents=True, entities=False)
    return out, rep["accents"]


def _furniture_lines(md: str, blocks, suggestions) -> set[int]:
    """Propose furniture matches without assuming the extractor emitted them.

    MinerU omits typed furniture from its Markdown. A matching body occurrence
    cannot therefore be identified as that block by its text, order or count.
    Keep these matches for review until occurrence-specific evidence exists.
    """
    if not blocks:
        return set()
    evidence = set()
    pages = defaultdict(set)
    for b in blocks:
        literal = (b.get("text") or "").strip()
        if not literal or len(literal) > 80:
            continue
        role = b.get("type")
        bbox = b.get("bbox")
        margin = bbox and len(bbox) == 4 and (bbox[3] <= MARGIN_PERMILLE or bbox[1] >= 1000 - MARGIN_PERMILLE)
        possible = role in FURNITURE_TYPES or (role == "text" and (margin or not bbox) and not b.get("text_level"))
        if possible:
            evidence.add(literal)
        if possible and b.get("page_idx") is not None:
            pages[literal].add(b["page_idx"])

    starts = [0] + [m.end() for m in re.finditer("\n", md)]
    protected = set()
    for m in markdown_spans(md):
        protected.update(range(bisect_right(starts, m.start()), bisect_right(starts, m.end()-1)+1))
    for number, line in enumerate(md.split("\n"), 1):
        literal = line.strip()
        if number in protected or line.startswith(("    ", "\t")) or literal.startswith(("#", "|", ">", "<", "![")):
            continue
        if literal in evidence and len(pages[literal]) >= 2:
            _propose(suggestions, number, literal, "",
                     "PDF furniture and a body occurrence can share this text. Check the source occurrence before removing it.")
    return set()


def strip_furniture(text: str, blocks: list[dict] | None) -> tuple[str, int]:
    """Compatibility helper: furniture removal is reserved; retain all text."""
    remove = _furniture_lines(text, blocks, [])
    return "\n".join(line for i, line in enumerate(text.split("\n"), 1) if i not in remove), len(remove)


def _clean_spans(md, latex, accents, entities, suggestions=None, remove=()):
    # controls and furniture retain their public counter names, reserved at
    # zero while these edits require explicit review.
    report = dict(latex=0, accents=0, entities=0, controls=0,
                  suggestions=suggestions if suggestions is not None else [])
    # Dotless i after an accent or a split cedilla are independent OT1
    # extraction cues. Count prose only: code, math and addresses are literal.
    prose_parts, cursor = [], 0
    for _, start, end in _cleanup_spans(md):
        prose_parts.append(md[cursor:start])
        cursor = end
    prose_parts.append(md[cursor:])
    ot1_evidence = bool(re.search(r"[´`\u02ca\u02cb]ı|¸[cC]", "".join(prose_parts)))
    out, pos, line = [], 0, 1
    for kind, start, end in _cleanup_spans(md):
        prose = md[pos:start]
        out.append(_prose(prose, line, accents, report, remove, ot1_evidence))
        line += prose.count("\n")
        original = value = md[start:end]
        if kind == "destination" and line in remove:
            value = ""
        elif kind in ("display", "inline") and (latex or entities):
            delimiter = "$$" if kind == "display" else "$"
            body = original[len(delimiter):-len(delimiter)]
            if original.endswith(delimiter) and len(original) > 2*len(delimiter):
                candidate, reason = delivery_format(body, entities, latex)
                if kind == "inline" and PROSE_RUN.search(body):
                    reason = "The dollar-delimited reading may be prose or shell variables rather than mathematics."
                if latex and delimiter == "$$" and not reason:
                    candidate = "\n" + candidate.strip() + "\n"
                proposed = delimiter + candidate + delimiter
                if reason:
                    _propose(report["suggestions"], line, original, proposed, reason)
                else:
                    value = proposed
                    report["latex"] += int(latex and value != original)
                    report["entities"] += int(entities and "&" in body and html.unescape(body) != body)
        out.append(value)
        line += original.count("\n")
        pos = end
    out.append(_prose(md[pos:], line, accents, report, remove, ot1_evidence))
    return "".join(out), report


def prettify_latex(text: str) -> tuple[str, int]:
    out, report = _clean_spans(text, latex=True, accents=False, entities=False)
    return out, report["latex"]


def unescape_entities(text: str) -> tuple[str, int]:
    out, report = _clean_spans(text, latex=False, accents=False, entities=True)
    return out, report["entities"]


def strip_controls(text: str) -> tuple[str, int]:
    return CONTROL_RE.subn("", text)


def write_review(path: Path, raw_name: str | None, report: dict) -> None:
    payload = {"source_markdown": raw_name, "suggestions": report["suggestions"]}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def process(md: str, blocks: list[dict] | None = None, latex: bool = True, accents: bool = True,
            furniture: bool = True, entities: bool = True) -> tuple[str, dict]:
    suggestions = []
    remove = _furniture_lines(md, blocks, suggestions) if furniture else set()
    md, report = _clean_spans(md, latex, accents, entities, suggestions, remove)
    report["furniture"] = len(remove)
    report["lost_delimiters"] = len(LOST_DELIM_RE.findall(md))
    report["pending_review"] = len(suggestions)
    return md if md.endswith("\n") else md + "\n", report


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("markdown", type=Path, help="Markdown produced by pipeline/extract.py")
    ap.add_argument("--blocks", type=Path, help="the <name>.blocks.json sidecar (enables the furniture pass)")
    ap.add_argument("-o", "--out", type=Path, help="output file (default: overwrite the input)")
    ap.add_argument("--no-latex", action="store_true", help="keep the formula model's token spacing")
    ap.add_argument("--no-accents", action="store_true", help="do not repair split accents")
    ap.add_argument("--no-furniture", action="store_true", help="do not propose repeated page furniture for review")
    ap.add_argument("--no-entities", action="store_true", help="do not unescape HTML entities in formulas")
    ap.add_argument("--report", action="store_true", help="print the per-pass counts as JSON")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    md = args.markdown.read_text(encoding="utf-8")
    blocks = None
    if args.blocks is None:
        cand = args.markdown.with_suffix(".blocks.json")
        if cand.exists():
            blocks = json.loads(cand.read_text(encoding="utf-8"))
    else:
        blocks = json.loads(args.blocks.read_text(encoding="utf-8"))
    out, rep = process(md, blocks, latex=not args.no_latex, accents=not args.no_accents,
                       furniture=not args.no_furniture, entities=not args.no_entities)
    destination = args.out or args.markdown
    destination.write_text(out, encoding="utf-8", newline="\n")
    sidecar = destination.with_suffix(".cleanup.json")
    if rep["pending_review"] or sidecar.exists():
        source = os.path.relpath(args.markdown, destination.parent) if args.markdown.resolve() != destination.resolve() else None
        write_review(sidecar, source, rep)
    if args.report:
        print(json.dumps(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
