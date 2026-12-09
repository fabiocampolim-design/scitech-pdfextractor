# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Round-trip checks that need no ground truth.

Element render round trip (level 2):
    python tools/roundtrip.py elements --pdf paper.pdf --content-list paper.blocks.json \
        [--md delivered.md] [--out report.json] [--dpi 150] [--threshold 0.5] [--work DIR]

  MinerU's content_list.json gives every block a page index and a bbox in
  per-mille page coordinates (0..1000 on each axis; middle.json carries the
  same boxes in PDF points). For every `equation` block the original region
  is cropped from the PDF with PyMuPDF, the extracted LaTeX is re-rendered
  with pdflatex (standalone, preview) and both images are compared as ink
  masks. A formula that does not compile, or whose ink does not resemble the
  crop, is flagged. The score is a heuristic (see ink_similarity); it ranks,
  it does not certify.

Document round trip (level 3):
    python tools/roundtrip.py document --pdf paper.pdf --md paper.md [--out report.json] [--work DIR]

  The Markdown is compiled to PDF with pandoc + xelatex (images stripped, the
  document must compile - malformed LaTeX or tables fail here), then the text
  layer of the regenerated PDF is compared with the original's: word recall
  and number-token recall. Never a pixel comparison of pages.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from latexnorm import pretty, strip_wrappers  # noqa: E402
from postprocess import SPANS, markdown_spans  # noqa: E402
from isolated_worker import IsolationUnavailable, run_isolated  # noqa: E402
from review_figures import definitions, images  # noqa: E402

STANDALONE = r"""\documentclass[preview,border=2pt,varwidth=%(width)s]{standalone}
\usepackage{amsmath,amssymb,amsfonts}
%(fonts)s
\begin{document}
\begin{equation*}
%(latex)s
\end{equation*}
\end{document}
"""
# Papers are set in many typefaces; the ink comparison is only fair when the
# re-render uses a similar one. Two families cover most of the literature:
# Computer Modern (LaTeX default: arXiv, most textbooks) and Times
# (APS, Elsevier, IEEE ...). Each formula is rendered in both, the better
# match counts.
FONT_VARIANTS = {"cm": "", "times": r"\usepackage{newtxtext,newtxmath}"}


def render_latex(latex: str, work: Path, name: str, width: str = "16cm", fonts: str = "") -> Path | None:
    """Render one formula with pdflatex; return the PDF path or None on failure."""
    work = work.resolve()
    # Every formula gets a fresh writable mount. Earlier untrusted formulas
    # cannot seed a later PDF, and a successful exit cannot accept stale output.
    with tempfile.TemporaryDirectory(prefix=f"{name}-", dir=work) as temporary:
        job = Path(temporary)
        tex = job / f"{name}.tex"
        latex = re.sub(r"\\tag\*?\{[^{}]*\}", "", latex).strip()
        tex.write_text(STANDALONE % {"latex": latex, "width": width, "fonts": fonts}, encoding="utf-8")
        proc = run_isolated(["pdflatex", "-no-shell-escape", "-interaction=nonstopmode",
                             "-halt-on-error", tex.name], job, timeout=60)
        pdf = job / f"{name}.pdf"
        if proc.returncode or pdf.is_symlink() or not pdf.is_file():
            return None
        # Keep only the measured artifact; discard every compiler-created file.
        output = work / (job.name + ".pdf")
        pdf.replace(output)
        return output


def ink_mask(pix) -> "list[list[int]]":
    """Binary ink mask (1 = dark) from a PyMuPDF pixmap, as rows of ints."""
    import numpy as np
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    gray = arr[:, :, :3].mean(axis=2) if pix.n >= 3 else arr[:, :, 0]
    return (gray < 140).astype(np.uint8)


