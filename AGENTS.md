# AGENTS.md — machine-oriented description of this repository

Hand this file to an AI agent (or read it yourself) before changing anything
here. It is the contract: what exists, how it is built, how it is verified,
and the rules that must not be broken. Keep it in sync with `README.md` and
`docs/USER_MANUAL.md` whenever a feature changes — `tests/test_docs_guard.py`
checks public CLI flags in their owning AGENTS entry and manual section;
README coverage is limited to the selftest pointer. (`SKILL.md` is the *other* agent
file: it teaches an agent how to *use* the tool, not how to maintain it.)

## 1. What this repository is

A scientific-PDF to Markdown extractor built on MinerU's `pipeline` backend,
a post-processor that fixes what the extractor gets wrong in ways that can
be fixed safely, a fixture suite with documents of known content that
measures both, and two round-trip checks that need no ground truth. Licence
Apache-2.0 (`LICENSE`, `NOTICE`); version in `VERSION` (0.11.1), history in
`CHANGELOG.md`, citation in `CITATION.cff`. The public project is
SciTech PDF Extractor, published as `scitech-pdfextractor`.

| Path | Role |
|---|---|
| `pipeline/extract.py` | the CLI. Flags: `input`, `--out`, `--quick`, `--lang`, `--retries`, `--timeout`, `--fallback`, `--no-blocks`, `--raw`, `--keep-raw`, `--log-dir`, `--quiet`, `--verbose`, `--selftest`, `--engines` (`0` default, `1,3`, keys, `all`), `--registry`, `--pages`, `--part-pages`, `--resume`, `--version`; `build_parser()`, `environment_report()` and `run_multi()` exposed |
| `tools/book_extract.py` | Verified page-part checkpoints, resumable extraction and assembly with source-page coordinates and per-part provenance |
| `tools/book_cleanup.py` | Carries raw part proposals into combined readings with explicit delivered locations; uncertain furniture occurrences remain proposals |
| `tools/review_lines.py` | Source-local native PDF line warnings and verified native line movement; loads matching direct/registered/book evidence |
| `tools/pdf_regions.py` | Builds native/raster retry PDFs and verifies source/crop/engine/runtime/config/artifact cache identities |
| `tools/private_regressions.py` | Replays fingerprinted private crop labels with `--manifest` and `--out`; no bundled papers, labels or archived executable code |
| `pipeline/review.py`, `tools/review_document.py`, `tools/review_state.py`, `review_ui/` | Local whole-paper reader. Open a permanent run or Markdown shortcut. Optional `--pdf`, `--ref`, `--registry`, `--alternative-run`, `--validation`, `--port`. State and outputs belong under that run’s `review/` directory. |
| `engines.toml` | the engine registry (data, not code): per engine `key`, `env`, `probe`, `command`, `output`, `sidecar`, `requires`, `identity_environment` (extra inherited variable names to fingerprint), `ocr`, `formulas` (false: skipped at display-formula spots), `gpu_gb`, `gpu_optional_gb`, `licence`, `notes`, `[engines.benchmark]` (dated); `[paths]` (conda root, recorded binaries), `[python]` (env → interpreter overrides) |
| `tools/engines.py` | `load_registry()`, `parse_selection()`, `availability()`, `run_engine()`, `render_template()`; CLI `--registry`, `--select`, `--run`, `--pdf`, `--out`, `--timeout` (no arguments: list engines with availability) |
| `tools/compare.py` | `split_units()`, `align()`, `compare(mds, reference, blocks, skip_kinds)`, `critical_first()`, `render_report()`; CLI `engine=path.md …`, `--ref`, `--blocks`, `--no-formulas` (engines skipped at display-formula spots), `--out`, `--json`, `--title` |
| `bench/` | the benchmark harness on a local difficult set: `manifest.toml` (public identifiers, page ranges, why each is hard), `local.toml` (gitignored: where the PDFs and outputs live), `run.py` (`--engines`, `--only`, `--timeout`, `--compare-only`, `--force`, `--local`, `--registry`, `--report`), `review.py` (`--only`, `--local`, `--outdir`: one HTML review page per document, critical spots first, with page crops; `--combined FILE`: one page for every document, critical spots and small crops, fit for sharing); outputs never committed |
| `bench/check_release.py` | Checks all 20 Linux CPU engine and input combinations from the permanent run directories; positional inputs/runs and `-o`/`--out` JSON report. See [test inputs, settings and expected outcomes](docs/LINUX_CPU_TEST.md). |
| `tools/figure_links.py` | Rewrites local image URLs for each delivered Markdown copy and resolves native MinerU image names against its retained assets. |
| `pipeline/environment.yml`, `pipeline/setup.ps1` | tested CPU conda spec (MinerU 3.4.5, six 1.17.0, PyMuPDF/4LLM 1.28.2, NumPy 2.4.6, torch 2.13.0+cpu, torchvision 0.28.0+cpu); historical Windows installer |
| `tools/marker_service.py` | owned local fast-layout/OCR-error/llama.cpp services; `--llama-server`, `--models`, `--threads`, `--startup-timeout`, `--timeout`, then `--` and Marker command. Durable setup in `docs/INSTALL_LINUX.md`. |
| `tools/latexnorm.py` | `tokens()`, `canonical()`, `similarity()`, `pretty()` — the LaTeX comparison and rewrite rules |
| `tools/score.py` | `score(md, truth) -> dict`; CLI `--md`, `--truth`, `--json` |
| `tools/postprocess.py` | `process(md, blocks) -> (md, report)`; CLI `markdown`, `--blocks`, `-o`/`--out`, `--no-latex`, `--no-accents`, `--no-furniture`, `--no-entities`, `--report`; `build_parser()` exposed |
| `tools/roundtrip.py` | `elements` (`--pdf`, `--content-list`, optional delivered `--md`, `--out`, `--dpi`, `--threshold`, `--work`) and `document` (`--pdf`, `--md`, `--out`, `--work`) |
| `tools/isolated_worker.py` | Fail-closed Linux bubblewrap worker for TeX/Pandoc; no network or host home/config, read-only public runtime, writable bounded job only |
| `tests/fixtures/spec.py` | the single source of every fixture (LaTeX source AND truth derive from it) |
| `tests/fixtures/build_fixtures.py` | `--no-tex`, `--check`; writes `src/*.tex`, `truth/*.json`, `pdf/*.pdf` (+ the rasterised scan) |
| `tests/fixtures/run_fixtures.py` | `--score-only`, `--refresh-golden`, `--only`, `--source`; writes `report.json` |
| `tests/fixtures/golden_raw/` | MinerU's untouched output on the reference machine (input of the post-processor tests) |
| `tests/fixtures/golden/` | Delivered output. The suite enforces `floors.json` and the one-to-one formula baselines in `formula_occurrence_floors.json`. |
| `tests/test_*.py` | the suite (`python -m unittest discover -s tests`); `PDFX_RUN_EXTRACTOR=1` enables live extraction |
| `tests/conformance.py`, `tests/test_githubify_conformance.py` | vendored publication checker (body comparison runs when the private canonical copy is available; public project copyright attribution) |
| `docs/USER_MANUAL.md`, `docs/build_manual.py` | the manual (`--outdir`, `--no-pdf`, `--strict`, `-v`/`--verbose`) |
| `docs/ROUNDTRIP.md` | how quality is checked and how blocks are located on the page |
| `docs/experiments/ensemble/` | archived MinerU + Marker merge experiment; not part of the product; its own README |
| `scripts/watch_upstream.py` | weekly upstream watch of MinerU (`--weekly`, `--snapshot`, `--state-dir`, `--outdir`, `--log-dir`, `--quiet`, `--version`); historical Windows `scripts/register_watch_task.ps1` schedules it |
| `SKILL.md` | the agent skill; if installed at `~/.claude/skills/pdf-extract/SKILL.md`, that optional copy must stay byte-identical |

