# DESIGN.md — decisions, trade-offs, and what was rejected

This document exists because a reviewer is entitled to ask *why the
repository is shaped this way*, and because the answers are not recoverable
from the code. It records the problem framing, every decision that had a
real alternative, the trade-off taken, and what was tried and abandoned.
Dates refer to the audits in the project's private `audits/` directory; the
measurements they cite are the ones in `tests/fixtures/report.json`.

---

## 1. The problem

Reading scientific literature with an AI assistant only works if the
assistant reads the *right* text. Text-layer dumps turn every formula into
noise and every table into one cell, and return nothing on scans. The
strong document parsers of 2026 (MinerU's VLM backends, PaddleOCR-VL,
GLM-OCR, olmOCR, Marker's balanced mode) want a Linux machine with 8 GB of
GPU memory or a cloud API that receives the document. The reference machine
here is a Windows laptop with a 4 GB Pascal GPU that current PyTorch builds
no longer target.

The gap this repository fills is narrow: an extractor that runs on such a
machine, a repair layer for the defects that can be fixed without guessing,
and — the part missing from every extractor we surveyed — **a number on the
result**: fixtures of known content that score each step, and round-trip
checks that work on any paper without ground truth.

### Prior art, and how this differs

| Work | What it does | How this differs |
|---|---|---|
| MinerU (OpenDataLab) | the extractor we drive; `pipeline` backend is the only one that runs on CPU and Windows | we add the post-processor, the fixture suite, the sidecar contract and the round trips; we redistribute none of it |
| Marker (Datalab) | best raw LaTeX on native PDFs; weights under a revenue-capped licence; CPU path needs a llama.cpp server | an optional second opinion in the engine registry, never the spine |
| Docling (IBM) | strong tables and reading order; formula enrichment impractical on CPU here | a registry engine for tables and order; formulas stay MinerU's |
| OmniDocBench, olmOCR-bench, CDM | benchmarks and metrics the field uses | we borrow their shapes (source ground truth, element render matching, pass/fail unit tests) at fixture scale, generated from LaTeX we wrote |
| Nougat | evaluated against arXiv LaTeX sources | the same idea, applied as a shippable fixture suite instead of a corpus |
| Mathpix, LlamaParse, Mistral OCR, Gemini | cloud parsers, good quality | they upload the document; one was caught altering numbers; out of scope by design |

---

## 2. Architectural decisions

### 2.1 One primary engine, one primary Markdown

**Decision.** `pipeline/extract.py` runs MinerU's `pipeline` backend and
delivers one `<name>.md`, post-processed.

**Alternative rejected:** picking the "best" engine per document or per
block. The six-tool benchmark of August 2026 (seven documents, judged by
eye) chose MinerU; the September audit turned that judgement into fixtures
so a tool update cannot silently reverse it. Anything that chooses per
block is §3.1.

### 2.2 A sidecar for positions; Markdown stays clean

**Decision.** `<name>.blocks.json` (MinerU's `content_list.json`, verbatim)
carries type, page index and bbox in per-mille page coordinates for every
block, in reading order. The Markdown has no coordinates.

**Alternative rejected:** HTML comments or attributes in the Markdown with
page and bbox. Rejected because every downstream reader (a person, an LLM,
pandoc) would have to strip them, and because the sidecar is what makes the
round trips and the multi-engine alignment possible without touching the
delivered text.

### 2.3 The post-processor never guesses

**Decision.** Passes rewrite formula spacing, compose accents that exist as
precomposed letters, remove lines proven repeated *in the page margins*,
unescape entities and strip control characters. A lost delimiter
(`\left. … \right.`) is counted and reported, never replaced.

**Trade-off.** Some defects stay (the `ff` ligature that loses a letter, a
Greek letter read as a CJK character). A dictionary-based repair would fix
some and invent others; a reader can check a reported gap, not an invented
word.

**Lesson recorded 2026-09-04.** The furniture pass originally keyed on any
short text block repeated on two pages. It passed every fixture and deleted
every "where" before an equation on a real paper. Every pass that removes
content now needs a false-positive fixture, and the pass is gated on the
extractor's own label or on the margin position of the block.

### 2.4 Fixtures generated from a single specification

**Decision.** `tests/fixtures/spec.py` is one Python structure per fixture;
`build_fixtures.py` writes the LaTeX source *and* the truth JSON from it,
compiles with TeX Live and rasterises one PDF into a text-less scan.

**Alternative rejected:** hand-written truth for real papers. Rejected
because real papers cannot be committed (licence, personal library), because
hand truth drifts, and because a fixture whose source and truth derive from
the same data cannot disagree with itself.

**Trade-off.** Fixtures are small and set in Computer Modern; they measure
the extractor on our layouts, not on Elsevier's. Real-paper survival runs
(the manual §6) and the benchmark harness (`bench/`) cover the gap without
shipping the papers.

### 2.5 Floors, not targets

**Decision.** `floors.json` holds regression floors per fixture and metric;
the suite fails when any metric drops below its floor; floors are refreshed
only upward.

**Alternative rejected:** exact golden-file equality. Rejected because a
newer MinerU that improves three formulas and changes the spacing of a
fourth would fail an exact comparison while being strictly better.

### 2.6 Round trips where they mean something

**Decision.** Three checks: source round trip on fixtures (ground truth
known); element render round trip on any paper (crop each formula's bbox,
re-render the extracted LaTeX, compare ink); document round trip as a
compile-and-recall regression gate.

**Alternative rejected:** PDF → Markdown → PDF with a page-level pixel
diff. Rejected on 2026-09-01 after a survey: no extractor validates itself
that way because pandoc or Typst reflow everything, so the diff measures
typesetting, not extraction. The pixel idea survives at element level, in
place, and the roadmap extends it to a layout-preserving reconstruction
(each block re-rendered into its own bbox) so that text and table blocks
get the same treatment as formulas.

**Known limit.** The ink metric over-flags journals set in Times (13 of 17
formulas on a 1999 PRL, all compiling). A character-level or
recogniser-consistency metric is the planned replacement; until then the
check is a ranking for review, and the manual says so.

### 2.7 An engine registry that is data, not code

**Decision (2026-09-04).** Available engines are described in
`engines.toml`: command line, environment, whether the engine OCRs, the GPU
memory it needs, licence of its weights, and measured accuracy and timing
on the fixtures. `tools/engines.py` reads the file, reports which engines
can actually run on this machine, and runs the ones asked for. The user
picks engines by number or name; `0` means the default (the primary).

**Alternative rejected:** one Python adapter class per engine, hard-wired.
Rejected because the engine landscape changes monthly and because a
contributor with a GPU we do not have should be able to add an engine by
adding an entry, with its benchmark, and nothing else.

### 2.8 Several outputs, compared, instead of one merged output

**Decision (2026-09-04, maintainer).** When more than one engine runs, every
engine's Markdown is delivered (`<name>.alt/<engine>.md`) and a comparison
aligns them block by block and reports, for each spot, whether all engines
agree, whether most agree and some falter, or whether all disagree — the
last category first. The reasoning that consumes the extraction sees all
the evidence; nothing chooses for it.

**Alternative rejected:** the merge (§3.1).

---

## 3. What was tried and abandoned

### 3.1 The block-level merge (August 2026, `docs/experiments/ensemble`)

MinerU and Marker were run on the same PDF and merged per block: tables
from MinerU, formulas from Marker where a confident spatial and content
match existed. On a 10-paper corpus 71 % of formulas were flagged for
review; on the September re-audit the merged output was *worse* than raw
MinerU — headings, images and tables dropped by the block mapper, page
furniture emitted as text, `&amp;` inside LaTeX, and a wrong Marker
formula chosen over MinerU's correct one. The matcher (page-scoped bbox
plus content fallback) was sound; the *decision* step was the failure. The
matcher is reused by the comparison of §2.8; the decision step is not.

### 3.2 Marker as a shipped dependency

Marker's CPU path needs a llama.cpp server binary that lived only in a
session's temporary directory; when that directory aged out, the ensemble
silently lost its second engine, and the September re-run never got the
server healthy. Rule recorded: a runtime dependency lives under the project
or a recorded bulk location and is named in the installer, or it is not a
dependency. Marker stays in the registry as optional, flagged unavailable
until its server is recorded.

### 3.3 Docling's formula enricher on CPU

Killed after 29 minutes on a four-page paper. Docling without the enricher
runs in under four minutes and is kept for tables and reading order.

### 3.4 GPU on the reference machine

PyTorch ≥ 2.8 dropped Pascal; `torch 2.7.x+cu126` is the recoverable pin
and is documented, not automated (decision pending).

---

## 4. Invariants the suite enforces

- Every command-line flag appears in `README.md`, `docs/USER_MANUAL.md` and
  `AGENTS.md` (`test_docs_guard.py`).
- Post-processing never lowers any fixture metric and raises accents on the
  OT1 fixture (`test_postprocess.py`).
- No fixture metric falls below its floor (`test_fixtures.py`).
- The installed skill copy is byte-identical to `SKILL.md`; the vendored
  publication checker is byte-identical to its canonical copy.
- LICENSE, NOTICE, disclaimer and SPDX headers are present and worded as
  required (`test_license.py`).
