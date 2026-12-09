# SciTech PDF Extractor — User Manual

Version 0.11.1, released 9 December 2026. Changes are listed in the
changelog. This manual describes maintained workflows
and their limitations. `tests/test_docs_guard.py` checks public CLI flags
in their owning manual section and AGENTS entry.

For the everyday Linux workflow and copyable agent prompts, start with the [CLI and agent quickstart](LINUX_QUICKSTART.md).

## 1. What it does

`pipeline/extract.py` turns scientific PDFs (papers, textbook chapters,
scans) into Markdown with LaTeX formulas, HTML tables, extracted images and a
sidecar that records where every block sat on its page. The maintained checkout targets Linux. Its default engine is MinerU with the
CPU-capable `pipeline` backend. Post-processing formats supported LaTeX,
repairs unambiguous split accents and proposes uncertain furniture cleanup. A fixture suite
with documents of known content measures every one of those steps.

## 2. Installation

Requirements: Linux and Python 3.11 or newer. Engine environments and model
snapshots need several GB of disk; allow additional space for retained runs
and figures. A GPU is optional. The shipped conda file is one installation
route; the engine registry also accepts existing virtual environments.

```bash
conda env create -f pipeline/environment.yml
conda activate pdfextract
python pipeline/extract.py --selftest
```

The environment file installs the default engine. Additional engines use their
own interpreters, weights and registry entries. [Tested Linux versions and settings](LINUX_CPU_TEST.md)
The [tested CPU installation recipe](INSTALL_LINUX.md) includes package pins,
durable model locations, pinned model revisions and the packaged Marker service
setup. Unpinned MinerU major upgrades are not supported by this adapter.

Copy `engines.toml` to `~/.config/pdfextractor/engines.toml` (or the
`pdfextractor/` directory under `$XDG_CONFIG_HOME`). Set each `[python]`
entry to its environment's absolute interpreter path. Keep downloaded model
snapshots and server binaries in durable locations recorded by the registry.
For offline MinerU, add an `[engines.environment]` table to the MinerU entry
and set `MINERU_MODEL_SOURCE`
to `local` and `MINERU_TOOLS_CONFIG_JSON` to a JSON file whose
`models-dir.pipeline` points to the snapshot. Then use the configured route:

```bash
python3 tools/engines.py
python3 pipeline/extract.py paper.pdf --engines mineru --out results
```

The launcher can use the system Python; registered commands use their own
interpreters. `--selftest` checks the current interpreter's direct MinerU
installation, while `tools/engines.py` probes configured registry engines.
The legacy `pipeline/setup.ps1` script is retained as historical Windows
setup. Current run storage uses Linux filesystem locking; Windows is not a
supported platform for this maintained checkout.