## 2. Data contracts

On Linux, `pipeline/extract.py` allocates `documents/<sha256>/runs/<run-id>/`
under the output root for each extraction. `tools/run_storage.py` hashes the
input snapshot, records the run in `run.json` and publishes shortcuts for
unambiguous filenames. Read the run record before consuming a draft or its
sidecar. Engine output directories must belong to the current run.
Only usable, non-comment Markdown can supply a primary draft. A later engine
or comparison failure must preserve earlier successful attempts and artifacts.
`--timeout` is finite positive seconds per attempt (default 3600), including
each part and direct Quick. Timeouts, Ctrl+C, SIGTERM and SIGHUP terminate the attempt's
process group and discoverable Linux descendants, including separate sessions.
This is lifecycle cleanup, not containment of deliberately daemonized commands.
Nested adapters inherit the requested timeout for each attempt. Explicit argument errors use exit 1 before creating output.

Book mode uses `--pages START-END` (physical PDF pages, one-based inclusive),
`--part-pages N` and optional verified reuse with `--resume`. Validate the
single-PDF selection before creating output. The parent run hashes the full
source snapshot. `page_ranges` records the selected original page interval;
the reader excludes unselected pages from omission checks. External review
alternatives must cover the same range (an explicit full range is equivalent
to an older whole-document run).

