# Full-review corrections

The 7 December 2026 review contained 102 items. Each was independently checked
before implementation. This record distinguishes repairs from qualified claims
and intentional behavior. These corrections were included in the 0.11.0 release;
the historical fixture floors and generated truth were not weakened.

This records the first correction pass. The subsequent review found remaining
variants; [second-pass corrections](SECOND_REVIEW_CORRECTIONS.md) supersede the
behavior and coverage claims below where noted.

Validation: 538 Python tests ran successfully with 3 expected optional skips;
37 Chromium tests passed; seven fresh MinerU fixture extractions preserved the
stored readings and floors; all 20 CPU release cases passed, including the
expected empty Quick scan. Real isolated TeX/Pandoc checks, pyflakes across all
Python directories, and the strict HTML/PDF manual build passed. All four private
archive cases (eight labels) also replayed successfully; their annotations still
require human approval.
[Controlled-input measurements](validation/2026-12-08-review-fixes.json)

## Extraction, registry and delivery

| Item | Result |
|---|---|
| A01 | Release recipe supplies `--keep-raw` only to MinerU. |
| A02 | Corrupt images and malformed truth become per-case checker errors. |
| A03 | Empty/comment-only output cannot become a successful primary draft. |
| A04 | Engine-local decoding, filesystem and comparison failures preserve earlier successes. |
| A05 | Finite `--timeout` defaults to 3600 seconds per attempt and terminates its process group. |
| A06 | Explicit CLI argument errors consistently exit 1. |
| A07 | Placeholder substitution is single-pass, preserving braces in filenames. |
| A08 | Registry keys are safe and unique; artifacts must stay in the engine directory. Commands remain trusted configuration. |
| A09 | Registry schema/type errors produce useful diagnostics. |
| A10 | Relative `XDG_CONFIG_HOME` is ignored. |
| A11 | Book/registry incompatibilities are collected before creating outputs. |
| A12 | Negative retry counts fail before extraction. |
| A13 | Direct selftest checks the matching interpreter/executable pair. |
| A14 | Audit logs quote actual arguments and distinguish launcher from registered metadata. Metadata probes are bounded and nonfatal. |
| A15 | Failure summaries identify source and permanent run paths. |
| A16 | Recursive discovery excludes recognized derived run trees. |
| A17 | Packaged Marker launcher starts and cleans up owned local services; availability checks executable presence. A universal stock-adapter failure was not established. |
| A18 | Tested MinerU 3.4.5 CPU dependencies and `six` are pinned. |
| A19 | Registered adapter supports language, retries and omitted blocks through its configured command. |
| A20 | Intentional: ambiguous filename shortcuts retire while successful permanent runs remain available; user-file conflicts are separate failures. |
| A21 | Intentional: latest shortcut may cover a selected interval; coverage is documented through `page_ranges`. |
| A22 | Primary coordinates come from the primary engine's sidecar. |
| A23 | Release checker intentionally measures table reading positions; extra caption rows are positional differences. The fixture scorer separately matches tables one-to-one. |
| A24 | Regressions cover the repaired boundaries; engine/CLI test temporary directories use cleanup. |

Primary coverage: [engine tests](../tests/test_engines.py),
[CLI tests](../tests/test_extract_engines.py), [delivery tests](../tests/test_figure_delivery.py),
[release records](../tests/test_release_records.py).

## Books and crop evidence

| Item | Result |
|---|---|
| B01 | Producer and reader use LF coordinates consistently; control separators cannot shift proposal locations. CRLF source bytes survive. |
| B02 | Effective relevant environment and configuration files, including default MinerU JSON, affect reuse identity. Configured environment values are hashed in all saved definitions. |
| B03 | Fallback evidence retains its actual producer; a later resume retries the primary engine. |
| B04 | Intentional: an actual missing Markdown image is a delivery failure. Literal code examples already remain literal. |
| B05 | Part-local evidence cannot be reassigned to another part's body occurrence. Uncertain furniture remains a proposal. |
| B06 | Native raw evidence is retained per part; toggling shortcut-only `--keep-raw` does not invalidate it. |
| B07 | Cropped native text excludes outside text visible to unbounded consumers. Full Docling conversion was tested; original-crop contamination in its final Markdown was not established. |
| B08 | Retry eligibility follows the actual derived input; rasterized rotated crops cannot consume a text-only Quick attempt. |
| B09 | Region helper rejects invalid page/box locations before writing. Public request validation already rejected them. |
| B10 | Published cleanup evidence has its assembled source shortcut available. |
| B11 | Book, artifact and crop regressions cover the repaired cases. |

