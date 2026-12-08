# Maintenance and books implementation plan

Historical implementation record. Public naming was subsequently resolved as
SciTech PDF Extractor; current contracts are in [AGENTS.md](../../../AGENTS.md).

> **For agentic workers:** Use the debugging and TDD workflows for behavior changes, and an independent whole-change review before completion. Track each task below.

**Goal:** Finish R12–R17, then safe resumable extraction for books, then A2–A4.

**Architecture:** Extend existing extraction histories and revision-checked review actions. Separate the isolated render worker, page-part storage and source-line diagnostics from their callers.

**Tech stack:** Python 3.11+, PyMuPDF, Linux bubblewrap, existing Node/Playwright browser tests.

**Spec:** `docs/superpowers/specs/2026-12-06-maintenance-books-design.md`.

## Global constraints

Linux support; no lowered floors; no manually edited fixture truth; SPDX headers and clean pyflakes. No personal paths or downloaded papers in tracked files. Preserve original engine readings, run identity and existing review approvals. Public naming stays parked.

## Review focus

- Failed records, unreadable artifacts and invalid JSON must become per-case errors.
- TeX input must not read private host files or write outside its job, including through symlinks.
- A changed PDF, engine configuration or retained part artifact must prevent reuse.
- Joined page ranges must preserve original geometry and all local image destinations.
- Local source-line warnings and forced OCR must respect saved approvals and retry provenance.

## Tasks

- [x] **1. R12:** `tools/roundtrip.py`, `tests/test_roundtrip.py`. Add occurrence recall with Counter intersection; test repeated measurements, extras and no numbers RED→GREEN. Keep unique-value results.
- [x] **2. R13:** `tools/run_storage.py`, `bench/check_release.py`, release-record tests. Initialize `engines=[]`; validate malformed/partial records per case and finish all 20. Test exceptions, invalid JSON, missing and wrong-typed fields RED→GREEN.
- [x] **3. R14:** focused worker module plus roundtrip callers/tests. Isolate TeX/Pandoc with read-only runtime and job-only writes. Test private-file/network denial, ordinary compilation, missing isolation and timeout handling RED→GREEN; use installed runtime where available.
- [x] **4. R15:** `SKILL.md`, `pipeline/README.md`, setup sections of README/manual. Use Linux registry commands, explicit interpreter selection and portable source hashes. Check commands and copied skill equality when installed.
- [x] **5. R16:** `CHANGELOG.md`. Describe the storage, reader, metrics, resumable books and archive features with validation boundaries; finalize after integration.
- [x] **6. R17:** `.github/workflows/tests.yml`, browser executable lookup if needed. Install locked Node dependencies and matching Chromium; run the full existing suite locally.
- [x] **7. Books:** `tools/book_extract.py`, CLI integration and `tests/test_book_extract.py`. Define page range parsing and part planning; test invalid CLI has no output. Extract each part through current dispatch, verify and persist artifact fingerprints, rejoin Markdown/assets and offset block indexes. Test interruption/resumption, renamed input, changed settings/PDF/artifacts, failures and separate reviewed runs RED→GREEN. Update CLI docs and guard. Exercise fresh small parts and a no-work resume.
- [x] **8. A2:** `tools/review_lines.py`, reader integration, MinerU evidence collection and tests. Preserve middle/model JSON. Compare line tokens inside matched source blocks, use native moved-line evidence, expose source-local warnings without altering readings or old approvals. Test repeated names elsewhere, cross-page moves, scans and native geometry RED→GREEN. Copy and fingerprint archived evidence privately.
- [x] **9. A3:** retry state/server/UI, `tools/pdf_regions.py` if needed, Python/browser tests. Explicit forced-OCR rasterization for source selection, eligibility validation, distinct cache identity and audit, original coordinates retained. Test ordinary versus OCR retry reuse, unsupported engine and joined regions RED→GREEN.
- [x] **10. A4:** private regression runner and ignored crop manifest/evidence. Inspect source crops, label a bounded set with agent provenance, use no archived executable code. Verify hashes before replaying checks; public tests use generated PDFs. Execute private regressions and document how to rerun them.
- [x] **11. Integration:** update README/manual/AGENTS/changelog and project handoff. Run full Python suite, browser suite, pyflakes, docs guard and saved 20-case release matrix. Independently review the entire diff and fix substantive findings with regression tests. Commit focused milestones without staging the five pre-existing untracked root files.

Final verification on 6 December 2026: 430 Python tests ran, with four optional
checks skipped; all 35 browser tests passed. Pyflakes and whitespace checks
passed. All seven fixtures were freshly extracted with unchanged outputs and
scores, all 20 saved CPU release cases passed, and bounded live book/resume
and forced-OCR checks succeeded. The four private crop regressions reproduced
their expected diagnostics. TeX/Pandoc were unavailable for live compilation;
the worker boundary tests ran, including denial and unavailable outcomes.
