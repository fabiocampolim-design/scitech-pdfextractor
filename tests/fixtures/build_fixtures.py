# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Build the fixture PDFs and their ground truth from spec.py.

    python tests/fixtures/build_fixtures.py            # write tex + truth, run pdflatex
    python tests/fixtures/build_fixtures.py --no-tex   # write tex + truth only
    python tests/fixtures/build_fixtures.py --check    # exit 1 if committed truth/tex differ

Outputs (committed):  tests/fixtures/src/<id>.tex, tests/fixtures/truth/<id>.json,
                      tests/fixtures/pdf/<id>.pdf (and <id>_scan.pdf for F01: a
                      rasterised copy with no text layer, to exercise the OCR path)
Scratch (ignored):    tests/fixtures/build/
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from spec import ACCENTS, FIXTURES  # noqa: E402

SRC, TRUTH, PDF, BUILD = HERE / "src", HERE / "truth", HERE / "pdf", HERE / "build"
SCAN_DPI = 200


def tex_to_text(s: str) -> str:
    """Expand the TeX accent macros and escapes used in the spec into the
    Unicode text a reader sees (NFC), keeping $...$ math untouched."""
    out, i = [], 0
    while i < len(s):
        if s[i] == "$":  # copy math verbatim
            j = s.index("$", i + 1)
            out.append(s[i:j + 1])
            i = j + 1
            continue
        matched = False
        for macro, ch in sorted(ACCENTS.items(), key=lambda kv: -len(kv[0])):
            if s.startswith(macro, i):
                out.append(ch)
                i += len(macro)
                matched = True
                break
        if matched:
            continue
        if s.startswith("\\ ", i):
            out.append(" ")
            i += 2
        elif s[i] == "~":
            out.append(" ")
            i += 1
        elif s.startswith("\\&", i):
            out.append("&")
            i += 2
        elif s.startswith("\\%", i):
            out.append("%")
            i += 2
        else:
            out.append(s[i])
            i += 1
    text = unicodedata.normalize("NFC", "".join(out))
    return re.sub(r"\s+", " ", text).strip()


def accented_words(text: str) -> list[str]:
    return sorted({w.strip(".,;:()") for w in text.split()
                   if any(ord(c) > 127 for c in w) and "$" not in w})


def render(fx: dict) -> tuple[str, dict]:
    """Return (tex source, truth dict) for one fixture."""
    enc = fx.get("font_encoding", "OT1")
    pre = [r"\documentclass[10pt" + (",twocolumn" if fx.get("twocolumn") else "") + "]{article}",
           r"\usepackage[margin=2.2cm]{geometry}"]
    if enc == "T1":
        pre.append(r"\usepackage[T1]{fontenc}")
    pre += fx.get("preamble", [])
    furniture: list[str] = []
    if fx.get("header_left") or fx.get("footer_center"):
        pre += [r"\pagestyle{fancy}", r"\fancyhf{}",
                r"\fancyhead[L]{%s}" % fx.get("header_left", ""),
                r"\fancyhead[R]{%s}" % fx.get("header_right", ""),
                r"\fancyfoot[C]{%s \thepage}" % fx.get("footer_center", "")]
        furniture = [t for t in (fx.get("header_left"), fx.get("header_right"), fx.get("footer_center")) if t]
    pre += [r"\title{%s}" % fx["title"], r"\author{%s}" % fx["author"], r"\date{}"]
    # article's \maketitle forces the plain page style on page 1 (no running
    # header); a one-page fixture would then never show its furniture
    body = [r"\maketitle"] + ([r"\thispagestyle{fancy}"] if furniture else [])
    truth = {"id": fx["id"], "title": fx["title"], "author": tex_to_text(fx["author"]),
             "sections": [], "paragraphs": [], "formulas": [], "tables": [],
             "furniture": furniture, "accented_words": [], "figures": 0, "font_encoding": enc}
    eqcount = 0
    n_tab = n_fig = 0
    for el in fx["elements"]:
        kind = el[0]
        if kind == "section":
            body.append(r"\section{%s}" % el[1])
            truth["sections"].append(el[1])
        elif kind == "para":
            body.append(el[1] + "\n")
            text = tex_to_text(el[1])
            truth["paragraphs"].append(text)
            for m in re.finditer(r"\$([^$]+)\$", el[1]):
                truth["formulas"].append({"latex": m.group(1).strip(), "display": False})
        elif kind == "equation":
            latex, num = el[1], el[2]
            eqcount += 1
            body.append("\\begin{equation}\n%s\n\\end{equation}\n" % latex)
            truth["formulas"].append({"latex": latex, "display": True, "number": num})
        elif kind == "table":
            caption, rows, tex = el[1], el[2], el[3]
            body.append("\\begin{table}[h]\n\\centering\n\\caption{%s}\n%s\n\\end{table}\n" % (caption, tex))
            n_tab += 1
            truth["tables"].append({"caption": caption, "grid": rows})
            truth["paragraphs"].append(tex_to_text("Table %d: %s" % (n_tab, caption)))
        elif kind == "figure":
            body.append("\\begin{figure}[h]\n\\centering\n\\rule{0.6\\linewidth}{2.5cm}\n"
                        "\\caption{%s}\n\\end{figure}\n" % el[1])
            n_fig += 1
            truth["figures"] += 1
            truth["paragraphs"].append(tex_to_text("Figure %d: %s" % (n_fig, el[1])))
        elif kind == "itemize":
            body.append("\\begin{itemize}\n" + "".join("\\item %s\n" % it for it in el[1]) + "\\end{itemize}\n")
            truth["paragraphs"].extend(tex_to_text(it) for it in el[1])
        else:
            raise ValueError(kind)
    truth["accented_words"] = accented_words(" ".join(truth["paragraphs"] + [truth["author"]]))
    tex = "\n".join(pre) + "\n\\begin{document}\n" + "\n".join(body) + "\\end{document}\n"
    return tex, truth