`--selftest` prints what will actually run: engine, backend, device (`cpu`
or `cuda` with the card's name) and versions. **Trust that output, not this
manual**, for the machine in front of you.

GPU note: MinerU needs `torch >= 2.6`; PyTorch's CUDA 12.8+ wheels dropped
Pascal cards (GTX 10xx). On such a card install `torch 2.7.x` from the
`cu126` index inside the env; on CPU everything works, only slower (about
one to five minutes per paper on eight cores).

For the fixture suite and the round-trip tools, install the Python dependencies
in the environment whose interpreter runs the checks:
`python -m pip install -r requirements.txt` (PyMuPDF, numpy). Also install
TeX Live (`pdflatex`, `xelatex`), pandoc, Linux bubblewrap (`bwrap`) and
util-linux `prlimit`. Without the rendering
tools the corresponding tests skip. If bubblewrap cannot provide isolation,
round-trip rendering reports unavailable and does not run the compiler.

## 3. Extracting

```bash
python pipeline/extract.py paper.pdf                       # -> ./extracted/paper.md
python pipeline/extract.py papers_dir/ --out results/      # every *.pdf below papers_dir
python pipeline/extract.py paper.pdf --quick               # text layer only, seconds
python pipeline/extract.py paper.pdf --keep-raw --verbose  # also MinerU's untouched Markdown
```

Each invocation of `pipeline/extract.py` prints the permanent path of every
successful draft. Within the chosen output root, each PDF has a history at
`documents/<sha256>/runs/<run-id>/`. The digest covers the PDF bytes. A renamed
copy gets a new run in the same history. Each run keeps its Markdown, figures,
coordinates and comparisons together. The run ID contains a UTC timestamp and a
unique suffix. `run.json` records the input path, digest, producing engine,
relative Markdown path, review status and audit log location. A usable draft
has `status` set to `succeeded` and `review_status` set to `unreviewed`.
A record still marked `running` after its process exits is incomplete.

Batch callers can use the existing filenames in the output root (default
`./extracted`). On Linux these are shortcuts to the latest successfully
published run for that name. To read several artifacts from the same run, use
the printed draft's directory or resolve the Markdown shortcut once and read
its siblings there. Failed runs retain their own record. When two different PDFs
share a stem, use each printed run path. The CLI retires the ambiguous shortcuts.
If a pre-existing file occupies a shortcut name, the CLI preserves it, prints
the permanent draft path and exits with status 2 so a batch job can detect the
conflict. Choose a fresh output root when importing older results.

Files in a run and its shared audit log include the following.

| file | content |
|---|---|
| `<name>.md` | the Markdown, post-processed unless `--raw` |
| `<name>_assets/` | images MinerU cropped (figures, and formulas/tables it could not parse) |
| `<name>.blocks.json` | MinerU's block list: `type`, `page_idx`, `bbox` in per-mille page coordinates, text; the position record (skip with `--no-blocks`) |
| `<name>.raw.md` | MinerU’s original bytes before post-processing. `--keep-raw` also exposes the shortcut in the output root. |
| `<name>.raw.blocks.json` | Original MinerU block list when a figure path had to change in the delivered block list. Page numbers and boxes are preserved. |
| `<name>.middle.json`, `<name>.model.json` | Retained native MinerU layout/intermediate evidence. Original bytes and PDF-point coordinates are preserved. For books these files remain with each part. |
| `<name>.cleanup.json` | Proposed cleanup edits, their original text and raw line numbers. |
| `logs/extract-<stamp>.log` | audit log: command line, environment report, per-file outcome (`--log-dir` moves it) |
| `<name>.alt/` | Files and logs from each registry-run engine and a convenient Markdown copy. |
| `<name>.compare.md`, `<name>.compare.json` | Comparison when at least two engines produce Markdown (§3.1). |

Open the Markdown where the extractor delivered it. The MinerU draft and block
list use the same `<name>_assets/` directory. Original MinerU Markdown uses
`images/`, which resolves in its permanent run directory. With `--raw` or
`--keep-raw`, the output root also exposes those native image names. If two
different images need the same native name, or a user-owned `images/` path
already exists, the CLI reports a shortcut conflict and prints the permanent
draft path. Each permanent run still opens its own images. To move a draft
with its figures, copy its entire run directory and preserve relative paths.

### Books and page ranges

For a book, choose a part size and optionally a source interval. Physical
PDF pages are one-based and inclusive; printed page labels do not change
the selection. Use a launcher environment with PyMuPDF, such as the reader
environment, and the configured engine registry.

```bash
python pipeline/extract.py book.pdf --engines mineru --part-pages 20 --out results
python pipeline/extract.py book.pdf --engines mineru --pages 41-120 --part-pages 20 --resume --out results
```

`--pages START-END` alone extracts one selected part. `--part-pages N`
without `--pages` covers the whole PDF. `--resume` requires one of these
options and reuses only completed parts with matching PDF bytes, page
interval, extraction settings and effective engine environment/configuration, after checking
recorded artifact fingerprints. Changed, missing or damaged part evidence
is extracted again. These options require a single PDF; invalid ranges,
nonpositive sizes and incompatible `--raw` fail before output is created.

Each invocation creates a separate permanent run for the original full PDF.
Completed parts survive interruption and can be reused by the next
`--resume` invocation. A partial book does not publish a successful draft.
Independently verified blank source parts receive explicit empty checkpoints,
without claiming an engine extraction. A wholly empty or placeholder-only
reading cannot publish success. Missing contained image files, empty destinations
and fragments remain literal with warnings stored in the part checkpoint and
run evidence; source plates and other nonblank pages still need usable output.
Paths escaping the part and nonregular asset files remain delivery failures.
Opening its failed run in the reader shows its outcomes without launching
a whole-book fallback; resume through the extraction CLI.
The run records each part's actual producer, including reused parts. It
copies reused evidence into the new run so its Markdown and local figures
travel together. Combined block indexes refer to the original PDF pages.
The reader checks only the selected interval for missing pages. External
alternative runs must cover the same interval.

The latest filename shortcut can point to a selected interval; check `page_ranges`
in its `run.json` before treating it as a whole-book extraction. Ambiguous names
use permanent run paths, while previous runs remain available.

An engine must succeed on every selected part to appear as a whole-book
reading. Only complete readings enter the combined comparison; incomplete
engine evidence remains with its parts. Native raw Markdown and sidecars are
retained per part regardless of `--keep-raw`; toggling that flag alone does not
invalidate a checkpoint. A fallback result retains its actual producer and is
retried for the primary engine on a later resume. There is no assembled raw shortcut because
joining parts changes the document. Earlier drafts and approved reviews
remain in their own runs.

The assembled MinerU reading carries cleanup proposals from every part.
Each proposal retains its original raw file and line, with a separate
location in the delivered copy. Repeated uncertain targets stay marked.
Furniture candidates retain source geometry and remain proposals when their
delivered occurrence is uncertain. `<name>.assembled.md` retains the joined
draft and is also available beside a published cleanup shortcut; untouched
engine readings remain per part.

### Whole-paper review

The server binds to loopback and rejects cross-site browser requests. It has
no per-user authentication; local clients can access a running session.

```bash
python pipeline/review.py results/paper.md
```

Use the permanent draft path for a specific run, or pass its directory or
`run.json`. Open the printed local URL in your browser. The reader uses
PyMuPDF and the bundled browser renderer. Source pages, fonts and equations
are served on this machine. Stop the reader with Ctrl+C and reopen the same
run to resume. If the source moved before the first review, supply
`--pdf /path/to/paper.pdf`. The reader checks the PDF fingerprint.

- **Read in order.** Every primary item appears in the reading pane. The
  left pane shows whole source pages. Select an item or its page highlight
  to center its source region on the left. **Link scroll** follows the
  current reading as you scroll. Switch it off to inspect the two panes
  independently. In the reading pane, ↑ and ↓ step through the excerpts.
  J and K also move to the next and previous excerpt. When the PDF pane has
  focus, its arrow keys scroll the source page. Hide **Sections** to widen
  both panes. **Show sections** in the PDF toolbar restores the outline.
  The **Raw** switch shows the Markdown and LaTeX behind the typeset view.
  A blue outline marks the selected source region. Running headers, footers
  and printed page numbers can also be highlighted. For repeated text,
  the reader checks the source page before drawing a box. For a short excerpt,
  **Matched in PDF text layer** means the reader found its position using
  the embedded text. Check the printed symbol there, especially in older
  math fonts. When its position is uncertain, the excerpt stays beside the
  preceding located item. The PDF pane offers **Go to preceding reading**
  when available, or **Place item** to mark the region yourself.
- **Compare and correct.** Open the readings for an item. Select a candidate
  or edit the Markdown after checking the PDF. Flagging an item or section
  asks for one alternative. The reader reuses a matching engine result or
  tries a configured engine against the selected region or regions. For
  a table, Docling reads the source pages with their layout intact. The reader
  proposes a table only when the region identifies a unique grid. It keeps
  the current reading until you choose. Incomplete checks, unavailable
  engines and ambiguous alignments require a reviewer decision.
- **Force OCR for a damaged text layer.** In **Flag a problem** or **Flag
  section**, select **Force OCR from the page image**. The retry renders the
  selected source region at 200 dpi in RGB and sends an image-only PDF to
  a suitable OCR engine. Table backends that need context receive the source
  page; the attempt records that scope. The returned reading has a separate
  **forced OCR** label, including when it comes from the same engine as the
  original. Compare before choosing it. The original PDF, prior readings and
  other sections' approvals remain available. A matching verified retry is
  reused after reopening; changed source regions, settings, engine/runtime
  configuration or retained files require new work. If no suitable OCR
  engine is available, the reader records that outcome for your decision.
- **Find outstanding items.** Click the **to review** count below a section
  title or in the footer for the current section. The list shows flagged
  items, alternative-only readings and unmatched PDF regions in section
  order. Choose an entry to go directly to it in the paper. Resolving an
  item updates the count. Choosing **Approve section** while decisions
  are outstanding opens the same list.
- **Check possible missing lines.** A fresh review checks substantial native
  PDF lines inside matched prose regions. A byline can be incomplete even
  when the missing names appear later in the paper. The warning shows the
  source line and region for you to inspect; it does not insert text.
  Retained MinerU evidence distinguishes a verified cross-page movement
  from a missing line. Reopening an existing approved review preserves its
  decisions. Scans and short or noisy lines are not covered, and a damaged
  text layer can still produce uncertain warnings.
- **Resolve a disputed number.** Select **Check disputed number** in the
  list, then open **Readings** to see the values in context beside the PDF.
  Choose **Keep this reading**, **Use this reading**, or **Edit reading**.
  If you merge excerpts across a page break, pending numbers remain on the
  joined excerpt. Undoing the choice restores the issue if no earlier
  choice remains. Older section approvals still export as before. If you
  reopen a section, the reader honors any explicit excerpt choices you saved.
- **Move or delete an excerpt.** Use the small ↑, ↓ and trash buttons at
  the upper right of the excerpt in the reading pane. Each arrow moves it
  past one neighboring excerpt, including across a section boundary. Its
  PDF highlight stays at the original source location. The trash button
  removes the excerpt from the review and its Markdown exports. In the
  reading pane, **Enter** opens the selected excerpt for editing and
  **Delete** removes it. Choose **Undo delete** to put it back, even
  after reopening the review. You can
  undo successive deletions, starting with the most recent. Review the
  affected sections again before exporting approved Markdown.
- **Undo a saved change.** In the reading pane, press **Ctrl+Z** to undo
  the most recent change, even if a different excerpt is selected. Press it
  again to step back through earlier changes. For example, if you edit a
  reading, move it and then delete it, three presses restore the excerpt,
  return it to its previous position and restore the earlier text. This
  history survives reopening the review. For reviews started with an older
  version, this history begins with changes made in the updated reader.
  **Undo delete** can still restore earlier deletions. Inside the text editor,
  **Ctrl+Z** undoes typing.
- **Join across pages.** Section actions let you split, join and reorder
  sections. Adjacent items can also be merged, or a continuation region
  attached on a second page. For a missing passage, mark its region on the
  source and supply or retry the reading.
- **Annotate a figure.** Select the figure and press **Enter** or click **Edit**.
  The dialog shows the figure, its printed caption when available, the candidate
  Markdown and an optional **Reviewer description**. Use **Save reading** once
  for both fields. The description appears below the printed caption in the
  reader and Markdown export. An image-only draft works the same way. If you
  marked a missing figure on the PDF, you can describe it even when its
  Markdown field is empty. After saving, **Ctrl+Z** in the reading pane
  restores both fields together.
- **Replace a remote or missing figure.** Open **Export** and select the
  figure by section and item number, or open **Edit** on the excerpt and
  choose **Resolve figure**. Compare it with the PDF. Select **Local image
  file** and **Use local image** to attach a PNG, JPEG, GIF, WebP or BMP
  up to 64 MiB. To substitute text, fill in **Replacement description**
  and choose **Use description instead of image**. An existing annotation
  can be used for this choice. For a standalone figure, the replacement
  description follows its printed caption. In a paragraph it replaces
  the image in place. Reapprove the section. Both reviewed downloads use
  that choice. You can still download a draft while deciding.
- **Save and export.** Approving a section records a human decision. Editing
  it reopens review. The draft export marks unresolved sections and their
  source pages. Reviewed export requires approval of every section. Download
  the ZIP to carry the Markdown and its relative figure files together.
  State, source snapshot, assets and retry evidence live under the permanent
  run's `review/` directory. Downloads return the selected revision's bytes
  without creating additional export files there. The original extraction
  remains available alongside the review.

A single-engine draft works immediately. To include independently extracted
readings, supply `--alternative-run` once per completed run of the same PDF
when first opening it. Multi-engine runs use their saved alternatives
automatically. If Marker is bundled and you also supply a Marker run, the
supplied run provides the Marker reading, figure files and source boxes.
When you supply several runs for one alternative engine, the last one on
the command line wins. A usable primary draft stays the reference.
This example opens a fresh review using a particular Marker extraction.

```bash
python pipeline/review.py /path/to/primary/run --alternative-run /path/to/marker/run
```

Older reviews keep their saved readings and approvals. If a bundled reading
was credited to an external run, reopening corrects that attribution.
**Decision history** shows the source run and the originally recorded ID.
`--registry` supplies your engine configurations for live
retries. `--port` selects a loopback port. `--validation` imports an elements
report produced with `--md` for these exact PDF and Markdown bytes. When
the run retains its source regions, their fingerprint must also match. An
automated render score and a reviewer's approval are recorded separately.
Moving a checked formula to a different rectangle or page, or attaching a
continuation region, marks its check **out of date** and hides the old score.
Reopening with the old report keeps that status. Undoing the move restores
the original region and its check. A region edit does not run the checker.

If the primary draft is blank or contains only HTML comments, the right pane
offers a **Use … as reference** button for each available reading. Select one
to start section review beside the PDF. For example, start the reader with Marker as the reference.

```bash
python pipeline/review.py /path/to/run --ref marker
```

If there are no candidates, reopen with `--alternative-run /path/to/other/run`
to supply a successful extraction of the same PDF. The reader saves the choice
with this review. The extraction Markdown and the comparison files retain their
original readings. The following command writes a separate comparison using Marker.

```bash
python tools/compare.py quick=paper.md marker=paper.alt/marker.md --ref marker --out selected.compare.md --json selected.compare.json
```

Use `--blocks` only with a sidecar for the chosen reference. A comparison that
needs a choice writes its requested reports and exits with status 2. Its JSON
lists the candidate engine keys in `reference_candidates` and has `counts: null`.

### 3.1 Several engines at once (`--engines`)

```powershell
python tools/engines.py                                   # which engines exist, which can run here, why not
python pipeline/extract.py paper.pdf --engines all        # every available engine, compared
python pipeline/extract.py paper.pdf --engines 1,3        # MinerU and Docling, by position in engines.toml
python pipeline/extract.py paper.pdf --engines quick,mineru   # by key; the first is the reference
```

`--engines mineru` runs the registered command, as does its numeric
position or `all` when only MinerU is available. A science project can
invoke `python3 /path/to/pipeline/extract.py paper.pdf --engines mineru --out results`
from its own shell. PDFEXTRACTOR supplies the registered Python and
model environment. The built-in adapter runs the MinerU executable beside
that Python. The run record includes the engine attempt. Omitting
`--engines` or specifying `--engines 0` uses direct mode when MinerU
is the default. With several engines the first successful reading is
the **reference**. Its Markdown is delivered
as `<name>.md` as usual. Each engine's full output and log live under
`<name>.alt/<engine>/`. The copy at `<name>.alt/<engine>.md` adjusts local
image links for its location. With two or more successful readings,
`tools/compare.py` writes `<name>.compare.md` and `.json`: the reference's
units (headings, paragraphs, display formulas, tables) aligned with every
other engine's, each spot classified as *agree* (every engine says the same,
spacing and paragraph breaks aside), *majority* (most agree, the others
differ or lack the unit), *disagree* (no unique strict majority), *extra* (content only
another engine produced) or *alone* (only the reference has the unit; the
others have nothing there — a table two engines lost entirely). Numbers are
compared exactly. In prose and table cells, `5 × 10⁻⁶ A`, `5 × 10^{-6} A`
and `5e-6 A` describe the same reading. A change to `5e-5 A` appears under
differing numbers. In English prose, adding or dropping a negation such as
“not,” “no,” “never,” or “without” also surfaces a disagreement. The check
compares the words in reading order and recognizes contractions such as
“didn’t.” The report retains each engine’s original text.
An alternative below the 20-word cutoff can still contribute a display equation
or a populated HTML or Markdown table. The report labels these engines
**structured readings only**. A matched reading contributes only to the verdict at its location. An equation or table with
no unique match appears under **EXTRA** for you to place or review. In the
whole-paper reader, open **Readings** on the excerpt to compare the values
with the PDF. A short prose fragment alone stays outside the comparison.
The report lists critical spots first — disagreements
with differing numbers, then disagreements, extras, alone, majorities — and
only counts agreements. Nothing is
merged and nothing is chosen: read the critical spots against the page and
decide.