Completed parts are reusable only with matching source, range, settings,
engine configuration and verified artifact fingerprints. Identity includes
hashes of the effective vendor/runtime environment and config files, including
the default MinerU JSON. Relative `MINERU_TOOLS_CONFIG_JSON` paths resolve
against the user home, matching MinerU. Registry `identity_environment` lists
additional inherited variables to fingerprint; declared engine environment
values are always included. Hash secret values instead of storing them.
Copy reused evidence
into the new run and retain the actual original producer run IDs. Combined
Markdown and sidecars use current-run assets and original page indexes.
Only an engine successful on every part can supply a whole-book reading.
Failed/incomplete alternatives retain their part evidence. A partial book
must not publish a successful draft. Independently verified blank source parts
retain explicit empty checkpoints; a wholly empty selection cannot succeed.
Missing contained image files and placeholder destinations remain literal with
persisted warnings; escaping paths and nonregular files fail the part. `--raw` is rejected in book mode;
native raw evidence is retained per part regardless of `--keep-raw`, without
an assembled raw shortcut. Toggling that flag alone does not invalidate a part.
Fallback output has its own producer/configuration identity and cannot be reused
as a successful primary-engine checkpoint. Earlier reviewed runs stay independent.

Assembled MinerU cleanup retains each proposal's original `line` and
`source_markdown` under its part. `delivered_line` or `delivered_range`
locates it in the joined copy; uncertain repeated targets remain marked.
`<name>.assembled.md` retains the joined pre-furniture draft and is not
claimed as native engine output. Cross-part furniture inspection uses original
block geometry, preserves uncertain delivered occurrences as proposals and never
alters native part files. All line/offset accounting uses LF boundaries.

Explicit engine keys, numeric positions and `all` dispatch through the
registry even if only MinerU is selected. The default and `--engines 0`
retain direct mode when MinerU is the default engine. Registered runs use
the engine interpreter's bin directory and configured environment for both
the probe and command. The built-in MinerU adapter pins the console script
to that interpreter. `--registry` takes precedence over `PDFEXTRACT_REGISTRY`,
the user config at an absolute `$XDG_CONFIG_HOME/pdfextractor/engines.toml` (default
`~/.config/pdfextractor/engines.toml`), and the shipped registry, in that order.
Relative XDG_CONFIG_HOME is ignored. Registry engine keys are unique safe
path components; output/sidecar templates must resolve within their engine's
current-run directory. Registry commands are trusted executable configuration.

For registry runs, validate explicit CLI options before creating output,
logs or a run. Direct-only options are `--lang`, `--retries`, `--fallback`,
`--no-blocks`, `--raw`, `--verbose` and the direct Quick selector `--quick`.
Report every incompatible option together and return exit code 1. A registry
selection can use `--keep-raw` when it includes MinerU. Publication exposes
the raw shortcut when the primary draft has a raw file.