def crop_to_ink(mask):
    import numpy as np
    rows = np.where(mask.any(axis=1))[0]
    cols = np.where(mask.any(axis=0))[0]
    if len(rows) == 0 or len(cols) == 0:
        return None
    return mask[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


def resample(mask, height: int):
    """Nearest-neighbour resample to a fixed height, keeping aspect ratio."""
    import numpy as np
    h, w = mask.shape
    width = max(1, round(w * height / h))
    ys = (np.arange(height) * h / height).astype(int)
    xs = (np.arange(width) * w / width).astype(int)
    return mask[ys][:, xs]


def ink_similarity(a, b, height: int = 48) -> float:
    """Similarity of two ink masks in [0, 1]: both are cropped to their ink,
    scaled to the same height, padded to the same width, and compared by the
    best intersection-over-union over small horizontal shifts, averaged with
    the similarity of their column ink profiles. Heuristic, orientation and
    scale tolerant, deliberately simple."""
    import numpy as np

    def dilate(m):  # 3x3 max filter: tolerate stroke-weight and hinting differences
        p = np.pad(m, 1)
        out = np.zeros_like(m)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                out |= p[1 + dy:1 + dy + m.shape[0], 1 + dx:1 + dx + m.shape[1]]
        return out

    a, b = crop_to_ink(a), crop_to_ink(b)
    if a is None or b is None:
        return 0.0
    a, b = dilate(resample(a, height)), dilate(resample(b, height))
    w = max(a.shape[1], b.shape[1])
    pa = np.zeros((height, w), dtype=np.uint8)
    pb = np.zeros((height, w), dtype=np.uint8)
    pa[:, :a.shape[1]] = a
    pb[:, :b.shape[1]] = b
    best = 0.0
    for shift in range(-4, 5):
        sb = np.roll(pb, shift, axis=1)
        inter = np.logical_and(pa, sb).sum()
        union = np.logical_or(pa, sb).sum()
        best = max(best, inter / union if union else 0.0)
    prof_a, prof_b = pa.sum(axis=0).astype(float), pb.sum(axis=0).astype(float)
    na, nb = np.linalg.norm(prof_a), np.linalg.norm(prof_b)
    prof = float(prof_a @ prof_b / (na * nb)) if na and nb else 0.0
    # aspect-ratio penalty: a formula twice as wide as its crop is not the same formula
    ratio = min(a.shape[1], b.shape[1]) / max(a.shape[1], b.shape[1])
    return round(float(0.5 * best + 0.5 * prof * ratio), 4)


def bbox_to_points(bbox, page_w: float, page_h: float):
    x0, y0, x1, y1 = bbox
    return (x0 / 1000 * page_w, y0 / 1000 * page_h, x1 / 1000 * page_w, y1 / 1000 * page_h)


MARKDOWN_SPANS = re.compile(r"(?P<comment><!--.*?(?:-->|\Z))|" + SPANS.pattern, SPANS.flags)


def display_formulas(markdown: str) -> list[str]:
    """Bodies of display equations in delivery order. An unclosed display has no usable body."""
    bodies = []
    for span in markdown_spans(markdown, MARKDOWN_SPANS):
        text = span[0]
        if span.lastgroup == "display":
            closing = "$$"
        elif span.lastgroup == "bracket" and text.startswith(r"\["):
            closing = r"\]"
        else:
            continue
        closed = len(text) >= 4 and text.endswith(closing) and not text.endswith("\\" + closing)
        bodies.append(text[2:-2].strip() if closed else "")
    return bodies


def _formula_keys(body):
    """Location evidence only. Always render the exact delivered body."""
    if not body:
        return set()
    keys = {("body", body), ("body", pretty(body).strip())}
    tag = re.search(r"\\tag\*?\s*\{\s*([a-zA-Z0-9().:-]+)\s*\}\s*$", body)
    if tag and "%" not in body:
        keys.add(("tag", tag[1]))
    return keys


def _formula_items(blocks, kinds, delivered):
    def item(index, block, ordinal, latex, error=""):
        return {"index": index, "markdown_index": ordinal, "latex": latex,
                "page": block.get("page_idx"), "bbox_permille": block.get("bbox"),
                "bbox_points": None, "compiles": None, "similarity": None, "font": None,
                "status": "unavailable", "error": error, "flag": None}

    sources = {i: b for i, b in enumerate(blocks) if b.get("type") in kinds}
    bodies = {i: strip_wrappers(b.get("text") or "") for i, b in sources.items()}
    if delivered is None:
        return [item(i, block, None, bodies[i]) for i, block in sources.items()]

    source_keys = defaultdict(set)
    for i, body in bodies.items():
        for key in _formula_keys(body):
            source_keys[key].add(i)
    # Require uniqueness in both directions. Repeated equations, insertions and
    # deletions cannot establish a crop by ordinal position alone.
    candidates = []
    owners = defaultdict(set)
    for ordinal, body in enumerate(delivered):
        matches = set().union(*(source_keys[key] for key in _formula_keys(body)))
        candidates.append(matches)
        for i in matches:
            owners[i].add(ordinal)
    items, used = [], set()
    for ordinal, matches in enumerate(candidates):
        index = next(iter(matches)) if len(matches) == 1 else None
        if index is not None and len(owners[index]) == 1:
            used.add(index)
            items.append(item(index, sources[index], ordinal, delivered[ordinal]))
        else:
            items.append(item(None, {}, ordinal, delivered[ordinal],
                              "No unique source equation location for this Markdown formula."))
    for i, block in sources.items():
        if i not in used:
            items.append(item(i, block, None, "", "No unique delivered Markdown formula for this source block."))
    return items


def _check_formula(doc, item, work, dpi, threshold):
    import pymupdf
    page_index, bbox = item["page"], item["bbox_permille"]
    if (type(page_index) is not int or not 0 <= page_index < len(doc)
            or not isinstance(bbox, list) or len(bbox) != 4
            or not all(type(v) in (float, int) and 0 <= v <= 1000 for v in bbox)
            or bbox[2] <= bbox[0] or bbox[3] <= bbox[1]):
        item["error"] = "Source page or bounding box unavailable."
        return
    page = doc[page_index]
    rect = pymupdf.Rect(*bbox_to_points(bbox, page.rect.width, page.rect.height))
    item["bbox_points"] = [round(v, 1) for v in rect]
    crop = ink_mask(page.get_pixmap(dpi=dpi, clip=rect, colorspace=pymupdf.csGRAY))
    for font, preamble in FONT_VARIANTS.items():
        out = render_latex(item["latex"], work, f"blk{item['index']:04d}_{font}", fonts=preamble)
        if out is None:
            continue
        item["compiles"] = True
        try:
            with pymupdf.open(out) as rendered:
                pix = rendered[0].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            similarity = ink_similarity(crop, ink_mask(pix))
        finally:
            if out.parent == work:
                out.unlink(missing_ok=True)
        if item["similarity"] is None or similarity > item["similarity"]:
            item.update(similarity=similarity, font=font)
    if item["similarity"] is None:
        item.update(status="failed", compiles=False, flag=True, error="Could not compile formula with pdflatex.")
    else:
        item.update(status="completed", flag=item["similarity"] < threshold)


def _measure_items(items, pdf_bytes, work, dpi, threshold, have_tex):
    pending = []
    for item in items:
        if item["error"]:
            continue
        if not item["latex"]:
            item["error"] = "Empty equation text."
        elif not have_tex:
            item["error"] = "pdflatex not found"
        else:
            pending.append(item)
    if not pending:
        return
    try:
        import pymupdf
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="elements-", dir=work) as temporary:
            render_dir = Path(temporary)
            with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
                for item in pending:
                    try:
                        _check_formula(doc, item, render_dir, dpi, threshold)
                    except IsolationUnavailable as exc:
                        item.update(status="unavailable", compiles=None, flag=None, error=str(exc))
                    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, pymupdf.mupdf.FzErrorBase) as exc:
                        item.update(status="failed", flag=True, error=str(exc))
    except ImportError as exc:
        for item in pending:
            if not item["error"] and item["status"] == "unavailable":
                item["error"] = str(exc)
    except (OSError, ValueError, RuntimeError, pymupdf.mupdf.FzErrorBase) as exc:
        for item in pending:
            if not item["error"] and item["status"] == "unavailable":
                item.update(status="failed", flag=True, error=str(exc))


