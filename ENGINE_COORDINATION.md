# How PDFEXTRACT coordinates its tools

Historical recovered-code report. Its baseline identifies private source
history (commit IDs refer to the private development history); current behavior is in [the manual](docs/USER_MANUAL.md).

Recovered version 0.10.0 · Git commit `ec81ee0842adfb395d9614a4fd740384778f3e94` · reviewed 1 December 2026

**First maintained release.** Linux is the sole target for this release. Private source locations and downstream callers are anonymized below.

**Confirmed product decisions.** MinerU is the default primary. The caller can choose another primary for a run. The reviewer compares the source PDF with the generated Markdown and approves one section at a time. Headings normally define those sections. The reviewer can flag a whole section or select an individual equation, table or figure within it. A flag automatically requests another suitable engine’s reading and returns it for human review. Approved replacements and reviewer-written figure descriptions go into one reviewed Markdown. The steps below describe the recovered code. [Review workflow design](REVIEW_WORKFLOW.md)

**Confirmed whole-document fallback.** If the selected primary fails or produces empty Markdown, try the next suitable engine once on the whole PDF. Open a successful result under its engine name with every section awaiting review. If both attempts fail or return empty Markdown, show both outcomes and let the reviewer choose what to do next.

**Confirmed batch access.** On a successful extraction, batch callers can consume the draft labeled **unreviewed** and any page coordinates from the engine that produced it. The reviewed Markdown is a separate output.

## Storage in the maintained Linux checkout

The public CLI gives each document a history keyed by the SHA-256 of the input bytes. Every extraction writes to its own run directory. The run record identifies the producing engine and the draft's review status. When MinerU or Quick participates through the registry, its adapter writes directly into the engine directory assigned by the parent run. [Output layout and batch compatibility](docs/USER_MANUAL.md#3-extracting)

MinerU cleanup now checks each occurrence against its block role. It retains
ambiguous readings and records suggested edits alongside the raw Markdown.
The collector keeps native images reachable and updates the delivered block
list and Markdown to point to the same files. The registry runner adjusts
image links when it copies an engine's Markdown into the primary or the
alternatives directory. Marker uses its installed `marker_single` executable.
The sections below describe the archived behavior. [Maintained CPU trial](docs/LINUX_CPU_TEST.md)

## From a PDF to the reader in the recovered version

1. **Choose inputs and engines.** The public entry point is `pipeline/extract.py`. It accepts one file or recursively collects `*.pdf` under a directory. The default selection, `0`, resolves to MinerU in the supplied registry. An explicit list uses the order supplied by the caller. `all` uses registry order after availability checks. Files and engines run sequentially. [CLI, lines 142–152 and 299–353][cli] · [Registry selection, lines 124–169][runner]
2. **Produce the default reading.** The direct path invokes the MinerU executable with the PDF, a temporary output directory, the `pipeline` backend and the OCR language hint (default `ch`). It retries once after an ordinary failed attempt. The collector copies the engine’s Markdown, optional block list and images, then deletes its temporary output. The block list records recognized blocks in reading order, with zero-based page index and bounding box in thousandths of page dimensions. Other engine diagnostics, including `middle.json`, are normally discarded. [CLI, lines 148–191][cli]
3. **Clean MinerU’s Markdown.** By default the wrapper strips control characters, decodes selected entities, removes lines identified as repeated headers or footers, repairs accents and rewrites LaTeX spacing. It counts suspected lost delimiters. The edits apply to the Markdown. The copied sidecar retains MinerU’s original block text. On the direct path, `--raw` bypasses cleanup and `--keep-raw` keeps both versions. Direct `--quick` takes a separate path. [Cleanup, lines 212–225][post] · [CLI, lines 193–216 and 349–359][cli]
4. **Collect alternative readings when requested.** The registry runner checks the configured environment and required paths, runs an import probe, expands the command arguments and launches each selected engine with a separate output directory. The first engine that returns success and has a Markdown file supplies the top-level Markdown. File existence suffices, even for a zero-byte file. The others can still succeed if the requested primary fails. [Registry runner, lines 124–146 and 190–227][runner] · [CLI, lines 250–297 and 340–349][cli]
5. **Compare the readings.** With at least two collected Markdown files, the comparator splits them into headings, paragraphs, display equations and tables, aligns each alternative to the reference, and reports agreement, disagreement, groups of agreeing engines, reference-only material, extras or unchecked spots. It uses MinerU coordinates when MinerU is the reference and a match can be found. A comparison verdict changes neither the primary text nor the chosen engine. [Comparison, lines 147–228, 280–382 and 493–612][compare]

## Which engine does what

| Tool | Invocation in the recovered configuration | Contribution and limits |
|---|---|---|
| MinerU | Direct CLI by default. In a multi-engine run, the registry calls the wrapper again with `--keep-raw --quiet`. Historical fixture environment had MinerU 3.4.5. | Layout, reading order, OCR, formulas, tables, images and block coordinates. Supplies the usual primary document. The wrapper can introduce errors after MinerU finishes. |
| Quick / PyMuPDF4LLM | `--quick` calls `pymupdf4llm.to_markdown(path)`. The registry entry launches the same quick path in its own interpreter. | Useful for text already present in the PDF, including author names. The registry excludes it from display-formula checks. The wrapper passes no explicit OCR or table settings. The archived library can enable layout and OCR depending on the installation. |
| Docling | Separate `pdfx-docling` interpreter and CLI. Standard pipeline, CPU, accurate table mode, formula enrichment off, 1,800-second document timeout, Torch compilation disabled for the invocation. | Independent reading order, prose and tables. The comparison excludes its display equations. There are saved results for all eight benchmark documents. |
| Marker | Separate `pdfx-marker` interpreter. Fast mode, paginated Markdown, nested output folder. Registry checks for a configured llama.cpp server path. | Potential additional formula reading. The stock server path is empty. Even when set, the supplied command does not pass that path to Marker. Marker has historical experiment outputs and no entry in the saved three-engine benchmark. |

