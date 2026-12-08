# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""LLM-assisted reconciliation for blocks the deterministic merge flagged
as ambiguous. Deliberately scoped to ONE small block at a time, never the
whole document -- both for cost (a flagged equation is a few dozen tokens,
not the few-thousand-token full page) and, more importantly, to keep the
model from having room to "helpfully" rewrite or invent content beyond the
specific region under review.

The prompt below is the actual hallucination guardrail: it is written as
select-or-repair-or-refuse, never "produce the best version." A model
asked to reconcile two OCR readings of a formula can fabricate a plausible
-looking term that's in neither source; this prompt exists specifically to
make that the wrong move rather than the easy one.

Same prompt, two callers:
  - This session (interactive, small batches, no API key needed) reads
    reconcile_requests.json, reasons over it directly, writes
    reconcile_results.json by hand. That's what "the current request as
    fallback" means per the pipeline's own routing rule.
  - api_reconcile.py (large batches, requires ANTHROPIC_API_KEY) calls the
    Anthropic API with this exact prompt per block, unattended.
"""
from __future__ import annotations

import json
from pathlib import Path

from merge import MergedBlock, needs_review

RECONCILE_SYSTEM_PROMPT = """You are reconciling two independent extractions of the SAME small region \
of a scientific PDF (a single equation, table, or short text block), produced by two different OCR/layout tools.

Your only job: decide which candidate is correct, or repair an obvious character-level OCR artifact \
using ONLY symbols/characters that already appear in at least one of the candidates. You are not \
writing new content -- you are choosing between, or lightly correcting, what's already there.

Rules, in order of priority:
1. If the candidates agree (or are trivially the same after whitespace/formatting differences), pick either.
2. If they disagree but one is clearly syntactically broken (unbalanced braces, truncated, garbled \
characters) and the other is well-formed, pick the well-formed one.
3. If both are well-formed but differ in actual content (different symbols, different terms), and you \
cannot determine which is correct from the region alone, output "uncertain" -- do NOT guess, do NOT \
average them, do NOT invent a third version.
4. Never introduce a symbol, term, subscript, or digit that does not appear in at least one candidate. \
"Repairing" means fixing an obvious scan artifact (e.g. a stray character), not improving or completing \
the math.

Respond with strict JSON: {"decision": "mineru"|"marker"|"repaired"|"uncertain", \
"final_text": "<only if not uncertain>", "rationale": "<one short sentence>"}"""


def build_reconciliation_requests(merged: list[MergedBlock]) -> list[dict]:
    requests = []
    for mb in merged:
        if not needs_review(mb) or mb.kind != "equation":
            continue
        if not mb.mineru_text and not mb.marker_text:
            continue
        requests.append({
            "block_id": mb.block_id,
            "page": mb.page,
            "kind": mb.kind,
            "candidates": {
                "mineru": mb.mineru_text,
                "marker": mb.marker_text,
            },
            "reason_flagged": mb.note,
        })
    return requests


def write_reconciliation_requests(merged: list[MergedBlock], out_path: Path) -> int:
    reqs = build_reconciliation_requests(merged)
    out_path.write_text(json.dumps(reqs, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(reqs)


def apply_reconciliation_results(merged: list[MergedBlock], results_path: Path) -> list[MergedBlock]:
    results = {r["block_id"]: r for r in json.loads(results_path.read_text(encoding="utf-8"))}
    out = []
    for mb in merged:
        r = results.get(mb.block_id)
        if r is None:
            out.append(mb)
            continue
        decision = r["decision"]
        if decision == "uncertain":
            out.append(MergedBlock(mb.page, mb.order, mb.kind, "flagged",
                                    mb.text, "low",
                                    note=f"LLM reconciliation: uncertain -- {r.get('rationale', '')}",
                                    mineru_text=mb.mineru_text, marker_text=mb.marker_text))
        else:
            out.append(MergedBlock(mb.page, mb.order, mb.kind, f"llm:{decision}",
                                    f"$${r['final_text']}$$", "high",
                                    note=f"LLM reconciliation: {r.get('rationale', '')}",
                                    mineru_text=mb.mineru_text, marker_text=mb.marker_text))
    return out
