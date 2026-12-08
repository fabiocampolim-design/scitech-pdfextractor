# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Score an extracted Markdown file against a fixture's ground truth
(tests/fixtures/truth/<id>.json, produced by build_fixtures.py from spec.py).

    python tools/score.py --md out/F01_formulas.md --truth tests/fixtures/truth/F01_formulas.json
    python tools/score.py ... --json report.json

Metrics (all in [0, 1], higher is better, except `furniture_leaks` = count):
  text_word_sim     1 - word-level normalised edit distance, body text vs truth
                    paragraphs (math replaced by a placeholder on both sides)
  text_char_sim     difflib ratio on the same strings (cheap second opinion)
  headings          fraction of truth section titles that appear as # headings
  accents           fraction of accented words (NFC) found intact in the body
  furniture_leaks   number of running-header/footer strings found in the body
  formula_sim       mean token similarity over one-to-one formula matches,
                    with zero credit for missing expected occurrences
  formula_exact     fraction of expected occurrences matched exactly
  formula_layout_mismatches   matched readings with differing inline/display layout
  table_cells       mean, over truth tables, of the fraction of cells matched
                    at the same (row, col) after rowspan/colspan expansion
  table_shape       fraction of truth tables whose extracted grid has the same
                    row and column count
  table_missing     unmatched truth table positions, starting at 1
  table_extra       unmatched extracted table positions, starting at 1
  images            number of image references in the Markdown
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import sys
import unicodedata
from collections.abc import Sequence
from html.parser import HTMLParser
from math import lcm
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from latexnorm import canonical, levenshtein, similarity  # noqa: E402
from postprocess import SPANS  # noqa: E402

DISPLAY_RE = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
INLINE_RE = re.compile(r"(?<![\\$])\$(?!\$)((?:\\.|[^$\\\n])+?)(?<!\\)\$(?!\$)")
PIPE_SEPARATOR = re.compile(r"\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$", re.MULTILINE)
MAX_TABLE_CELLS = 10000


class TableGrid(list):
    """A usable partial grid with explicit diagnostics for malformed HTML."""

    def __init__(self, rows=(), diagnostics=()):
        super().__init__(rows)
        self.diagnostics = list(diagnostics)


