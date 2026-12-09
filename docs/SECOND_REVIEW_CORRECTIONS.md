# Second-review corrections

The second independent review of 8 December 2026 checked the 0.11.0 tree.
These follow-up changes address the confirmed residual defects and their
neighboring input classes. Existing approved readings and raw engine evidence
remain independent. This record supersedes conflicting claims in the
[first correction record](REVIEW_CORRECTIONS.md).

## Extraction and books

| Review items | Result |
|---|---|
| A-N01, A-N02, A-N07; A-05 | Nested adapters inherit the selected per-attempt timeout. Each attempt owns its process session. Timeout, Ctrl+C, SIGTERM and SIGHUP clean up discoverable descendants and persist interruption. Detached-session workers are tested. |
| A-N03–A-N05; A-17 | Marker bypasses proxies for local health checks, verifies listener ownership before accepting health or sending extraction work, and cleans up on protocol errors and hangups. Availability checks packaged launchers and installed entry points. |
| A-N06 | Failure delivering one successful engine's draft preserves its evidence and tries the next successful reading. |
| A-02 | Oversized JSON and heading integers become per-case release-check errors; deeply nested and repeated formula normalization runs in bounded passes. |
| A-N08, F-N01, F-N02 | Registry precedence tests isolate inherited overrides. Unix-socket tests use short temporary paths. |
| B-N01; B-07 | Native crop redaction preserves every intersecting glyph. Tests check all four edges, source-crop pixels, CropBox offsets and Form XObjects. Unseparable overlapping boxes use an explicitly recorded raster input and OCR-capable engine. |
| B-N02; B-02 | Relative MinerU configuration resolves against the effective home directory. Configured values, recognized runtime/provider/proxy settings and extra registry `identity_environment` names affect hashed reuse identity. Launcher PyMuPDF identity also affects crop reuse. |
| B-N03; B-04 | Independently verified blank source pages receive explicit `verified_blank_source` checkpoints. They are not claimed as engine extractions. A wholly empty selection or placeholder-only whole reading cannot publish success. Missing contained images and placeholders retain their reading with persisted warnings; escaping paths and nonregular files still fail. |
| B-N05 | Mixed fallback or incomplete alternatives are identified in the run summary and retain part evidence. |
| B-N04, C-N04; B-01, B-05 | Furniture cleanup is proposal-only. LF-coordinate and occurrence tests check proposal placement and preservation of body text; automatic furniture-removal and control-repair counters remain zero. Documentation now says so. |

## Text and reader decisions

| Review items | Result |
|---|---|
| C-02 | Spacing acute/grave composition requires independent OT1 evidence and a suitable word context. Elisions, contractions, names, primes, quotes, escaped emphasis and escaped grave retain their engine reading with proposals. Isolated symbols and uppercase scientific bases also retain nonacute marks, such as `mean ¯E` and `operator ˆH`. Those classes are tested both with and without OT1 evidence. |
| C-N01 | Scientific case distinctions such as `meV`/`MeV`, `Co`/`CO` and sample identifiers cannot become agreement. |
| C-N02 | Harmless ligatures, supported HTML/entities, micro signs, range dashes and equivalent inequality spelling are normalized internally. Mathematical text and distinct scientific symbols remain distinct. |
| C-09, C-11, C-16 | Unit spacing remains significant. Currency does not swallow adjacent prose. Script braces remain when removing them could change TeX token binding. |
| C-N03 | Escaped punctuation in Markdown image destinations resolves to the actual file. Code and mathematical image-like syntax stay literal. |
| C-18–C-20 | Leading norm/absolute-value prose requires a real table shape before table parsing. Double-backtick quotation marks cannot hide later images. Currency-aware inline scanning is shared by cleanup and comparison. |
| C-N05 | The fixture specification's accent derivation now recognizes `\~a`; regenerated truth measures `Educação` correctly. No truth file was edited by hand and no floor was lowered. |
| D-N01, D-N05; D-07 | Private line labels require one horizontally adjacent printed row and a covering prose location. Separate columns and unlocated items cannot prove an `ok` label. |
| D-N02 | A merge containing primary text clears the optional-extra flag while retaining unresolved decisions. The joined primary cannot be omitted through the extra-reading control. |
| D-N03; D-05 | Ordinary engine exceptions finish retries. Recovery checks kernel ownership of `retry.lock`, avoiding PID reuse errors. |
| D-N04, E-N07 | Reviewed GET downloads return bytes without creating export files. Same-site requests from another origin are rejected; cross-site navigation is allowed only to the root document, with API and source requests still protected. |
| D-02 residue | Local reference-style images are resolved using whole-reading definitions and packaged for reviewed downloads, retaining URL query strings and fragments. Retry candidates can also use their own definitions. |
| E-N02 | Ctrl+Z follows the labelled Latin key; physical-key fallback applies only to non-ASCII characters. QWERTZ, AZERTY, Dvorak and Russian event pairs are tested; editor undo remains native. |

