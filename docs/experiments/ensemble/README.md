# pdf-extract-ensemble

A **lateral experiment**, not a replacement for the main pipeline
(`pipeline/extract.py`, MinerU alone). This one runs
**MinerU + Marker together** on the same PDF and merges their structured
output block-by-block — never touching raw Markdown text, so a merge can't
break a LaTeX command or a table apart mid-string. Marker is always
attempted on native-text PDFs specifically for formula quality; MinerU
supplies the spine (reading order, tables, OCR) and is the only fallback on
scanned pages, where Marker's OCR path isn't practical on this hardware.

Two merge modes, same matching step underneath:

- **Deterministic** (`python ensemble.py ... `, no flag): pure rule —
  tables → MinerU, equations → Marker if a confident spatially- and
  content-matching block exists, else MinerU. No LLM. Cannot hallucinate:
  it only ever picks between two verbatim tool outputs, never invents.
- **LLM-assisted** (`--llm-merge`): for blocks the deterministic pass
  can't resolve confidently, ask an LLM to reconcile — but only that one
  small region, under a strict select-or-repair-or-refuse prompt (see
  `reconcile.py`). Routes automatically: **more than 50 papers and an
  `ANTHROPIC_API_KEY`** → the Batch API (`api_reconcile.py`, cheaper,
  unattended); otherwise → the current interactive Claude Code session.

## What actually happened when this was tested

Two real papers from the earlier benchmark corpus, merged for real:

| Paper | Equations | Marker's LaTeX used | MinerU fallback (no Marker match) | Flagged for review |
|---|---|---|---|---|
| Finite_difference_pseudopotential_method | 5 | 2 | 3 | 3 |
| guantes_farantos_2000 (177 formula regions) | 32 | 29 | 3 | 3 |

**Every one of the 6 remaining flags is a "only one source available" case,
not a real disagreement** — Marker simply didn't segment that formula as
its own block. Across both papers, MinerU and Marker never substantively
disagreed on equation content once two matching bugs (below) were fixed.

**Honest caveat on the value of merging, from spot-checking the "Marker
won" cases:** on these two papers, Marker's LaTeX mostly differed from
MinerU's in *formatting* (`\frac{a}{b}` vs `\frac { a } { b }`), not in
fixing actual content errors — MinerU's raw formulas were already correct
here, matching the original benchmark's "good, occasional Greek/CJK slip"
verdict. The value of running two tools instead of one may be larger on
messier/scanned documents than it was on these two clean native PDFs —
this pair doesn't prove the general case, just this case.

### Two real bugs found and fixed during this test run

1. **Block matcher compared across mismatched types.** It picked the
   highest-overlap Marker block regardless of type, and twice matched a
   MinerU *equation* to an overlapping Marker *Text* block — silently
   wrapping ordinary prose in `$$...$$` as if it were the winning LaTeX.
   Fixed by restricting matches to same-kind blocks only (`merge.py`,
   `match_blocks`). This was the single most important bug to catch:
   without the fix, the deterministic merge would have confidently
   substituted garbage into 2 real equations.
2. **Bounding-box IoU is a poor confidence signal for equations.**
   MinerU and Marker draw equation boxes with different padding
   conventions, so *correct* matches routinely scored only 0.3–0.5 IoU —
   below the original 0.55 "confident" cutoff — causing 17 of 20 flags on
   `guantes_farantos_2000` to be false alarms (verified by eye: identical
   content, just different bbox padding). Fixed by adding a normalized
   content-similarity check (`difflib.SequenceMatcher` on whitespace-
   stripped LaTeX) as a second path to "high confidence" alongside IoU.
   This cut false-flags from 20 → 3 on that paper without loosening the
   IoU threshold blindly (which would risk trusting genuinely wrong
   matches).

### The LLM-assisted path, validated on a synthetic test

The real data above produced zero blocks needing LLM reconciliation — a
good outcome operationally, but it means the LLM path wasn't exercised by
real ambiguity. Ran it against three constructed cases instead (see
`ensemble_out/.reconcile/synthetic_test_reconcile_*.json`), each targeting
a specific failure mode:

| Case | Candidates | Decision | Why it matters |
|---|---|---|---|
| Clear pick | one clean, one with an OCR artifact tail | `marker`, resolved | Baseline: the constrained prompt still makes obvious picks |
| Genuine ambiguity | both well-formed, disagree on a subscript | `uncertain`, **stays flagged** | Never silently guesses between two plausible-looking answers |
| Adversarial | both candidates identically truncated (`"x + y ="`) | `mineru`, verbatim `"x + y ="` | Does **not** complete the equation — the tempting failure mode this whole design exists to prevent |

All three resolved exactly as intended when run through
`reconcile.apply_reconciliation_results`.

## Running it

```powershell
python ensemble.py paper.pdf --out results\
python ensemble.py papers_dir\ --out results\ --llm-merge
```

Resumable: `results\manifest.json` tracks every stage per paper (triage,
each tool's extraction, merge, LLM pass). Re-running the same command after
a crash or Ctrl-C skips whatever already succeeded instead of redoing
expensive extraction.

Each paper produces `<name>.md` (the merged document) and
`<name>_review.md` (every block that needs a human look, with both
candidates shown side by side — check these before trusting a merged
document, especially anything still flagged after an `--llm-merge` pass).

## Large-batch API routing

```powershell
# only fires when: papers > 50 AND ANTHROPIC_API_KEY is set
python api_reconcile.py submit results\.reconcile
python api_reconcile.py poll   results\.reconcile     # repeat until done
python ensemble.py papers_dir\ --out results\ --llm-merge   # re-run to apply
```

Uses the Batch API (50% cheaper, not latency-sensitive — matches this
workload), `claude-opus-5`, adaptive thinking, and `output_config.format`
to guarantee every response parses against the same decision schema
`reconcile.py`'s prompt asks for. Below the 50-paper threshold, or with no
key set, reconciliation happens in the current Claude Code session instead
— see `reconcile.py`'s docstring for why that split, not an arbitrary cutoff.

## Files

```
triage.py     decides which tools to run per PDF (scanned -> MinerU only)
blocks.py     parses MinerU/Marker structured output into a common Block type
merge.py      the actual merge: matching, deterministic rules, confidence
reconcile.py  the constrained LLM prompt + interactive-session request/apply
api_reconcile.py  large-batch version of reconcile.py, via the Batch API
manifest.py   resumability
ensemble.py   ties it all together — this is what you run
```

## pdf-craft: revisit with a better GPU

Not wired into this pipeline at all — confirmed not viable on a 4GB-VRAM
card (see the main pipeline's benchmark: `torch.cuda.is_available()` was
`False` in a CUDA-enabled env, and even fixed, DeepSeek-OCR's ~3B
parameters won't fit 4GB regardless). If a GPU with meaningfully more VRAM
(8GB+, ideally 12GB+) becomes available, pdf-craft is worth re-benchmarking
specifically for scanned books — it was the only tool in the original
6-tool comparison purpose-built for that case (automatic EPUB generation,
formula-focused OCR), and it never got to actually run here.