The registry (`engines.toml`) is data: each engine records its command
line, whether it OCRs, the GPU memory it needs (`0` = runs on CPU), the
licence of its weights and a dated benchmark. An engine whose environment or
recorded binary is missing is listed as unavailable with the reason
(`python tools/engines.py`); `all` skips it. Adding an engine means adding a
table to that file. Use `identity_environment = ["CUSTOM_VARIABLE"]` in an
engine entry to fingerprint additional inherited settings affecting its output.
Declared engine environment values are fingerprinted automatically, with secrets
hashed. Relative MinerU config paths resolve against the user home.

Registry runs use the settings in each engine’s command. This applies to
comparisons and to a single registered engine such as `--engines mineru`.
The CLI lists every incompatible option and exits with code 1 before it
creates a run or audit log. Direct extraction options are `--lang`,
`--retries`, `--fallback`, `--no-blocks`, `--raw` and `--verbose`.
An explicitly supplied default such as `--retries 1` still counts.
Use `--engines quick,mineru` to include Quick in a comparison and
`--quick` for direct Quick extraction. You can add `--keep-raw` when
the selection includes MinerU. The shortcut is published when MinerU
supplies the primary draft and produces raw Markdown.

Flags of `extract.py`:

| flag | meaning |
|---|---|
| `input` | a PDF or a directory (recursive `*.pdf`) |
| `--out` | output directory (default `extracted`) |
| `--quick` | pymupdf4llm instead of MinerU: no OCR, no formula or table recognition, near-instant |
| `--lang` | MinerU OCR language hint (default `ch`, which covers English; see §6) |
| `--retries` | automatic retries after a MinerU failure (default 1) |
| `--timeout` | finite positive seconds per engine attempt, including each book part (default 3600); timeouts, Ctrl+C, SIGTERM and SIGHUP terminate the attempt's process group and discoverable Linux descendants; nested adapters inherit the limit |
| `--fallback` | after the retries, fall back to `--quick` instead of leaving the file unprocessed |
| `--no-blocks` | do not write the `.blocks.json` sidecar |
| `--raw` | deliver MinerU's Markdown untouched (no post-processing) |
| `--keep-raw` | also expose the raw Markdown shortcut in the output root |
| `--log-dir` | where the audit log goes (default `<out>/logs`) |
| `--quiet` | print draft paths and the final summary, with diagnostics on failure or shortcut conflicts |
| `--verbose` | also print the post-processing counts per file |
| `--selftest` | print engine, backend, device, versions; exit 1 if MinerU is missing |
| `--engines` | `0` (default engine), `1,3` or keys from `engines.toml`, or `all`; several engines are delivered side by side and compared (§3.1) |
| `--registry` | registry file for this invocation. The default lookup uses `PDFEXTRACT_REGISTRY`, then `~/.config/pdfextractor/engines.toml` (honoring `XDG_CONFIG_HOME`), then the shipped registry. |
| `--pages` | one-based inclusive physical page interval `START-END`, for a single PDF |
| `--part-pages` | positive maximum pages per extraction part; requires PyMuPDF in the launcher |
| `--resume` | verify and reuse matching completed parts; requires `--pages` or `--part-pages` |
| `--version` | print the version from `VERSION` |

