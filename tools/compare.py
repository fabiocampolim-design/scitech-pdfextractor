# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Compare several engines' Markdown for the same PDF, spot by spot.

    python tools/compare.py mineru=out/mineru/paper.md quick=out/quick/paper.md docling=out/docling/paper.md \
        [--ref mineru] [--blocks out/mineru/paper.blocks.json] [--out paper.compare.md] [--json paper.compare.json]

The reference engine's Markdown is split into units (headings, paragraphs,
display formulas, tables); every other engine's units are aligned to them
(monotonic, tolerant of paragraphs split or joined differently); then each
spot is classified from pairwise agreement, judged on the aligned *group*
(so a paragraph one engine split in two is one comparison, not two):

    agree      every engine says the same thing (spacing, macro and
               paragraph-break differences are not disagreements; inline
               math rendered as plain text by an engine is not either)
    majority   most engines agree; the others differ or lack the unit
    disagree   no unique strict majority of mutually agreeing readings
    extra      a unit another engine produced that the reference lacks
    unchecked  fewer than two engines can be compared at this spot (an
               engine declared unable to produce this kind, e.g. formulas)

Each aligned reading retains the order, signs and units of its quantities.
Tables are compared by cell position. A short alternative can participate
where its display equation or table aligns. Engines whose output has no
usable text (a scan's text layer) are listed as empty and excluded. The
report lists critical spots first: disagreements with differing numbers,
disagreements, extras, then majorities; agreements are counted only.
Nothing is merged and nothing is chosen -- the reader gets the evidence
(docs/DESIGN.md 2.8).
"""
from __future__ import annotations

import argparse
import difflib
import html
import json
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from latexnorm import canonical, similarity as latex_similarity  # noqa: E402
from postprocess import SPANS, markdown_spans  # noqa: E402
from score import html_table_grid, pipe_table_grid, pipe_table_header  # noqa: E402

THRESHOLDS = {"heading": 0.9, "para": 0.9, "display": 0.95, "table": 0.9, "extra": 0.9}
ALIGN_THRESHOLD = 0.45
ALIGN_WINDOW = 8
MIN_WORDS = 20   # shorter alternatives can contribute individual structured readings
NUMBER_RE = re.compile(r"(?:[+\-±∓]\s*)?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+-]?\d+)?")
SUPERSCRIPT_DIGITS = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
NUMERIC_SUPERSCRIPT = re.compile(r"(?<=\d)[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+")
HTML_NUMERIC_SUPERSCRIPT = re.compile(r"(?<=\d)<sup>\s*([+−-]?\s*\d+)\s*</sup>", re.IGNORECASE)
SCIENTIFIC_NUMBER = re.compile(
    r"(?<![\d.])(?P<coefficient>\d+(?:[.,]\d+)?|\.\d+)"
    r"(?:[eE](?P<e_power>[+−-]?\d+)|\s*[×·⋅]\s*10\s*\^\s*"
    r"(?:\{\s*(?P<braced>[+−-]?\s*\d+)\s*\}|(?P<bare>[+−-]?\s*\d+)))"
    r"(?!\d|[.,]\d)")
WORD = r"[^\W\d_]+"
SUFFIX_RE = re.compile(r"\s*(%|°\s*[CFK]?|" + WORD + r"(?:\s*[/·⋅*]\s*" + WORD + r")*)")
OPERATORS = re.compile(r"[+\-±∓=<>≈≠≤≥×·÷]")
NEGATION = re.compile(r"\b(?:no(?!\.\s*\d)|not|never|without|cannot|none|neither|nor|nothing|nobody|nowhere)\b|n['’ʼ‘]t\b")
INLINE_RE = re.compile(r"(?<![\\$])\$(?!\$)((?:\\.|[^$\\\n])+?)(?<!\\)\$(?!\$)")
IMAGE_RE = re.compile(r"^!\[[^\]]*\]\([^)]*\)\s*$")
HEADING_RE = re.compile(r"^#{1,6}\s+")
MATH_TOKEN = "⟨m⟩"


@dataclass
class Unit:
    kind: str            # heading | para | display | table | image
    text: str
    index: int
    norm: str = ""       # comparison text: inline math as a placeholder, lower case
    words: list = field(default_factory=list)
    chars: str = ""      # alphanumeric characters only, inline math flattened (text kinds)
    grid: list | None = None
    cells: tuple = ()    # normalized table rows, including empty cells
    literal_code: bool = False
    diagnostics: tuple = ()


GREEK = {"alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
         "eta": "η", "theta": "θ", "vartheta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
         "xi": "ξ", "pi": "π", "rho": "ρ", "sigma": "σ", "tau": "τ", "upsilon": "υ", "phi": "φ", "varphi": "φ",
         "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
         "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω", "hbar": "ħ", "infty": "∞",
         "ell": "ℓ", "cdot": "·", "times": "×", "pm": "±", "mp": "∓", "prime": "′", "partial": "∂", "nabla": "∇",
         "approx": "≈", "neq": "≠", "ne": "≠", "leq": "≤", "geq": "≥", "le": "≤", "ge": "≥"}
_FORMAT_CMDS = re.compile(r"\\(?:mathrm|mathbf|mathit|mathcal|mathbb|mathsf|mathfrak|text|textrm|operatorname|left|right|hat|vec|bar|"
                          r"tilde|dot|ddot|overline|underline|displaystyle|big|Big|bigl|bigr|Bigl|Bigr|,|;|!|:)\b")


def _math_plain(latex: str) -> str:
    """A formula as an engine without math support would write it: canonical
    LaTeX with Greek names as letters and formatting commands dropped
    (`E_0 + i\\Gamma` -> `E_0+iΓ`; the caller strips punctuation)."""
    # Spaces inside a TeX text argument are printed. Keep them through the
    # math-mode canonicalizer so that e.g. metres times seconds stays distinct
    # from milliseconds. The marker is removed before any text is compared.
    latex = re.sub(r"(\\(?:text|textrm|mbox|textit|textbf|textsf|texttt|textnormal)\s*\{)([^{}]*)(\})",
                   lambda m: m[1] + re.sub(r"\s+", "\ue000", m[2].strip()) + m[3], latex)
    s = canonical(latex).replace("\ue000", " ")
    s = _FORMAT_CMDS.sub("", s)
    s = re.sub(r"\\([A-Za-z]+)", lambda m: GREEK.get(m.group(1), m.group(1)), s)
    return s


def _visible(text):
    """Normalize printed typography, excluding hidden HTML attributes."""
    text = re.sub(r"<(sup|sub)\b[^>]*>\s*(.*?)\s*</\1>",
                  lambda m: ("^{" if m[1].lower() == "sup" else "_{") + m[2] + "}", text, flags=re.I)
    text = re.sub(r"</?(?:span|a|u|b|i|em|strong|small|mark|s|del|ins|br)(?:\s[^<>]*|\s*/?)>", "", text, flags=re.I)
    text = html.unescape(text)
    # Expand presentation ligatures and the micro sign only. Mathematical
    # alphabets and superscript digits carry scientific meaning.
    text = "".join(unicodedata.normalize("NFKC", c) if "\ufb00" <= c <= "\ufb06" or c == "µ" else c for c in text)
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"(?<=\d)[–−](?=\d)", "-", text)
    return text


def _inline_math(text):
    return [m for m in markdown_spans(text) if m.lastgroup == "inline"]


def _replace_inline(text, replacement):
    parts, pos = [], 0
    for match in _inline_math(text):
        parts.extend((text[pos:match.start()], replacement(match[0][1:-1])))
        pos = match.end()
    parts.append(text[pos:])
    return "".join(parts)


def _plain(s: str, math: str = "placeholder", fold_case: bool = True) -> str:
    """Text with inline math reduced to a placeholder (or flattened with
    math="plain"), markdown emphasis dropped, whitespace collapsed, lower
    case. An engine that writes a formula as plain letters (E0 + iΓ) and
    one that writes LaTeX ($E_0 + i\\Gamma$) then compare on their prose,
    not on their notation."""
    s = _visible(s)
    s = re.sub(r"\b(\w+)n['’ʼ‘]t\b", lambda m: {"wo": "will", "sha": "shall", "ca": "can"}.get(m[1].lower(), m[1]) + " not", s, flags=re.I)
    s = re.sub(r"\bcannot\b", "can not", s, flags=re.I)
    if math == "plain":
        s = _replace_inline(s, lambda body: " " + _math_plain(body) + " ")
    else:
        s = _replace_inline(s, lambda body: " " + MATH_TOKEN + " ")
    s = re.sub(r"[*`]+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower() if fold_case else s


def _numeric_superscripts(text: str) -> str:
    text = HTML_NUMERIC_SUPERSCRIPT.sub(r"^{\1}", text)
    return NUMERIC_SUPERSCRIPT.sub(lambda m: "^{" + m[0].translate(SUPERSCRIPT_DIGITS) + "}", text)


def _scientific_numbers(text: str) -> str:
    """Compare explicit powers of ten as decimal strings, retaining mantissa precision."""
    def reading(match: re.Match) -> str:
        raw = "".join((match["e_power"] or match["braced"] or match["bare"]).split())
        digits = raw.lstrip("+−-").lstrip("0") or "0"
        sign = "-" if raw.startswith(("-", "−")) and digits != "0" else ""
        return match["coefficient"] + "e" + sign + digits

    text = SCIENTIFIC_NUMBER.sub(reading, _numeric_superscripts(text))
    # A bare power is also an explicit scientific reading. Do not turn its
    # exponent into an ordinary subtraction when flattening typography.
    return re.sub(r"(?<![\w.])10\s*\^\s*(?:\{\s*([+−-]?\s*\d+)\s*\}|([+−-]?\s*\d+))",
                  lambda m: "1e" + "".join((m[1] or m[2]).split()).replace("−", "-"), text)


def _chars(s: str) -> str:
    """Alphanumeric characters only (Unicode letters kept): tokenisation,
    spacing and punctuation differences between engines vanish."""
    text = _scientific_numbers(_plain(s, "plain", fold_case=False))
    # Short symbols, labels and mixed-case scientific names retain case.
    # Ordinary long words can differ in title/small-cap presentation.
    text = re.sub(r"[^\W\d_]+", lambda m: m[0] if len(m[0]) <= 4 or
                  (not m[0].islower() and not m[0].isupper() and not m[0].istitle())
                  else m[0].lower(), text)
    return re.sub(r"[\W_]+", "", text)


def _words_for_similarity(norm: str) -> list[str]:
    # the placeholder itself carries no information about agreement: an engine
    # without math support has the surrounding words only
    return [w for w in norm.split() if w != MATH_TOKEN]


def _surface(text: str) -> str:
    """Flatten inline typography while retaining case, operators and units."""
    text = _visible(text)
    text = _replace_inline(text, lambda body: " " + _math_plain(body) + " ")
    text = _scientific_numbers(text)
    return re.sub(r"[{}_^`]", " ", text).replace("−", "-")


def _cell_key(cell: str) -> tuple:
    # Separate words, numbers and symbols so that spaces around parentheses
    # or between a measurement and its unit do not affect equality.
    roles = tuple("script" + m[1] + (m[2] if m[2] is not None else m[3]) for m in re.finditer(
        r"([_^])\s*(?:\{([^{}]*)\}|([\w+−-]))", _scientific_numbers(cell)))
    return tuple(re.findall(WORD + r"|\d+|[^\w\s]", _surface(cell))) + roles


def _strip_display(s: str) -> str:
    s = s.strip()
    for a, b in (("$$", "$$"), ("\\[", "\\]")):
        if s.startswith(a):
            end = display_close(s, b, 2)
            if end is not None:
                expression = s[2:end - len(b)].strip()
                number = re.fullmatch(r"\s*\((\d+[a-z]?)\)\s*", s[end:])
                return expression + (r" \tag{" + number[1] + "}" if number else "")
    return s


def display_close(text, marker, start=0):
    """Find a real closing delimiter, even when printed numbering follows it."""
    pattern = r"(?<!\\)\$\$" if marker == "$$" else re.escape(marker)
    match = re.compile(pattern).search(text, start)
    return match.end() if match else None


_COMMENTS = re.compile(r"<!--.*?-->", re.DOTALL)


def has_reference_content(markdown: str) -> bool:
    return bool(_COMMENTS.sub("", markdown).strip())


def split_units(md: str) -> list[Unit]:
    """Split Markdown into comparison units in reading order."""
    md = _COMMENTS.sub("", md)   # Docling's "formula-not-decoded" markers and the like
    md = md.replace("\r\n", "\n")
    # Preserve the old unit indices, but never place an isolated scientific
    # reading on an example printed inside a code block.
    code_lines = set()
    if re.search(r"(?m)^(?: {0,3}(?:`{3}|~{3})| {4}|\t)", md):
        pos = line = 0
        for match in SPANS.finditer(md):
            if match.lastgroup not in ("fenced", "indented"):
                continue
            line += md.count("\n", pos, match.start())
            end = line + match[0].count("\n")
            code_lines.update(range(line, line + len(match[0].splitlines())))
            pos, line = match.end(), end
    lines = md.split("\n")
    units: list[Unit] = []
    i, n = 0, len(lines)

    def add(kind, text, grid=None):
        u = Unit(kind, text.strip(), len(units), literal_code=start_line in code_lines)
        if kind == "display":
            u.norm = canonical(_numeric_superscripts(_strip_display(u.text)))
            u.words = [u.norm]
        elif kind == "table":
            u.grid = grid or []
            u.diagnostics = tuple(getattr(grid, "diagnostics", ()))
            u.cells = tuple(tuple(_cell_key(c) for c in row) for row in u.grid)
            u.norm = " | ".join("".join(c) for row in u.cells for c in row)
            u.words = u.norm.split()
        else:
            u.norm = _plain(u.text)
            u.words = _words_for_similarity(u.norm)
            u.chars = _chars(u.text)
        units.append(u)

    def pipe_table_at(pos):
        line = lines[pos].strip()
        return (line.startswith("|") and line.endswith("|") and line.count("|") > 1) or (
            pos + 1 < n and pipe_table_header(line, lines[pos + 1])
        )

    while i < n:
        start_line = i
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if HEADING_RE.match(s):
            add("heading", HEADING_RE.sub("", s))
            i += 1
            continue
        if IMAGE_RE.match(s):
            add("image", s)
            i += 1
            continue
        if s.startswith("$$") or s.startswith("\\["):
            close = "$$" if s.startswith("$$") else "\\]"
            buf = [s]
            if display_close(s, close, 2) is None:
                i += 1
                while i < n:
                    buf.append(lines[i].strip())
                    if display_close(lines[i], close) is not None:
                        break
                    i += 1
            text = "\n".join(buf)
            stop = display_close(text, close, 2)
            tail = text[stop:].strip() if stop is not None else ""
            if stop is not None:
                number = re.fullmatch(r"\((\d+[a-z]?)\)", tail)
                if tail and not number:
                    # Preserve unexpected same-line text as an ordinary unit.
                    add("display", text[:stop])
                    add("para", tail)
                    i += 1
                    continue
            add("display", text)
            i += 1
            continue
        if s.lower().startswith("<table"):
            buf = [s]
            while "</table>" not in buf[-1].lower() and i + 1 < n:
                i += 1
                buf.append(lines[i].strip())
            html_text = "\n".join(buf)
            add("table", html_text, html_table_grid(_numeric_superscripts(html_text)))
            i += 1
            continue
        if pipe_table_at(i):
            # The outer pipes are optional in a Markdown table with a header rule.
            outer_optional = i + 1 < n and pipe_table_header(s, lines[i + 1])
            buf = []
            while i < n and (lines[i].strip().startswith("|") or (outer_optional and "|" in lines[i])):
                buf.append(lines[i].strip())
                i += 1
            add("table", "\n".join(buf), pipe_table_grid(buf))
            continue
        buf = [s]
        i += 1
        while i < n:
            t = lines[i].strip()
            if not t or HEADING_RE.match(t) or t.startswith("$$") or t.startswith("\\[") \
                    or t.lower().startswith("<table") or pipe_table_at(i) or IMAGE_RE.match(t):
                break
            buf.append(t)
            i += 1
        add("para", " ".join(buf))
    return units


def _ratio(a: list[str], b: list[str]) -> float:
    if not a and not b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()


def _containment(a: list[str], b: list[str]) -> float:
    """How much of the shorter word list appears, in order, in the longer."""
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if not short:
        return 0.0
    m = difflib.SequenceMatcher(None, short, long_, autojunk=False)
    return sum(bl.size for bl in m.get_matching_blocks()) / len(short)


def unit_similarity(a: Unit, b: Unit) -> float:
    if a.kind == "display" and b.kind == "display":
        return latex_similarity(a.norm, b.norm)
    if a.kind == "table" and b.kind == "table":
        matched = total = 0
        for ra, rb in zip_longest(a.cells, b.cells, fillvalue=()):
            matched += sum(ca == cb for ca, cb in zip(ra, rb))
            total += max(len(ra), len(rb))
        return matched / total if total else 1.0
    if a.chars or b.chars:
        # character level: tokenisation, punctuation and notation differences vanish
        if not a.chars or not b.chars:
            return 0.0
        return difflib.SequenceMatcher(None, a.chars, b.chars, autojunk=False).ratio()
    return _ratio(a.words, b.words)


@dataclass
class Group:
    ref: list[int]
    other: list[int]
    sim: float = 0.0


def _concat(units: list[Unit], idx: list[int]) -> Unit:
    if len(idx) == 1:
        return units[idx[0]]
    kind = units[idx[0]].kind
    u = Unit(kind, "\n\n".join(units[k].text for k in idx), idx[0])
    u.norm = " ".join(units[k].norm for k in idx)
    u.words = [w for k in idx for w in units[k].words]
    u.chars = "".join(units[k].chars for k in idx)
    return u


def _candidate_score(r: Unit, o: Unit) -> float:
    if r.kind == o.kind == "table":
        # Shared cells can locate a seriously reordered table. Its
        # positional similarity and verdict are computed independently.
        rc, oc = (Counter(c for row in u.cells for c in row if c) for u in (r, o))
        s = 2 * (rc & oc).total() / max(1, rc.total() + oc.total())
    elif r.kind in ("display", "table") or o.kind in ("display", "table"):
        s = unit_similarity(r, o) if r.kind == o.kind else 0.0
    else:
        s = 0.5 * _ratio(r.words, o.words) + 0.5 * _containment(r.words, o.words)
    return s + (0.1 if r.kind == o.kind else 0.0)


def align(ref: list[Unit], oth: list[Unit]) -> list[Group]:
    """Monotonic alignment of `oth` units onto `ref` units; a unit may be
    grouped with neighbours when the other engine split or joined
    paragraphs differently. Unmatched other units become Group([], [k])."""
    groups: list[Group] = []
    i = j = 0

    def extend_forward(r: Unit, O: list[int], score: float) -> tuple[list[int], float]:
        """Append following other units while the match improves; up to two
        short units (a running header at a page break) may be stepped over."""
        while r.kind == "para" and oth[O[0]].kind == "para":
            nxt, hops = O[-1] + 1, []
            while nxt < len(oth) and len(hops) < 2 and len(oth[nxt].words) < 6 and oth[nxt].kind == oth[O[0]].kind:
                hops.append(nxt)
                nxt += 1
            found = False
            for cand in ([O[-1] + 1] if hops else []) + [nxt]:
                if cand >= len(oth) or oth[cand].kind != oth[O[0]].kind:
                    continue
                s2 = unit_similarity(r, _concat(oth, O + [cand]))
                if s2 > score + 1e-9:
                    O, score, found = O + [cand], s2, True
                    break
            if not found:
                break
        return O, score

    while i < len(ref):
        r = ref[i]
        best = None      # (jj, O, score): the start unit and the forward-joined group it begins
        for jj in range(j, min(len(oth), j + ALIGN_WINDOW)):
            o = oth[jj]
            if r.kind == "image" or o.kind == "image" or _candidate_score(r, o) <= ALIGN_THRESHOLD:
                continue
            O, score = extend_forward(r, [jj], unit_similarity(r, o))
            # the other engine may have split off the *beginning* of this unit
            # into units we would otherwise report as extras: pull them in
            while r.kind == o.kind == "para" and O[0] - 1 >= j and oth[O[0] - 1].kind == "para":
                s2 = unit_similarity(r, _concat(oth, [O[0] - 1] + O))
                if s2 <= score + 1e-9:
                    break
                O.insert(0, O[0] - 1)
                score = s2
            if best is None or score > best[2] + 1e-9:
                best = (O[0], O, score)
        if best is None:
            groups.append(Group([i], []))
            i += 1
            continue
        jj, O, cur = best
        for k in range(j, jj):
            groups.append(Group([], [k]))
        R = [i]
        i, j = i + 1, O[-1] + 1
        while True:
            # extend the other side (their paragraph continues after a page break)
            O2, s = extend_forward(_concat(ref, R), O, cur)
            if O2 != O:
                O, cur, j = O2, s, O2[-1] + 1
                continue
            # extend the reference side; a paragraph the other engine joined
            # across a display formula it did not decode is still one paragraph
            nxt = i
            if ref[R[0]].kind == "para":
                while nxt < len(ref) and ref[nxt].kind in ("display", "image"):
                    nxt += 1
            if nxt < len(ref) and ref[nxt].kind == ref[R[0]].kind == oth[O[0]].kind == "para":
                s = unit_similarity(_concat(ref, R + [nxt]), _concat(oth, O))
                if s > cur + 1e-9:
                    for k in range(i, nxt):
                        groups.append(Group([k], []))
                    R.append(nxt)
                    i = nxt + 1
                    cur = s
                    continue
            break
        for k in range(O[0], O[-1] + 1):       # stepped-over furniture becomes an (ignorable) extra
            if k not in O:
                groups.append(Group([], [k]))
        groups.append(Group(R, O, round(cur, 4)))
    for k in range(j, len(oth)):
        groups.append(Group([], [k]))
    return groups


def _usable_structure(u):
    if u.literal_code:
        return False
    if u.kind == "display":
        return bool(u.norm and _strip_display(u.text) != u.text)
    if u.kind != "table" or not any(
        cell.strip() and not re.fullmatch(r":?-{2,}:?", cell.strip())
        for row in u.grid for cell in row
    ):
        return False
    if u.text.lower().startswith("<table"):
        return u.text.lower().endswith("</table>")
    return any(len(row) > 1 for row in u.grid) or len(u.text.splitlines()) > 1


def _align_fragments(ref, fragments):
    """An isolated reading has no prose anchors. Withhold ambiguous placements."""
    candidates = [(i, u) for i, u in enumerate(ref) if _usable_structure(u)]
    matches = {}
    for j, fragment in enumerate(fragments):
        scores = [(_candidate_score(u, fragment), unit_similarity(u, fragment), i)
                  for i, u in candidates if u.kind == fragment.kind]
        scores.sort(reverse=True)
        if scores and scores[0][0] > ALIGN_THRESHOLD and (len(scores) == 1 or scores[0][:2] != scores[1][:2]):
            matches[j] = scores[0][2]
    claims = Counter(matches.values())
    for j in range(len(fragments)):
        i = matches.get(j)
        yield Group([i] if i is not None and claims[i] == 1 else [], [j])


@dataclass
class Spot:
    kind: str
    index: int
    ref_text: str
    verdict: str                       # agree | majority | disagree | extra | unchecked
    per_engine: dict = field(default_factory=dict)    # engine -> text or None
    sims: dict = field(default_factory=dict)          # engine -> similarity to reference
    faltering: list = field(default_factory=list)
    numbers_differ: list = field(default_factory=list)
    engine: str | None = None          # for extras: who produced it
    page: int | None = None
    bbox: list | None = None

    def as_dict(self) -> dict:
        return {"kind": self.kind, "index": self.index, "verdict": self.verdict, "engine": self.engine,
                "page": self.page, "bbox": self.bbox, "ref_text": self.ref_text, "per_engine": self.per_engine,
                "sims": self.sims, "faltering": self.faltering, "numbers_differ": self.numbers_differ}


@dataclass
class Report:
    reference: str
    engines: list
    spots: list
    counts: dict | None
    empty: list = field(default_factory=list)   # engines excluded from comparison
    structured_only: list = field(default_factory=list)
    reference_candidates: list[str] | None = None
    diagnostics: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        result = {"reference": self.reference, "engines": self.engines, "empty": self.empty,
                  "counts": self.counts, "spots": [s.as_dict() for s in self.spots]}
        if self.structured_only:
            result["structured_only"] = self.structured_only
        if self.diagnostics:
            result["diagnostics"] = self.diagnostics
        if self.reference_candidates is not None:
            result.update(status="reference_required", reference_candidates=self.reference_candidates)
        return result


def _quantities(text: str) -> list[tuple[str, str, str]]:
    """Ordered readings, with their nearby words or variable and unit."""
    out = []
    previous = 0
    for match in NUMBER_RE.finditer(text):
        value = re.sub(r"\s+", "", match[0]).replace("E", "e")
        suffix = SUFFIX_RE.match(text, match.end())
        unit = re.sub(r"\s+", "", suffix[1]) if suffix else ""
        # Keep a short left context to distinguish readings such as "sample
        # A required 5 mV" and "sample B required 5 mV" in the same paragraph.
        context = " ".join(re.findall(WORD, text[previous:match.start()])[-3:])
        out.append((context, value, unit))
        previous = match.end()
    return out


def _number_gap(left: str, right: str) -> set[str]:
    gaps = set()
    for a, b in zip_longest(_quantities(left), _quantities(right)):
        if a == b:
            continue
        if a and b and a[1] == b[1]:
            # An equal value attached to a different unit or variable is a
            # conflict. Show the two readings so the difference is visible.
            for context, value, unit in (a, b):
                gaps.add(" ".join(filter(None, [context, value, unit])))
        else:
            gaps.update(item[1] for item in (a, b) if item)
    return gaps


def _formula_key(latex: str) -> tuple:
    # The alignment normalizer omits printed equation tags and text-mode
    # spaces. Include those separately in the agreement decision.
    return (canonical(_numeric_superscripts(latex)), tuple(re.findall(r"\\tag\s*\{([^{}]*)\}", latex)),
            tuple(" ".join(t.split()) for t in re.findall(r"\\(?:text|textrm)\s*\{([^{}]*)\}", latex)))


def _inline_conflict(a: str, b: str) -> bool:
    if re.search(r"<(?:sup|sub)\b", a + b, re.I):
        def roles(text):
            return [(m[1], canonical(m[2] if m[2] is not None else m[3])) for m in re.finditer(
                r"([_^])\s*(?:\{([^{}]*)\}|([\w+−-]))", _visible(text))]
        if roles(a) != roles(b):
            return True
    left, right = ([m[0][1:-1] for m in _inline_math(text)] for text in (a, b))
    # A plain-text engine may have flattened an expression. When both mark
    # the same number of formulas, compare the expressions themselves.
    return bool(left) and len(left) == len(right) and any(
        _formula_key(x) != _formula_key(y) for x, y in zip(left, right))


def _negations(normalized_prose: str) -> list[str]:
    """Read the English negation markers in order, including contracted 'not'."""
    return ["not" if word in ("cannot", "n't", "n’t") else word
            for word in NEGATION.findall(normalized_prose)]


def _agree(kind: str, a: Unit, b: Unit) -> tuple[bool, float, set[str]]:
    sim = unit_similarity(a, b)
    if kind == "table":
        gaps = set()
        same = a.cells == b.cells and not a.diagnostics and not b.diagnostics
        for ra, rb in zip_longest(a.grid or [], b.grid or [], fillvalue=()):
            for ca, cb in zip_longest(ra, rb, fillvalue=""):
                if ca != cb:
                    gaps.update(_number_gap(_surface(ca), _surface(cb)))
                    if _inline_conflict(ca, cb):
                        same = False
        return same and not gaps, sim, gaps
    if kind == "display":
        left, right = _strip_display(a.text), _strip_display(b.text)
        gaps = _number_gap(_surface(_math_plain(left)), _surface(_math_plain(right)))
        left_key, right_key = _formula_key(left), _formula_key(right)
        gaps.update(_number_gap(" ".join(left_key[1]), " ".join(right_key[1])))
        return left_key == right_key and not gaps, sim, gaps

    a_surface, b_surface = _surface(a.text), _surface(b.text)
    gaps = _number_gap(a_surface, b_surface)
    # Similarity locates readings; it cannot certify a missing sentence or a
    # changed word. Agreement permits formatting/tokenization differences,
    # while retaining all printed letters and digits in their original order.
    ok = (a.chars == b.chars and _negations(a.norm) == _negations(b.norm)
          and not _inline_conflict(a.text, b.text)
          and OPERATORS.findall(a_surface) == OPERATORS.findall(b_surface))
    return ok and not gaps, sim, gaps


def _consensus(agreements: dict[str, set[str]]) -> tuple[str, set[str]]:
    """Only a unique maximal set of mutually agreeing participants can win."""
    n = len(agreements)
    if all(len(peers) == n for peers in agreements.values()):
        return "agree", set(agreements)
    winners = []

    def visit(group: set, remaining: set, excluded: set) -> None:
        if len(group) + len(remaining) <= n // 2 or len(winners) > 1:
            return
        if not remaining and not excluded:
            winners.append(group)
            return
        # A maximal clique extending this group contains the pivot or at least
        # one participant who disagrees with the pivot.
        pivot = max(remaining | excluded, key=lambda k: len(agreements[k] & remaining))
        for k in (remaining - agreements[pivot]) | ({pivot} & remaining):
            peers = agreements[k] - {k}
            visit(group | {k}, remaining & peers, excluded & peers)
            remaining.remove(k)
            excluded.add(k)

    visit(set(), set(agreements), set())
    if len(winners) == 1:
        return "majority", winners[0]
    return "disagree", set()


def _locate(units: list[Unit], blocks: list[dict] | None) -> dict[int, tuple[int, list]]:
    """Map reference unit index -> (page_idx, bbox) using a MinerU sidecar."""
    if not blocks:
        return {}

    def block_text(b: dict) -> str:
        parts = [b.get("text", "") or "", b.get("table_body", "") or ""]
        for key in ("image_caption", "table_caption", "image_footnote", "table_footnote"):
            parts.extend(b.get(key, []) or [])
        return " ".join(p for p in parts if p)

    def score(u: Unit, b: dict, words: list[str]) -> float:
        if u.kind == "display":
            if b.get("type") not in ("equation", "interline_equation"):
                return 0.0
            return latex_similarity(u.norm, canonical(_strip_display(b.get("text", ""))))
        head = u.words[:20]
        if not head or not words or len(words) < 0.5 * len(head):
            return 0.0
        m = difflib.SequenceMatcher(None, head, words, autojunk=False)
        return sum(bl.size for bl in m.get_matching_blocks()) / len(head)

    where: dict[int, tuple[int, list]] = {}
    j = 0
    texts = [(_words_for_similarity(_plain(block_text(b))), b) for b in blocks]
    for u in units:
        if u.kind == "image" or not u.words:
            continue
        # a strong match may be far ahead (blocks the Markdown skipped); a weak
        # one only counts when it is near, or the pointer jumps past everything
        hit = None
        for jj in range(j, min(len(texts), j + 40)):
            s = score(u, texts[jj][1], texts[jj][0])
            if s >= 0.8 or (s >= 0.5 and jj - j < 6):
                hit = jj
                break
        if hit is not None:
            b = texts[hit][1]
            where[u.index] = (b.get("page_idx", 0), b.get("bbox"))
            j = hit + 1
    return where


def compare(mds: dict[str, str], reference: str, blocks: list[dict] | None = None,
            skip_kinds: dict[str, set] | None = None) -> Report:
    """skip_kinds: engine -> unit kinds it is declared unable to produce
    (e.g. {"docling": {"display"}}); such an engine is left out of the
    verdict at those spots instead of being counted as faltering."""
    if reference not in mds:
        raise ValueError(f"reference engine '{reference}' not among {list(mds)}")
    if not has_reference_content(mds[reference]):
        candidates = [k for k, reading in mds.items() if has_reference_content(reading)]
        return Report(reference, [], [], None, empty=[k for k in mds if k not in candidates],
                      reference_candidates=candidates)
    skip_kinds = skip_kinds or {}
    units = {k: split_units(v) for k, v in mds.items()}
    diagnostics = {k: [issue for unit in reading for issue in unit.diagnostics]
                   for k, reading in units.items() if any(u.diagnostics for u in reading)}
    ref_units = units[reference]
    empty, structured_only = [], []
    for k, reading in units.items():
        if k == reference or sum(len(_plain(u.text, "plain").split()) for u in reading if u.kind in ("para", "heading") and not u.literal_code) >= MIN_WORDS:
            continue
        units[k] = [u for u in reading if u.kind not in skip_kinds.get(k, ()) and _usable_structure(u)]
        if units[k]:
            structured_only.append(k)
        else:
            empty.append(k)
    others = [k for k in mds if k != reference and k not in empty]
    engines = [reference] + others
    # per engine: ref index -> its alignment group
    aligned: dict[str, dict[int, Group]] = {}
    extras: list[Spot] = []
    ref_chars = "".join(u.chars for u in ref_units)

    def reference_has(o: Unit) -> bool:
        """The reference contains this text somewhere (moved by reading order,
        or joined into a paragraph the alignment did not reach): not an omission."""
        if not o.chars:
            return False
        if o.chars in ref_chars:
            return True
        return False

    for k in others:
        m: dict[int, Group] = {}
        # page furniture the reference removed on purpose repeats within the
        # other engine's own output; a stray symbol from a figure has no words
        seen: dict[str, int] = {}
        for o in units[k]:
            seen[o.norm] = seen.get(o.norm, 0) + 1
        groups = _align_fragments(ref_units, units[k]) if k in structured_only else align(ref_units, units[k])
        for g in groups:
            if not g.ref:
                o = units[k][g.other[0]]
                if o.kind in skip_kinds.get(k, set()):
                    continue
                if o.kind in ("display", "table") or (o.kind != "image" and o.words
                                                       and len(o.chars) > 1 and seen.get(o.norm, 0) < 2 and not reference_has(o)):
                    extras.append(Spot("extra", o.index, o.text, "extra", {k: o.text}, {}, [], [], k))
                continue
            for ri in g.ref:
                m[ri] = g
        aligned[k] = m
    located = _locate(ref_units, blocks)
    spots: list[Spot] = []
    counts = {"agree": 0, "majority": 0, "disagree": 0, "extra": len(extras), "alone": 0, "unchecked": 0}
    for u in ref_units:
        if u.kind == "image":
            continue
        # per engine: the aligned group's two sides (reference side may span several ref units)
        sides: dict[str, tuple[Unit, Unit | None, tuple]] = {}
        per_engine: dict[str, str | None] = {reference: u.text}
        participants = [reference]
        for k in others:
            if k in structured_only and u.index not in aligned[k]:
                continue
            if u.kind in skip_kinds.get(k, set()):
                per_engine[k] = None
                continue
            participants.append(k)
            g = aligned[k].get(u.index)
            if g is None or not g.other:
                per_engine[k] = None
                sides[k] = (u, None, (u.index,))
                continue
            o = _concat(units[k], g.other)
            per_engine[k] = o.text
            sides[k] = (_concat(ref_units, g.ref), o, tuple(g.ref))
        n = len(participants)
        page, bbox = located.get(u.index, (None, None))
        if n < 2:
            counts["unchecked"] += 1
            spots.append(Spot(u.kind, u.index, u.text, "unchecked", per_engine, {}, [], [], None, page, bbox))
            continue
        if all(sides[k][1] is None for k in participants if k != reference):
            # nobody contradicts the reference; the others simply have nothing here
            counts["alone"] += 1
            spots.append(Spot(u.kind, u.index, u.text, "alone", per_engine, {}, [k for k in participants if k != reference],
                              [], None, page, bbox))
            continue
        agree_with_ref: dict[str, bool] = {}
        sims: dict[str, float] = {}
        gaps: set[str] = set()
        for k in others:
            if k not in sides:
                continue
            r_side, o_side, _ = sides[k]
            if o_side is None:
                agree_with_ref[k] = False
                continue
            ok, sim, gap = _agree(u.kind, r_side, o_side)
            agree_with_ref[k], sims[k] = ok, round(sim, 3)
            gaps.update(gap)
        agree_m = {a: {a} for a in participants}
        for k, ok in agree_with_ref.items():
            if ok:
                agree_m[reference].add(k)
                agree_m[k].add(reference)
        non_ref = [k for k in participants if k != reference and sides[k][1] is not None]
        for x in range(len(non_ref)):
            for y in range(x + 1, len(non_ref)):
                a, b = non_ref[x], non_ref[y]
                aa, bb = sides[a][1], sides[b][1]
                if sides[a][2] != sides[b][2]:
                    # Compare both alternatives over the same reference
                    # paragraphs even if just one joined them at a page break.
                    scope = set(sides[a][2]) | set(sides[b][2])
                    expanded = []
                    for k in (a, b):
                        groups = [aligned[k][i] for i in scope]
                        if any(not g.other or not scope.issuperset(g.ref) for g in groups):
                            break
                        expanded.append(_concat(units[k], sorted({j for g in groups for j in g.other})))
                    if len(expanded) != 2:
                        continue
                    aa, bb = expanded
                ok, _, gap = _agree(u.kind, aa, bb)
                gaps.update(gap)
                if ok:
                    agree_m[a].add(b)
                    agree_m[b].add(a)
        verdict, best = _consensus(agree_m)
        faltering = [k for k in participants if k not in best] if best else []
        counts[verdict] += 1
        spots.append(Spot(u.kind, u.index, u.text, verdict, per_engine, sims, faltering, sorted(gaps), None, page, bbox))
    spots.extend(extras)
    return Report(reference, engines, spots, counts, empty, structured_only, diagnostics=diagnostics)


_RANK = {"disagree": 0, "extra": 1, "alone": 2, "majority": 3, "unchecked": 4, "agree": 5}


def critical_first(rep: Report) -> list[Spot]:
    return sorted(rep.spots, key=lambda s: (_RANK[s.verdict], 0 if s.numbers_differ else 1, s.index))


def _short(text: str | None, n: int | None = 240) -> str:
    if text is None:
        return "(missing)"
    t = " ".join(text.split())
    return t if n is None or len(t) <= n else t[:n] + " …"


def reference_message(reference, candidates):
    reason = f"The selected reference ({reference}) has no content to compare."
    if candidates:
        return reason + " Choose a reference in the review page or rerun with --ref ENGINE. Available: " + ", ".join(candidates) + "."
    return reason + " Supply another engine reading of this PDF to choose a reference."


def render_report(rep: Report, title: str = "") -> str:
    if rep.reference_candidates is not None:
        return f"# Engine comparison{(': ' + title) if title else ''}\n\n" + reference_message(rep.reference, rep.reference_candidates) + "\n"
    c = rep.counts
    lines = [f"# Engine comparison{(': ' + title) if title else ''}", "",
             f"engines: {', '.join(rep.engines)} (reference: {rep.reference})"
             + (f"; structured readings only: {', '.join(rep.structured_only)}" if rep.structured_only else "")
             + (f"; empty: {', '.join(rep.empty)} (no usable text, excluded from the verdicts)" if rep.empty else ""),
             f"spots: {c['agree']} agree, {c['majority']} majority, {c['disagree']} disagree, {c['extra']} extra, "
             f"{c.get('alone', 0)} alone"
             + (f", {c['unchecked']} unchecked" if c.get("unchecked") else ""), ""]
    ordered = critical_first(rep)
    for engine, issues in rep.diagnostics.items():
        lines += [f"Parser warnings ({engine}): " + "; ".join(issues), ""]
    extras_heading = "EXTRA — unmatched alternative readings" if rep.structured_only else "EXTRA — content the reference lacks"
    for verdict, heading in (("disagree", "DISAGREE — no unique strict majority"),
                             ("extra", extras_heading),
                             ("alone", "ALONE — only the reference has this unit; the others have nothing there"),
                             ("majority", "MAJORITY — most agree, some falter")):
        group = [s for s in ordered if s.verdict == verdict]
        if not group:
            continue
        lines += [f"## {heading} ({len(group)})", ""]
        for s in group:
            loc = f" p{s.page + 1}" if s.page is not None else ""
            head = f"### #{s.index} {s.kind}{loc}"
            if s.numbers_differ:
                head += f"  numbers differ: {', '.join(s.numbers_differ[:12])}"
            if s.faltering and verdict == "majority":
                head += f"  faltering: {', '.join(s.faltering)}"
            if verdict == "alone":
                head += f"  missing in: {', '.join(s.faltering)}"
            lines.append(head)
            if verdict == "extra":
                lines.append(f"- **{s.engine}**: {_short(s.per_engine[s.engine], None)}")
            elif verdict == "alone":
                lines.append(f"- **{rep.reference}**: {_short(s.ref_text)}")
            else:
                for k in rep.engines:
                    if k not in s.per_engine:
                        continue
                    sim = f" ({s.sims[k]:.2f})" if k in s.sims else ""
                    lines.append(f"- **{k}**{sim}: {_short(s.per_engine.get(k), None)}")
            lines.append("")
    lines += [f"## AGREE ({c['agree']})", "", "All participating readings passed the pairwise comparison at these spots.", ""]
    if c.get("unchecked"):
        lines += [f"## UNCHECKED ({c['unchecked']})", "",
                  "Only one engine participates at these spots.", ""]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", help="engine=path.md pairs; the first is the reference unless --ref")
    ap.add_argument("--ref", help="reference engine key (default: the first input)")
    ap.add_argument("--blocks", type=Path, help="reference engine's .blocks.json (adds page numbers)")
    ap.add_argument("--no-formulas", default="", help="comma list of engines that do not produce formulas (skipped at display-formula spots)")
    ap.add_argument("--out", type=Path, help="write the Markdown report here")
    ap.add_argument("--json", type=Path, help="write the full report as JSON here")
    ap.add_argument("--title", default="")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    mds = {}
    for item in args.inputs:
        if "=" not in item:
            print(f"error: expected engine=path, got {item}", file=sys.stderr)
            return 1
        k, p = item.split("=", 1)
        mds[k] = Path(p).read_text(encoding="utf-8")
    ref = args.ref or next(iter(mds))
    if ref not in mds:
        print(f"Unknown reference {ref!r}. Available engine keys: {', '.join(mds)}.", file=sys.stderr)
        return 2
    blocks = json.loads(args.blocks.read_text(encoding="utf-8")) if args.blocks and args.blocks.exists() else None
    skip = {k.strip(): {"display"} for k in args.no_formulas.split(",") if k.strip()}
    rep = compare(mds, ref, blocks, skip)
    text = render_report(rep, args.title)
    if args.out:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    else:
        print(text)
    if args.json:
        args.json.write_text(json.dumps(rep.as_dict(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if rep.reference_candidates is not None:
        if args.out:
            print(reference_message(ref, rep.reference_candidates), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
