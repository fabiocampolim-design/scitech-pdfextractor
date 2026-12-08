# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[Semantic Versioning](https://semver.org/). The current version is in
`VERSION` and is printed by `extract.py --version`.

## [Unreleased]

### Added

- Linux content-addressed PDF histories: each extraction has an independent
  permanent run with its source fingerprint, engine outcomes, draft,
  figures, coordinates and audit trail. Filename shortcuts preserve
  compatible access where names are unambiguous.
- Local whole-paper reader with PDF highlights, rendered Markdown,
  section approvals, independent readings, region retries and portable
  reviewed exports. Move, delete, restore and undo preserve source locations
  and saved review history. Figure edits support reviewer descriptions.
- Linux setup and bounded agent prompts for science projects using
  configured engine interpreters and durable local models.
- Document round trips report retained, missing and extra number occurrences
  alongside the historical unique-value score. TeX/Pandoc run in a Linux
  bubblewrap worker with no private host files or network; unavailable
  isolation is reported without an unsafe fallback.
- Browser CI installs the Chromium revision selected by the locked
  Playwright package and runs the reader's existing regression suite.
- Resumable book extraction selects physical page ranges, checkpoints
  fixed-size parts, and verifies source, runtime, settings and every retained
  artifact before reuse. New drafts retain producer provenance, original
  page coordinates and portable figures; incomplete engines stay out of
  whole-book comparisons. Cleanup proposals survive assembly, and only
  uncertain furniture remains available as a source-located proposal.
- Native MinerU layout/model evidence is retained. Fresh reviews warn about
  substantial lines lost inside matched prose regions, using local ordered
  coverage and verified native movement evidence. Existing saved approvals
  are preserved.
- Reviewer-controlled forced OCR rasterizes chosen regions with recorded
  transforms and settings, preserves original candidates, and exposes a
  separately attributed reading. Verified retry evidence can be reused after
  reopening; unsuitable engines and incomplete checks retain visible outcomes.
- Private crop replay verifies source fingerprints and expected line, table
  and formula diagnostics. Papers and visually inspected labels stay outside
  the repository, with annotation authorship and human approval state recorded.

### Fixed

- Verified the December full review and repaired content preservation, numeric
  comparison, table bounds, engine failures, book checkpoints, reader merges,
  crop evidence and reviewed figure packaging. See `docs/REVIEW_CORRECTIONS.md`
  for all review dispositions and regression coverage.
- Registry definitions in saved book/retry provenance hash configured environment
  values. Failed configuration-path inspection cannot expose a credential as a key.
- Private source-row labels verify aligned native PDF pieces together, retaining
  uniqueness and crop bounds when author links partition one printed row.
- Engine attempts have finite process-group deadlines; a later engine-local
  filesystem failure does not discard an earlier successful primary reading.
- TeX/Pandoc execution bounds output, address space, CPU, file sizes and monitored
  aggregate job usage. Generated page numbers cannot earn measurement recall.
- Pinned the tested MinerU CPU stack and shipped the local Marker service launcher
  with durable model/binary setup instructions and model snapshot identities.
- Benchmark home paths expand correctly, default reports stay under outputs,
  weekly watch history survives reruns, strict manual builds report glyph failures,
  and CI checks real compiler paths plus vendor reproducibility.

- Public distribution uses project-level attribution and portable review-note
  links. The generated-fixture evidence bundle omits personal machine paths.
- Element round-trip reports use ordinary Python scores and flags, so JSON
  export succeeds and flagged equations are counted correctly.
- Sandboxed Pandoc/XeLaTeX uses a nonhidden job-local temporary directory
  and read-only public paper-size definitions. TeX's restrictive file policy,
  shell-escape prohibition and filesystem/network isolation remain enforced.
- Scientific comparison detects changed powers of ten and English
  negations. Short equation/table alternatives contribute at supported
  spots, and an empty reference requires an explicit replacement choice.
- Disputed numeric readings require an explicit selection or edit before
  section approval. Changing a formula crop invalidates its old render score.
- Explicit external alternatives keep their Markdown, assets, geometry and
  actual source run together. Both reviewed exports require local figure
  assets or a reviewer-chosen description.
- Cleanup preserves literal link destinations, ambiguous spacing accents
  and currency adjacent to inline math, recording uncertain proposals.
- Explicit engine selections consistently use registered interpreters and
  reject unsupported direct-mode options before creating output.
- Difficult-set comparisons consume current successful attempt records;
  fixture refresh verifies every new extraction before publishing baselines.
- Formula and table metrics match extracted occurrences one-to-one,
  report unmatched items and retain historical formula regression floors.
  Table scoring accepts HTML and Markdown pipe grids.
- Early failed/interrupted runs retain an attempts list. Release checks
  report damaged or incomplete run evidence per case and finish the matrix.
- The shipped extraction skill and pipeline setup guide use the Linux
  registry route, including successful direct MinerU records with no
  individual registry attempts.

### Validation checkpoint

On 7 December 2026, the compiler follow-up ran 431 Python tests with two
optional checks skipped. All 26 round-trip tests and nine worker tests passed
without skips, including live pdfLaTeX and Pandoc/XeLaTeX compilation inside
bubblewrap. CLI checks exported equation JSON with the correct flagged count
and compiled the document fixture with 96% word recall. Pyflakes and the
documentation guard passed.