Exit codes: 0 all files succeeded, 1 bad arguments or missing input, 2 at
least one file failed (listed at the end).

## 4. Post-processing (`tools/postprocess.py`)

Runs automatically inside `extract.py`; can also be run on any Markdown:

```powershell
python tools/postprocess.py paper.md --blocks paper.blocks.json -o clean.md --report
```

| flag | meaning |
|---|---|
| `markdown` | the Markdown to process |
| `--blocks` | the sidecar (default: `<name>.blocks.json` next to the input, if present) |
| `-o`, `--out` | output file (default: overwrite the input) |
| `--no-latex` | keep the formula model's token spacing |
| `--no-accents` | do not repair split accents |
| `--no-furniture` | do not inspect repeated page furniture or propose its removal |
| `--no-entities` | do not unescape HTML entities inside formulas |
| `--report` | print the per-pass counts as JSON |

Cleanup uses the original Markdown and its ordered MinerU blocks. A repeated
header, footer or page number is proposed for review: its literal text and
block label cannot alone prove which delivered occurrence it names. Matching
body text and author bylines remain intact. Headings, code, tables and displayed
equations retain matching numbers and text. Book assembly uses LF line boundaries
consistently, including when native readings contain other control separators.

The formula pass can normalize tokenized decimals and common math notation.
If a proposed edit joins characters inside a unit, changes an empty argument,
or encounters a command whose spacing may matter, the draft keeps the original
expression. For example, a proposed change from `\text{m s}` to `\text{ms}`
is held for review. In `costs $5 per unit; the parameter $2 x$`, cleanup
preserves the price and surrounding words and formats the formula as `$2x$`.
The prose pass composes common OT1 split accents in visible link text and
image descriptions. When independent OT1 evidence is present, `![Mart´inez](figures/Mart´inez.png)`
can repair the label to `Martínez` while retaining its literal destination.
Without that evidence the label remains available as a proposal.
The same protection applies to reference-definition destinations, angle-bracket
autolinks, plain HTTP(S) addresses, and HTML link and image addresses.
When a draft is copied to a different directory, figure delivery can still
adjust a relative image path.
Ambiguous degree signs, operators and lost control bytes are recorded for review.
Prime-like apostrophes beside digits and possessives stay literal. Markdown
escapes such as `\~N` cannot bypass accent ambiguity checks, and an accent is
never composed across a word boundary. `latex` counts applied formula changes;
preserved control characters contribute proposals, not successful repairs.
A spacing tilde can also mean approximation. The draft keeps `˜N observations`
and offers `Ñ` as a possible reading. Within words, cleanup still repairs
split accents such as `S˜ao Paulo` → `São Paulo`. Furniture and preserved
control characters produce proposals; the legacy `furniture` and `controls`
repair counters remain zero. Spacing acute/grave accents need independent
OT1 evidence as well as a safe local context.
Standalone scientific symbols and uppercase bases retain other spacing marks,
including macrons, dots and circumflexes. Word-initial lowercase repairs need
OT1 evidence and a continuing word; explicit superscript-ring Å is supported.

