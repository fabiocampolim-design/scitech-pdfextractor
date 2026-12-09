# SciTech PDF Extractor

A local workflow for turning scientific PDFs into **Markdown you can check
and revise against the source**. PDFEXTRACTOR brings together independent
engine readings, conservative cleanup, source-linked retries and explicit
review decisions. MinerU's CPU-capable `pipeline` backend is the default;
Marker, Docling and PyMuPDF4LLM provide optional alternatives.

Built for papers, textbook chapters and scans, the workflow retains LaTeX
formulas, tables, figures and available source geometry alongside the draft.
Generated fixtures and round-trip checks help locate defects and catch
regressions. Scientific correctness still requires checking the source.

[![Watch the 82-second walkthrough: command-line extraction, a Codex handoff, and checking and editing Markdown beside the source PDF.](docs/demo/poster.png)](https://fabiocampolim-design.github.io/scitech-pdfextractor/)

**[Watch the walkthrough](https://fabiocampolim-design.github.io/scitech-pdfextractor/)**
— silent, with English captions. [Download MP4](docs/demo/walkthrough.mp4)
or [read the transcript and commands](docs/demo/transcript.md).
The demonstration uses a generated sample; extraction waits are shortened.

**Feedback is highly appreciated** — especially reports of formulas that
came out wrong, tables that lost cells, accents the repair did not catch,
and timings on other hardware. [Report a problem](https://github.com/fabiocampolim-design/scitech-pdfextractor/issues/new?template=bug_report.yml)
with the PDF page (if you may share it) and the `.blocks.json` sidecar.

[Contributing guide](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Citation](CITATION.cff)

## Why this exists

Reading the literature with an AI assistant only works if the assistant is
reading the *right* text. Text-layer extraction can lose mathematical notation,
table structure and reading order. Different engines lose different parts of
the same document. A plausible-looking draft or agreement between engines
does not establish that a sign, exponent, matrix row or table cell survived.

This project keeps those uncertainties close to the source: retain the
original readings, surface disagreements, inspect the relevant PDF region,
and record the reviewer's correction. Its contribution is the integration
of scientific comparison, human revision and traceable evidence. The fixture
suite grew from inspecting real extractions and finding split accents,
tokenised numbers and a lost bra-ket; those failures became regression cases.

## How this compares to other tools

The comparison below describes upstream features checked on **8 December
2026**, rather than a new accuracy benchmark. MinerU, Marker, Docling and
PyMuPDF4LLM are registered engines in this project; the other tools are
related alternatives. Current upstream features may be newer than the
versions in our [tested Linux configuration](docs/LINUX_CPU_TEST.md).

| Tool | What it already provides | PDFEXTRACTOR's relationship and focus |
|---|---|---|
| [MinerU](https://mineru.atomgit.com/en/usage/webui.html) | Scientific extraction, formulas, tables and structured output; its current WebUI links PDF and Markdown previews. | Our default recognition backend. We add comparisons with independent engines, cleanup proposals and persistent review decisions with retained evidence. |
| [Marker](https://github.com/datalab-to/marker/releases) | Conversion with equations, tables and images, optional LLM correction, and an interactive viewer with layout and reading-order overlays. | An optional independent reading. The reviewer can compare or edit a disputed expression while preserving both engines' original output. |
| [Docling](https://github.com/docling-project/docling) | Local parsing of many formats, structured documents, layout, tables and formulas; it also reports [conversion confidence grades](https://docling-project.github.io/docling/concepts/confidence_scores/). | An optional layout and table reading; formula enrichment is off in our tested CPU configuration. Our workflow connects disagreements to source crops, retries and approval. |
| [PyMuPDF4LLM](https://pymupdf.readthedocs.io/en/latest/pymupdf4llm/) | Lightweight extraction to Markdown, JSON and text, with layout analysis and no GPU requirement. | Powers our Quick text-layer route. Use it for a fast reading; use the additional comparison and review machinery when scientific details need inspection. |
| [olmOCR](https://github.com/allenai/olmocr) | VLM-based document conversion covering equations, tables, scans and reading order, with its own evaluation suite. | A related recognition and evaluation project, currently outside our registry. PDFEXTRACTOR concentrates on retaining and reviewing individual documents and corrections. |
| [Chunky](https://github.com/GiovanniPasq/chunky) | Multiple converters, linked PDF/Markdown navigation, deterministic cleanup, previews of LLM corrections, chunking and export for RAG preparation. | A close workflow comparison. Our emphasis is scientific disagreements, explicit section decisions, source-linked crop retries and verified book checkpoints. |
| [Scribe OCR](https://github.com/scribeocr/scribeocr) | Proofreading and editing OCR overlaid on the original scan, including correction of imported OCR. | An established example of human OCR correction. Our focus is scientific Markdown, competing formula and table readings, and their review history. |

The implemented contribution is how the following features work together:

- **Scientific disagreements remain decisions.** Comparisons retain printed
  quantities, signs, unit case, explicit powers of ten and English negation.
  An unresolved numeric difference needs an explicit choice or edit before
  its section can be approved.
- **Retries retain their evidence.** A crop retry records its source
  location, engine, raster settings and runtime/configuration and artifact
  identities. Moving a formula's source region marks its previous displayed
  check out of date.
- **Revision stays attached to the document.** Selection, editing, section
  approval, movement, deletion and undo preserve source associations and
  the original engine readings. Draft and reviewed exports stay distinct.
- **Book reuse is verified.** Completed parts are reused only when the
  source, settings, runtime/configuration and artifact fingerprints match.
  Assembly preserves original page coordinates and producer identities.

PDF/Markdown viewers, multiple converters, human OCR correction and quality
assessment all have precedents. [OmniDocBench](https://github.com/opendatalab/OmniDocBench)
and [olmOCR-bench](https://github.com/allenai/olmocr#benchmark)
already evaluate document parsing. Our generated fixtures and round-trip
scores provide regression checks and diagnostics; they do not establish
research novelty or certify a reading's correctness.

The [recorded CPU comparison](docs/LINUX_CPU_TEST.md) illustrates why
independent readings help: Marker 2.0.0 recovered all six tested display
equations on both native and scanned inputs, while MinerU 3.4.5 recovered
four. On the merged table, the positional cell scores were 1/16 for Marker
and 16/16 for MinerU. These results cover five generated PDFs and specific
settings. They do not establish general superiority over the tools above.
A controlled study on held-out documents is still needed to measure whether
this review workflow reduces correction time or remaining scientific errors.

## Review a paper on Linux

![Local reader with the original PDF on the left, extracted Markdown on the right, a highlighted equation, and section review controls.](docs/images/reader-overview.png)

*The original PDF stays beside the rendered Markdown. Selecting an excerpt
highlights its source region; the outline tracks approved sections and
outstanding decisions. This example uses a generated fixture.*

Reviewers can approve or defer sections, flag an excerpt for another engine,
edit the Markdown, and add figure descriptions. Disputed numbers require an
explicit choice. Move, delete and undo controls preserve the review history;
draft and reviewed exports remain separate.

<details>
<summary>Compare engine readings before accepting a correction</summary>

![Human review of a formula: the PDF remains visible while MinerU and Marker readings offer Keep this reading, Use this reading, and Edit reading controls.](docs/images/reader-human-review.png)

The reviewer checks the source, keeps the current reading, chooses an
alternative, or edits it. An unavailable automated check is shown separately
from the reviewer's decision; agreement between engines does not approve text.

</details>

For commands you can run from another science project, workstation setup and ready-to-use agent prompts, see the [Linux quickstart](docs/LINUX_QUICKSTART.md).

Open the local reader with the Markdown path printed by extraction. It shows
the original PDF on the left and the typeset draft on the right, including
inline and display math, tables and figures. Select a passage to find it on the
page, or use ↑ and ↓ in the reading pane to step through the paper. The
**to review** count opens a list of the items that still need a decision
in that section. When engines disagree on a number, check it against the
PDF and explicitly keep, replace, or edit the reading before approval.
You can also retry a region. Press **Enter** on a figure to edit its Markdown
and optional **Reviewer description** together. Moving a checked formula to a
different PDF region marks its automated check **out of date**. Each excerpt has up,
down and delete buttons in its upper-right corner. In the reading pane,
**Enter** edits the selected excerpt, **Delete** removes it and **Ctrl+Z**
undoes the most recent saved change. Inside the text editor, **Ctrl+Z**
undoes typing. Hide **Sections** to give both comparison panes more room.

```bash
python pipeline/review.py results/paper.md
```

If you supply `--alternative-run` for an engine already bundled with the paper,
the reader uses the supplied run’s Markdown, figure files and source boxes for
that alternative. Open the loopback URL printed in the terminal. Decisions survive restarting
the reader. **Export** lists figures that need a local file or a replacement
description. Choose one, then reapprove its section. Both reviewed downloads
use the same Markdown. Take the ZIP to carry its images to another project.
[Reader guide](docs/USER_MANUAL.md#whole-paper-review)

Fresh reviews also warn about substantial source lines missing inside a
matched paragraph, including names that survive elsewhere in the paper.
Native MinerU evidence distinguishes verified cross-page moves. These are
conservative text-layer warnings for inspection; saved approvals stand.

## Quick start

On a configured Linux workstation, call the extractor from any project with Python 3.11 or newer. PDFEXTRACTOR looks up the engine interpreter and its model configuration.

```bash
PDFEXTRACT_HOME="/absolute/path/to/scitech-pdfextractor"  # your checkout
python3 "$PDFEXTRACT_HOME/pipeline/extract.py" paper.pdf --engines mineru --out results
python3 "$PDFEXTRACT_HOME/pipeline/extract.py" papers/ --engines all --out results
```

The user registry lives at `~/.config/pdfextractor/engines.toml`. For direct MinerU extraction, activate its environment and omit `--engines` or use `--engines 0`. Run `python pipeline/extract.py --selftest` there to check that direct setup.

Linux is the maintained platform. For a new installation, the
[installation guide](docs/USER_MANUAL.md#2-installation) explains the
environment file, registry interpreter paths and offline model configuration.
The older PowerShell installer is retained for historical reference.

Comparisons use each engine’s registered command. If you pass a direct
extraction option such as `--raw` or `--lang`, the CLI lists the incompatible
options and exits before creating a run. Use `--engines quick,mineru` to
include Quick in a comparison. [Engine selection](docs/USER_MANUAL.md#31-several-engines-at-once---engines)

The CLI prints the permanent draft path for each successful extraction. Open the
adjacent `run.json` to see the source PDF, engine and review status. Byte-identical
PDFs share one history under `results/documents/<sha256>/runs/`. Each extraction
adds a fresh run. Batch readers can still use `results/paper.md` when the name is
unambiguous. [Output layout and existing files](docs/USER_MANUAL.md#3-extracting)

For books, use `--part-pages 20` and repeat with `--resume` after an
interruption. Add `--pages 41-120` for an inclusive physical page interval.
The launcher needs PyMuPDF for this mode. Completed parts are reused only
after their input, settings and artifact fingerprints pass verification.
`--timeout 3600` bounds each engine attempt. Changes to effective engine
environment or model configuration invalidate reuse.
Every invocation still creates a new run; combined coordinates keep the
original PDF page numbers. [Books and page ranges](docs/USER_MANUAL.md#books-and-page-ranges)
The latest filename shortcut may cover only a selected range; read `page_ranges`
in its run record. Ambiguous filenames use their permanent run paths.

## What the workflow provides

- **Markdown a reader can use**: `# ` headings, paragraphs, `$…$` / `$$…$$`
  LaTeX rewritten without the formula model's token spacing
  (`0 . 0 5 0 \mathrm { V }` → `0.050 \mathrm{V}`), HTML tables with
  `rowspan`/`colspan`, images in `<name>_assets/`.
- **Source positions for MinerU blocks**: `<name>.blocks.json` gives type,
  page and bounding box (per-mille page coordinates) in reading order.
  Other engines can supply less geometry; uncertain locations stay visible
  for review. Markdown has no coordinates; the sidecar does.
- **Accents repaired** where the PDF's text layer split them (OT1 fonts):
  `Mart´ınez` → `Martínez`. Measured: 19 of 19 words on the OT1 fixture,
  up from 1 of 19 raw. A spacing tilde in `˜N observations` can mean
  “approximately N.” The draft keeps `˜N` and the reader offers `Ñ` for review.
- **Cleanup evidence**. The draft retains scientific readings that need a human
  decision. File `<name>.cleanup.json` lists each proposed edit next to its
  original reading and raw line number. A price such as `$5 per unit` stays
  in the prose when an inline formula follows it. Accent repair preserves
  link targets and image filenames while cleaning their visible labels.
  A matching header or footer string alone cannot identify its occurrence;
  uncertain furniture stays in the reading with a proposal.
- **Regression checks** (`tests/`, Linux Python and browser CI, plus real compiler checks) use a fixture suite generated from LaTeX sources with
  known content (`tests/fixtures/spec.py`), plus a dated report of the
  reference machine's scores (`tests/fixtures/report.json`).
- **Several engines, compared, never merged** (`--engines all`, or `1,3`,
  or keys from `engines.toml`): the first engine's Markdown is delivered as
  usual, every other engine's is kept untouched under `<name>.alt/`, and
  `<name>.compare.md` lists, critical spots first, where engines have no unique strict majority, what one engine found that the reference lacks, and where most
  agree but some falter. A change from 5 × 10⁻⁶ A to 5 × 10⁻⁵ A appears
  as a numeric difference. The report also surfaces an added or omitted
  English negation, such as “the sample was not soluble.” Even an alternative
  containing just one display equation or table can contribute that reading.
  You can compare it with the source in the reader. If the primary draft is
  blank or contains only HTML comments, choose a replacement on the review
  page or with `--ref ENGINE` on the review or comparison CLI.
  High similarity alone does not establish agreement: changed words, missing
  sentences and short alternative readings remain visible for review.
- **Engines are data**: `engines.toml` records each engine's command line,
  whether it OCRs, the GPU memory it needs, the licence of its weights and
  a dated benchmark; `tools/engines.py` says which ones can run on your
  machine and why the others cannot.
- **An audit log per run** (`<out>/logs/`): command line, engine, backend,
  device, versions, per-file outcome.
- **`--selftest`** prints what actually runs on your machine. The manual
  and this README describe the reference machine; the selftest describes
  yours.

The maintained Linux CPU test runs all four engines on the same five PDFs.
It checks delivered figure links, signed table cells and the empty-scan outcome,
and reports equation fidelity and reading order by engine. [Linux CPU results](docs/LINUX_CPU_TEST.md)

## Fixture scores, reference outputs extracted on 2026-12-08 (MinerU 3.4.5 `pipeline`, CPU)

Run fixture tests and round-trip checks with a Python environment containing
`requirements.txt` (including PyMuPDF and NumPy).

To update the reference outputs, run `python tests/fixtures/run_fixtures.py --refresh-golden`.
The runner checks the fresh MinerU record, delivered and raw Markdown, and source blocks
for every selected PDF before publishing the baselines and scores together.

| fixture | text | headings | accents | furniture leaks | formula sim / exact | table cells / shape |
|---|---|---|---|---|---|---|
| formulas (6 display, 17 inline) | 0.91 | 0.67 | – | 0 | 0.64 / 0.52 | – |
| the same page as a scan (no text layer) | 0.91 | 1.00 | – | 0 | 0.64 / 0.52 | – |
| tables: booktabs, numeric, rowspan/colspan | 1.00 | 1.00 | – | 0 | 1.00 / 1.00 | 1.00 / 1.00 |
| accents, OT1 fonts (raw → post-processed) | 0.81 → 1.00 | 1.00 | **0.05 → 1.00** | 0 | – | – |
| accents, T1 fonts | 1.00 | 1.00 | 1.00 | 0 | – | – |
| Greek symbol table | 0.91 | 1.00 | – | 0 | 0.64 / 0.43 | **0.39 / 0.00** |
| two columns, running header/footer, figure, list | 0.97 | 1.00 | – | 0 | 0.51 / 0.40 | – |

Formula scores pair each expected equation with at most one extracted occurrence.
Seven of the 23 expected formulas on the native formula page have no match.
The score report also identifies equations that changed between inline and display layout.
Table scores accept both HTML and Markdown pipe tables. Each extracted table
can earn credit once. The report lists unmatched tables in both the fixture
and the extracted document.

What the extractor still gets wrong (all measured, all in the manual's
limitations list): one of six display equations lost its bra-ket bars and a
matrix row; two inline formulas on a two-column page came out as text; the
Greek table had two columns merged; an "ff" ligature lost a letter in a
heading. These are the open items, not a footnote.

The dated four-engine Linux CPU test records the actual
equations, table grids, section order and figure delivery on common inputs. [Linux CPU results](docs/LINUX_CPU_TEST.md)

## The difficult set (`bench/`)

Fixtures measure the extractor on layouts we wrote. `bench/manifest.toml`
names eight real documents that break extractors — scanned textbook pages
with dense mathematics, a 1939 journal scan, a 1999 PRL with a broken text
layer, a formula-dense two-column paper, multi-row-header tables, a title
block with eight authors, a Greek-symbol table — by public identifier and
page range; the copies stay on the owner's disk. `bench/run.py` runs every
available engine on them, `bench/review.py` renders one page per document
for a human check (critical spots first, with the page crop), and
`<outputs>/report.json` carries the current numbers; the committed
`bench/report.json` is a historical snapshot. The benchmark checks each engine’s
latest run record and uses its Markdown when that attempt succeeded. A failed rerun excludes
that engine even if its earlier draft is still on disk. See `bench/README.md`.

For a private set of inspected crops, `tools/private_regressions.py` checks
fingerprinted evidence against source-line, table-cell and formula labels.
A known error passes only when its expected diagnostic is reproduced.
Papers and annotations stay outside the checkout, with authorship recorded.
[Private crop replay](docs/USER_MANUAL.md#private-crop-regressions)

## Roadmap

- A controlled review study on held-out papers, scans and book sections:
  compare raw extraction, cleanup, disagreement warnings and the full reader.
  Measure warning precision/recall, reviewer time and scientific errors left
  after review.
- Element round trip: a layout-preserving reconstruction (every block
  re-rendered into its own bounding box, then compared in place, text and
  tables included) and a recogniser-consistency check for formulas, in
  place of the ink heuristic. Today the check separates right from wrong
  on the fixtures (0.75–0.83 vs 0.33) but over-flags real journal pages
  set in Times (13 of 17 on a 1999 PRL, all compiling, none with a lost
  delimiter); until then read it as a ranking.
- More human-reviewed crop labels on the difficult set, extending the
  fingerprinted private regression replay already available.
- Post-processor: heading-level repair from the sidecar; Greek/CJK sanity
  pass on table cells; ligature repair with a word list (validated on the
  fixtures before it ships).
- Optional GPU install path for Pascal cards (`torch 2.7.x` + `cu126`),
  documented but not automated yet.
- Optional remote MinerU backend (`hybrid-http-client`): off by default
  because it uploads documents; not wired in yet.
- More fixtures: a reference list, a multi-page table, a landscape figure
  page, a non-Latin scan.
- Real-paper survival reports on other hardware (send yours).

## How it was built

Built in Claude Code sessions in August–September 2026 by the project maintainer
with Claude as the implementing agent: a six-tool benchmark on seven
documents (MinerU chosen), a MinerU + Marker merge experiment (archived
under `docs/experiments/ensemble`: it produced worse output than MinerU
alone, and the audit of why became the fixture suite), then the unified
repository, the suite, the post-processor and the round-trip checks in one
day of sessions. Subsequent Linux maintenance, the whole-paper reader,
permanent run storage, scoring fixes, resumable books and review retries were
developed with OpenAI Codex and GPT models.

Contributor roles (CRediT): conceptualisation, decisions and validation on
real literature — the project maintainer; software, fixtures, tests and
documentation — Claude (Anthropic) and Codex/GPT (OpenAI), under the
maintainer’s direction.

## Licence

[Apache License 2.0](LICENSE) — see [NOTICE](NOTICE) and the
[bundled reader library licences](review_ui/vendor/LICENSES.txt). This project
contains no source code of the extractors it drives and redistributes none
of their model weights: MinerU (MinerU Open Source License, Apache-2.0
based), PyMuPDF (AGPL-3.0 or Artifex commercial), and the optional Marker
engine (Apache-2.0 code, Open RAIL-M weights) are installed
by you under their own terms. Docling is another optional external engine;
its code and downloaded models retain their upstream terms. These dependency
licences are separate from this repository's original code. You may use, modify and redistribute this
project, including commercially, provided the licence and notice travel
with it; contributions are accepted under the same terms (section 5).

The local reader and book slicing also require PyMuPDF. MinerU's
[additional terms](https://github.com/opendatalab/MinerU/blob/master/LICENSE.md)
include commercial MAU/revenue thresholds, online-service attribution and
termination provisions; consult those terms for the installed version.

### Disclaimer

This software is provided **as is**, without warranties or conditions of
any kind, express or implied, including but not limited to any warranty of
merchantability, fitness for a particular purpose, title or
non-infringement. In no event shall the author be liable for any damages of
any character — direct, indirect, special, incidental or consequential — or
for any other claim or liability, whether in contract, tort or otherwise,
arising from, out of or in connection with the software or its use, even if
advised of the possibility of such damages (Apache License 2.0, sections 7
and 8). Extraction is lossy by nature and the fixture scores are floors,
not certificates: you alone are responsible for checking any extracted
number, formula or table you rely on, for the documents you feed the tool,
and for the terms of every third-party program, model or dataset it uses.

This project is independent and is **not affiliated** with, endorsed by or
supported by OpenDataLab, the Shanghai AI Laboratory, Artifex, Datalab,
IBM, Anthropic or any other organisation whose software or name appears
here; names are used only to identify what the tool talks to.
