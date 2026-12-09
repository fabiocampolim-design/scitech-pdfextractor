# PDFEXTRACT salvage review

Historical review and repair record. The baseline hash below belongs to the
private source history, not the sanitized public Git history. Current behavior
is documented in [the manual](docs/USER_MANUAL.md) and [review corrections](docs/REVIEW_CORRECTIONS.md).

Commit IDs in this record refer to private development history.

1 December 2026 · Version 0.10.0 · `main` at `ec81ee0842adfb395d9614a4fd740384778f3e94`

**The recovered extractor is worth preserving. Its most urgent defects can change scientific content or publish the wrong document while reporting success.** On a real paper, cleanup erased the author’s byline. On another, the comparison labeled a numerical error as agreement and hid the passage from the HTML review. Both failures can be tested with material already in the archive.

the maintainer confirmed that the extractor should deliver one primary Markdown and show alternative readings for review. The companion guide traces the current implementation, the earlier merge experiment and the projects that call the extractor. This review changed documentation only. [Engine coordination guide](ENGINE_COORDINATION.md)

## Highest-priority findings

### 1. Distinct PDFs and repeated runs can share the same output

**Reproduced.** A recursive run over `a/paper.pdf` and `b/paper.pdf` reported `2/2 succeeded`. Only one `paper.md` survived, containing the second document. The wrapper uses the stem for Markdown, figures, sidecars, comparison reports and the MinerU staging directory. The audit uses the basename, so it also loses the distinction. Concurrent invocations can share the same staging path and second-resolution log name. [CLI, lines 142–185, 259–269 and 327–370][cli]

**A rerun can also mix generations.** In a controlled rerun with `--no-blocks`, an old sidecar survived. Its repeated footer text matched the new document’s `# Conclusion` heading, which cleanup deleted. In a two-engine rerun, the first engine failed, the second became primary, the command exited zero, and the old comparison remained byte-identical beside the new Markdown. A subprocess returning zero without producing Markdown can claim a previous run’s file. [CLI, lines 164–173, 205–215 and 276–296][cli] · [Runner, lines 198–225][runner]

**Proposed acceptance check.** Extract two different PDFs named `paper.pdf` and verify each opens its own history. Then extract a renamed, byte-identical copy of the first PDF and verify its new draft appears alongside the first run in that document’s history. A failed, interrupted or partial rerun should preserve each earlier result and its associated metadata.