Each post-processed MinerU run writes `<name>.cleanup.json`. Each suggestion
contains the original reading, proposed replacement, reason and 1-based line
number in the raw Markdown. The same file is copied beside the draft when
MinerU supplies the reference in a registry run. In the reader, select the
excerpt and open **Readings** (C). Under **Proposed cleanup**, compare
**Original** and **Proposed** with the PDF. Choose **Accept cleanup** if the
PDF supports the change. To keep the literal tilde, leave the proposal
unapplied. The standalone post-processor writes a sidecar beside its output
when proposals exist. Use `-o` to preserve your input file.

## 5. Measuring quality

### 5.1 The fixture suite

The four-engine Linux CPU test covers native and scanned equations, signed
table values, two-column reading order and chart delivery. It exercises the
public CLI and opens the images from each output location. [Results and repeat instructions](LINUX_CPU_TEST.md)

```powershell
python tests/fixtures/build_fixtures.py          # LaTeX -> PDF + truth (needs pdflatex)
python tests/fixtures/run_fixtures.py            # extract + score every fixture
python tests/fixtures/run_fixtures.py --score-only --source golden
python -m unittest discover -s tests             # the whole suite
```

`build_fixtures.py` flags: `--no-tex` (write source and truth only),
`--check` (exit 1 if the committed source/truth differ from `spec.py`).
`run_fixtures.py` flags: `--score-only`, `--refresh-golden`, `--only`
(fixture id prefix), `--source` (`out` or `golden`).

