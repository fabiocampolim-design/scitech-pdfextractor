# Linux engine trials for scientific PDFs

Historical private-development snapshot: 1 December 2026 · recovered version
0.10.0, commit `ec81ee0`. Commit IDs in this record refer to that private
history, rather than the public release history.

All four engines ran locally on the same five inputs. These comprised a native formula page, its image-only copy, a page with three tables, a two-column page with a figure, and a controlled plot. Marker required a different launch command. Quick returned an empty result on the scan. The evidence bundle contains the five input PDFs, expected content, delivered Markdown, available figures, per-engine measurements, and the three specialist trials. [Download trial evidence](ENGINE_TRIAL_EVIDENCE.zip)

The maintained Linux checkout now has a second set of runs through the repaired CLI. The archived observations below provide the baseline. [Maintained test results](docs/LINUX_CPU_TEST.md)

## Required Linux CPU release test

For each release, run all four engines through PDFEXTRACTOR’s normal entry point on each of the five PDFs in the evidence bundle. Record a result for each of the 20 engine and PDF combinations. Attribute any fallback output to the engine that produced it and retain the outcome of the requested engine.

Check the delivered Markdown against the known content. Inspect equation signs and matrix rows, table cells under their headers, and section order on the two-column page. Open figure links from the delivered Markdown and check the figure and caption against the source. Record which checks each engine supports and any differences observed.

If Quick returns empty Markdown on the image-only PDF, PDFEXTRACTOR must report an empty extraction for Quick. If Marker exits successfully without writing Markdown on a native PDF, the release test fails. Verify that PDFEXTRACTOR’s configured Marker adapter produces its own readable output. The trials below used a separate launcher for Marker and reproduced Quick’s false success, so the archived version does not meet this requirement.

## What to try when a section fails

The native equation fixture gives a concrete reason to keep Marker as a reviewer’s second reader. MinerU preserved four of six display equations exactly. Marker preserved all six once the printed equation numbers were separated from the expressions. For tables, the best reading depended on the table structure. For plots, recovering the image, transcribing the legend and recovering a numeric series are three different outcomes.

### Tables

F02 contains a two-column notation table, a table of signed numbers in scientific notation, and a two-level header with merged cells. The known answers contain 12, 16 and 16 cell positions respectively. A merged heading is expanded across its occupied positions for this check.

| Engine | Notation | Signed numeric data | Merged headers |
|---|---|---|---|
| MinerU 3.4.5 | All 12 positions | All 16 | All 16, with explicit HTML spans |
| Quick / PyMuPDF4LLM 1.28.2 | All 12 | All 16 | 10/16. Split “Sample” and “Unit” across cells. |
| Docling 2.120.1 | 2/12. Collapsed five body rows into one. | All 16 | All 16 in the expanded grid |
| Marker 2.0.0 | All 12 after separating an extra caption row | All 16 | Fused the minimum and maximum columns, including their values |

The archived fixture scorer reads HTML tables only. It gave Quick, Docling and Marker zero detected tables even though all three delivered Markdown pipe tables. The counts above use the delivered grid and source truth. For Marker, the notation-row adjustment is explicit. Passing these small fixtures establishes neither a general ranking nor the validity of an unseen table. [Source tables and truth](<tests/fixtures/truth/F02_tables.json>)

### Equations and plots

F01 has six display and seventeen inline reference formulas. In native-text extraction, MinerU matched 12/23 exactly under the archived canonicalizer, including 4/6 displays. Its second display lost ket delimiters and a matrix component. Marker emitted six displays and no delimited inline expressions. Its raw score was 0/23 because the printed equation numbers were included in its LaTeX. Removing only the trailing number yielded 6/6 exact display matches. Docling’s registered configuration disables formula enrichment and produced six undecoded placeholders. Quick returned ordinary text with no delimited display expressions. [Source formulas and truth](<tests/fixtures/truth/F01_formulas.json>)

The raster copy of the same page exposed different behavior. MinerU took 63 s and again matched 12/23 overall and 4/6 displays. Marker took 334 s, emitted all six display and seventeen inline expressions, and matched 10/23 under the raw scoring rule. All six display bodies matched after printed-number removal. Docling took 59 s and recovered prose and some inline symbols as text, with six undecoded displays. Quick delivered an empty file. Native-page speed and output are poor predictors for a scan.

The two-column F05 page also exercises section review. Docling retained the three headings but placed section 3 before sections 1 and 2. Marker retained the figure but separated its crop from its caption. A form that displays only low-scoring text differences could miss both defects.