Numbered selections follow the table order, starting at 1. The registry also accepts engine keys and per-environment Python overrides. The direct MinerU path bypasses the registry command and interpreter even when `mineru` was selected explicitly. GPU figures in the registry are metadata. The availability probe checks imports and paths and does not establish model readiness or successful extraction. [Engine declarations][toml] · [Interpreter and availability checks, lines 76–146][runner] · Archived PyMuPDF4LLM defaults, lines 50–81 and 209–242 (private evidence not distributed)

## What is on disk after a run

| Location under the output directory | What the code puts there |
|---|---|
| `paper.md` | Primary Markdown. Its filename does not identify which engine produced it. |
| `paper.blocks.json`, `paper_assets/` | MinerU block coordinates and figure files, when produced and collected. Current Markdown image links can point to a different directory. |
| `paper.raw.md` | Direct MinerU run with `--keep-raw` and cleanup enabled. The stock multi-engine MinerU command keeps the raw copy inside its own engine directory. |
| `paper.alt/<engine>/`, `paper.alt/<engine>.md` | Engine-specific files and log, plus a convenient Markdown copy, for each successful registry-run engine including the reference. A copied Markdown file can need assets from its original directory. |
| `paper.compare.md`, `paper.compare.json` | Human-readable and machine-readable comparison when at least two engines produce Markdown. A previous comparison can survive a later run. |
| `logs/extract-<UTC timestamp>.log` | Command, host environment, selected engines and per-file outcome. Updated after each completed file. Timestamps have one-second resolution. In a registry run the host environment line describes the parent process. |

The main CLI has no persistent work queue or resume manifest. Repeating a run reuses output names. Its optional direct `--fallback` tries Quick after MinerU returns a failed result. A missing executable raises before this branch. [CLI, lines 154–216, 257–297 and 327–380][cli]

## Other code found in the salvage

| Location | Relationship to the extractor |
|---|---|
| `private source archive` | Unified source and Git history. September subtree commits preserve both the original MinerU wrapper and the earlier ensemble. The installed Windows `pdf-extract` skill matches the repository’s `SKILL.md` byte-for-byte. [Source tree][root] · Installed skill (private evidence not distributed) |
| `private benchmark archive` | Eight local PDF inputs, prior engine outputs, logs, comparisons and HTML for visual review. The committed summary is byte-identical to the bulk copy. This directory contains evidence from the Windows runs. Benchmark archive (private evidence not distributed) |
| `docs/experiments/ensemble/` | Separate August program. Samples the first three pages to classify scans. Normally runs MinerU alone on scans and MinerU plus Marker on native text. Starts with MinerU blocks and can substitute a matched Marker equation. It records stages in a manifest and writes reconciliation requests. Existing result files can be applied on rerun. `--llm-merge` prints interactive or batch instructions. Sending requests requires running the separate API helper. The production CLI does not invoke this program. [Triage][triage] · [Ensemble, lines 174–246 and 285–299][ensemble] · [Merge rules, lines 149–212][merge] |
| `a downstream science project` | Real caller. Its converter chooses Quick or full extraction. Its own batch code splits large PDFs into page ranges, can rasterize input to force OCR, invokes the extractor with a GPU environment and resumes completed parts. Its index reads MinerU sidecars. The bulk library contains saved part sidecars. Batch caller, lines 171–198 and 267–305 (private evidence not distributed) · Sidecar reader (private evidence not distributed) |
| `a downstream paper-review project` | Real caller. Its launcher sets Windows sandbox paths and forwards CLI arguments. A saved October log records a `docling,quick` run when MinerU’s local service could not run there. Its verifier checks text-layer word and number recall and DOI presence. It does not verify formulas. Launcher (private evidence not distributed) · October log, lines 17–20 (private evidence not distributed) · Verifier (private evidence not distributed) |
| Other OCR tools and maintenance scripts | `pdfplumber` is in the base installation and import check. The production extractor does not call it. A `pdfx-pdfcraft` environment survives, and `a separate OCR study` is a separate OCR study. Neither is a registered engine. The upstream watcher queries release and package metadata. The Windows task-registration script is a separate entry point. [Environment][env] · [Registry][toml] · OCR study (private evidence not distributed) · [Watcher][watch] |

The runtime map describes the archived implementation. The reports cover failures reproduced from real papers, Linux adapter trials, and specialist tools for retries. [Code review](CODE_REVIEW.md) · [Engine trials](ENGINE_TRIALS.md)

[root]: <.>
[cli]: <pipeline/extract.py>
[post]: <tools/postprocess.py>
[runner]: <tools/engines.py>
[toml]: <engines.toml>
[compare]: <tools/compare.py>
[triage]: <docs/experiments/ensemble/triage.py>
[ensemble]: <docs/experiments/ensemble/ensemble.py>
[merge]: <docs/experiments/ensemble/merge.py>
[env]: <pipeline/environment.yml>
[watch]: <scripts/watch_upstream.py>