Run `python tests/fixtures/run_fixtures.py --refresh-golden` in the MinerU
environment to update the baselines. Add `--only F02` to refresh the table
fixture. The runner verifies the new run for each selected PDF and scores its
delivered and raw Markdown. It checks the block data for both baselines. When
the extractor rewrites image paths, it also verifies the separate raw block
file. A failed check returns exit code 2 and retains
the previous baselines and report. A partial refresh keeps the other fixtures’
scores and lists the updated fixtures in the report. If publication is
interrupted, the next fixture invocation restores the previous batch first.
The per-fixture `provenance` records actual extraction time, versions, run ID,
input and artifact fingerprints. `scoring` has its own timestamp and inputs;
rescoring saved Markdown does not relabel it as a newly produced extraction.
Partial refreshes preserve producer metadata for unselected fixtures.

Metrics (`tools/score.py`, flags `--md`, `--truth`, `--json`): text word
similarity, headings found, accented words intact, furniture leaks (must be
0), formula similarity and exact matches (canonical LaTeX), table cells
matched after rowspan/colspan expansion, table shape. The committed
`tests/fixtures/report.json` carries the reference machine's numbers with
the extractor versions and report date.

Each extracted formula can match one expected occurrence. The scorer first
maximizes the number of exact canonical readings, then total token similarity.
When the content scores tie, it prefers matching inline with inline and display
with display. A missing equation contributes zero. An exact equation in a
different layout earns its content credit and appears in `formula_layout_mismatches`.
For example, one inline `$x=2$` for two expected display equations earns 50%
exact credit, with one missing occurrence and one layout mismatch.

Use `--json` for the occurrence details. `formula_missing` uses 1-based
positions in the truth formula list. `formula_extra` identifies unused readings
by layout and 1-based position within that layout in the extracted Markdown.
Layout mismatches identify both positions. When identical readings are
interchangeable, the indices identify the scorer’s chosen pairing.
`formula_occurrence_floors.json`
holds the one-to-one regression floors. The suite also applies the original
formula floors in `floors.json` to the historical scores under `formula_legacy`.
To update an older fixture report from its saved Markdown, run
`python tests/fixtures/run_fixtures.py --score-only --source golden` for the full set.

The scorer reads HTML tables and Markdown pipe tables with a header and
delimiter row. It compares cell values at the same row and column, expanding
HTML row and column spans. Each extracted table can match one expected table.
`table_cells` averages the fraction of correct cells across expected tables.
`table_shape` gives the fraction with a matched grid of the expected dimensions.
An unmatched expected table contributes zero to both metrics.

`table_missing` lists unmatched positions in the fixture and `table_extra`
lists unmatched positions in the extracted Markdown, both starting at 1.
A table with a caption inserted as its first row can appear in both lists
if the shift leaves no matching nonempty cell at its original coordinates.

### 5.2 Round trips (`tools/roundtrip.py`)

```powershell
python tools/roundtrip.py elements --pdf paper.pdf --content-list paper.blocks.json --out check.json
python tools/roundtrip.py document --pdf paper.pdf --md paper.md --out doc.json
```

`elements` flags: `--pdf`, `--content-list`, `--md`, `--out`, `--dpi` (150),
`--threshold` (0.5), `--work`. For every formula block it crops the original
region (bbox from the sidecar), re-renders the extracted LaTeX with
`pdflatex` — twice, in Computer Modern and in Times (`newtxmath`), keeping
the better match, because a Times-set journal formula compared with a
Computer Modern render scores low for the typeface alone — and compares the
two as ink; a formula that does not compile or whose ink does not resemble
its crop is flagged. On the reference machine correct fixture formulas score
0.75–0.83 and a formula with lost bars and a dropped matrix row scores 0.33.
Heuristic: it ranks, it does not certify; on real papers read the flagged
blocks against the page rather than trusting the threshold.
`--dpi` must be 36–600 and `--threshold` must be finite and within 0–1.
Invalid settings fail before creating outputs. A failed element retains its
diagnostic while later elements continue.

`document` flags: `--pdf`, `--md`, `--out`, `--work`. Compiles the Markdown
with pandoc + xelatex (must compile) and compares the regenerated PDF's text
layer with the original's. `number_recall` retains the unique-value score.
`number_occurrence_recall` additionally counts repeated measurements:
keeping one of three identical numbers gives one third occurrence recall.
The report includes original, retained, missing and extra occurrence totals
and counted missing/extra token strings. No original numbers means no
occurrence recall score. Word recall still measures unique word types.
Automatic page numbering is suppressed, including on title pages. Raw TeX can
explicitly restore it, and generated caption/equation counters and original-page
furniture can still affect these whole-document counts.
Never a pixel comparison of pages; see `docs/ROUNDTRIP.md` for why.