Commit `2349cd1` completed the December maintenance, resumable books and
archive proposals. The final suite ran 430 Python tests with four optional
checks skipped, and all 35 browser tests passed. Pyflakes and documentation
checks passed. Seven fresh MinerU fixture extractions preserved all baseline
outputs and scores; all 20 saved CPU release cases passed. Bounded live tests
verified book-part reuse and forced OCR, and four private crop cases reproduced
their expected diagnostics. Private labels are agent-authored, without human
approval. At that checkpoint TeX/Pandoc were absent, so live compilation
was not tested; isolated worker boundary and unavailable-path tests passed.

Before the December maintenance follow-up, commit `bf2120d` passed 312
Python checks with four optional checks skipped, 32 browser tests and the
20 saved Linux CPU release cases. Saved-case verification is distinct from
fresh engine extraction. The first maintained release targets Linux;
legacy PowerShell setup is retained as historical documentation.

## [0.10.0] - 2026-09-04

Several engines, compared instead of merged; an engine registry that is
data; the difficult-set benchmark harness; two post-processor defects fixed
with failing-first tests.

### Added
- `engines.toml`, the engine registry: per engine the command line,
  environment, OCR capability, GPU memory needed, weight licence and a dated
  benchmark; `[paths]` for recorded binaries, `[python]` for interpreter
  overrides, `[engines.environment]` for per-engine variables. Entries:
  MinerU (default), pymupdf4llm text layer, Docling (no formula enricher,
  `TORCH_COMPILE_DISABLE=1` because its layout stage wants MSVC on Windows),
  Marker (unavailable until its llama.cpp server is recorded).
- `tools/engines.py`: registry loader, selection syntax (`0`, `1,3`, keys,
  `all`), availability with a reason, runner with timing and log.
- `tools/compare.py`: several engines' Markdown split into units, aligned
  to the reference (tolerant of split or joined paragraphs), each spot
  classified agree / majority / disagree / extra with numbers compared
  exactly; report with critical spots first; nothing merged or chosen.
- `extract.py --engines` and `--registry`: the first selected engine is
  delivered as `<name>.md`, the others as `<name>.alt/<engine>.md`, plus
  `<name>.compare.md` and `.json`.
- `bench/`: `manifest.toml` (eight difficult documents by public identifier
  and page range), `run.py` (every available engine, timings, comparisons,
  numbers-only `report.json`), `review.py` (one self-contained HTML page per
  document, critical spots first with page crops).
- Community files (`CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`) and
  `docs/DESIGN.md` (decisions, trade-offs, what was abandoned).
- Tests: 86 (was 60): registry, selection, availability, runner, comparison
  alignment and verdicts, the `--engines` flow, the two fixes below.

### Fixed
- The furniture pass removed any short body line that repeated on two
  pages — "where" before an equation, on every page of a physics paper.
  It now removes only blocks the extractor typed as header/footer/page
  number or short text blocks that sit in the page margins (bbox from the
  sidecar). False-positive test added.
- Prose dollar amounts ("$5 and $10") were rewritten as a formula.

## [0.9.0] - 2026-09-02

First version of the unified repository (pre-release: the product name is
still the working name, see README).

### Added
- One repository: the MinerU wrapper (`pipeline/`, history kept) and the
  MinerU + Marker merge experiment (`docs/experiments/ensemble/`, history
  kept, not part of the product).
- Fixture suite (`tests/fixtures/`): seven documents specified once in
  `spec.py`, rendered by `build_fixtures.py` to LaTeX source, PDF (pdflatex)
  and ground-truth JSON, including a rasterised text-less scan;
  `run_fixtures.py` extracts and scores; `golden/`, `floors.json` and
  `report.json` are the dated regression baseline.
- `tools/latexnorm.py`: canonical LaTeX (spacing, braces, `\tag`,
  `\left…\right` are not differences) and `pretty()` for tokenised
  formula-model output.
- `tools/score.py`: text, headings, accents, page-furniture, formula and
  table (rowspan/colspan-expanded) metrics against a fixture's truth.
- `tools/roundtrip.py`: element round trip (crop each formula from the PDF at
  the sidecar's bbox, re-render the extracted LaTeX, compare ink) and
  document round trip (pandoc compile + text-layer word/number recall).
- `tools/postprocess.py`: LaTeX pretty-printing, split-accent repair,
  repeated-furniture removal, entity unescaping; wired into `extract.py`
  (`--raw` keeps the extractor's output untouched).
- `extract.py`: `<name>.blocks.json` sidecar (MinerU block list with page
  index and per-mille bbox), `--no-blocks`, `--raw`, `--keep-raw`,
  `--selftest`, `--version`, per-run audit log under `<out>/logs/`,
  `--log-dir`, `--quiet`, `--verbose`; `build_parser()` exposed.
- `docs/ROUNDTRIP.md`, `docs/USER_MANUAL.md` (+ `docs/build_manual.py`),
  `AGENTS.md`, `LICENSE` (Apache-2.0), `NOTICE`, `CITATION.cff`, CI on
  Linux/Windows/macOS with pyflakes before the suite, vendored
  `tests/conformance.py`.

### Fixed
- Four pyflakes findings in the ensemble experiment; its README and demo
  script no longer carry machine-specific paths.
