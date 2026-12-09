# Section review and engine retries

Dated workflow decision record; historical commit IDs refer to private
development history. For current commands, controls and limitations,
use [the maintained reader guide](docs/USER_MANUAL.md#whole-paper-review).

Confirmed workflow · 1 December 2026

The maintained Linux reader implements the workflow below. Open it with `python pipeline/review.py results/paper.md`. Unlocated items stay beside their preceding item and carry an uncertain-position label until placed on the source. [Reader guide](docs/USER_MANUAL.md#whole-paper-review)

## What the reviewer gets

One reviewed Markdown document. MinerU supplies the initial reading unless the caller chooses another primary. The reviewer compares each section with the original PDF, approves it, or flags a problem. A flag automatically requests another suitable engine’s reading. Only the reviewer accepts a replacement. An approved figure description goes into the reviewed Markdown. These are the maintainer’s confirmed decisions. This pass covers design and engine trials.

Unattended jobs can read the draft as soon as extraction succeeds, before anyone opens the form. The draft carries the label **unreviewed** and comes with any page coordinates the producing engine supplied for that run. The reviewed Markdown is available separately after review.

**Cleanup edits that could change scientific meaning require reviewer approval.** Keep the engine’s original reading in the draft, including the copy available to batch jobs. Show the proposed edit alongside the original and the source PDF. For example, if the engine reads `m s` and cleanup proposes `ms`, the draft keeps `m s`. The reviewer can retain that reading or explicitly accept the edit after checking the page.

**A reviewer can approve a formula when its automated check is unavailable.** After comparing the displayed formula with the source PDF, the reviewer can accept it for the reviewed Markdown. The form and the review record then show both **Approved by reviewer** and **Automated check unavailable** for that formula.

**If the primary fails or returns empty Markdown**, the extractor automatically tries the next suitable engine once on the whole PDF. If that engine produces Markdown, the form opens it beside the PDF, identifies the engine that produced it and marks every section as awaiting review. If it also fails or returns empty Markdown, the form shows both engines and what happened on each attempt. Further attempts require a reviewer choice.

## The form

I propose a local browser form connected to the extractor. A section list shows review progress. The left pane displays the **original PDF page** with a highlighted region, zoom and access to surrounding pages. The right pane renders the **candidate Markdown**, including equations, figures and tables, with a switch to the Markdown source. An engine label identifies every candidate. The original page remains available when a crop, coordinate or figure link is missing.

The existing benchmark HTML can supply ideas for crops and side-by-side text. It shows selected comparison spots and has no approval controls. The new form needs to work after a single extraction and show every section, including those the comparator calls an agreement. A stand-alone HTML file could serve as a portable record. A live local process is my recommendation for saving reviews and launching a retry as soon as a section is flagged. [Existing HTML generator](<bench/review.py>)

| Reviewer action | What happens |
|---|---|
| **Split a section** | Choose a boundary on the source page so the material on either side can be reviewed and approved separately. |
| **Join material across pages** | Select the relevant part of each source page and review the selections together in reading order. For a table continued on the next page, both parts form one table the reviewer can flag for retry. |
| **Approve section** | Accept the displayed candidate for that section. Record all contributing PDF regions, the candidate, engine and decision. Advance to the next unreviewed section. |
| **Flag a problem** | Select the affected prose, equation, table or figure, or mark a missing region directly on the PDF. Choose a reason, with an optional note. Automatically try the next suitable engine and show its result beside the previous reading. Keep other approvals intact. |
| **Use this reading** | Preview the proposed change in context. Accept it into the section, then approve the section when satisfied. Preserve the earlier candidate and the reason it was rejected. |
| **Describe figure** | View the full-resolution source figure. Add a reviewer-written description, preview it below the figure and its original caption, and approve it for export. A figure can be described even when no engine returns an image. |
| **Defer or reopen** | Keep an unresolved section visible. On reopening an approval, preserve its history and update the completion count. |
| **Correct reading order** *(proposed)* | Move a section alongside its neighbors using the source pages as evidence. Preview the resulting order and record the change independently of the section’s text. The two-column trial gives a test case where the extracted headings came out 3, 1, 2. |
| **Export draft** | Keep each unresolved section’s current text in reading order. Directly above it, show **Needs review** and the source PDF page number or numbers, including all contributing pages for a joined section. Exporting a draft preserves the section’s review status. |
| **Export reviewed Markdown** | Assemble approved sections in reading order into one Markdown file with working relative asset links. Retain the raw engine outputs and decision history separately. |

## Which work a flag triggers

A document heading normally starts a section for approval. Within that section, the reviewer can select an individual equation, table or figure for retry. The form returns the alternative for comparison with the source PDF. The reviewer chooses the reading and approves the section as a whole. These boundaries are confirmed.

When headings are missing or unreliable, the form starts with one section per PDF page. The reviewer can split a page into smaller sections or join selected material across pages before approval. For example, the last paragraph on one page and its continuation on the next can be reviewed together. Both parts stay linked to their original page locations.

| Flag | Input for the next engine | What the reviewer compares |
|---|---|---|
| Missing or scrambled prose | The affected page, or neighboring pages for a continuation. A text-layer reader is useful on a native PDF. A scan needs OCR. | Names, reading order and full sentences against the page. |
| Wrong table | Send the selected table regions from every contributing page, with the caption when available. A page-only engine can process each page. Present the resulting rows together for review. | Check column alignment, signs, units and merged headers. At a page break, check the last row before the break and the first row after it for omissions or duplication. |
| Wrong equation | Original equation crop plus a page view, including delimiters and all matrix rows. Try a formula-capable reader. | Typeset expression and literal LaTeX. The current Quick and Docling configurations offer no independent display-equation reading. |
| Figure or plot | A crop rendered from the original PDF. Preserve the figure and caption. If numeric values are wanted, try a chart reader with series and axis labels. | The image, reviewer description, and any proposed data table separately. A digitized value should retain its units, series and status as an estimate. |

**Bound the automatic work.** One flag requests one new candidate. Reuse a matching result if it exists. Record engine, version, options, input region and outcome. An empty result, timeout or unsupported input is visible. If the reviewer asks for another attempt, advance to the next eligible engine. When candidates run out, offer manual correction, description or deferral. A repeated click or a restart should not launch the same job twice.

**Handle different reading orders.** When an engine has to process a whole page, use its coordinates and the surrounding text to propose the affected passage. If it split the original table into several blocks, or two matches are plausible, let the reviewer select the rows or blocks to use. Show a preview that includes the unchanged text on either side. Applying the replacement should preserve adjacent material exactly once.

## An example

On the table fixture, Docling preserved the signed measurements but collapsed five notation rows into one. The reviewer can approve the measurements, select the notation table on the PDF and flag **rows merged**. PDFEXTRACT returns another reading of that table. The reviewer checks five rows and their definitions, accepts the better reading and exports one reviewed section. The recorded reason distinguishes a table-structure failure from a bad number.

On the two-channel plot trial, MinerU saved a usable chart image and its caption. The Markdown contained no series data. A reviewer could describe the two curves crossing at 2 s and 0 mA. That statement would be attributed to the reviewer and would enter the document only after approval.

## Persistence and acceptance

**The PDF’s file contents identify the document.** Byte-identical copies share one review history across filenames and folders. Two PDFs with different contents have separate histories even if both are named `paper.pdf`.

**Starting a new extraction of the same PDF creates a separate draft.** The earlier reviewed Markdown remains available with its figures and review history. Keep each run’s engine outputs and comparison report with that run so either version can be opened independently.

I propose a review record tied to the source PDF fingerprint, page regions and extraction run. It should survive closing the form. Keep candidate text, engine settings, reviewer decisions, notes and asset references. Associate a retry with the section revision that requested it. If a result arrives after the reviewer has split or edited that section, retain it in history for comparison. Replacing the input PDF or changing section boundaries should prompt rechecking the affected approvals. Store a figure’s original caption separately from the reviewer’s description. This gives feedback that can later be counted by engine, document type and failure reason.

The first pilot should demonstrate these outcomes on local fixtures. Reload preserves approvals. Flagging one table yields a different engine’s candidate while retaining the adjacent table and paragraph. A table joined across two pages can be retried as one item and exports with each data row exactly once. An approved figure description appears once in the exported Markdown. An exhausted retry leaves the section visibly unresolved.