Both render paths run third-party TeX and Markdown inside a Linux bubblewrap
worker with no network. Public system runtime
files are read-only; only a fresh job directory is writable. Shell escape
is disabled and compiler deadlines remain bounded. Public runtime mounts are
readable; host home directories and private configuration are not mounted.
Output capture and file sizes are bounded. Address-space and CPU limits are
per process; util-linux `prlimit` applies a namespace-local process-count
ceiling. Aggregate job bytes are monitored by polling, rather than a hard disk
quota. Completed or failed compiler jobs and auto-created work roots are deleted;
only the current formula PDF remains until measurement. Missing or unusable
isolation produces an unavailable check. A private TeX installation whose
runtime cannot be exposed safely also remains unavailable.

### 5.3 The engine registry and the comparison (`tools/engines.py`, `tools/compare.py`)

```powershell
python tools/engines.py --select all                      # what "all" resolves to on this machine
python tools/engines.py --run 2,3 --pdf paper.pdf --out results/ --timeout 1800
python tools/compare.py mineru=a.md docling=b.md quick=c.md --ref mineru --blocks a.blocks.json --out cmp.md --json cmp.json --title paper
```

`engines.py` accepts `--registry` (same lookup as extraction), `--select`,
`--run`, `--pdf`, `--out`, `--timeout` (seconds per engine run). Without
flags it lists every engine with its availability.
The optional `tools/marker_service.py` launcher takes `--llama-server`,
`--models`, `--threads`, `--startup-timeout`, `--timeout`, then `--` and its
Marker command. Its normal use is through the shipped registry; see the
[installation recipe](INSTALL_LINUX.md#optional-marker-fast-mode).
`compare.py` takes `engine=path.md` pairs; flags `--ref` (default: the
first pair), `--blocks` (the reference's sidecar, adds page numbers to the
spots), `--no-formulas` (comma list of engines that do not produce
formulas; `extract.py` and `bench/run.py` take this from `formulas = false`
in the registry), `--out`, `--json`, `--title`. Verdicts are judged on the
aligned group, so a paragraph one engine split in two is one comparison;
inline math is reduced to a placeholder before comparing prose, so an
engine that writes `E0 + iΓ` where another writes `$E_0 + i\Gamma$` still
agrees on the sentence. The comparator checks quantities in the aligned passage and compares table
cells in their rows and columns. Changed signs, units or bindings can veto
agreement. A majority requires more than half the participating engines to
agree pairwise. A tie remains a disagreement. Engine agreement can still
reflect a shared extraction error. The whole-paper reader includes these
items so you can check them against the source.
Similarity locates candidates; agreement also requires the same normalized
letter/digit content. Changed words, lost sentences and short unmatched readings
remain visible. Table-only fragments do not vote on unrelated prose. Superscript
and subscript roles, SI unit case and separated digits remain distinct. Invalid
HTML spans are diagnosed locally; expanded grids are limited to 10,000 cells.

### 5.4 The benchmark harness (`bench/`)

`bench/manifest.toml` names a local set of difficult documents by public
identifier and page range (scanned textbook pages, old journal scans, a
formula-dense paper, multi-row-header tables, a title block with many
authors, a Greek-symbol table); `bench/local.toml` (gitignored) says where
the PDFs and outputs live. `python bench/run.py --engines all` runs every
available engine on every document (`--only D4`, `--timeout`,
`--compare-only` to re-run just the comparison, `--local` for another
local file; `--registry` overrides the engine registry), records timings,
and writes one comparison per document plus `<outputs>/report.json`
(counts and timings only — no document text). `--report FILE` writes an
additional report copy. `~/` paths in the local file expand to the user's home.
Each engine’s latest run record identifies the Markdown, including Marker’s
nested file, and any source coordinates. An ordinary invocation reuses a
successful record with an existing draft and retries failures. Use `--force`
to rerun successful engines too. A missing input or an engine without a usable
record gives exit code 2. The report still compares any two successful readings.
`python bench/review.py` renders one HTML page per document for a human
check: the critical spots first, each with the page crop from the reference
sidecar and every engine's text; flags `--only`, `--local`, `--outdir`, and
`--combined FILE` for a single page over every document (critical spots,
small crops, a document switcher) fit for sharing. The documents themselves
are never committed.

`python bench/check_release.py INPUTS RUNS --out checks.json` checks the
20 generated-fixture release cases (`-o` is the short form of `--out`).
Malformed truth, run records and corrupt or escaping image paths become
case errors while later cases continue. Table positions are checked in source
reading order; an extra caption row can therefore produce positional mismatches.

After a rerun, regenerate the HTML with the same `--outdir` and `--combined`
destinations to refresh those copies. When fewer than two readings qualify,
the runner retires the document’s comparison. The review command clears its
old page and shows an empty summary if the combined selection has no comparisons.
For an older benchmark, rebuild the comparison with `--compare-only` before
rendering HTML. Rerun an engine if its draft has no run record.

### 5.5 The manual itself

`python docs/build_manual.py` builds this file to HTML and PDF (flags
`--outdir`, `--no-pdf`, `--strict`, `-v`/`--verbose`).
`--strict` fails on missing rendering tools, conversion failures and missing
PDF glyphs. HTML conversion errors return a diagnostic without a traceback.

### 5.6 Upstream watch

`python scripts/watch_upstream.py --weekly` fetches MinerU's releases,
updated issues and pull requests and the PyPI versions of `mineru`,
`pymupdf4llm` and `pymupdf`, diffs them against the stored state and writes
`docs/watch/YYYY-WW.md` ending with the project's own open findings to
re-check. Flags: `--weekly`, `--snapshot` (store the state without a
report), `--state-dir`, `--outdir`, `--log-dir`, `--quiet`, `--version`.
Exit 1 when the network or saved state is unusable. Repeating a weekly run
preserves earlier changes; later updates are appended, and state publication
is atomic. `scripts/register_watch_task.ps1` is a historical Windows Task
Scheduler helper (`-Python`, `-Day`, `-At`, `-Remove`, `-DryRun`, `-Version`),
not a maintained Linux scheduler. A cron or systemd timer can invoke the same
`--weekly` command. Only public metadata is kept: numbers,
titles, states, dates, URLs; never comment bodies or identities.

### Private crop regressions

Keep private papers, crops and labels outside the checkout. To replay a
local labeled corpus, use a manifest that records every input's relative
path and SHA-256, inspected crop locations, reference text or LaTeX and
expected `ok`, `wrong`, `missing` or `moved` diagnostics.

```bash
python tools/private_regressions.py --manifest /path/to/private/manifest.json --out results/private-checks.json
```

`--manifest` selects that private JSON file; `--out` writes the replay
report. The runner validates input fingerprints and containment, then checks
local source-line warnings, labeled table cells or canonical formula
readings. Source-line labels require a unique printed row within the inspected
crop; aligned native pieces of that row are verified together. This derived
evidence never inserts source text into the delivered reading.
It runs no archived executable code. Exit 0 means the expected
diagnostics were reproduced, 1 means the manifest was unusable, and 2 means
a case failed or its evidence changed. Later cases still run after a case
error. A known wrong reading can pass this regression while remaining wrong.
The report retains annotation authorship and whether human approval was
recorded. Agent annotations do not count as human approval. Public automated
tests use generated PDFs; private papers and labels are never bundled. A
source-line label must match one unique nearby printed row and be covered by
a prose location; separate columns and unlocated readings cannot prove an `ok` label.

## 6. Known limitations (fixtures and dated observations)

- **Formulas can be wrong, not just ugly.** On the formula fixture MinerU
  lost the bra-ket bars and the second row of a 2×1 matrix in one of six
  display equations; two inline formulas on a two-column page came out as
  plain text. Exact canonical match: 52 % of formulas on the formula
  fixture, 100 % on the tables fixture. Run `roundtrip.py elements` on
  anything that matters and read the flagged blocks.
- **Greek letters in dense tables.** MinerU's OCR model (`--lang ch`) has
  read Ξ as a CJK character and Π as Ⅱ on a physics classification table; on the Greek
  fixture it merged the Ξ and Π columns into one cell (table cells 39 %,
  shape wrong). Spot-check symbol-heavy tables by hand.
- **Ligatures.** An `ff` ligature lost a letter in a heading
  ("diferences"). Not repaired: no safe rule exists without a dictionary.
- **Accents.** Repaired for the spacing-accent forms the fixtures produce
  (19 of 19 words on the OT1 fixture). Ambiguous forms stay as extracted
  with proposals; spacing acute/grave composition requires independent OT1
  evidence and a safe local word context.
- **Reading order and columns** are MinerU's; the fixtures show correct
  order on two-column text, real papers with floats may differ.
- **No citation or reference structuring.** Reference lists come out as
  paragraphs. GROBID solves that problem, not this tool.
- **Models must be provisioned.** MinerU defaults to downloading missing models.
  The installation recipe pre-downloads a fixed snapshot and selects local
  models so extraction can run offline.
- **Speed.** CPU timing depends on page density and engine settings; see the
  dated [Linux CPU measurements](LINUX_CPU_TEST.md).
- **The element round trip over-flags real journal pages.** On a 1999
  Physical Review Letter (Times fonts, `array` environments) it flagged 13
  of 17 formulas that all compile and show no lost delimiter; the ink metric
  is calibrated on the fixtures' Computer Modern only. Read it as a ranking
  (the lowest-scoring blocks first), not as a verdict; a character-level
  comparison (CDM-style) is on the roadmap.
- **Only MinerU's `pipeline` backend.** Its `hybrid`/`vlm` backends are
  outside this wrapper's tested configuration. Hardware requirements and
  extraction behavior for those backends are not certified here.
- **Marker and Docling** are optional registered engines for comparisons and
  reader retries. The historical automatic merge experiment under
  `docs/experiments/ensemble` is separate from the maintained product.

## 7. Files

```
pipeline/extract.py            the CLI
pipeline/environment.yml       pinned conda CPU stack (MinerU, PyMuPDF, NumPy, PyTorch)
pipeline/setup.ps1             historical Windows setup
pipeline/review.py             local whole-paper reader
tools/run_storage.py           permanent source/run histories and shortcuts
tools/book_extract.py          verified page-part checkpoints and assembly
tools/book_cleanup.py          joined cleanup evidence with delivered locations
tools/pdf_regions.py           source-local native/raster retry evidence
tools/review_document.py       builds ordered readings and source locations
tools/review_lines.py          source-local omission and moved-line evidence
tools/review_state.py          revision-checked decisions, undo and exports
tools/review_figures.py        figure occurrences and packaged assets
tools/review_undo.py           saved reversible action fields
tools/figure_links.py          image URL delivery and rebasing
tools/isolated_worker.py       fail-closed TeX/Pandoc worker
review_ui/                     offline browser interface and bundled libraries
tools/latexnorm.py             canonical + pretty LaTeX
tools/score.py                 fixture scorer
tools/postprocess.py           the post-processor
tools/roundtrip.py             element and document round trips
tools/engines.py               engine registry loader, availability, runner
tools/compare.py               spot-by-spot comparison of several engines' Markdown
engines.toml                   the engine registry (data)
bench/                         benchmark harness: manifest, run.py, review.py (documents and outputs local, never committed)
tests/fixtures/                spec, sources, PDFs, truth, golden outputs, floors, report
tests/test_*.py                the suite
docs/ROUNDTRIP.md              how quality is checked, how blocks are located
scripts/watch_upstream.py      weekly MinerU release/issue watch (docs/watch/)
AGENTS.md                      the machine-oriented contract for agents
```