def _validate_element_settings(dpi, threshold):
    if type(dpi) is not int or not 36 <= dpi <= 600:
        raise ValueError("dpi must be an integer from 36 to 600.")
    if (type(threshold) not in (int, float) or not math.isfinite(threshold)
            or not 0 <= threshold <= 1):
        raise ValueError("threshold must be a finite number from 0 to 1.")


def check_elements(pdf: Path, content_list: Path, work: Path, dpi: int = 150,
                   threshold: float = 0.5, kinds=("equation",), *, md: Path | None = None) -> dict:
    """Compare delivered equations with matched source crops, or check the sidecar itself."""
    _validate_element_settings(dpi, threshold)
    have_tex = shutil.which("pdflatex") is not None
    rep = {"pdf": str(pdf), "pdf_sha256": None, "content_list": str(content_list),
           "content_list_sha256": None, "md": str(md) if md else None,
           "md_sha256": None, "dpi": dpi, "threshold": threshold, "tex_available": have_tex,
           "status": "failed", "error": "", "n_checked": 0, "n_flagged": 0, "n_unavailable": 0,
           "n_not_compiling": 0, "items": []}
    try:
        pdf_bytes = pdf.read_bytes()
        rep["pdf_sha256"] = hashlib.sha256(pdf_bytes).hexdigest()
        source = content_list.read_bytes()
        rep["content_list_sha256"] = hashlib.sha256(source).hexdigest()
        blocks = json.loads(source)
        if not isinstance(blocks, list) or not all(isinstance(b, dict) for b in blocks):
            raise ValueError("Expected a JSON array of source blocks.")
        delivered = None
        if md is not None:
            raw = md.read_bytes()
            rep["md_sha256"] = hashlib.sha256(raw).hexdigest()
            delivered = display_formulas(raw.decode("utf-8-sig"))
        items = rep["items"] = _formula_items(blocks, kinds, delivered)
    except (OSError, ValueError, TypeError) as exc:
        rep["error"] = str(exc)
        return rep
    if not items:
        rep.update(status="unavailable", error="No display equations to check.")
        return rep
    _measure_items(items, pdf_bytes, work, dpi, threshold, have_tex)
    rep["n_checked"] = sum(i["status"] == "completed" for i in items)
    rep["n_flagged"] = sum(i["flag"] is True for i in items)
    rep["n_not_compiling"] = sum(i["compiles"] is False for i in items)
    rep["n_unavailable"] = sum(i["status"] == "unavailable" for i in items)
    if any(i["status"] == "failed" for i in items):
        rep["status"] = "failed"
    elif rep["n_unavailable"]:
        rep["status"] = "unavailable"
    else:
        rep["status"] = "completed"
    rep["error"] = " ".join(dict.fromkeys(i["error"] for i in items if i["error"]))
    return rep


