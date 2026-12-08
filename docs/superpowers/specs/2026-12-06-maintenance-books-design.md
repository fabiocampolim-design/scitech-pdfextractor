# Maintenance, book extraction and archived regression evidence

Historical specification. Naming was subsequently resolved as SciTech PDF
Extractor. Current behavior and review corrections supersede dated planning notes.

The operator authorized R12–R17, then resumable page ranges, then archive proposals A2–A4 on 6 December 2026. Implement that order. Existing successful extraction and saved reviews must keep working. Linux is the supported platform. The public name remains parked.

## Review fixes

- R12: retain the existing unique-number score; additionally count original, retained, missing and extra number occurrences. Repeated values earn credit only once per observed occurrence. Empty originals have no recall score.
- R13: initialize every run with an attempts list. A malformed or incomplete saved record produces a per-case error, never an aborted release matrix. Preserve the expected empty Quick scan outcome.
- R14: execute third-party TeX and Pandoc in a filesystem-isolated Linux worker, without network or access to private host files. Only the job directory is writable. Keep process deadlines and shell escape disabled. Missing or unusable isolation yields an explicit unavailable result; no unsafe fallback.
- R15: make the shipped skill and setup documentation follow the working Linux registry route. Preserve documented legacy Windows setup as historical. Keep an installed skill copy identical when present.
- R16: document the run-storage and reader checkpoint and all delivered work under Unreleased. Do not publish a release or invent a version/tag.
- R17: run the existing browser suite in CI with a reproducibly installed browser, alongside Python tests.

## Resumable book extraction

Add opt-in page selection and fixed-size parts to the existing extraction CLI. Page numbers are physical PDF pages, one based and inclusive. Use the existing engine registry and per-engine run records. Each invocation still creates a distinct draft under the full input's content-addressed history. Completed parts can be reused only with matching input SHA-256, page range, extraction settings and engine configuration, after checking recorded artifacts. Missing, changed or failed artifacts are rerun. An interrupted invocation leaves completed parts available.

Join delivered Markdown in source order and rebase every image URL. Publish combined sidecars with original page indexes. The book record lists source ranges and their actual producing run IDs. Keep part-local raw sidecars and engine evidence unchanged. A partially completed book is never advertised as successful. Do not republish reviewed Markdown or mutate prior reviews.

The CLI is `--pages START-END` (one-based inclusive; omit for the whole PDF),
`--part-pages N` (positive fixed part size), and `--resume` (opt-in verified
part reuse). Page selection without a part size is one part. These options
require a single PDF; validation happens before output creation. The book
launcher needs PyMuPDF. Segmented extraction rejects `--raw`; `--keep-raw`
retains the untouched files per part rather than claiming an assembled file
is an original engine reading. Select a primary that succeeded for every
part. Include a combined alternative/comparison only for engines with every
part; retain incomplete engines' evidence and outcomes separately. A reader
must not invent missing-page warnings outside the explicitly selected range.

## Archive proposals

- A2: preserve native MinerU middle/model evidence in new runs. Detect missing PDF text lines locally inside matched prose blocks, even when the same words survive elsewhere. Recognize evidence of cross-page line movement so a moved line is not called lost. Present uncertain source-line warnings for review, never insert text or change an approved section on load. Retain the two archived investigations privately with input/evidence fingerprints.
- A3: add an explicit reviewer retry option that rasterizes only the selected source page/region before sending it to an OCR-capable engine. Record that choice in the retry cache key and audit. Retain original PDF coordinates and original engine readings. Unsupported engines must report a useful error.
- Persist A3 raster DPI, colour mode and source-to-raster transform with the
  attempt; materially different rasterization must never reuse another input.
- A4: copy a small set of difficult archived crops and associated outputs into ignored private evidence storage with a manifest of hashes and per-crop labels. Include missing lines, moved lines and a scientific structured reading. Clearly identify agent annotations; do not claim human approval. Provide an executable private regression runner and public generated-fixture regression tests. Never commit downloaded papers, crops, personal paths or private engine outputs.
- Each private case names executable expectations: the specific missing
  source line, moved-line classification, or structured content discrepancy.
  Hash checks alone do not count as regression checks.

## Approach and constraints

Extend the current CLI/run and review-action contracts rather than adding a separate book application or reviving the ensemble. A standalone book driver would duplicate engine configuration and publication; reusing unverified archived part manifests would risk accepting stale output. Keep new responsibilities in focused helper modules.

The existing unique-value metric and original engine evidence remain available. Never lower scoring floors or edit generated truth by hand. Every Python file carries the SPDX header. Update README, AGENTS and the user manual with public behavior and flag changes. Validate with focused failure reproductions, the complete Python/browser suites, pyflakes, saved Linux release records, and fresh bounded engine runs where needed. Do not rerun an entire book merely to test resumption.
