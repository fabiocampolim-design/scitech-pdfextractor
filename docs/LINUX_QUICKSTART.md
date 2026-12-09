# Using PDFEXTRACTOR from a science project

Start Bash in the **science project**. Keep the original PDF and write the extraction under that project's output directory. The commands below work from any directory.

## 1. Check the configuration

PDFEXTRACTOR owns the engine setup on this workstation. From a science project, point to the checkout and list the registered engines with Python 3.11 or newer.

```bash
PDFEXTRACT_HOME="/absolute/path/to/scitech-pdfextractor"  # your checkout
PDFEXTRACT_PY="$PDFEXTRACT_HOME/.venv/bin/python"         # launcher with requirements.txt
"$PDFEXTRACT_PY" "$PDFEXTRACT_HOME/tools/engines.py"
```

The workstation registry is `~/.config/pdfextractor/engines.toml` (under `$XDG_CONFIG_HOME` when set). The extractor, engine CLI, benchmark and reader retries use the same lookup order: an explicit `--registry`, then `PDFEXTRACT_REGISTRY`, then the user registry, then the checkout's `engines.toml`.

**For a new installation**, copy the shipped registry to the user location. In `[python]`, set the interpreter for MinerU's environment, for example `pdfextract = "/absolute/path/to/venv/bin/python"`. For offline models, set `MINERU_MODEL_SOURCE = "local"` and `MINERU_TOOLS_CONFIG_JSON = "/absolute/path/to/mineru.json"` in a new `[engines.environment]` table within the MinerU entry, before its benchmark table. Point that JSON's `models-dir.pipeline` at the installed snapshot. If Quick uses a different Python, give it a distinct `env` and interpreter entry. [Installation guide](USER_MANUAL.md#2-installation)

Create the lightweight launcher once from the checkout root with
`python3 -m venv .venv` and `.venv/bin/python -m pip install -r requirements.txt`.
The engine environments are configured separately. Save the two variables
above in your own shell profile if useful; no unpublished handoff profile is needed.

## 2. Extract a paper

```bash
pdf="$PWD/papers/example.pdf"       # set to your actual file
out="$PWD/extracted"
"$PDFEXTRACT_PY" "$PDFEXTRACT_HOME/pipeline/extract.py" "$pdf" --engines mineru --out "$out"
```

This runs **MinerU** with cleanup. Keep the printed `draft:` path. Its directory contains `run.json`, the Markdown and, for a normal MinerU run, the page-coordinate sidecar `*.blocks.json`. Keep the PDF available at its recorded location until you first open the review. Use `--pdf "$pdf"` if it has moved.

Choose a different command when the task calls for it. Each extraction creates a new run.

| Task | Change to the command above |
|---|---|
| Skim a born-digital paper | Change the engine selection to `--engines quick`. Quick uses the PDF text layer. Use MinerU for scans. |
| Compare tables | Use `--engines mineru,docling`. Inspect row and column headings, merged cells, signs and units. |
| Compare equations | Use `--engines mineru,marker`. Check delimiters, matrix rows, subscripts and equation numbers on the source page. |
| Run a folder | Supply the input directory in place of `"$pdf"`. Discovery is recursive for lowercase `*.pdf`. |

For comparisons, the first **successful** engine supplies the primary draft. Inspect `run.json` for the actual `engine` and the outcomes in `engines`. A single successful engine can yield a draft even when another selected engine failed. Explicit `--engines mineru` records a MinerU attempt in `engines`. Direct MinerU runs (default or `--engines 0`) normally have `engines: []`. For those runs, check `status`, `engine`, the recorded `markdown` file, and the sidecar if your project requires it.

Registry runs use each engine’s configured settings. If the CLI lists incompatible options, remove them before retrying. For example, run `--engines mineru,docling` for a comparison, or use direct MinerU with `--raw` for its untouched Markdown. A rejected combination exits with code 1 before creating a run or log. Use `--keep-raw` on a comparison that includes MinerU to expose the raw shortcut when MinerU supplies the primary draft.

## 3. Review and hand off

Use `PDFEXTRACT_PY` from step 1, with PyMuPDF installed through `requirements.txt`.

```bash
draft='/paste/the/permanent/draft/path/printed/above.md'
"$PDFEXTRACT_PY" "$PDFEXTRACT_HOME/pipeline/review.py" "$draft"
```

Open the local URL printed in the terminal. Compare each excerpt against its highlighted PDF region. **Enter** edits, **Delete** removes, and **Ctrl+Z** undoes the last saved change. Use **Readings** for alternatives and **Flag & retry** for another reading. For a plot, check axes, units and legend, then enter a figure description. Check important quantities even when engines agree or the section shows zero outstanding items.

Choose **Approve section** for each section you have checked. Then choose **Export → Download reviewed Markdown with figures (.zip)** and unpack the ZIP together in the destination project. Open the figures from the unpacked copy before handing it off, especially if a reading contains external image URLs. Keep the source SHA-256, permanent `run.json` path and reviewed revision. Stop the local reader with **Ctrl+C**. Reopening the same run resumes your decisions. [Full reader controls](USER_MANUAL.md#whole-paper-review)

## 4. Give an agent a bounded task

These prompts work with a terminal-capable agent. Replace the bracketed paths. For repeated use, add this line to the science project's agent instructions.

> For scientific PDFs, read [absolute path to this guide] and put runs under [the project's output directory]. The researcher approves scientific readings.

**Extract or reuse a draft**

> Read [absolute path to LINUX_QUICKSTART.md]. Use `[launcher Python] [checkout]/pipeline/extract.py [PDF] --engines mineru --out [project/extracted]` if extraction is needed. First check for a successful run with the same PDF SHA-256, requested engine, selected page range, nonempty Markdown and block sidecar. Reuse it if present. Otherwise extract this paper once. Report the SHA-256, engine, page coverage, permanent run.json, Markdown and sidecar paths, and whether human review is pending. On failure, report the log path and stop.

**Prepare a paper for scientific review**

> Use [permanent run.json] and its source PDF. Open the local reader and give me its URL. List the source pages of disputed equations, numerical values, table cells, and figures needing a description. Include the competing readings when present and identify any missing engine result. Leave section approvals and scientific corrections to me.

**Use the reviewed result**

> Use [reviewed ZIP] from [run.json, revision] in [science project]. Preserve the Markdown and relative figure paths together. For each requested value or equation, cite the PDF page and its table or equation number when printed. Mark anything the reviewed material cannot establish.
