# Round trips: how extraction quality is checked, and how things are located on the page

Markdown has no coordinates. Once a PDF has become `paper.md`, nothing in
that file says where a paragraph, a formula or a table cell sat on the page,
and converting the Markdown back to PDF produces a *different* page
(other fonts, line breaks, columns, figure placement). A pixel diff between
the regenerated PDF and the original therefore measures typesetting, not
extraction. This project checks generated source fixtures, element renders
and document text, with a sidecar that carries the positions.

To check a delivered draft, pass its Markdown as well as the original
coordinates. The report records fingerprints for the PDF, Markdown and
sidecar. Open the reader with `--validation checks.json` to attach the
results to those readings. Editing a formula clears its automated status.

```bash
python tools/roundtrip.py elements --pdf original.pdf --content-list paper.blocks.json --md paper.md --out checks.json
```

An element can be completed, failed or unavailable. Missing tools, an
unmatched region or a skipped formula cannot count as a successful
comparison. Exit 0 means the checks completed without flags, 1 signals a
failure or flag, and 2 signals unavailable checks.

## The sidecar: `<name>.blocks.json`

`pipeline/extract.py` writes, next to `<name>.md`, MinerU's
`content_list.json` as `<name>.blocks.json` (disable with `--no-blocks`).
Every block of the Markdown is one entry, in reading order:

```json
{"type": "equation", "page_idx": 0, "bbox": [76, 780, 480, 853],
 "text": "$$\n\\begin{array}{c} ... \\end{array}\n$$", "text_format": "latex"}
```

* `page_idx` is 0-based.
* `bbox` is `[x0, y0, x1, y1]` in **per-mille page coordinates**: 0..1000
  on each axis, origin top-left. To get PDF points multiply by the page
  size: `x_pt = x / 1000 * page_width_pt`, `y_pt = y / 1000 * page_height_pt`
  (MinerU's `middle.json` carries the same boxes in points; we verified both on
  a 612 x 792 pt page: `[76, 780, 480, 853]` per-mille is `[47, 618, 294, 676]` pt).
* `type` is one of `text`, `equation`, `table`, `image`, `list`, `header`,
  `footer`, `page_number` (and a few rarer ones). `text` blocks carry
  `text_level` (1 = title, 2 = section heading). Page furniture is labelled,
  which supplies evidence for cleanup proposals; matching text alone does
  not establish which delivered occurrence is page furniture.

So the question "where was this formula on the page?" is answered by the
sidecar, not by the Markdown; the Markdown stays clean for readers and LLMs.
A delivered formula is matched by canonical key only when that reading and
source occurrence are unique; ambiguous or missing matches remain unavailable.

## Level 1 - source round trip (fixtures, ground truth known)

`tests/fixtures/spec.py` describes seven small documents; `build_fixtures.py`
writes each as a LaTeX source **and** as a truth JSON from the same data,
compiles the source with `pdflatex` (TeX Live) and rasterises one of them to
a text-less "scan". `run_fixtures.py` extracts them and `tools/score.py`
scores the Markdown against the truth:

| metric | what it measures |
|---|---|
| `text_word_sim` | 1 - word-level edit distance of the body text (math replaced by a placeholder on both sides) |
| `headings` | fraction of section titles that came out as `#` headings |
| `accents` | fraction of accented words (NFC) that survived intact |
| `furniture_leaks` | declared furniture strings found in prose, headings or table cells (must be 0 on fixtures) |
| `formula_sim`, `formula_exact` | Mean token similarity and fraction of canonical exact matches across expected formula occurrences. Each extracted occurrence can earn credit once. Missing occurrences score zero. |
| `formula_layout_mismatches` | Matched occurrences that changed between inline and display layout, with the expected and observed positions. |
| `table_cells`, `table_shape` | Mean cell accuracy at the original row and column and fraction of grids with matching dimensions. Each HTML or Markdown pipe table can match once. |
| `table_missing`, `table_extra` | Unmatched table positions in the truth and extracted Markdown respectively, starting at 1. |

The committed `tests/fixtures/golden/*.md` are what MinerU produced on the
reference machine. The suite enforces the original thresholds in `floors.json`
using `formula_legacy` for the historical formula metrics. It also enforces
the occurrence-based thresholds in `formula_occurrence_floors.json`. A score
below either applicable threshold fails the check.

## Level 2 - element render round trip (any real paper, no ground truth)

`tools/roundtrip.py elements --pdf paper.pdf --content-list paper.blocks.json`

For every `equation` block: crop the original region from the PDF (PyMuPDF,
bbox from the sidecar), re-render the *extracted* LaTeX with `pdflatex`
(`standalone`, `preview`), turn both into ink masks and compare them
(`ink_similarity`: cropped to ink, scaled to one height, best
intersection-over-union over small shifts, blended with the column ink
profile, penalised for aspect ratio). A formula that does not compile, or
whose ink does not resemble its crop, is flagged. This is the round trip that
locates things properly: each element is compared *in place*, against the
pixels it was read from, so it needs no ground truth and works on any paper.
The score is a heuristic that ranks blocks for review; it does not certify
them. Rendering doubles as a syntax check (`&amp;` inside a matrix, an
unclosed `\sqrt{`, a stray `{}` all fail to compile).

## Level 3 - document round trip (regression gate only)

`tools/roundtrip.py document --pdf paper.pdf --md paper.md`

The Markdown is compiled with `pandoc --pdf-engine=xelatex`;
it must compile (malformed LaTeX and tables fail here). Then the text layer
of the regenerated PDF is compared with the original's. The historical
`number_recall` measures unique number strings. The additional
`number_occurrence_recall` matches each printed occurrence once: three
`42` tokens in the source and one in the regenerated PDF give 100% unique
coverage and 33.33% occurrence recall. Original, retained, missing and extra
totals and missing/extra token counts expose the difference. Neither metric
establishes that a value remains in the right paragraph or table cell.
Word recall measures unique word types. Never a pixel comparison of pages.
Automatic page numbering is disabled so a generated footer cannot replace a
dropped measurement in the recall counts, including title pages. Raw TeX
can explicitly restore numbering, and generated equation/caption counters or
source-page furniture can still affect these whole-document counts. Image handling follows the shared
Markdown image inventory; a render remains subject to the isolated worker.

Both render checks use Linux bubblewrap (`bwrap`) and util-linux `prlimit`. The compiler receives a
fresh job directory, read-only public runtime files and no network. Shell escape is disabled; formula and document jobs
retain their process deadlines. If isolation is unavailable, the check is
unavailable and the host compiler is not used as a fallback. TeX Live and
Pandoc must be installed in locations the worker can access safely.
Public runtime mounts are readable; host home directories and private
configuration are not mounted. Compiler capture and file sizes are bounded;
address-space and CPU limits apply per process, with a per-user process-count
ceiling applied inside the namespace. These are not aggregate cgroup memory
or CPU quotas. A job-size monitor stops excessive output.
The monitor is polling, so it is not a hard filesystem quota. Raw TeX remains
supported inside this boundary. Jobs are removed after success or failure;
only the current formula PDF survives until measurement. Thus formulas do
not accumulate compiler output across a run. Auto-created work directories
are also deleted; a supplied `--work` directory is kept without job contents.

Run the checks with a Python interpreter that has `requirements.txt`
installed, including PyMuPDF and NumPy. Equation scores and flags use
ordinary Python numbers and booleans so reports can be exported as JSON.