For whole-document alternatives, the last explicitly supplied run for an
engine takes precedence over its bundled alternative. The nonempty primary
keeps its own Markdown and run ID. `candidate_runs` names the actual source
run for each engine, and `external_sources` maps selected external engines
to their folders for geometry recovery. Both derive from the same choice as
the Markdown and asset root. In an older saved review, `corrected_run_ids`
keeps formerly misattributed run IDs. The public retry history exposes the
corrected `run_id` and the original `recorded_run_id`. Stored audit
events and reviewed text retain their original contents.

The reader's section issue list follows the same rule as section approval:
include every item with `needs_decision` or an unresolved `optional` reading.
In a pending or deferred section, an excerpt with `numbers_differ` needs an
explicit `select` or `edit` before approval. Merging retains pending numeric
decisions from either excerpt. The public view exposes `number_choice_required`
and `needs_decision`. Older reviews use their saved excerpt history, including
undo. Existing approved sections retain their status on load.
Retry recovery uses the kernel-owned `retry.lock`, rather than PID liveness.
Navigation and the collapsible outline are browser interactions, separate from
the saved revision and the reviewer's section order.
Merging preserves unresolved flags from either excerpt. If either excerpt is
included, the joined reading stays included with an explicit choice required
when inclusion differs. Engine order is retained; uncertain geometry cannot
silently reorder the delivered reading. Abandoned pending retries recover as
interrupted when no worker holds their run's retry lock. A joined primary and
optional reading is no longer optional; unresolved choices still require a decision.

Fresh reviews check substantial native text lines within matched prose
regions. Text repeated elsewhere does not prove the local line survived.
Possible omissions become optional source-gap warnings with empty reading
text and a `source_line` annotation. They never insert PDF text into the
Markdown. Native `lines_deleted`/`cross_page` evidence suppresses a moved-line
warning only when the receiving occurrence survives in the delivered reading.
Existing approved reviews are not rebuilt or revised on load for new warnings.
Scans and short/noisy lines remain outside this conservative text-layer check.
MinerU's `<name>.middle.json` and `<name>.model.json` are retained byte-for-byte;
book evidence remains per part, with original-page offsets applied only in
the reader's derived view. Native boxes are PDF points, not per-mille.

Revision-checked `retry` accepts `force_ocr` (boolean), optional `raster_dpi`
(36–600, default 200) and `raster_color_mode` (`rgb` default or `gray`). Only
suitable OCR-capable registry engines receive forced raster inputs. An OCR
candidate has its own alternatives key and `candidate_metadata`; selection
retains the actual `engine` with a separate `reading_key`. Original readings
remain available. Attempts retain source/input hashes, requested locations,
raster settings and transforms, runtime/config identities and artifact hashes.
Only verified matching evidence can be reused. A repeated forced request can
reuse its reading; an ordinary retry still requests the next independent
engine. Table context scope is recorded explicitly. Other section approvals,
revision checks, undo and superseded results retain their existing semantics.

In the difficult-set benchmark, `<outputs>/<engine>/<id>.run.json` describes
the latest attempt. Use Markdown and optional sidecar paths from a successful
record. An ordinary run retries failed or missing results. `--compare-only`
uses saved records and returns exit code 2 for incomplete selections. Each
local comparison stores the participating record hashes for the HTML renderer.

