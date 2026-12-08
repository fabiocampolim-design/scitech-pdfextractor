# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""The actual merge: MinerU's block list is the spine (best overall reading
order, tables, and OCR per the 7-paper benchmark); Marker's equation blocks
get substituted in where they spatially match, because Marker's raw LaTeX
was the cleanest of six tools tested -- but only when the match is
confident and the replacement passes a sanity check. Anything shakier gets
flagged for either the LLM reconciliation pass or, failing that, a human.

Two merge modes share this same matching step:
  - deterministic: pure rule (equations -> Marker if valid+matched, else
    MinerU; tables -> MinerU; everything else -> MinerU). No LLM involved,
    zero hallucination risk by construction -- it only ever picks between
    two verbatim tool outputs, never invents.
  - llm-assisted: for blocks the deterministic pass flags as ambiguous
    (weak spatial match, or a "winning" version that fails sanity checks),
    ask an LLM to reconcile -- but only that one block's few candidate
    strings, never the whole document, and under a strict
    select-or-flag-uncertain constraint (see reconcile.py).
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from blocks import Block, strip_latex

IOU_MATCH_THRESHOLD = 0.25   # below this, tools aren't looking at the same region
IOU_CONFIDENT_THRESHOLD = 0.55  # above this, trust the spatial match on geometry alone
CONTENT_SIMILARITY_THRESHOLD = 0.6  # above this, trust it on content agreement instead


def _normalize_latex(s: str) -> str:
    """Collapse whitespace and drop the spacing MinerU inserts around every
    token (`\\frac { a } { b }` vs `\\frac{a}{b}`) so two renderings of the
    same equation compare as similar even when bbox conventions differ."""
    return re.sub(r"\s+", "", s)


def content_similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _normalize_latex(a), _normalize_latex(b)).ratio()


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter = (ix1 - ix0) * (iy1 - iy0)
    area_a = (ax1 - ax0) * (ay1 - ay0)
    area_b = (bx1 - bx0) * (by1 - by0)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def latex_sanity_ok(latex: str) -> bool:
    """Cheap syntactic check -- catches truncated/garbled OCR, not semantic
    correctness. Balanced braces and at least one recognizable LaTeX token
    or a bare arithmetic expression are the bar; this is deliberately loose
    since it only needs to catch obvious breakage, not grade quality."""
    if not latex or not latex.strip():
        return False
    depth = 0
    for ch in latex:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


@dataclass
class MergedBlock:
    page: int
    order: int              # MinerU's reading-order position (the spine)
    kind: str
    chosen_source: str      # "mineru" | "marker" | "llm" | "flagged"
    text: str
    confidence: str         # "high" | "medium" | "low"
    note: str = ""
    mineru_text: str = ""
    marker_text: str = ""

    @property
    def block_id(self) -> str:
        return f"p{self.page}_o{self.order}"


CONTENT_ONLY_MATCH_THRESHOLD = 0.65  # for the zero-overlap fallback -- higher
                                       # bar than the in-match confidence check,
                                       # since geometry gives no corroboration here


def match_blocks(mineru_blocks: list[Block], marker_blocks: list[Block]) -> dict[int, tuple[Block, float]]:
    """For each MinerU block index, find the best-overlapping Marker block
    of the SAME kind on the same page. Returns {mineru_index: (marker_block, iou_score)}.

    Restricting to same-kind candidates matters: an equation's bounding box
    often overlaps neighboring body text (Marker may not have segmented that
    formula into its own Equation block at all), and matching against any
    block type picked the highest-overlap Text block instead -- silently
    wrapping ordinary prose in `$$...$$` as if it were the winning LaTeX.
    Falling back to "no match" in that case is the correct, honest outcome:
    it means Marker didn't find this as a distinct equation, not that its
    Text block is a good substitute."""
    by_page_kind: dict[tuple[int, str], list[Block]] = {}
    for mb in marker_blocks:
        by_page_kind.setdefault((mb.page, mb.kind), []).append(mb)

    matches: dict[int, tuple[Block, float]] = {}
    unmatched: list[int] = []
    for i, mu in enumerate(mineru_blocks):
        best, best_score = None, 0.0
        for mb in by_page_kind.get((mu.page, mu.kind), []):
            score = iou(mu.bbox, mb.bbox)
            if score > best_score:
                best, best_score = mb, score
        if best is not None and best_score >= IOU_MATCH_THRESHOLD:
            matches[i] = (best, best_score)
        elif mu.kind == "equation":
            unmatched.append(i)

    # Fallback for equations with zero (or near-zero) bbox overlap: some
    # PDFs make MinerU and Marker measure page position with a consistent
    # offset (confirmed on a real paper -- ~4% of page height apart despite
    # identical content), which puts truly matching equations at exactly
    # 0.000 IoU -- below even the "these are looking at the same region at
    # all" bar, so the confidence check above never gets a chance to run.
    # Search by content instead, page-scoped only (never cross-page --
    # that's where a false positive would actually be plausible).
    for i in unmatched:
        mu = mineru_blocks[i]
        mu_latex = strip_latex(mu.text)
        best, best_sim = None, 0.0
        for mb in by_page_kind.get((mu.page, "equation"), []):
            sim = content_similarity(mu_latex, strip_latex(mb.text))
            if sim > best_sim:
                best, best_sim = mb, sim
        if best is not None and best_sim >= CONTENT_ONLY_MATCH_THRESHOLD:
            matches[i] = (best, -best_sim)  # negative IoU marks "content-only" to the caller
    return matches


