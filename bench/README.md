# bench — the difficult set

A benchmark harness for real documents that break extractors, run on a
local copy of each document that never enters the repository.

- `manifest.toml` — the documents, by public identifier and page range,
  with what makes each one hard (scans without a text layer, 1939 typesetting,
  formula density, multi-row-header tables, a title block with eight
  authors, a Greek-symbol table).
- `local.toml` (gitignored; copy `local.toml.example`) — where the PDF
  slices and the outputs live on this machine.
- `run.py` — every selected engine (`--engines all`, or by number/key from
  `engines.toml`) on every document; outputs, logs and timings per engine;
  then `tools/compare.py` per document; `report.json` with numbers only.
- `review.py` — one self-contained HTML page per document for a human
  check: critical spots first, page crops from the reference sidecar,
  every engine's text side by side, full Markdown collapsed below.
- `report.json` — a historical snapshot of engine timings and agreement
  counts. New `run.py` summaries go under the configured outputs directory
  unless `--report` explicitly selects another file.

```
python bench/run.py --engines all
python bench/review.py
```

Each engine’s latest `<id>.run.json` supplies its outcome, Markdown path
and optional sidecar path. New records store paths relative to the engine
directory. The runner can read older native paths and restored Windows paths
with the same output and engine directory names. A draft without a successful
record needs a fresh extraction. `--compare-only` rebuilds comparisons from
the recorded files. An ordinary run retries missing or failed results, and
`--force` repeats successful attempts too.

Exit code 2 means a requested input or engine result was unavailable.
Successful engines still contribute to a comparison when at least two qualify.
Run `review.py` after refreshing comparisons to update your HTML, including
any custom output directory or combined page. The renderer checks that the
participating run records match the ones used to produce each comparison.

The verdict files a reviewer produces from the pages (per spot: ok, wrong,
missing, which engine) are the next step; they become pass/fail tests in
the style of olmOCR-bench that future engine versions are held to.