The excerpt controls send revision-checked `move_item`, `delete_item` and
`restore_item` actions. A move changes reading order and retains the
excerpt’s PDF locations. Deleted excerpts stay recoverable within the run.
Both draft and reviewed exports follow the saved list of excerpts.
Reviewed downloads return bytes without creating export files on GET.
Both reviewed downloads require a packaged file for each included image
or a reviewer-supplied replacement description. A revision-checked
`resolve_figure` changes a single occurrence and reopens its section.
`tools/review_figures.py` identifies image occurrences and packaged assets.
The ZIP includes the same Markdown bytes and the local images it references.
The reader maps Delete and Enter to the selected excerpt's delete and edit
actions. Ctrl+Z uses the revision-checked `undo` action on the saved review.
`tools/review_undo.py` records the fields needed to reverse a change in
the run's state. The response exposes `last_undo` for the most recent
reversible action. Text editors retain their native undo behavior.
An image `edit` accepts an optional `description` alongside `text` in one
revision and undo entry. An annotation-only save uses `describe` and retains
the reading's engine. Both paths use the same exported figure description.
An imported formula check uses `source_region` (1-based page and per-mille
box). A changed page, box or appended region sets `validation.status` to
`stale` and clears the displayed score. Report import still verifies the PDF,
Markdown and retained sidecar fingerprints. Only a check for the current crop
can restore a score after a placement change.
For a repeated header or footer, the reader uses the engine's original
excerpt order and source geometry to identify the occurrence. Reopening
a review can recover missing highlights independently of the saved order.

