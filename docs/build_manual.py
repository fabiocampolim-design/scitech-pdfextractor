# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Build docs/USER_MANUAL.md into HTML and PDF.

Uses pandoc (and a LaTeX engine for the PDF) when they are on PATH and degrades
gracefully: without pandoc, a minimal built-in Markdown->HTML converter produces
the HTML and the PDF step is skipped with a notice. `--strict` fails instead of
degrading (rule 14: a fallback renderer must not pass silently).

Usage:
    python docs/build_manual.py                # docs/USER_MANUAL.{html,pdf}
    python docs/build_manual.py --outdir out/  # elsewhere
    python docs/build_manual.py --no-pdf -v
"""
from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "USER_MANUAL.md")
TITLE = "SciTech PDF Extractor - User Manual"


def md_to_html_minimal(text: str) -> str:
    """Very small Markdown subset: headings, paragraphs, lists, code, tables, inline code/bold."""
    out, in_code, in_list, in_table = [], False, False, False
    for line in text.splitlines():
        if line.startswith("```"):
            in_code = not in_code
            out.append("<pre><code>" if in_code else "</code></pre>")
            continue
        if in_code:
            out.append(html.escape(line))
            continue
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            if not in_table:
                out.append("<table>")
                in_table = True
            tag = "th" if out[-1] == "<table>" else "td"
            out.append("<tr>" + "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in cells) + "</tr>")
            continue
        if in_table:
            out.append("</table>")
            in_table = False
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
            continue
        if re.match(r"^\s*[-*]\s+", line):
            if not in_list:
                out.append("<ul>")
                in_list = True
            out.append("<li>" + _inline(re.sub(r"^\s*[-*]\s+", "", line)) + "</li>")
            continue
        if in_list and not line.strip():
            out.append("</ul>")
            in_list = False
        if line.strip():
            out.append("<p>" + _inline(line) + "</p>")
    if in_list:
        out.append("</ul>")
    if in_table:
        out.append("</table>")
    return "\n".join(out)


def _inline(s: str) -> str:
    s = html.escape(s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    return s


STYLE = """<style>body{max-width:860px;margin:2em auto;font:15px/1.5 system-ui,sans-serif;padding:0 1em}
code,pre{font-family:ui-monospace,Consolas,monospace;font-size:.92em}pre{background:#f4f4f4;padding:.8em;overflow-x:auto}
table{border-collapse:collapse}td,th{border:1px solid #bbb;padding:.3em .6em;vertical-align:top}th{background:#eee}</style>"""


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--outdir", default=HERE, help="where USER_MANUAL.html/.pdf are written")
    ap.add_argument("--no-pdf", action="store_true", help="HTML only")
    ap.add_argument("--strict", action="store_true", help="exit 1 on missing tools, conversion failure or missing PDF glyphs")
    ap.add_argument("-v", "--verbose", action="store_true")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)
    html_out = os.path.join(args.outdir, "USER_MANUAL.html")
    pdf_out = os.path.join(args.outdir, "USER_MANUAL.pdf")
    pandoc = shutil.which("pandoc")
    print(f"pandoc: {pandoc or 'none'}")

    if pandoc:
        try:
            proc = subprocess.run([pandoc, "--from", "markdown-raw_tex", SRC,"-s", "--toc", "-o", html_out, "--metadata", f"title={TITLE}"],
                                  capture_output=True, text=True, errors="replace", timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"HTML failed: {exc}", file=sys.stderr)
            return 1
        if proc.returncode:
            print("HTML failed: " + proc.stderr[-2000:], file=sys.stderr)
            return 1
        print(f"wrote {html_out} (pandoc)")
    else:
        if args.strict:
            print("pandoc not found (--strict)")
            return 1
        with open(SRC, encoding="utf-8") as f:
            body = md_to_html_minimal(f.read())
        with open(html_out, "w", encoding="utf-8") as f:
            f.write(f"<!doctype html><meta charset='utf-8'><title>{TITLE}</title>" + STYLE + body)
        print(f"wrote {html_out} (built-in converter; install pandoc for a nicer build)")

    if args.no_pdf:
        return 0
    engine = next((e for e in ("xelatex", "lualatex") if shutil.which(e)), None)
    if not (pandoc and engine):
        print("PDF skipped: needs pandoc + xelatex/lualatex on PATH")
        return 1 if args.strict else 0
    base = [pandoc, "--from", "markdown-raw_tex", SRC,"-o", pdf_out, f"--pdf-engine={engine}", "--toc",
            "-V", "geometry:margin=2.2cm", "--metadata", f"title={TITLE}"]
    candidates = ["DejaVuSerif.ttf", "DejaVu Serif", None]
    proc = None
    for font in candidates:
        cmd = base + (["-V", f"mainfont={font}", "-V", "monofont=DejaVu Sans Mono"] if font else [])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"PDF failed: {exc}", file=sys.stderr)
            return 1
        if proc.returncode == 0 and "Missing character" not in proc.stderr:
            print(f"wrote {pdf_out} ({engine}, font {font or 'default'})")
            return 0
        if args.verbose:
            print(f"  font {font!r}: rc={proc.returncode}, missing glyphs={'Missing character' in proc.stderr}")
    if proc is not None and proc.returncode == 0:
        print(f"wrote {pdf_out} ({engine}) - some glyphs missing, install DejaVu Serif")
        return 1 if args.strict else 0
    print("PDF failed:", (proc.stderr if proc else "")[-400:])
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
