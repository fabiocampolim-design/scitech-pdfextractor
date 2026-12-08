---
name: pdf-extract
description: Use when extracting, converting, reading or summarising a scientific PDF with equations, tables, figures or scanned pages using PDFEXTRACTOR, including papers and textbook chapters. Use for requests such as extract this PDF, convert this paper to Markdown, OCR this scan or read this textbook. Plain short PDFs without scientific layout can use a text reader directly.
license: Apache-2.0
---

# Scientific PDF extraction on Linux

PDFEXTRACTOR owns engine discovery, interpreter selection and model
configuration. The science project supplies the PDF, engine selection and
output directory. The researcher approves scientific readings.

## Configured workstation

Use Python 3.11 or newer to launch the registry route. Set the checkout
location; commands work from any project directory.

```bash
PDFEXTRACT_HOME="${PDFEXTRACT_HOME:-$HOME/Projects/PDFEXTRACTOR}"
python3 "$PDFEXTRACT_HOME/tools/engines.py"
python3 "$PDFEXTRACT_HOME/pipeline/extract.py" paper.pdf --engines mineru --out extracted
```

The launcher need not be the engine interpreter. Each registered engine
uses its own configured environment. Registry lookup order is explicit
`--registry`, `PDFEXTRACT_REGISTRY`, the user registry at
`$XDG_CONFIG_HOME/pdfextractor/engines.toml` (default
`~/.config/pdfextractor/engines.toml`), then the shipped registry.

If the engine probe fails, report its reason. For a new installation, read
`docs/LINUX_QUICKSTART.md` and the installation section of
`docs/USER_MANUAL.md` in the checkout. Configure interpreter paths under
`[python]` and model paths in durable storage. `pipeline/environment.yml`
provides the default conda installation route; existing virtual environments
can be registered directly. The old `pipeline/setup.ps1` is historical
Windows setup. Current run storage requires Linux.

## Select the engine for the job

| Task | Engine selection |
|---|---|
| Scientific paper or scan | `--engines mineru` |
| Fast text-layer skim | `--engines quick` |
| Compare table readings | `--engines mineru,docling` |
| Compare equation readings | `--engines mineru,marker` |
| Explicit full comparison | `--engines all` |

Quick uses the existing text layer; use an OCR engine for scans. Table and
formula support varies by engine. Inspect source signs, exponents, units,
matrix rows and table headers even where engines agree. Marker requires its
recorded dependencies. Comparisons report agreement; they never choose or
merge scientific readings.

Explicit keys and numeric selections use the registry. Direct MinerU mode
(omit `--engines` or use `--engines 0`) requires its own environment to be
active. Its `--selftest` describes that interpreter, backend and hardware;
`tools/engines.py` probes registry engines. Registry runs reject direct-only
`--quick`, `--lang`, `--retries`, `--fallback`, `--no-blocks`, `--raw` and
`--verbose`. If rejected, remove the incompatible options or use a configured
direct environment for that task. A registry selection including MinerU can
use `--keep-raw`.

## Books

For a book, use a launcher environment with PyMuPDF and split the original
PDF into parts. These options require a single PDF:

```bash
python3 "$PDFEXTRACT_HOME/pipeline/extract.py" book.pdf --engines mineru --part-pages 20 --resume --out extracted
```

Add `--pages 41-120` to select one inclusive physical PDF page interval.
`--resume` verifies the source, engine/runtime/settings and retained part
artifacts before reuse. Each invocation creates a new draft; failed or
interrupted parts are retried. Only an engine that completed every selected
part supplies a whole-book reading. Original page indexes and image links
survive assembly. `--raw` is incompatible with parts; native raw evidence
stays per part. To resume an incomplete book, repeat the extraction command;
opening its failed run does not launch an unbounded whole-book fallback.

## Consume one verified run

Keep the printed `draft:` path and read its adjacent `run.json` first.
Successful runs live at `documents/<sha256>/runs/<run-id>/` under the output
root. Every invocation creates a new draft and preserves earlier reviews.
A renamed byte-identical PDF shares its history. Filename shortcuts are
available only for unambiguous names.

Before reusing a run, verify the source SHA-256, `status="succeeded"`,
requested producing `engine`, nonempty recorded `markdown`, and usable block
sidecar when the caller requires geometry. A direct MinerU success normally
has `engines=[]`; that empty list does not mean failure. Registry attempts
appear in `engines`, and one engine's failure can coexist with a usable
primary draft. `running`, interrupted, failed or partial records are not
completed extractions. Carry the run ID, source hash and review status into
the science project. Do not infer completion from a leftover Markdown file.

The delivered Markdown, figures and `*.blocks.json` belong to that run.
Blocks use zero-based page indexes and per-mille bounding boxes. Preserve
relative image paths when moving output. `*.raw.md` retains MinerU's original
reading; `*.cleanup.json` records proposed edits. The draft is unreviewed.

## Review and hand off

Use a Python environment with PyMuPDF for the local reader:

```bash
python3 "$PDFEXTRACT_HOME/pipeline/review.py" /path/to/permanent/run
```

If system Python lacks PyMuPDF, call the configured reader environment's
Python instead. The terminal prints a loopback URL. Read the whole paper
beside the PDF, check disputed readings, and flag affected regions for an
alternative engine. Enter edits; Delete removes the selected excerpt;
Ctrl+Z undoes saved changes outside the editor. Figure edits accept a
reviewer-written description. Keep scientific choices and section approvals
with the researcher.

For a garbled existing text layer, the flag dialog offers **Force OCR from
the page image**. It rasterizes the chosen region for an OCR-capable engine
and shows a separate candidate. Original readings remain available; this
does not approve the new reading. Fresh reviews can also flag possible
missing native text lines inside a matched paragraph, even when those words
appear elsewhere. Inspect the source; short/noisy lines and scans are not
covered by that line check. Saved approvals are preserved on reopening.

Take the reviewed ZIP when transferring to another project: its Markdown
and local images belong together. Carry the source hash, run.json path and
reviewed revision. An unavailable automated formula check and a human
approval are separate outcomes. An ink score ranks possible problems; it
does not certify scientific correctness.

Known losses include bra-ket delimiters and matrix components, inline math
in two-column layouts, Greek table symbols and merged columns, and ligatures.
Never reconstruct missing scientific content from context. Report uncertain
readings with their source pages. See `docs/USER_MANUAL.md` for measured
limitations and `docs/LINUX_QUICKSTART.md` for bounded agent prompts.