NUMBER_RE = re.compile(r"(?<![\w.])[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?(?![\w])")


def _words(text: str) -> set[str]:
    text = unicodedata.normalize("NFC", text)
    return {w for w in re.findall(r"[^\W\d_]{3,}", text.lower())}


def _numbers(text: str) -> set[str]:
    return set(NUMBER_RE.findall(unicodedata.normalize("NFC", text)))


def number_occurrence_metrics(original: str, observed: str) -> dict:
    """Count each number token once, retaining the existing spelling rules."""
    source = Counter(NUMBER_RE.findall(unicodedata.normalize("NFC", original)))
    back = Counter(NUMBER_RE.findall(unicodedata.normalize("NFC", observed)))
    retained, missing, extra = source & back, source - back, back - source
    total, kept = sum(source.values()), sum(retained.values())
    return {
        "number_occurrence_recall": round(kept / total, 4) if total else None,
        "n_number_occurrences_original": total,
        "n_number_occurrences_retained": kept,
        "n_number_occurrences_missing": sum(missing.values()),
        "n_number_occurrences_extra": sum(extra.values()),
        "missing_number_occurrences": dict(sorted(missing.items())),
        "extra_number_occurrences": dict(sorted(extra.items())),
    }


def check_document(pdf: Path, md: Path, work: Path) -> dict:
    rep = {"pdf": str(pdf), "pdf_sha256": None, "md": str(md), "md_sha256": None, "pandoc": shutil.which("pandoc"),
           "xelatex": shutil.which("xelatex"), "status": "failed", "compiled": False,
           "error": "", "word_recall": None, "number_recall": None,
           "n_words_original": 0, "n_numbers_original": 0}
    rep.update(number_occurrence_metrics("", ""))
    native_errors = ()
    try:
        pdf_bytes = pdf.read_bytes()
        rep["pdf_sha256"] = hashlib.sha256(pdf_bytes).hexdigest()
        raw = md.read_bytes()
        rep["md_sha256"] = hashlib.sha256(raw).hexdigest()
        text = raw.decode("utf-8-sig")
        missing = [tool for tool in ("pandoc", "xelatex") if not rep[tool]]
        if missing:
            rep.update(status="unavailable", error=" and ".join(missing) + " not found")
            return rep
        import pymupdf
        native_errors = (pymupdf.mupdf.FzErrorBase,)
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="document-", dir=work) as temporary:
            render_dir = Path(temporary)
            for image in reversed(list(images(text, definitions([text])))):
                text = text[:image.start] + text[image.end:]
            text = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
            clean = render_dir / "roundtrip.md"
            clean.write_text(text, encoding="utf-8")
            out_pdf = render_dir / "roundtrip.pdf"
            (render_dir / "no-page-numbers.tex").write_text(r"\pagenumbering{gobble}", encoding="utf-8")
            proc = run_isolated([rep["pandoc"], clean.name, "-o", out_pdf.name, "--pdf-engine=xelatex",
                                 "--pdf-engine-opt=-no-shell-escape", "-V", "geometry:margin=2cm",
                                 "-V", "pagestyle:empty", "--include-in-header=no-page-numbers.tex",
                                 "--from", "markdown+tex_math_dollars+raw_html"],
                                render_dir, timeout=300, executables=[rep["xelatex"]])
            if proc.returncode != 0 or out_pdf.is_symlink() or not out_pdf.is_file():
                rep["error"] = (proc.stderr or proc.stdout or "pandoc produced no regular PDF")[-2000:]
                return rep
            with pymupdf.open(out_pdf) as document:
                back = "\n".join(p.get_text() for p in document)
            rep["compiled"] = True
            with pymupdf.open(stream=pdf_bytes, filetype="pdf") as original:
                orig = "\n".join(p.get_text() for p in original)
    except (ImportError, IsolationUnavailable) as exc:
        rep.update(status="unavailable", error=str(exc))
        return rep
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired, *native_errors) as exc:
        rep["error"] = str(exc)
        return rep
    ow, bw = _words(orig), _words(back)
    on, bn = _numbers(orig), _numbers(back)
    rep["n_words_original"], rep["n_numbers_original"] = len(ow), len(on)
    rep["word_recall"] = round(len(ow & bw) / len(ow), 4) if ow else None
    rep["number_recall"] = round(len(on & bn) / len(on), 4) if on else None
    rep["missing_numbers"] = sorted(on - bn)[:40]
    rep.update(number_occurrence_metrics(orig, back))
    if ow or on:
        rep["status"] = "completed"
    else:
        rep.update(status="unavailable", error="Original PDF contains no word or number tokens to compare.")
    return rep


