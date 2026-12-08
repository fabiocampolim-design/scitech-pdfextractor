# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Decide which tools to run on a given PDF.

Rule, per the actual benchmark evidence (not aspiration):
  - Marker is always attempted on native-text PDFs, because formula
    fidelity is the explicit priority here and Marker's LaTeX was the
    cleanest of six tools tested.
  - Marker is SKIPPED on genuinely scanned PDFs. This is a deliberate
    exception to "always use Marker": its OCR path needs Docker (not
    installed) or a CPU fallback that took 33+ minutes for 5 pages in
    testing -- not "spending more for quality", just not functional at
    reasonable timescales. Overridable with --force-marker-scanned.
  - MinerU always runs -- it's the only tool in this lineup with a
    working OCR path, and it's the table/structure spine regardless.
  - pdf-craft is never selected. It's not viable on this GPU (see the
    original benchmark's finding: no CPU fallback, model too large for
    4GB VRAM). A note is left in the README for revisiting with a
    better GPU -- it isn't wired into this triage at all.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import fitz  # pymupdf

SCANNED_CHARS_PER_PAGE_THRESHOLD = 200


@dataclass
class TriageResult:
    is_scanned: bool
    n_pages: int
    run_marker: bool
    run_mineru: bool
    reason: str


def classify(pdf_path: Path, force_marker_scanned: bool = False) -> TriageResult:
    doc = fitz.open(pdf_path)
    n_pages = len(doc)
    sample = min(3, n_pages)
    chars = sum(len(doc[i].get_text()) for i in range(sample))
    doc.close()
    chars_per_page = chars / sample if sample else 0
    is_scanned = chars_per_page < SCANNED_CHARS_PER_PAGE_THRESHOLD

    if is_scanned and not force_marker_scanned:
        return TriageResult(
            is_scanned=True, n_pages=n_pages, run_marker=False, run_mineru=True,
            reason=f"scanned ({chars_per_page:.0f} chars/page) -- Marker's OCR path is "
                    "impractical here (needs Docker or a slow CPU fallback); MinerU only. "
                    "Use --force-marker-scanned to override.",
        )
    if is_scanned:
        return TriageResult(
            is_scanned=True, n_pages=n_pages, run_marker=True, run_mineru=True,
            reason=f"scanned ({chars_per_page:.0f} chars/page) but --force-marker-scanned set -- "
                    "expect Marker to be very slow.",
        )
    return TriageResult(
        is_scanned=False, n_pages=n_pages, run_marker=True, run_mineru=True,
        reason=f"native text ({chars_per_page:.0f} chars/page) -- both tools run, merged.",
    )