class _TableParser(HTMLParser):
    """HTML table -> expanded grid (rowspan/colspan filled by repetition)."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[tuple[str, int, int]]] = []
        self._cell: list[str] | None = None
        self._span = (1, 1)
        self.diagnostics = []

    def _span_value(self, attrs, key):
        raw = attrs.get(key, "1") or "1"
        if not re.fullmatch(r"[0-9]+", str(raw)) or not str(raw).strip("0"):
            self.diagnostics.append(f"invalid {key}={raw!r}; using 1")
            return 1
        # Avoid converting an arbitrarily long untrusted integer.
        if len(str(raw).lstrip("0")) > 5:
            return MAX_TABLE_CELLS + 1
        return int(str(raw).lstrip("0") or "0")

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr":
            self.rows.append([])
        elif tag in ("td", "th"):
            self._cell = []
            self._span = (self._span_value(a, "rowspan"), self._span_value(a, "colspan"))
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")
        elif tag in ("sup", "sub") and self._cell is not None:
            self._cell.append("^{" if tag == "sup" else "_{")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            if not self.rows:
                self.rows.append([])
            self.rows[-1].append(("".join(self._cell), *self._span))
            self._cell = None
        elif tag in ("sup", "sub") and self._cell is not None:
            self._cell.append("}")

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def grid(self) -> list[list[str]]:
        grid: list[list[str | None]] = []
        width = 0
        for r, row in enumerate(self.rows):
            if (r + 1) * max(1, width) > MAX_TABLE_CELLS:
                self.diagnostics.append("table expansion exceeds 10000 cells")
                break
            while len(grid) <= r:
                grid.append([])
            c = 0
            for text, rs, cs in row:
                while c < len(grid[r]) and grid[r][c] is not None:
                    c += 1
                if max(len(grid), r + rs) * max(width, c + cs) > MAX_TABLE_CELLS:
                    self.diagnostics.append("table expansion exceeds 10000 cells")
                    return TableGrid([[x or "" for x in line] for line in grid if line], self.diagnostics)
                width = max(width, c + cs)
                for dr in range(rs):
                    while len(grid) <= r + dr:
                        grid.append([])
                    line = grid[r + dr]
                    while len(line) < c + cs:
                        line.append(None)
                    for dc in range(cs):
                        line[c + dc] = text
                c += cs
        width = max((len(g) for g in grid), default=0)
        return TableGrid([[(x or "") for x in g] + [""] * (width - len(g)) for g in grid if g], self.diagnostics)


def html_table_grid(html_text: str) -> list[list[str]]:
    p = _TableParser()
    p.feed(html_text)
    return p.grid()


def pipe_table_header(line: str, rule: str) -> bool:
    """A pipe header and delimiter row must identify the same columns."""
    return ("|" in line and "|" in rule and bool(PIPE_SEPARATOR.fullmatch(rule.strip()))
            and line.strip().removeprefix("|").removesuffix("|").count("|")
            == rule.strip().removeprefix("|").removesuffix("|").count("|"))


def pipe_table_grid(lines: list[str]) -> list[list[str]]:
    grid = []
    for index, ln in enumerate(lines):
        cells = [c.strip() for c in ln.strip().removeprefix("|").removesuffix("|").split("|")]
        if index == 1 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        grid.append(cells)
    return grid


def _collect_pipe_tables(text: str, tables: list) -> str:
    lines = text.splitlines(keepends=True)
    # Protect a Markdown-escaped pipe from column splitting. Literal entities
    # and escaped pipes are decoded to cell text after the grid is assembled.
    rows = [re.sub(r"\\[\\|]", lambda m: "&#124;" if m[0] == r"\|" else m[0], line)
            for line in lines]
    body = []
    i = 0
    while i < len(lines):
        if i + 1 < len(lines) and pipe_table_header(rows[i], rows[i + 1]):
            start = i
            i += 2
            while i < len(lines) and "|" in rows[i]:
                if HEADING_RE.match(rows[i]) or (i + 1 < len(lines) and pipe_table_header(rows[i], rows[i + 1])):
                    break
                i += 1
            grid = pipe_table_grid(rows[start:i])
            tables.append([[html.unescape(cell) for cell in row] for row in grid])
            body.append("\n")
        else:
            body.append(lines[i])
            i += 1
    return "".join(body)


def _extract_tables(md: str) -> tuple[list, str]:
    """Collect grids in document order and leave surrounding text for the other metrics."""
    tables, body = [], []
    start = 0
    for match in SPANS.finditer(md):
        if match.lastgroup not in ("fenced", "indented", "table"):
            continue
        body.append(_collect_pipe_tables(md[start:match.start()], tables))
        if match.lastgroup == "table" and match[0].lower().endswith("</table>"):
            tables.append(html_table_grid(match[0]))
            body.append(" ")
        else:
            body.append(match[0])
        start = match.end()
    body.append(_collect_pipe_tables(md[start:], tables))
    return tables, "".join(body)


def norm_text(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace("–", "-").replace("—", "-").replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_cell(s: str) -> str:
    s = norm_text(s)
    s = re.sub(r"<(sup|sub)>\s*(.*?)\s*</\1>", lambda m: ("^{" if m[1] == "sup" else "_{") + m[2] + "}", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    if "$" in s or "\\" in s:
        return canonical(s.replace("$", ""))
    # SI prefixes and separated digits carry scientific meaning. Normalize
    # layout around tokens without collapsing different printed readings.
    return " ".join(re.findall(r"[^\W\d_]+|\d+(?:\.\d+)?|[^\w\s]", s))


def parse_markdown(md: str) -> dict:
    """Split Markdown into what the metrics need."""
    tables, body = _extract_tables(md)
    display = [m.group(1).strip() for m in DISPLAY_RE.finditer(md)]
    body = DISPLAY_RE.sub(" ", body)             # display formulas are scored separately
    images = len(IMAGE_RE.findall(body))
    body = IMAGE_RE.sub(" ", body)
    headings = [norm_text(h[1]) for h in HEADING_RE.findall(body)]
    body = HEADING_RE.sub(" ", body)             # headings are scored separately
    inline = [m.group(1).strip() for m in INLINE_RE.finditer(body)]
    body = INLINE_RE.sub(" ◇ ", body)
    body = re.sub(r"<[^>]+>", " ", body)            # residual html (sup, br)
    body = re.sub(r"[*_`]{1,3}", "", body)          # emphasis markers
    return {"display": display, "inline": inline, "tables": tables, "images": images,
            "headings": headings, "body": norm_text(body)}


def truth_body(truth: dict) -> str:
    paras = [re.sub(r"\$[^$]+\$", " ◇ ", p) for p in truth["paragraphs"]]
    return norm_text(" ".join(paras))


def word_similarity(a: str, b: str) -> float:
    wa, wb = a.split(), b.split()
    if not wa and not wb:
        return 1.0
    return 1.0 - levenshtein(wa, wb) / max(len(wa), len(wb))


def _maximum_weight_pairs(weights: Sequence[Sequence[int]]) -> list[tuple[int, int]]:
    """Rectangular Hungarian assignment. Each index occurs in at most one pair."""
    if not weights or not weights[0]:
        return []
    if len(weights) > len(weights[0]):
        return [(row, col) for col, row in _maximum_weight_pairs(list(zip(*weights)))]

    # Minimize negative weights. Column 0 is the start of each augmenting path.
    rows, cols = len(weights), len(weights[0])
    row_potential = [0] * (rows + 1)
    col_potential = [0] * (cols + 1)
    owner = [0] * (cols + 1)
    for row in range(1, rows + 1):
        owner[0] = row
        col = 0
        used = [False] * (cols + 1)
        slack = [float("inf")] * (cols + 1)
        previous = [0] * (cols + 1)
        while owner[col]:
            used[col] = True
            active = owner[col]
            next_col = 0
            for candidate in range(1, cols + 1):
                if used[candidate]:
                    continue
                cost = -weights[active - 1][candidate - 1] - row_potential[active] - col_potential[candidate]
                if cost < slack[candidate]:
                    slack[candidate] = cost
                    previous[candidate] = col
                if slack[candidate] < slack[next_col]:
                    next_col = candidate
            delta = slack[next_col]
            for candidate in range(cols + 1):
                if used[candidate]:
                    row_potential[owner[candidate]] += delta
                    col_potential[candidate] -= delta
                else:
                    slack[candidate] -= delta
            col = next_col
        while col:
            parent = previous[col]
            owner[col] = owner[parent]
            col = parent
    return [(row - 1, col - 1) for col, row in enumerate(owner[1:], 1) if row]


def formula_scores(formulas: list[dict], extracted: dict) -> dict:
    observed = [(kind, index, latex) for kind in ("display", "inline")
                for index, latex in enumerate(extracted[kind], 1)]
    layouts = [{True: "display", False: "inline"}.get(f.get("display")) for f in formulas]
    expected_keys = [canonical(f["latex"]) for f in formulas]
    observed_keys = [canonical(latex) for _, _, latex in observed]
    similarities = [[similarity(f["latex"], latex) for _, _, latex in observed] for f in formulas]

    # Maximize exact matches first, then total token similarity. Layout breaks
    # ties. A common binary denominator preserves the existing float scores
    # exactly and lets each priority outrank every possible lower-priority gain.
    capacity = min(len(formulas), len(observed))
    scale = max((s.as_integer_ratio()[1] for row in similarities for s in row), default=1)
    exact_bonus = capacity * scale + 1
    weights = []
    for i, row in enumerate(similarities):
        values = []
        for j, sim in enumerate(row):
            exact = expected_keys[i] == observed_keys[j]
            content = exact_bonus * exact + int(sim * scale)
            same_layout = content > 0 and layouts[i] == observed[j][0]
            values.append(content * (capacity + 1) + same_layout)
        weights.append(values)
    matched = {i: j for i, j in _maximum_weight_pairs(weights) if weights[i][j] > 0}
    used = set(matched.values())
    per_item = [similarities[i][matched[i]] if i in matched else 0.0 for i in range(len(formulas))]
    exact_count = sum(expected_keys[i] == observed_keys[j] for i, j in matched.items())
    mismatches = []
    for i, j in sorted(matched.items()):
        kind, index, _ = observed[j]
        if layouts[i] is not None and layouts[i] != kind:
            mismatches.append({"truth_index": i + 1, "expected": layouts[i], "observed": kind,
                               "observed_index": index})

    count = len(formulas)
    observed_set = set(observed_keys)
    legacy_exact = sum(key in observed_set for key in expected_keys)
    legacy_sim = sum(max(row, default=0.0) for row in similarities)
    return {
        "formula_sim": round(sum(per_item) / count, 4) if count else 1.0,
        "formula_exact": round(exact_count / count, 4) if count else 1.0,
        "formula_per_item": [round(s, 3) for s in per_item],
        "formula_missing": [i + 1 for i in range(count) if i not in matched],
        "formula_extra": [{"layout": kind, "index": index} for j, (kind, index, _) in enumerate(observed)
                          if j not in used],
        "formula_layout_mismatches": mismatches,
        "formula_legacy": {"formula_sim": round(legacy_sim / count, 4) if count else 1.0,
                           "formula_exact": round(legacy_exact / count, 4) if count else 1.0},
    }


def table_scores(tables: list[dict], grids: list) -> dict:
    def normalized(grid):
        return [[norm_cell(cell) for cell in row] for row in grid]

    expected = [normalized(table["grid"]) for table in tables]
    observed = [normalized(grid) for grid in grids]
    sizes = [sum(map(len, grid)) for grid in expected]
    # Represent each table's fraction of correct cells on a common integer
    # scale. Shape breaks ties without outweighing a gain in cell content.
    scale = lcm(*(n or 1 for n in sizes))
    shape_stride = min(len(expected), len(observed)) + 1
    weights = []
    for grid, size in zip(expected, sizes):
        row_weights = []
        for candidate in observed:
            hits = nonempty_hits = 0
            for row, other_row in zip(grid, candidate):
                for cell, other in zip(row, other_row):
                    if cell == other:
                        hits += 1
                        nonempty_hits += bool(cell)
            if nonempty_hits:
                same_shape = list(map(len, grid)) == list(map(len, candidate))
                row_weights.append(hits * (scale // size) * shape_stride + same_shape)
            else:
                row_weights.append(0)
        weights.append(row_weights)
    matched = {i: j for i, j in _maximum_weight_pairs(weights) if weights[i][j]}
    used = set(matched.values())
    content = shape = 0
    for i, j in matched.items():
        cells, same_shape = divmod(weights[i][j], shape_stride)
        content += cells
        shape += same_shape
    return {
        "table_cells": round(content / (len(expected) * scale), 4) if expected else 1.0,
        "table_shape": round(shape / len(expected), 4) if expected else 1.0,
        "table_missing": [i + 1 for i in range(len(expected)) if i not in matched],
        "table_extra": [j + 1 for j in range(len(observed)) if j not in used],
    }


def score(md: str, truth: dict) -> dict:
    ex = parse_markdown(md)
    tb = truth_body(truth)
    # the extracted body also carries title/author/captions; compare on the
    # truth's own window by aligning with difflib and keeping the matched span
    body = ex["body"]
    sm = difflib.SequenceMatcher(None, body.split(), tb.split(), autojunk=False)
    blocks = [b for b in sm.get_matching_blocks() if b.size]
    if blocks:
        first, last = blocks[0], blocks[-1]
        words = body.split()
        lo = max(0, first.a - first.b)
        hi = min(len(words), last.a + last.size + (len(tb.split()) - (last.b + last.size)))
        window = " ".join(words[lo:hi])
    else:
        window = body
    text_word_sim = word_similarity(window, tb)
    text_char_sim = difflib.SequenceMatcher(None, window, tb, autojunk=False).ratio()

    body_low = body.lower()
    headings = [norm_text(s).lower() for s in truth["sections"]]
    found_h = sum(1 for s in headings if any(re.search(r"(?<!\w)" + re.escape(s) + r"(?!\w)", h.lower()) for h in ex["headings"]))
    headings_score = found_h / len(headings) if headings else 1.0

    acc = truth.get("accented_words", [])
    acc_found = sum(1 for w in acc if unicodedata.normalize("NFC", w) in body)
    accents = acc_found / len(acc) if acc else 1.0

    furniture = [norm_text(f).lower() for f in truth.get("furniture", [])]
    visible = " ".join([body_low, *(h.lower() for h in ex["headings"]),
                        *(norm_text(c).lower() for grid in ex["tables"] for row in grid for c in row)])
    furniture_leaks = sum(1 for f in furniture if f and f in visible)

    return {
        "id": truth.get("id"),
        "text_word_sim": round(text_word_sim, 4),
        "text_char_sim": round(text_char_sim, 4),
        "headings": round(headings_score, 4),
        "accents": round(accents, 4),
        "accents_found": f"{acc_found}/{len(acc)}",
        "furniture_leaks": furniture_leaks,
        **formula_scores(truth["formulas"], ex),
        **table_scores(truth["tables"], ex["tables"]),
        "images": ex["images"],
        "n_display_extracted": len(ex["display"]),
        "n_inline_extracted": len(ex["inline"]),
        "n_tables_extracted": len(ex["tables"]),
        "table_diagnostics": [issue for grid in ex["tables"] for issue in getattr(grid, "diagnostics", ())],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--md", required=True, type=Path)
    ap.add_argument("--truth", required=True, type=Path)
    ap.add_argument("--json", type=Path, help="write the report here as JSON")
    args = ap.parse_args()
    rep = score(args.md.read_text(encoding="utf-8"), json.loads(args.truth.read_text(encoding="utf-8")))
    if args.json:
        args.json.write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    for k, v in rep.items():
        if k == "formula_layout_mismatches":
            print(f"{k:26} {len(v)}")
            for item in v:
                print(f"  truth #{item['truth_index']} ({item['expected']}) matched "
                      f"{item['observed']} #{item['observed_index']}")
        elif k in ("formula_missing", "formula_extra"):
            print(f"{k:26} {len(v)}")
        elif k not in ("formula_per_item", "formula_legacy"):
            print(f"{k:26} {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