Coverage: [book cleanup](../tests/test_book_cleanup.py), [book extraction](../tests/test_book_extract.py),
[runtime identity](../tests/test_book_runtime.py), [verified reader](../tests/test_review_verified.py).

## Scientific text, comparison and scoring

| Item | Result |
|---|---|
| C01 | Markdown escapes cannot bypass ambiguous accent checks or compose across word boundaries. |
| C02 | Ambiguous possessives, primes and numeric contexts retain the original reading with proposals. |
| C03 | High similarity cannot hide changed words or missing sentences; competing report readings remain visible. |
| C04 | Explicit negation markers and OCR apostrophes are recognized. No general antonym/morphology guarantee is claimed. |
| C05 | Moved changed alternatives are retained rather than suppressed by fuzzy presence elsewhere. |
| C06 | Meaningful short unmatched sentences/headings remain visible. |
| C07 | Bare powers of ten remain distinct from ordinary subtraction. |
| C08 | Table superscript/subscript roles survive parsing, including noisy empty groups without a crash. |
| C09 | Text-mode unit spacing and explicit digit separators retain meaning. |
| C10 | Text-only furniture matches become proposals, protecting colliding body content. |
| C11 | Currency handling preserves genuine numeric math and surrounding prose boundaries. |
| C12 | Table-only output does not vote on unrelated prose. |
| C13 | Malformed spans are diagnosed locally; total expanded table size is bounded at 10,000 cells. |
| C14 | Code spans cannot cross blank paragraphs; valid intraword and single-newline code remains supported. |
| C15 | Formula counts describe applied changes; preserved controls are proposals. |
| C16 | Backslash/newline tokenization preserves semantics. Equivalent single-token script braces were not treated as a defect. |
| C17 | Cell scoring preserves SI case and separated digits; heading matching respects word boundaries; furniture checks include headings/tables. |
| C18 | Numbered displays stop at their closing delimiter in comparison and reader. Original engine text stays literal; synthetic tag normalization is internal. |
| C19 | Shared image inventory handles nested labels, escaped ticks, references, picture/srcset markup and actual `src` attributes. Shared ordinary link definitions stay literal. |
| C20 | Escaped currency does not create phantom inline formulas; visible prose cleanup preserves literal addresses. |

Coverage: [cleanup regressions](../tests/test_text_review_regressions.py),
[comparison/scoring regressions](../tests/test_comparison_review_regressions.py),
[independent-review regressions](../tests/test_final_review_regressions.py).

## Reader decisions and exports

| Item | Result |
|---|---|
| D01 | Primary engine order is preserved; uncertain geometry cannot silently reorder text. |
| D02 | Export inventories each included excerpt using current Markdown syntax and packages its referenced assets. |
| D03 | Merging omitted and included excerpts preserves the included reading and requires an explicit decision. |
| D04 | Merging retains unresolved flags, numeric decisions and reasons. |
| D05 | Retry errors finalize visibly; abandoned pending work recovers as interrupted after restart. |
| D06 | Cross-site reads are rejected and resources use same-origin policy. Loopback service is not per-user authentication. |
| D07 | Native line labels must uniquely match an actual printed source row inside the crop, including rows encoded as several aligned PDF line pieces. |
| D08 | Revision, merge, retry, HTTP and ZIP regressions cover these behaviors, including edits that change an excerpt's syntax. |

Coverage: [verified reader tests](../tests/test_review_verified.py),
[reader state](../tests/test_review_reader.py), [private replay](../tests/test_private_regressions.py).

## Compilers and browser