The plot trial uses a known vector PDF with two five-point series, different markers, a legend and signed current values. Both curves cross at 2 s and 0 mA. The caption does not disclose the series values. MinerU saved a readable 1123 × 606 chart crop and its original caption. The wrapper wrote an incorrect relative image link. Docling embedded a readable 803 × 430 PNG and the original caption. Marker saved a readable, correctly linked 1178 × 632 JPEG, but omitted the caption from its Markdown. Quick retained the axis labels, ticks, legend text and caption, losing the association between each curve and its values. None of the four produced the series values or described the crossing in text.

### What it took to run the adapters

- **MinerU.** Ran the recovered wrapper and `pipeline` backend on CPU using the archived model snapshot and an isolated Linux environment. The initial parse exposed a missing `six` dependency. With `six` 1.17.0 supplied, F02 took 52 s and native F01 took 61 s. Their results reproduced the archived quality measurements. [Trial outputs](ENGINE_TRIAL_EVIDENCE.zip)
- **Quick.** Ran version 1.28.2 through the recovered registry on all seven fixtures and the plot. The scan returned a zero-byte Markdown file with exit status zero. The secondary probe with PyMuPDF4LLM 2.2 also returned an empty scan. [Version-matched outputs](ENGINE_TRIAL_EVIDENCE.zip)
- **Docling.** Ran the registered CPU pipeline with accurate tables, formula enrichment off, matching Docling model weights and the historical release. Native F02 took 30 s and F01 took 27 s. [Trial outputs](ENGINE_TRIAL_EVIDENCE.zip)
- **Marker.** The stock registry command imports the `convert_single` module. After supplying a missing `six` import, that command exited zero without creating Markdown. Genuine conversions used the installed `marker_single` entry point and a local CPU llama.cpp service with the fast-mode weights. F02 took 46 s and native F01 took 54 s after service warmup. The workaround was confined to the trial. [Trial outputs](ENGINE_TRIAL_EVIDENCE.zip)

The host has 15 GiB RAM and a 4 GiB GTX 1050 Ti. The heavy runs used CPU and took turns. These are small, local smoke tests with different startup costs. Timing them does not establish comparative throughput. Reusable trial environments and weights remain under [the local trial directory](ENGINE_TRIAL_EVIDENCE.zip), approximately 8.6 GiB at verification, excluding shared download caches.

## Additional tools from the web search

| Candidate | Why it fits a flagged section | Evidence |
|---|---|---|
| Camelot | Route a native table crop to its whitespace or ruled-line parser. On F02, Stream recovered the complete notation grid from the indicated region. It preserved all signed numeric rows in the next table, with an extra caption row. On the whole page, Lattice found the ruled table and preserved both sample data rows. The tested modes needed different settings for different tables. | Local trial with 2.2.0. [Crop outputs](ENGINE_TRIAL_EVIDENCE.zip) · [Camelot parser documentation](https://github.com/camelot-dev/camelot/blob/master/docs/user/how-it-works.rst) |
| PaddleOCR-VL-1.6 | Candidate for tables and equations, with a separate chart-recognition mode to investigate. OmniDocBench v1.6_full reports formula CDM 97.53 and table TEDS 94.76. Those metrics measure rendered formulas and table structure/content on that benchmark. They do not measure numeric plot fidelity on this host. | Research candidate. [Benchmark and metric definitions](https://github.com/opendatalab/OmniDocBench#end-to-end-evaluation) · [Model card](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6) |
| pix2tex / RapidLaTeXOCR | RapidLaTeXOCR 0.0.9 matched 4/6 display expressions exactly from source crops in 0.52–1.36 s per crop after model loading. On the troublesome second expression it recovered the ket delimiters and still missed the second matrix row. Useful as a fast retry whose result needs inspection. | Local ONNX CPU trial. [Crop results](ENGINE_TRIAL_EVIDENCE.zip) · [Original project](https://lukas-blecher.github.io/LaTeX-OCR/) · [ONNX implementation](https://github.com/RapidAI/RapidLaTeXOCR) |
| DePlot | On the two-channel crop, recovered both series labels, all five time coordinates and the crossing. Six of ten current values matched after decimal parsing. For channel A at 0 s it returned `02` for −2 mA. For channel B it returned `02.1` for +2 mA. A plausible-looking table still needs visual approval. | Local CPU trial, 57 s including model loading. [Original output](ENGINE_TRIAL_EVIDENCE.zip) · [Research paper](https://aclanthology.org/2023.findings-acl.660/) · [Google model card](https://huggingface.co/google/deplot) |
| WebPlotDigitizer | A reviewer can calibrate axes, select a curve or points and export values as CSV. Suitable when a graph needs defensible point estimates. For a schematic or photograph, the source crop and reviewer’s description are often the useful deliverables. | Documented manual or assisted digitization. [Axes, calibration and extraction](https://automeris.io/docs/digitize/) |

No reviewed alternative has been added to the production registry. Engine order by content type belongs in the [review workflow](REVIEW_WORKFLOW.md) after testing a representative set of the owner’s papers.
