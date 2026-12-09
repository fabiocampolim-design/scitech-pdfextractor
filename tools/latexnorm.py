# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Canonical form for LaTeX formulas so that two spellings of the same
mathematics compare equal:

    0 . 2  ==  0.2            \\frac { a } { b }  ==  \\frac{a}{b}
    a { } _ { n }  ==  a_n     \\mathrm { e V }  ==  \\mathrm{eV}
    { \\frac{a}{b} } == \\frac{a}{b}     (redundant grouping braces)
    \\tag{4}, \\displaystyle, \\, \\; \\! \\quad  are dropped
    \\left( ... \\right)  ==  ( ... )
    &amp; &lt; &gt;  are unescaped (Marker's HTML-wrapped LaTeX)

The unit is the *token*: a control word (\\alpha), a control symbol (\\,),
a single letter or digit, or any other single non-space character.
Whitespace is never a token, so spacing differences vanish by construction.
Only standard relation and arrow synonyms are aliased; structural commands
remain distinct (pmatrix stays pmatrix, array stays array).

For delivery, pretty() keeps the original expression when a formatting
proposal could change its scientific reading. delivery_format() also returns
the proposal and its reason for the review record.
"""
from __future__ import annotations

import html
import re

_TOKEN = re.compile(r"\\[A-Za-z]+|\\\s|\\.|[^\s]")
_DROP_COMMANDS = {r"\displaystyle", r"\textstyle", r"\scriptstyle", r"\,", r"\;", r"\:", r"\!",
                  r"\quad", r"\qquad", r"\ ", r"\nonumber", r"\notag", r"\limits", r"\nolimits"}
_DROP_WITH_ARG = {r"\tag", r"\label", r"\hspace", r"\vspace"}
_DELIMS = {r"\left", r"\right", r"\bigl", r"\bigr", r"\Bigl", r"\Bigr", r"\big", r"\Big",
           r"\bigg", r"\Bigg", r"\biggl", r"\biggr"}
_RELATIONS = {"=", r"\approx", r"\neq", r"\ne", r"\le", r"\ge", r"\leq", r"\geq", r"\to",
              r"\equiv", r"\sim", r"\simeq", r"\propto", "<", ">", r"\ll", r"\gg", r"\pm", r"\mp"}
_CW = re.compile(r"\\[A-Za-z]+$")
_UNIT_COMMANDS = {r"\mathrm", r"\mathsf", r"\mathtt"}
_ALIASES = {r"\le": r"\leq", r"\ge": r"\geq", r"\ne": r"\neq", r"\to": r"\rightarrow"}
_TEXT_COMMANDS = {"\\" + name for name in ("text", "textrm", "mbox", "textit", "textbf", "textsf",
                                            "texttt", "textnormal", "operatorname")}
_SEPARATORS = {r"\quad", r"\qquad", r"\;", r"\:", r"\,", "\\ "}


def _lex_tokens(s: str, text_spaces: bool = False) -> list[str]:
    """Keep TeX control spaces and meaningful whitespace in text arguments."""
    out = []
    text_groups = []
    unit_groups = []
    previous_end = 0
    previous = None
    for match in _TOKEN.finditer(s):
        token = match[0]
        if text_spaces and text_groups and text_groups[-1] and match.start() > previous_end:
            out.append(" ")
        if token == "{":
            text_groups.append(previous in _TEXT_COMMANDS or bool(text_groups and text_groups[-1]))
            unit_groups.append(previous in _UNIT_COMMANDS or bool(unit_groups and unit_groups[-1]))
        elif token == "}" and text_groups:
            text_groups.pop()
            unit_groups.pop()
        if token.startswith("\\") and token[1:].isspace():
            token = "\\ "
        if text_spaces and text_groups and text_groups[-1] and token in _SEPARATORS:
            token = " "
        if text_spaces and unit_groups and unit_groups[-1] and token in _SEPARATORS | {"~"}:
            token = "\\ "
        out.append(token)
        previous_end = match.end()
        previous = token
    return out


def strip_wrappers(s: str) -> str:
    """Remove $$ / $ / \\[ \\] wrappers, <math> tags and HTML entities."""
    s = html.unescape(s)
    m = re.search(r"<math[^>]*>(.*?)</math>", s, re.DOTALL)
    if m:
        s = m.group(1)
    s = s.strip()
    for a, b in (("$$", "$$"), (r"\[", r"\]"), ("$", "$"), (r"\(", r"\)")):
        if s.startswith(a) and s.endswith(b) and len(s) >= len(a) + len(b):
            s = s[len(a):len(s) - len(b)].strip()
            break
    return s


def _skip_group(toks: list[str], i: int) -> int:
    """toks[i] == '{' -> index just past the matching '}'."""
    depth = 0
    while i < len(toks):
        depth += (toks[i] == "{") - (toks[i] == "}")
        i += 1
        if depth == 0:
            break
    return i


def _match(toks: list[str], i: int) -> int:
    """index of the '}' matching toks[i] == '{' (or len if unbalanced)."""
    depth = 0
    for j in range(i, len(toks)):
        depth += (toks[j] == "{") - (toks[j] == "}")
        if depth == 0:
            return j
    return len(toks)


def _tidy_braces(out: list[str], redundant: bool) -> list[str]:
    """Normalize balanced groups in one pass, using a rope for deep nesting."""
    # Each node is (children, wrapped, token_count, last_token). Keeping
    # children by reference avoids copying every inner group at every depth.
    root = []
    current = root
    stack = []

    def count(node):
        return 1 if isinstance(node, str) else node[2]

    def last(node):
        return node if isinstance(node, str) else node[3]

    for index, token in enumerate(out):
        if token == "{":
            previous = last(current[-1]) if current else None
            stack.append((current, previous))
            current = []
        elif token == "}" and stack:
            parent, previous = stack.pop()
            size = sum(count(node) for node in current)
            is_arg = previous in ("_", "^", "}") or (previous is not None and _CW.match(previous))
            following = out[index + 1] if index + 1 < len(out) else ""
            ambiguous_script = (not redundant and bool(re.match(r"[A-Za-z0-9]", following))
                                and bool(current and isinstance(current[0], str) and current[0].isalnum()))
            wrapped = not (redundant and not is_arg and not (following in ("_", "^") and size > 1))
            if not size:
                if previous is not None and _CW.match(previous):
                    if redundant:
                        parent.pop()
                    else:
                        parent.append(([], True, 2, "}"))
            else:
                if previous in ("_", "^") and size == 1 and not ambiguous_script:
                    wrapped = False
                parent.append((current, wrapped, size + 2 * wrapped,
                               "}" if wrapped else last(current[-1])))
            current = parent
        else:
            current.append(token)
    # Malformed groups remain literal; never discard their content.
    while stack:
        parent, _ = stack.pop()
        parent.append((current, False, sum(count(node) for node in current),
                       last(current[-1]) if current else "{"))
        parent.insert(len(parent) - 1, "{")
        current = parent
    result = []
    pending = list(reversed(root))
    while pending:
        node = pending.pop()
        if isinstance(node, str):
            result.append(node)
        else:
            children, wrapped, _, _ = node
            if wrapped:
                result.append("{")
                pending.append("}")
            pending.extend(reversed(children))
    return result


def tokens(s: str, keep_all: bool = False) -> list[str]:
    """Tokenise; canonical (drops spacing/sizing/tag commands, strips
    redundant braces) unless keep_all, which only removes empty groups and
    single-token argument braces."""
    s = strip_wrappers(s)
    # Text/unit arguments may print a punctuation apostrophe rather than a
    # superscript prime. Leave those formulas literal in this optional alias.
    if not keep_all and not any(command in _TEXT_COMMANDS | _UNIT_COMMANDS
                                 for command in re.findall(r"\\[A-Za-z]+", s)):
        s = re.sub(r"(?<=[A-Za-z0-9}\]])'+", lambda m: "^{" + r"\prime" * len(m[0]) + "}", s)
    toks = _lex_tokens(s, text_spaces=not keep_all)
    if keep_all:
        return _tidy_braces(toks, redundant=False)
    out: list[str] = []
    i = 0
    while i < len(toks):
        t = _ALIASES.get(toks[i], toks[i])
        if t in _DROP_COMMANDS:
            if (t in _SEPARATORS and out and i + 1 < len(toks)
                    and ((out[-1].isdigit() and toks[i + 1].isdigit()) or t == "\\ ")):
                out.append("\\ ")
            i += 1
            continue
        if t in _DROP_WITH_ARG:
            i += 1
            if i < len(toks) and toks[i] == "{":
                i = _skip_group(toks, i)
            continue
        if t in _DELIMS:
            i += 1
            if i < len(toks) and toks[i] == ".":
                i += 1                              # \right. has no visible delimiter
            continue
        out.append(t)
        i += 1
    return _tidy_braces(out, redundant=True)


def _join(toks: list[str], spaced: bool) -> str:
    """Join tokens; a space between a control word and a following letter or
    digit is mandatory (\\alpha b), the rest only when `spaced` (readability:
    around relations and top-level binary + -, after commas, before a control
    word that follows a letter/digit/closing bracket)."""
    out = []
    depth = 0
    for k, t in enumerate(toks):
        prev = toks[k - 1] if k else None
        need = False
        if prev is not None:
            if _CW.match(prev) and re.match(r"[A-Za-z0-9]", t):
                need = True
            elif spaced:
                if t in _RELATIONS or prev in _RELATIONS or t == "\\\\" or prev == "\\\\":
                    need = True
                elif prev == ",":
                    need = True
                elif depth == 0 and t in ("+", "-") and re.match(r"[A-Za-z0-9)\]}]$|\\[A-Za-z]+$", prev) \
                        and prev not in _RELATIONS:
                    need = True
                elif depth == 0 and prev in ("+", "-") and k >= 2 and \
                        re.match(r"[A-Za-z0-9)\]}]$|\\[A-Za-z]+$", toks[k - 2]) and toks[k - 2] not in _RELATIONS:
                    need = True
                elif _CW.match(t) and t not in _RELATIONS and \
                        (re.match(r"[A-Za-z0-9)\]]$", prev) or (_CW.match(prev) and prev not in _DELIMS)):
                    need = True
                elif t == r"\tag":
                    need = True
        if need:
            out.append(" ")
        out.append(t)
        depth += (t == "{") - (t == "}")
    return "".join(out)


def canonical(s: str) -> str:
    """Canonical string for equality comparison."""
    return _join(tokens(s), spaced=False)


# This list is only for automatic delivery formatting. Unknown macros can
# switch to text mode or interpret whitespace in their arguments.
_MATH_WORDS = set("""
alpha beta gamma delta epsilon varepsilon zeta eta theta vartheta iota kappa lambda mu nu xi
pi varpi rho varrho sigma varsigma tau upsilon phi varphi chi psi omega Gamma Delta Theta Lambda
Xi Pi Sigma Upsilon Phi Psi Omega frac dfrac tfrac sqrt sum prod int oint lim min max sin cos tan
exp log ln dag dagger cdot times pm mp infty partial nabla approx equiv neq ne le ge leq geq to
rightarrow leftarrow Rightarrow left right big Big bigg Bigg bigl bigr Bigl Bigr langle rangle
lvert rvert vert Vert lVert rVert hat bar vec dot ddot mathrm mathit mathbf mathsf mathtt mathcal
mathbb begin end tag quad qquad displaystyle textstyle ldots cdots dots sim propto in otimes
""".split())
_FONT = re.compile(r"\\math(?:rm|it|bf|sf|tt|cal|bb)\s*\{")
_GROUP = re.compile(r"\\(?:begin|end)\s*\{\s*(?:[pbvBV]?matrix|cases|aligned|array)\s*\}")
_COMMAND = re.compile(r"\\([A-Za-z]+)|\\.")


def delivery_format(body: str, entities: bool = True, latex: bool = True) -> tuple[str, str | None]:
    """Return the candidate and, when acceptance requires the PDF, a reason."""
    decoded = html.unescape(body) if entities else body
    tokens_in = _lex_tokens(decoded)
    depth = 0
    for token in tokens_in:
        depth += (token == "{") - (token == "}")
        if depth < 0:
            return body, None
    if depth:
        return body, None
    candidate = _join(_tidy_braces(tokens_in, redundant=False), spaced=True) if latex else decoded
    if candidate == body:
        return body, None
    if entities and decoded != re.sub(r"&(amp|lt|gt);", lambda m: html.unescape(m[0]), body):
        return candidate, "Check the meaning of the decoded HTML entity in the source formula."
    if any(m[1] and m[1] not in _MATH_WORDS for m in _COMMAND.finditer(decoded)):
        return candidate, "A text or unknown command may depend on its literal spacing."
    if re.search(r"[%#~]|\^\^|\\(?:begin|end)\b", _GROUP.sub("", decoded)):
        return candidate, "This TeX syntax can give spaces or line breaks meaning."
    if re.search(r"\\tag\s*\{(?!\s*\d+\s*\})", decoded):
        return candidate, "Check the printed equation label."
    for match in _FONT.finditer(decoded):
        tail = decoded[match.end():]
        closing = re.search(r"(?<!\\)[{}]", tail)
        if closing and (closing[0] == "{" or re.search(r"[A-Za-z]\s+[A-Za-z]", tail[:closing.start()])):
            return candidate, "Joining characters in a unit or name can change its reading."
    if len(re.findall(r"\{\s*\}", decoded)) != candidate.count("{}") and latex:
        return candidate, "Removing an empty group can change a command argument or script."
    return candidate, None


def pretty(s: str) -> str:
    """Apply only formatting suitable for an unreviewed draft."""
    candidate, reason = delivery_format(s)
    return s if reason else candidate


def levenshtein(a: list, b: list) -> int:
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def similarity(a: str, b: str) -> float:
    """1 - normalised token edit distance between two formulas (1.0 = same
    mathematics up to spacing, braces and the dropped commands)."""
    ta, tb = tokens(a), tokens(b)
    if not ta and not tb:
        return 1.0
    return 1.0 - levenshtein(ta, tb) / max(len(ta), len(tb))
