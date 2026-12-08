# Contributing

This project connects scientific PDF extraction, source-based review and
retained evidence. Useful contributions help a reader identify, reproduce
and correct a scientific reading without losing its source or history.

## What is most useful

In rough order of value:

1. **A page the extractor gets wrong.** A formula that lost a delimiter, a
   table whose columns were merged, an author line that vanished, an accent
   the repair did not catch. Open an issue with the PDF page (if you may
   share it), the produced Markdown and the `<name>.blocks.json` sidecar.
   The [bug report form](https://github.com/fabiocampolim-design/scitech-pdfextractor/issues/new?template=bug_report.yml)
   asks for the command, engine/version and source location needed to reproduce it.
   If you can, add the case as a fixture in `tests/fixtures/spec.py` — it
   is then measured on every run, forever.
2. **A post-processing pass that removed something it should not have.**
   Every pass that deletes content must have a *false-positive* fixture as
   well as a true-positive one (the furniture pass once deleted every
   "where" before an equation because the word repeats on every page).
3. **Timings and `--selftest` output on other hardware**, especially a
   working GPU path. The README describes the reference machine; we cannot
   see yours.
4. **An engine we cannot run here.** The engine registry (`engines.toml`)
   is data, not code: an entry with the right command line, requirements
   and a measured score on the fixtures is a contribution by itself.
5. **Corrections to the prose.** English is not the author's first language.

## Ground rules for code

- **Failing test first.** Every behavior fix arrives with a test that failed before it
  (`tests/`, `python -m unittest discover -s tests`).
- **Floors never go down.** `tests/fixtures/floors.json` and
  `tests/fixtures/formula_occurrence_floors.json` hold regression floors; a change that
  lowers a metric fails the suite. Refresh baselines with
  `run_fixtures.py --refresh-golden` and inspect the measured changes.
- **The post-processor never guesses.** It rewrites spacing, composes
  accents that exist as letters, removes lines proven repeated in the page
  margins, unescapes entities. Lost content is *reported*, never invented.
- **`pyflakes` must be clean** over the whole tree, before the suite:
  `python -m pyflakes pipeline tools tests docs scripts bench`.
- **Every `.py` file carries an SPDX header** in its first five lines.
- **Do not hand-edit a generated file.** `tests/fixtures/{src,truth,pdf}/`
  and `docs/USER_MANUAL.{html,pdf}` are generated; regenerate them:
  ```
  python tests/fixtures/build_fixtures.py
  python docs/build_manual.py
  ```
- **Document command-line flags in their owning sections** of
  `docs/USER_MANUAL.md` and `AGENTS.md`. Keep the README's workflow examples
  and selftest pointer consistent. `tests/test_docs_guard.py` checks this contract.
- **No personal data.** Fixtures are generated from LaTeX sources we wrote;
  real papers used for survival runs are never committed (`.gitignore`).

## Before opening a pull request

```
python -m pip install -r requirements.txt
python -m pyflakes pipeline tools tests docs scripts bench  # must be silent
python -m unittest discover -s tests                     # read the exit code
python pipeline/extract.py --selftest                    # if MinerU is installed
```

If the fixture suite lowers a number, say so in the pull request instead of
touching `floors.json`: a lower score is a finding, and findings are what
this repository is for.

## Scope

The product is a review workflow around independent extraction engines.
Contributions to scientific comparison, source geometry, conservative
cleanup, verified book checkpoints, review controls, measurement and engine
integration are welcome. Scientific reading choices stay explicit. The
archived automatic-merge experiment in `docs/experiments/ensemble` explains
that decision (see `docs/DESIGN.md` §3).

## Commit attribution

Use an author email associated with your GitHub account if you want GitHub
to link your commits to its contributor display. GitHub provides a `noreply`
address for this purpose; a personal email is unnecessary. See
[GitHub's commit email guide](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address).

Describe AI assistance in the pull request when relevant. The README's
**How it was built** section records maintainer and AI-tool roles separately.

## Conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).

## Licence

By contributing you agree that your contributions are licensed under the
Apache License 2.0, as in [`LICENSE`](LICENSE).