**`<name>.blocks.json`** (copied from MinerU's `content_list.json`): a JSON
array in reading order; each entry has `type` (`text`, `equation`, `table`,
`image`, `list`, `header`, `footer`, `page_number`, …), `page_idx` (0-based),
`bbox` `[x0, y0, x1, y1]` in **per-mille page coordinates** (0..1000 per
axis, origin top-left; multiply by the page size in points), `text`
(`text_level` 1/2 for title/heading on text blocks; `text_format: latex` on
equations; `table_body` HTML on tables; `img_path` on images).

**Truth JSON** (`tests/fixtures/truth/<id>.json`): `id`, `title`, `author`,
`sections[]`, `paragraphs[]` (reading order, inline math as `$…$`, captions
as `Table N: …` / `Figure N: …`), `formulas[{latex, display, number?}]`,
`tables[{caption, grid}]` (grid expanded: rowspan/colspan cells repeated),
`furniture[]` (strings that must not appear), `accented_words[]` (NFC),
`figures`, `font_encoding`, `scanned?`.

**Score report** (`tools/score.py`): `text_word_sim`, `text_char_sim`,
`headings`, `accents`, `accents_found`, `furniture_leaks`, `formula_sim`,
`formula_exact`, `formula_per_item`, `table_cells`, `table_shape`, `images`,
`n_display_extracted`, `n_inline_extracted`, `n_tables_extracted`.

Formula content scores use one-to-one assignment. `formula_per_item` follows
truth order. `formula_missing` lists 1-based truth positions and `formula_extra`
lists observed positions within each layout. `formula_layout_mismatches`
identifies matched pairs with different layouts. `formula_legacy` retains the
historical independent best matches for the original regression floors.

Table scoring reads HTML and Markdown pipe grids in source order. It pairs
truth and extracted tables one-to-one to maximize mean cell accuracy at the
original row and column. A match needs at least one equal nonempty cell.
Identical grid dimensions break ties. `table_missing` and `table_extra` list
1-based unmatched table positions in the truth and Markdown respectively.

**Post-process report.** Counts include `latex`, `accents`, `furniture`,
`entities`, `controls`, `lost_delimiters` and `pending_review`. `latex` counts
applied changes; preserved controls produce proposals rather than repairs.
Typed header/footer text matches remain proposals without occurrence proof. The
`suggestions` array is persisted in `<name>.cleanup.json` with the source
Markdown filename and 1-based raw line numbers. Pending edits preserve the
engine reading. Cleanup distinguishes currency next to inline math, so prices
leave the following formula delimiter available to the span scanner.
Spacing acute/grave accents require independent OT1 evidence and a safe
word context; contractions, elisions, primes and escaped grave remain proposals.
Other spacing marks on isolated symbols or uppercase scientific bases also
remain proposals. Word-initial lowercase repairs need OT1 evidence and a word
continuation; the explicit superscript-ring encoding for Å is supported.
For a spacing tilde (U+02DC) that could form a precomposed letter, ordinary
prose cleanup composes the accent only when a letter precedes the mark and
the base and following letter are adjacent lowercase letters. Other such
matches retain their engine reading and receive a line-numbered proposal.
Cleanup preserves literal link and image destinations, including HTML
`href` and `src` values. Visible labels receive ordinary prose cleanup.
Relative image rebasing remains the responsibility of `tools/figure_links.py`.
Marker uses the registered interpreter’s `{python_bin}/marker_single`
and receives the configured `{llama_server}` path in `LLAMA_CPP_BINARY`.

**Comparison report** (`<name>.compare.json`, `tools/compare.py`):
`reference`, `engines` (participants), `empty` (excluded alternatives),
and optional `structured_only` (short alternatives contributing display equations
or tables). Below 20 comparison words, only supported, nonempty structured
readings qualify. They participate at matched spots and stay out of other
spots' `per_engine` and `faltering` fields. An unplaced reading is an `extra`.
`counts` (`agree`, `majority`, `disagree`, `extra`, `alone` — only the
reference has the unit, no other engine has anything there —, `unchecked` — spots
where fewer than two engines participate, including capability skips),
`spots[]` each with `kind` (`heading`, `para`, `display`, `table`, `extra`),
`index` (reference unit), `verdict`, `per_engine` (engine → text or null),
`sims` (engine → similarity to the reference), `faltering`, `numbers_differ`,
`page`/`bbox` (from the reference sidecar when it is MinerU's). Multi-engine
layout: `<name>.md` (reference), `<name>.alt/<engine>.md`,
`<name>.alt/<engine>/` (full output + log), `<name>.compare.md`.
A blank or HTML-comment-only reference produces `status: "reference_required"`,
`reference_candidates` (engine keys), `counts: null`, and empty `spots` and
`engines` arrays. The comparison CLI writes its requested reports and exits 2.
The reader persists the explicit reference choice under the original run,
rebuilds its excerpts using that reading, and starts them pending review.
For prose and table cells, the comparator normalizes explicit powers of ten
and E notation for numeric comparison. It preserves the printed mantissa
digits and the original readings in `per_engine`.
For prose and headings, pairwise agreement requires the same sequence
of explicit English negation markers, including contracted forms of “not.”
Similarity aligns readings; changed letter/digit content cannot be hidden as
agreement. Short unmatched readings remain visible. Table-only alternatives
do not meet the prose threshold. Table script roles, SI unit case and separated
digits remain distinct. HTML expansion is capped at 10,000 cells; invalid spans
produce local `diagnostics`/`table_diagnostics`. Engine readings remain literal;
normalizing printed equation tags happens only in internal comparison keys.

**Audit log** (`<out>/logs/extract-<stamp>.log`): version, command line,
registry path, launcher `environment_report()` JSON, registered interpreter
per selected registry engine, file results and outcome.

Every run starts with `engines: []`, including early failures and interrupts.
The release checker validates saved records and artifacts per case and finishes
the full matrix even when a case has malformed JSON or incomplete fields.

Document round trips retain unique `number_recall` and additionally expose
`number_occurrence_recall`, original/retained/missing/extra occurrence totals,
and counted missing/extra token strings. Each observed token earns credit
once. These are whole-document counts, not evidence of correct placement.
Both render paths require Linux bubblewrap isolation. Unavailable isolation
must never fall back to a compiler with host filesystem access.
Automatic Pandoc page numbering is disabled. Render DPI is 36–600 and
threshold finite within 0–1; validate before writes. Worker limits bound output capture and file sizes, per-process address space
and CPU, and per-user process count inside the isolated namespace (`prlimit`
from util-linux is required). A polling aggregate job limit bounds each active
job. Completed and failed jobs are deleted, retaining only the current PDF
until measurement; auto-created work directories are removed on exit. These
are not cgroup aggregate memory/CPU limits or hard disk quotas.
Public system runtime mounts remain readable; home directories and private
host configuration are not exposed. Raw TeX is supported inside this boundary.

Private regression inputs and inspected crop labels live outside the tree.
The replay verifies every declared file's SHA-256 and containment before
using it. A known wrong reading passes only when its annotated diagnostic is
reproduced; this is not extraction accuracy certification. Validation requires
source-line label uniqueness inside the crop, grouping only vertically aligned
native pieces of one printed row. Derived source text is never inserted into
a delivered reading. Reports preserve
annotation authorship and whether human approval was recorded. Public tests
use generated PDFs. The NTFS archive remains a read-only source.

## 3. Workflows

Run verification with a Python environment containing `requirements.txt`,
including PyMuPDF and NumPy. Round-trip scores and flags must be ordinary
Python floats and booleans, with accurate flagged totals and JSON export.

Extract on configured Linux: `python3 pipeline/extract.py <pdf|dir>
--engines mineru --out <dir>`. The registry owns the engine interpreter and
model configuration. For direct mode, activate the MinerU environment and
omit `--engines` or use `--engines 0`; `--selftest` checks that interpreter.
Book slicing and the reader need PyMuPDF in the launcher environment.

Change the extractor or the post-processor → `python
tests/fixtures/run_fixtures.py --refresh-golden` (needs MinerU) → read the
table → commit `golden/`, `golden_raw/`, `report.json` and, if a metric legitimately moved
up, `floors.json` (never lower a floor to make a test pass).

Refresh requires a successful new MinerU run for every selected PDF, with its
matching SHA-256, delivered and raw Markdown, and nonempty block data. The
native block file serves both baselines when MinerU kept the original paths.
A rewritten image path requires the separate raw block file from that run. The
fixture runner stages all replacements, including the score report. The next
invocation recovers an interrupted publication. Use `--score-only` separately
to score saved outputs. A partial refresh preserves scores for unselected fixtures.
Scoring-only and partial refreshes preserve producer metadata. Per-fixture
`provenance` records extraction identity; `scoring` records its own timestamp,
selection, versions and hashes. Fixture `--check` includes derived scan truth
and must not create output directories.

Change a fixture → edit `spec.py` only → `python
tests/fixtures/build_fixtures.py` (needs pdflatex) → commit `src/`, `pdf/`,
`truth/` together.

Release: bump `VERSION`, add the `CHANGELOG.md` section, update
`CITATION.cff` (version, date; validate with `cffconvert --validate -i CITATION.cff`), `python -m unittest discover -s tests`,
pyflakes over `pipeline tools tests docs scripts bench`, annotated tag, GitHub
Release from the changelog section.

## 4. Hard rules

- Never lower a floor in `floors.json` or `formula_occurrence_floors.json`; never edit `truth/*.json` by hand
  (regenerate from `spec.py`).
- The post-processor must never invent content: it rewrites spacing,
  composes unambiguous accents that exist as precomposed letters and unescapes
  entities. Repeated furniture and ambiguous controls remain proposals for
  review; automatic furniture removal is disabled. A lost delimiter is reported,
  not guessed.
- `SKILL.md` claims about hardware or backend must match
  `extract.py --selftest` on the machine they describe.
- Engines are added to `engines.toml`, never hard-wired in Python; an
  entry carries a dated `[engines.benchmark]`. `tools/compare.py` never
  merges or chooses between engines: it reports agreement, and the reader
  decides (docs/DESIGN.md 2.7–2.8).
- A runtime dependency (a server binary, a model) lives under the project
  or a recorded bulk location named in `[paths]`; never in a temporary
  directory (docs/DESIGN.md 3.2).
- No personal paths, research data, downloaded papers or model weights in
  the tree (`.gitignore` covers `audits/`, `.remember/`, outputs); the
  only committed PDFs are project-generated fixtures. The regression suite
  uses `tests/fixtures/spec.py`. The CPU release test also uses the controlled
  plot and its series values under `bench/fixtures/`.
- Every `.py` carries the SPDX header; pyflakes is clean at every commit.