def run_pdflatex(tex_path: Path, out_dir: Path) -> Path:
    for _ in range(2):  # two passes for stable layout
        proc = subprocess.run(["pdflatex", "-interaction=nonstopmode", "-halt-on-error",
                               "-output-directory", str(out_dir), str(tex_path)],
                              capture_output=True, text=True, errors="replace")
        if proc.returncode != 0:
            log = (out_dir / (tex_path.stem + ".log"))
            tail = log.read_text(errors="replace")[-1500:] if log.exists() else proc.stdout[-1500:]
            raise RuntimeError(f"pdflatex failed for {tex_path.name}:\n{tail}")
    return out_dir / (tex_path.stem + ".pdf")


def rasterise(pdf_in: Path, pdf_out: Path, dpi: int = SCAN_DPI) -> None:
    """Make a 'scan': every page rendered to a grayscale image, no text layer."""
    import pymupdf
    src = pymupdf.open(pdf_in)
    dst = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        p = dst.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, pixmap=pix)
    dst.save(pdf_out, deflate=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-tex", action="store_true", help="write .tex and truth only")
    ap.add_argument("--check", action="store_true", help="verify committed .tex/truth match the spec")
    args = ap.parse_args()
    for d in (SRC, TRUTH, PDF, BUILD):
        d.mkdir(parents=True, exist_ok=True)
    drift = []
    for fx in FIXTURES:
        tex, truth = render(fx)
        tex_path, truth_path = SRC / f"{fx['id']}.tex", TRUTH / f"{fx['id']}.json"
        truth_json = json.dumps(truth, ensure_ascii=False, indent=1) + "\n"
        if args.check:
            if not tex_path.exists() or tex_path.read_text(encoding="utf-8") != tex:
                drift.append(tex_path.name)
            if not truth_path.exists() or truth_path.read_text(encoding="utf-8") != truth_json:
                drift.append(truth_path.name)
            continue
        tex_path.write_text(tex, encoding="utf-8", newline="\n")
        truth_path.write_text(truth_json, encoding="utf-8", newline="\n")
        if fx["id"] == "F01_formulas":
            scan_truth = dict(truth, id="F01_formulas_scan", scanned=True)
            (TRUTH / "F01_formulas_scan.json").write_text(
                json.dumps(scan_truth, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        if args.no_tex:
            continue
        if shutil.which("pdflatex") is None:
            print("pdflatex not found: wrote .tex and truth only", file=sys.stderr)
            return 2
        built = run_pdflatex(tex_path, BUILD)
        shutil.copyfile(built, PDF / f"{fx['id']}.pdf")
        print(f"built {fx['id']}.pdf")
        if fx["id"] == "F01_formulas":
            rasterise(built, PDF / "F01_formulas_scan.pdf")
            print("built F01_formulas_scan.pdf (rasterised, no text layer)")
    if args.check:
        if drift:
            print("spec drift:", ", ".join(drift))
            return 1
        print("committed fixtures match spec.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