def main() -> int:
    def interrupted(_signum, _frame):
        raise KeyboardInterrupt
    previous = {getattr(signal, name): signal.signal(getattr(signal, name), interrupted)
                for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)}
    try:
        return _main()
    except KeyboardInterrupt:
        print("Round-trip interrupted.", file=sys.stderr)
        return 130
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def _main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("elements", help="crop-vs-render check of every formula block")
    e.add_argument("--pdf", required=True, type=Path)
    e.add_argument("--content-list", required=True, type=Path)
    e.add_argument("--md", type=Path, help="check this delivered Markdown against source block locations")
    e.add_argument("--out", type=Path)
    e.add_argument("--dpi", type=int, default=150)
    e.add_argument("--threshold", type=float, default=0.5,
                   help="flag below this ink similarity (reference machine: correct formulas 0.75-0.83, a formula with lost bars and a dropped matrix row 0.33)")
    e.add_argument("--work", type=Path)
    d = sub.add_parser("document", help="pandoc compile + text-layer recall")
    d.add_argument("--pdf", required=True, type=Path)
    d.add_argument("--md", required=True, type=Path)
    d.add_argument("--out", type=Path)
    d.add_argument("--work", type=Path)
    args = ap.parse_args()
    if args.cmd == "elements":
        try:
            _validate_element_settings(args.dpi, args.threshold)
        except ValueError as exc:
            ap.error(str(exc))
    with tempfile.TemporaryDirectory(prefix="pdfx_roundtrip_") as temporary:
        work = args.work or Path(temporary)
        if args.cmd == "elements":
            rep = check_elements(args.pdf, args.content_list, work, args.dpi, args.threshold, md=args.md)
            print(f"{rep['status']}: compared {rep['n_checked']} formulas, {rep['n_flagged']} flagged, "
                  f"{rep['n_unavailable']} unavailable ({args.md or args.content_list})")
            for it in rep["items"]:
                mark = "flagged" if it["status"] == "completed" and it["flag"] else it["status"]
                print(f"  {mark} page={it['page']} block={it['index']} sim={it['similarity']} "
                      f"compiles={it['compiles']}  {it['latex'][:56]}")
        else:
            rep = check_document(args.pdf, args.md, work)
            print(f"{rep['status']}: {args.md} compiled={rep['compiled']} "
                  f"word_recall={rep['word_recall']} number_recall={rep['number_recall']}")
    if rep["error"]:
        print(rep["error"][-600:])
    if args.out:
        args.out.write_text(json.dumps(rep, indent=1) + "\n", encoding="utf-8")
    if rep["status"] == "failed" or rep.get("n_flagged"):
        return 1
    return 2 if rep["status"] == "unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