**Linux repair.** The maintained CLI now records one history per PDF fingerprint and one directory per extraction. Existing flat files are preserved. Collision, rerun, interruption and concurrency checks exercise the public CLI. A Linux CPU replay of all seven MinerU fixtures reproduced all 14 stored raw and processed Markdown files byte for byte, along with their scores. [Storage contract](docs/USER_MANUAL.md#3-extracting) · [Regression tests](tests/test_run_storage.py)

### 2. Default cleanup can remove authors and change physical units

**Observed on D3, the 1939 Shockley paper.** Raw MinerU Markdown contains `WILLIAM SHOCKLEY` below the title. The sidecar correctly identifies the byline as body text and later occurrences as page headers. Cleanup learns the repeated name, then removes every matching line throughout the Markdown. Replaying cleanup reproduced the archived delivered file exactly, including the missing author. The same rule removed `42` from a display equation in a two-page synthetic example with numbered footers. Raw extraction, line 3 (private evidence not distributed) · Delivered extraction (private evidence not distributed) · Sidecar, line 16 (private evidence not distributed) · [Removal rule, lines 163–196][post]

**Reproduced in formula cleanup.** The formatter rewrote `5\,\text{m s}` as `5\,\text{ms}`. A product of metres and seconds can consequently read as milliseconds. The tokenizer discards whitespace inside text arguments. It can also drop an empty denominator group and change how a following token is parsed. [Tokenizer and brace handling, lines 29, 88–101 and 118–125][latex]

**Proposed acceptance check.** Keep the Shockley byline and remove only its header occurrences. Preserve literal text inside formulas and retain the original expression whenever a safe transformation cannot be demonstrated. Compare the result with both the raw output and the source page.

**Maintained Linux result.** Replaying the same raw paper now keeps the Shockley byline on line 3. Regression tests cover repeated page numbers inside equations, literal unit spacing, empty math arguments and ambiguous edits held for the reviewer. [Cleanup regression tests](tests/test_cleanup_review.py)

### 3. Cross-engine agreement can conceal a wrong number, a swapped column or a missing equation

| Evidence | What the report says | Why it matters |
|---|---|---|
| **D4, real PDF, page 2.** The page prints `2K or −2K` and `∓2K`. Quick reads the negative term as `22 K` and the second expression as `72 K`. Docling also loses the signs. MinerU retains them. | Spot 28 is `agree` with no faltering engines, even though its own JSON lists differing numbers `22` and `72`. | The HTML omits the spot from review. PDF (private evidence not distributed) · Comparison, lines 684–706 (private evidence not distributed) · [HTML selection, lines 78–105][review] |
| **F02 table.** Swapping sample A’s minimum `0.12` and maximum `0.48` in one copy of the committed fixture. | `agree`, similarity 1.000. | Table matching compares a collection of cells. Moving a value to a different column preserves that collection. [Fixture, line 24][f02] · [Table comparison, lines 239–251][cmp] |
| **F01 sign.** Reversing a reported energy gap from −0.2 to +0.2 eV. | Paragraph similarity 1.000. Reversing the leading sign in the Hamiltonian also passes at 0.982. | Punctuation and signs can disappear from the text comparison. The numeric check strips signs, searches the whole document and skips display equations. [Number comparison, lines 407–448][cmp] |
| **F01 omission.** Delete equation 2 from the reference while leaving the complete alternate intact. | 18 agreements, zero extras and zero disagreements. | Extras require at least four words. Every display equation is represented as one token at this step. [Unit splitting and extras, lines 154–159 and 530–541][cmp] |

The reverse error occurs too. Comparing F02 with itself flags eight numerical differences in its scientific-notation table. The local and document-wide parsers tokenize exponents differently. With four synthetic engines split two against two, the largest group is labeled a majority. With three engines, one engine agreeing separately with both others can yield unanimity even when those two differ. [Number parsing and verdict selection, lines 407–425 and 586–610][cmp]

**Proposed acceptance check.** Flag each of the four cases above and pass the identical-input control. Bind numbers and units to their local expression, row and column. A tie should remain a tie. A recorded numeric conflict should always be visible.

**Maintained Linux result.** The real D4 passage now records disagreement. The ordered reader exposes it alongside agreements. Position-sensitive table checks, signed quantities, missing formulas, ties and the identical-input controls have regression coverage. Replay measurements (private evidence not distributed)

### 4. Delivered Markdown loses its figures

**Observed across all eight benchmark papers.** All 68 embedded MinerU image links point into `images/`. Zero resolve from the delivered Markdown. All 68 files exist under the corresponding `<stem>_assets/` directory. The collector moves the images but copies the Markdown and sidecar paths verbatim. The whole-document validation removes image links before compilation. [Collector, lines 160–174][cli] · [Fixture example, line 11][f05] · [Document validation, line 201][rt]

**Proposed acceptance check.** Open the delivered Markdown from its actual destination. Verify every local figure reference, including figures in alternative engine copies and image references in the sidecar.

**Maintained Linux result.** MinerU now publishes consistent Markdown and block image paths, and the registry runner adjusts figure URLs in primary and alternative copies. The four-engine trial checks each delivered image from its actual location. [Engine test and evidence](docs/LINUX_CPU_TEST.md)

### 5. A successful command can yield no usable extraction or no completed validation

**Reproduced on Linux.** Direct Quick extraction returned exit code zero and `1/1 succeeded` for the image-only F01 fixture, producing a zero-byte Markdown file. The native F02 table fixture produced 1,119 bytes with the same interpreter. The archived Windows benchmark likewise records Quick success for D1 (zero bytes) and D2 (only line breaks). Empty alternatives may be excluded by the comparator, but an empty reference is exempt from that filter. [Quick path and success handling, lines 193–202 and 340–379][cli] · [Empty-reference handling, lines 499–506][cmp] · [Archived results, lines 13–25 and 43–55][benchreport]

**Reproduced without a TeX renderer.** The formula checker printed six `ok` lines, zero flagged and `tex=False`. Every similarity and compilation result was null. The element check takes formulas from the original sidecar, so even a successful render would not verify a later edit to delivered Markdown. The document-level command can also exit zero after a compilation failure. [Element and document checks, lines 145–182 and 245–263][rt]

**Proposed acceptance check.** Preserve distinct outcomes for usable output, empty output, failed extraction, missing checker and completed check. Show the actual producing engine and which artifact was validated.

For the missing-renderer case, compare a formula with the source PDF and approve it. Verify that the formula appears in the reviewed Markdown and that reopening the review shows both the human approval and the unavailable automated check.

**Maintained Linux result.** The validation CLI now records unavailable, failed and completed checks separately. The reader can attach a formula check to the same source PDF and delivered Markdown, and can record human approval independently. [Validation guide](docs/ROUNDTRIP.md)

## Other findings that affect maintenance

| Area | Finding and consequence |
|---|---|
| Engine selection and flags | A sole `mineru` selection bypasses the registered command and interpreter. With multiple engines, the outer CLI does not propagate settings such as `--lang`, `--raw`, `--retries` or `--no-blocks` to its MinerU child. Conversely, `--quick` overrides an explicit engine list. Identical flags can therefore produce different artifacts depending on the entry path. [CLI, lines 317–359][cli] · [MinerU registry command][registry] |
| Runtime discovery and recovery | On Linux, launching the environment’s Python without activation can make discovery look under `env/bin/bin/mineru`. PATH is checked first and may identify another environment. A missing executable bypasses retry, fallback and the normal audit. The normal CLI has no overall engine timeout. The benchmark timeout stops the direct child and a controlled child process survived it. [CLI, lines 68–80, 148–152 and 337–370][cli] · [Runner, lines 190–218][runner] |
| Installation and reproducibility | The base environment leaves the engine versions open and does not install the separate Docling or Marker environments. PowerShell tries an update with `--prune` after any create failure and prints completion without checking the final native verification status. The self-test checks installed metadata and executable discovery. Marker’s server path is tested for existence but never delivered by the stock adapter. [Environment][env] · [Setup, lines 7–18][setup] · [Self-test, lines 90–129][cli] · [Registry][registry] |
| Quick mode assumptions | The manual describes a text-only extraction. The wrapper delegates to library defaults. The installed Windows PyMuPDF4LLM 1.28.2 attempts to enable layout on import and its layout route defaults to OCR enabled. Which features actually run depends on the environment. This matters if Quick is used as independent evidence of what was in the text layer. [Wrapper, line 198][cli] · Archived dependency, lines 50–81 and 209–242 (private evidence not distributed) |
| Benchmark reuse and identity | The harness treats an existing flat Markdown file as success, including after a failed forced rerun. It can reuse prior comparisons and overwrite the combined summary with a selected subset. It misses the stock Marker's nested output path. D7’s manifest DOI ends in `ac0eb5`, while the archived paper prints `ac0e67`. [Benchmark, lines 97–137][bench] · [Registry][registry] · [Manifest, line 59][manifest] · D7 source, page 2 (private evidence not distributed) |
| Scientific test coverage | Appending invented prose, an equation and a table to F02 left every enforced score perfect. Removing F05’s only figure still passed its floors. The cell scorer treated `4 mW` and `4 MW` as equal. D7 also illustrates the limits of document-wide recall. Three authors missing from MinerU’s title block remain present in its ORCID section. [Scorer, lines 116–127 and 149–207][score] · [Enforced metrics, lines 28–43][floors] · D7 extraction, lines 27 and 172–174 (private evidence not distributed) |
| Review and documentation | Of 360 spots classified as disagreement, majority, extra or reference-only, 190 lack coordinates for a page crop. The installed skill tells the reader to trust agreement and estimates elapsed time as the slowest engine. The runner is sequential. The manual lists Docling as selectable and later describes it as outside the product. These passages can mislead future agents. [Skill, lines 49–65][skill] · [Manual, lines 70–87 and 302–306][manual] · [Review code][review] |
| Optional TeX processing | Element validation feeds extracted LaTeX to a local compiler with inherited process permissions and no subprocess timeout. If validation is part of the maintained product, its execution limits and input isolation deserve an explicit decision. [Renderer, lines 58–71][rt] |
| Archived ensemble | Reconciliation result files are reapplied by block ID on rerun, including without the `--llm-merge` flag. The manifest keys papers by stem, and non-uncertain decisions substitute supplied text with high confidence. Its old saved state would be unsafe evidence for another document with the same stem. The confirmed product decision removes any need to revive this code for delivering a primary Markdown. [Ensemble, lines 174–182 and 230–247][ensemble] · [Results application, lines 79–97][reconcile] |

## What the evidence supports

- **Recovery.** The Linux project directory started empty. The Windows D: volume was mounted read-only. Its Git tree had 114 tracked files, no tracked changes and one visible untracked `.project-class` marker. All 114 files matched their SHA-256 entries in the 12 November backup manifest. Ignored local material includes the private audits and actual outputs. A Git checkout by itself would leave much of the evidence behind. [Recovered repository][root] · Backup manifest (private evidence not distributed)
- **Portable baseline.** In a temporary Python 3.13.18 environment using cached packages, 98 of 102 tests passed. Four skipped checks cover live MinerU extraction, private conformance rules, the TeX element render and the Pandoc/XeLaTeX document render. Pyflakes reported no findings across `pipeline`, `tools`, `tests`, `docs`, `scripts` and `bench`. All seven raw fixture outputs replayed to their saved cleaned Markdown, and all 14 saved raw/clean score records reproduced. [CI definition][ci] · [Fixture results][fxreport]
- **Known-content quality.** On the old-font accent fixture, cleanup recovered 18 of 19 accented words, up from 1 of 19 in raw Markdown. F02’s tables meet the cell and shape checks. F01’s formula exact-match score is 12/23 (52.17%). Digital and scanned readings agree even where both lose a ket and a matrix component. F04’s dense Greek table scores 38.96% on cells and zero on shape. These figures describe the archived Windows run and its scorer. [Fixture results][fxreport]
- **Eight real papers.** The stored comparisons contain 861 spots. The labels break down into 362 agreements, 203 majority verdicts, 50 disagreements, 59 extras, 48 reference-only and 139 unchecked. All 139 display-equation spots were unchecked. Quick and Docling have display-formula comparison disabled, leaving MinerU as the only participant there. The archive provides engine readings and review pages. An independently labeled accuracy rate for these papers is still missing. [Benchmark summary][benchreport] · [Review-label status][benchreadme]
- **Runtime boundary of the initial review.** The host’s default registry resolved no available engines. The two Quick runs above used cached Linux PyMuPDF4LLM 2.2. The Windows fixture run used PyMuPDF4LLM 1.28.2 and MinerU 3.4.5. The subsequent Linux trials exercised all four engines, including a working alternative to the stock Marker launcher. [Linux engine trials](ENGINE_TRIALS.md)

## Decisions to take in order

| Order | Decision | Status |
|---|---|---|
| 1 | What should the reader receive when tools disagree? | **Confirmed.** The reviewer compares Markdown with the PDF and approves sections normally defined by headings. Individual equations, tables and figures can be retried within a section. Approved readings and reviewer-written figure descriptions go into one reviewed Markdown. Original engine outputs remain available. [Workflow design](REVIEW_WORKFLOW.md) |
| 2 | Which engine normally supplies the primary, and can a caller select a different one for a run? | **Confirmed.** MinerU is the default primary. The caller can select another primary for a run. |
| 3 | When should accessory engines run, and what happens when the chosen primary fails or returns empty? | **Confirmed.** A section flag requests another engine’s reading. If the primary fails or returns empty Markdown for the document, try one suitable alternative on the whole PDF. Identify the successful engine and open its sections for review. If both attempts fail or return empty Markdown, show both outcomes and wait for the reviewer. |
| 4 | What belongs to one input and one run, including raw output, Markdown, figures, block coordinates, alternatives and audit? | **Confirmed for document identity, reruns and batch access.** Byte-identical PDFs share one history across filenames and folders. Each extraction starts a separate draft and preserves previously reviewed Markdown. Unattended callers can use that run’s draft labeled **unreviewed** and any available page coordinates immediately. Compatibility of output paths and file formats with existing callers still needs verification. |
| 5 | Which changes to the text are safe, and what can the UI claim has been checked? | **Confirmed for cleanup and unavailable formula checks.** Edits that could change scientific meaning require reviewer approval. A reviewer can approve a formula against the PDF when its automated check is unavailable. The form records and displays both outcomes independently. [Workflow design](REVIEW_WORKFLOW.md) |
| 6 | Which environments must be supported and which real-engine tests will qualify a release? | **Confirmed.** Linux is the sole target for the first maintained release. Each release must exercise MinerU, Quick, Docling and Marker through PDFEXTRACTOR on CPU against the five trial PDFs and check the delivered Markdown, figures and reported failures. [Release test and trial results](ENGINE_TRIALS.md#required-linux-cpu-release-test) |

My proposed repair order after those decisions is to protect document identity and preserve raw evidence first, correct cleanup and figure delivery second, and then repair comparison and validation against the archived examples.

[root]: <.>
[cli]: <pipeline/extract.py>
[runner]: <tools/engines.py>
[registry]: <engines.toml>
[env]: <pipeline/environment.yml>
[setup]: <pipeline/setup.ps1>
[post]: <tools/postprocess.py>
[latex]: <tools/latexnorm.py>
[cmp]: <tools/compare.py>
[rt]: <tools/roundtrip.py>
[review]: <bench/review.py>
[score]: <tools/score.py>
[bench]: <bench/run.py>
[manifest]: <bench/manifest.toml>
[benchreport]: <bench/report.json>
[benchreadme]: <bench/README.md>
[ci]: <.github/workflows/tests.yml>
[fxreport]: <tests/fixtures/report.json>
[floors]: <tests/test_fixtures.py>
[f02]: <tests/fixtures/golden/F02_tables.md>
[f05]: <tests/fixtures/golden/F05_furniture_twocol.md>
[skill]: <SKILL.md>
[manual]: <docs/USER_MANUAL.md>
[ensemble]: <docs/experiments/ensemble/ensemble.py>
[reconcile]: <docs/experiments/ensemble/reconcile.py>
