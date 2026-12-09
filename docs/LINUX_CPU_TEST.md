# Linux CPU extraction test

On 1 December 2026, four engines processed the same five PDFs through
`pipeline/extract.py`. Nineteen runs produced readable, unreviewed drafts.
Quick reported empty Markdown for the image-only scan and published no draft.
The repaired run passed the delivery checks for all 20 cases.

A fresh rerun on 8 December 2026 used the packaged Marker service launcher
and durable model/server copies. All 20 delivery checks passed again: 19 drafts
and the expected empty Quick scan. [Dated generated-fixture results](validation/2026-12-08-review-fixes.json)

The 0.11.1 release candidate was rerun on 9 December 2026 with fresh inputs and
run directories for all four engines. All 20 delivery checks passed: 19 drafts
and the expected empty Quick scan. The table below records this latest run;
[measurements, versions and artifact fingerprints](validation/2026-12-09-release-0.11.1.json)
include all cases. The tested code remained unchanged during the matrix.

## What the engines recovered

| Engine and settings | Display equations, native / scan (of 6) | Table cells in position, notation / signed / merged | Two-column section order | Controlled plot in Markdown |
|---|---|---|---|---|
| MinerU 3.4.5, pipeline | 4 / 4 | 12/12 · 16/16 · 16/16 | 1, 2, 3 | 1123 × 606 image and caption |
| Quick, PyMuPDF4LLM 1.28.2 | 0 / empty scan | 12/12 · 16/16 · 10/16 | 1, 3, 2 | Axis and legend text, caption |
| Docling 2.120.1, accurate tables, formula enrichment off | 0 / 0 | 2/12 · 16/16 · 16/16 | 3, 1, 2 | Embedded 803 × 430 image and caption |
| Marker 2.0.0, fast mode with local CPU inference | 6 / 5 | 0/12 · 16/16 · 1/16 | 1, 2, 3 | 1178 × 632 image, caption missing |

Equation counts measure agreement with the reference LaTeX under the project's
canonicalizer, after separating a trailing printed equation number. They cover
the six display bodies. MinerU lost ket delimiters and part of a matrix in the
second display on both inputs. The table counts compare cells in their expected
row and column, preserving case and signs. Marker's extra caption row shifted
the entire notation table down one row. All 12 notation cells match once that
single row is set aside. Its merged table still combines two measurement
columns.

Marker's scanned equation (2) retains both vector rows and ket delimiters.
Its explicit `\ ` spacing produces a different canonical key from the
reference's `\;\;`, giving five exact keys on this scan. Exact-key counts
therefore depend on normalization and remain review aids. The literal engine
reading is retained.

Visual inspection of the three delivered plot images confirmed the axis units,
legend, marker shapes and crossing at 2 s and 0 mA. None of the four drafts
gave the values of both series in text. That is a concrete case for retaining
the source crop alongside a reviewer's figure description. [Source plot](../bench/fixtures/plot_trial.pdf) · [Series values](../bench/fixtures/plot_truth.json)

## What changed and how it was verified

- **Figure delivery.** Before the repair, seven of the 20 runs had a broken
  figure reference in a published file. On the fresh runs, all 30 checked
  references decoded as images from their actual locations. These comprised
  six in primary Markdown, four in copied alternatives, two in native raw
  Markdown and 18 in the MinerU block lists. A separate MinerU + Quick plot
  run verified all 14 tested views of the Markdown and block lists from both
  the permanent directory and the output shortcuts.
- **Eight archived papers (private evidence, not distributed or publicly reproducible).** Replaying their existing MinerU output through
  the repaired collector and cleanup restored all 68 previously broken
  Markdown image links. All 227 image paths in the delivered block lists
  also opened. This replay used temporary Linux copies. The four-engine test
  above used fresh extractions.