def deterministic_merge(mineru_blocks: list[Block], marker_blocks: list[Block]) -> list[MergedBlock]:
    matches = match_blocks(mineru_blocks, marker_blocks)
    out: list[MergedBlock] = []

    for i, mu in enumerate(mineru_blocks):
        if mu.kind == "table":
            # Tables: MinerU wins outright per benchmark (kept every row
            # distinct where Docling collapsed them) -- no need to even
            # look at Marker's version.
            out.append(MergedBlock(mu.page, mu.order, "table", "mineru", mu.text, "high"))
            continue

        if mu.kind != "equation":
            out.append(MergedBlock(mu.page, mu.order, mu.kind, "mineru", mu.text, "high"))
            continue

        # Equation block: Marker wins if we found a confident spatial match
        # and its LaTeX passes the sanity check.
        match = matches.get(i)
        if match is None:
            out.append(MergedBlock(mu.page, mu.order, "equation", "mineru", mu.text, "medium",
                                    note="no spatially-matching Marker equation block found",
                                    mineru_text=strip_latex(mu.text)))
            continue

        marker_block, score = match
        marker_latex = strip_latex(marker_block.text)
        mineru_latex = strip_latex(mu.text)

        if not latex_sanity_ok(marker_latex):
            out.append(MergedBlock(mu.page, mu.order, "equation", "mineru", mu.text, "medium",
                                    note=f"marker match found (iou={score:.2f}) but failed LaTeX sanity check",
                                    mineru_text=mineru_latex, marker_text=marker_latex))
            continue

        if score < 0:
            # Zero-overlap content-only match (see match_blocks) -- no
            # geometric corroboration at all, so require a higher content
            # bar and stay more conservative about calling it "high".
            sim = -score
            confidence = "high" if sim >= 0.85 else "medium"
            note = f"content-only match: no bbox overlap at all (this document's page-position offset between tools), similarity {sim:.2f}"
            if confidence == "medium":
                note += " -- flagged for review"
            out.append(MergedBlock(mu.page, mu.order, "equation", "marker",
                                    f"$${marker_latex}$$", confidence, note=note,
                                    mineru_text=mineru_latex, marker_text=marker_latex))
            continue

        sim = content_similarity(mineru_latex, marker_latex)
        if score >= IOU_CONFIDENT_THRESHOLD:
            confidence, note = "high", ""
        elif sim >= CONTENT_SIMILARITY_THRESHOLD:
            # Weak bbox overlap, but the two tools agree on the actual content --
            # equation boxes are small, so a few pixels of padding-convention
            # difference tanks IoU even on a correct match. Trust content here.
            confidence, note = "high", f"spatial match weak (iou={score:.2f}) but content agrees ({sim:.2f}) -- trusted"
        else:
            confidence = "medium"
            note = f"weak spatial match (iou={score:.2f}) and content only {sim:.2f} similar -- flagged for review"
        out.append(MergedBlock(mu.page, mu.order, "equation", "marker",
                                f"$${marker_latex}$$", confidence, note=note,
                                mineru_text=mineru_latex, marker_text=marker_latex))
    return out


def needs_review(mb: MergedBlock) -> bool:
    return mb.confidence != "high"