## Worker, tests and documentation

| Review items | Result |
|---|---|
| E-N01 | Compiler jobs are removed on success, failure, limit errors and handled termination signals. Only the current formula PDF remains until measurement. Auto-created work roots are deleted. |
| E-N03–E-N06 | A namespace-local process ceiling respects the inherited hard limit. File-size and pipe signals reset before exec. Budget-scan failures are flagged worker failures, and timeout reports contain the selected command rather than the launcher source. |
| E-02 | Title pages also suppress automatic page numbers. Generated equation/caption counters, source furniture and explicit raw-TeX numbering can still affect whole-document token counts; the documentation states this limitation. |
| F-N03 | The compiler CI job fails if any selected compiler check skips. |
| F-N04 | Every fetched change is reported before the watcher advances state. The fetch remains a recent window of 20 releases and 50 issues/PRs. |
| F-N05 | Neighboring class tests replace narrow guards where the review demonstrated a variant. Existing tests that already passed old code are retained as invariant checks, without claiming they demonstrate a fix. |
| F-N06 | Benchmark tests no longer rewrite the tracked historical report during cleanup. |
| F-03, F-07, F-08, F-10, F-17 | Private canonical-checker comparison is explicitly conditional. Fixture checks compare bytes, require a producer version, and match complete CLI flags. New process-lock and legacy-provenance tests preserve audit contents and approved text. |
| G-N01–G-N07; F-06 | Release/history labels, furniture claims, setup tables, manual module inventory, citation schema, local links and private-evidence descriptions were corrected. Local chat notes are ignored. The demo records the version used at recording time. Dependency licence pointers identify their separate terms. |

## Verification and limits

Seven fresh CPU MinerU extractions completed and were transactionally published
through the fixture runner. All stored readings equal cleanup of their matching
raw outputs after explicit asset rebasing. Raw Markdown, native blocks, fixture
PDFs and TeX sources remain unchanged. The delivered F01 equations retain two
script braces; corrected OT1 truth measures all 19 accent words. The increase
comes from correcting truth derivation; rendered fixtures and their accent
readings are unchanged.

Final verification passed: **611 Python tests, 3 expected optional skips**,
**37 Chromium tests**, and **52 compiler checks with no skips**. The full suite
used a long temporary directory and an inherited registry selection. Pyflakes,
fixture-spec checks, strict HTML/PDF manual generation, citation schema validation
and diff checks also passed. The independent integration review rechecked its
three additional findings and found no remaining actionable correctness defects.
[Verification record and fixture fingerprints](validation/2026-12-08-second-review.json)

For release 0.11.1 on 9 December, the complete 20-case Linux CPU matrix was
rerun with MinerU, Quick, Docling and Marker. All delivery checks passed:
19 successful drafts and the expected empty Quick scan. The 611-test Python
suite and 37 browser tests also passed again. [Fresh release validation](validation/2026-12-09-release-0.11.1.json)
records the actual scientific measurements, including Marker's 5/6 scanned
exact-key count caused by a TeX spacing difference.

The first integration run found ten obsolete acute-accent expectations in three
cleanup tests. Those tests now supply explicit OT1 evidence while retaining the
same URL, raw-image and math-boundary assertions. Class tests separately require
ambiguous forms without encoding evidence to remain literal. The complete suite
was rerun after those test updates.

Process-tree cleanup is not cgroup containment of deliberately daemonized
registry commands. Compiler address-space and CPU limits apply per process;
the disk monitor polls and is not a hard filesystem quota. Physical keyboard
hardware and a clean conda installation were not exercised. Private papers or
annotations are not distributed and are not extraction-accuracy certification.