- **Cleanup (private evidence, not distributed).** On the archived Shockley paper, the raw byline and repaired
  draft both contain the author on line 3. The historical draft dropped it.
  The repair also preserves literal unit spacing and empty formula arguments.
  Ambiguous cleanup suggestions carry the original reading and its source
  line. [Regression cases](../tests/test_cleanup_review.py)
- **Historical baseline.** Fresh Linux extractions of all seven MinerU
  regression PDFs reproduced every stored raw Markdown and raw block file
  byte for byte. The recorded raw and cleaned fixture scores also matched
  the earlier baseline. The refreshed cleaned snapshots include the repaired
  figure paths. [Fixture results](../tests/fixtures/report.json)

## Whole-paper review verification

The local reader was tested on the native formula fixture and on all four
pages of *End States, Ladder Compounds, and Domain-Wall Fermions*. MinerU,
Quick, Docling and Marker each completed a fresh CPU extraction of the
four-page paper. The reader shows one section per source page on that paper
because its interior has no reliable section headings. Uncertain items stay
alongside their preceding source item.

Chrome displayed the original page renders and typeset inline and display
equations without external requests. The equation fixture lets a reviewer
compare Marker’s complete two-entry vector with the missing entry in MinerU’s
equation (2). That inspection reported the independent PDF-to-TeX check
unavailable because `pdflatex` was absent. December repair validation also
exercised actual pdfLaTeX, XeLaTeX and Pandoc inside bubblewrap isolation.

Docling returned 13 short, alternative-only fragments on the four-page
paper. The reader could locate 11 from the PDF text and surrounding prose.
One `X` points to the summation sign printed in equation (1). The text
mapping identifies its position but gives the wrong character. The fragment
`BO` and one `µ` still require manual placement. Reopening the saved
review preserved its edits, approvals and section order.

A live Docling retry exposed a distinction between table recognition on a
tight crop and on a full page. The crop retained signed values but lost the
grid. With page context, the retry returned the three-row, four-column
measurements table with its header and all signed entries. Only that table
was offered for substitution. Acceptance persisted on reopening and
neighboring readings retained their original text. [Reader guide](USER_MANUAL.md#whole-paper-review)

## Repeating the test

Run the following in Bash at the repository root. Start in the MinerU CPU
environment with its pipeline executable on `PATH`. Point `registry` at a
copy of `engines.toml` configured with the installed engine interpreters and
llama.cpp binary. On the test machine, Marker used local Surya fast layout,
OCR-error and llama.cpp services with its fast-mode weights. Docling used its
local model cache. The reported results used these engine versions and
settings. [Engine registry](../engines.toml)

```bash
trial=$(mktemp -d)
registry=engines.toml  # or the configured local registry
mkdir "$trial/inputs"
for name in F01_formulas F01_formulas_scan F02_tables F05_furniture_twocol; do
    cp "tests/fixtures/pdf/$name.pdf" "tests/fixtures/truth/$name.json" "$trial/inputs/"
done
cp bench/fixtures/plot* "$trial/inputs/"

for engine in mineru quick docling marker; do
    status=0
    raw_flags=()
    if [[ "$engine" == mineru ]]; then raw_flags=(--keep-raw); fi
    python pipeline/extract.py "$trial/inputs" --engines "$engine" --registry "$registry" \
        "${raw_flags[@]}" --out "$trial/runs/$engine" || status=$?
    echo "$engine exit $status"
done
python bench/check_release.py "$trial/inputs" "$trial/runs" -o "$trial/checks.json"
```

Expected batch exits on this corpus are 0 for MinerU, Docling and Marker, and
2 for Quick. The checker accepts that Quick outcome only when the scan has a
failed record, an explicit empty-Markdown reason and no delivered draft. It
rejects missing and ambiguous runs, unreadable referenced images, missing
expected figures, changed signed-table cells, and missing displays on a
formula-capable engine. Each result includes the PDF fingerprint and run ID.
Equation readings, other table structures, section order and captions appear
in the measurements for human review. [Checker](../bench/check_release.py)