| Item | Result |
|---|---|
| E01 | Compiler output, address space, CPU and file sizes are bounded; aggregate job size is monitored. Polling can allow transient overshoot and is not a hard filesystem quota. |
| E02 | Generated document page numbers cannot earn recall credit for dropped measurements. |
| E03 | Finite render settings are validated before writes; native element failures retain per-item diagnostics. |
| E04 | Bundled library licences were already present; README/NOTICE now point to them. |
| E05 | Shared image inventory strips reference/HTML images for the text round trip. Raw TeX remains supported inside isolation. |
| E06 | Exact mount boundary is documented: public runtime is readable, host home/config is absent. No private-file escape was demonstrated. |
| E07 | DOMPurify 3.5.0 has no established applicable advisory in this configuration; no unsupported emergency upgrade claim was adopted. |
| E08 | Browser adversarial payload and resource checks plus locked-vendor rebuild verification were added. |
| E09 | Saved undo accepts the physical KeyZ shortcut on non-Latin layouts. |
| E10 | Round-trip guidance describes unique canonical matching and delivered sidecar filenames accurately. |

Coverage: [isolated worker](../tests/test_isolated_worker.py), [real compiler tests](../tests/test_roundtrip.py),
[browser suite](../review_ui/test/reader.test.cjs).

## Tooling and project guidance

| Item | Result |
|---|---|
| F01 | Reference-choice tests isolate registry configuration from the user's environment. |
| F02 | CI includes real TeX/Pandoc/bubblewrap validation. |
| F03 | Conformance accepts only the explicit Linux-only matrix waiver; additional failures fail the test. |
| F04 | Watch validates API/state shapes, preserves same-week history and atomically publishes state. |
| F05 | Benchmark paths expand `~`, correcting the earlier portable-example regression. |
| F06 | Default benchmark reports stay in outputs; tracked report is labeled historical. |
| F07 | Fixture check covers derived scan truth without creating directories. |
| F08 | Producer and rescoring provenance are separate; partial updates preserve untouched attribution. |
| F09 | Tests pin raw-to-delivered consistency, report values and README score table. |
| F10 | CLI inventory checks owning documentation sections rather than unrelated flag mentions. |
| F11 | Strict manual build fails on missing glyphs and reports conversion errors clearly; current title is used. |
| F12 | Combined benchmark pages use local/system fonts, removing external font requests. |
| F13 | Windows scheduler is labeled historical; Linux scheduling remains an external cron/systemd choice. |
| F14 | CI lint includes bench, read-only permissions and job deadlines. Linux support remains intentional. |
| F15 | Release image paths must resolve within the run. |
| F16 | Known low/zero metric floors and empty-truth conventions remain; missing/extra and structural diagnostics supplement them. No floor was lowered. |
| F17 | Real lock contention and optional installed-skill consistency are checked. Existing provenance/undo tests were retained without internal-key-only assertions. |
| G01 | Tested MinerU major and dependencies are pinned. |
| G02 | The corrections were subsequently included in 0.11.0. Annotated release tags are maintained in the public repository. |
| G03 | Documentation guard scope is stated accurately. |
| G04 | Current manual describes optional engines, maintained Linux workflow and current files; dated records are labeled. |
| G05 | Portable launcher setup, interpreter examples, model acquisition and packaged services replace unpublished handoff assumptions. |
| G06 | Dependency and bundled-reader licence scope/pointers are clearer; no blanket licence-combination conclusion is claimed. |
| G07 | Installed skill comparison is conditional on that optional local copy existing. |
| G08 | Stale check counts and unsupported competitor claims were removed. |
| G09 | Optional repository templates/topics and additional OS support are not correctness requirements. Historical private baseline hashes are labeled. |
| G10 | Retained review/design records are labeled historical; current product naming is consistent. |
| G11 | No correction needed: README already credits Claude and Codex/GPT as requested. AI is not added as a copyright or citation author. |
| G12 | Current claims and section numbering were corrected; accurate historical changelog facts remain. |

Additional independent review reproduced eight material edge cases, each added
to the regression suite before correction: numeric math/currency boundaries,
empty table scripts, edited excerpt figure gating, credential-safe identities,
composite/reference image relocation, literal numbered equations, LF proposal
coordinates and failed later engine filesystem operations.
