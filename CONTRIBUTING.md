# Contributing

Thank you for looking. This is a small repository whose whole point is to
*measure* PDF extraction rather than to trust it, so the most valuable
contributions are evidence, not features.

## What is most useful

In rough order of value:

1. **A page the extractor gets wrong.** A formula that lost a delimiter, a
   table whose columns were merged, an author line that vanished, an accent
   the repair did not catch. Open an issue with the PDF page (if you may
   share it), the produced Markdown and the `<name>.blocks.json` sidecar.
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

- **Failing test first.** Every fix arrives with a test that failed before it
  (`tests/`, `python -m unittest discover -s tests`).
- **Floors never go down.** `tests/fixtures/floors.json` holds regression
  floors per fixture and metric; a change that lowers a metric fails the
  suite. Raising one is recorded with `run_fixtures.py --refresh-golden`.
- **The post-processor never guesses.** It rewrites spacing, composes
  accents that exist as letters, removes lines proven repeated in the page
  margins, unescapes entities. Lost content is *reported*, never invented.
- **`pyflakes` must be clean** over the whole tree, before the suite:
  `python -m pyflakes pipeline tools tests docs scripts`.
- **Every `.py` file carries an SPDX header** in its first five lines.
- **Do not hand-edit a generated file.** `tests/fixtures/{src,truth,pdf}/`
  and `docs/USER_MANUAL.{html,pdf}` are generated; regenerate them:
  ```
  python tests/fixtures/build_fixtures.py
  python docs/build_manual.py
  ```
- **Command-line flags are documented in three places** (`README.md`,
  `docs/USER_MANUAL.md`, `AGENTS.md`); `tests/test_docs_guard.py` fails
  when they drift.
- **No personal data.** Fixtures are generated from LaTeX sources we wrote;
  real papers used for survival runs are never committed (`.gitignore`).

## Before opening a pull request

```
python -m pip install -r requirements.txt
python -m pyflakes pipeline tools tests docs scripts     # must be silent
python -m unittest discover -s tests                     # read the exit code
python pipeline/extract.py --selftest                    # if MinerU is installed
```

If the fixture suite lowers a number, say so in the pull request instead of
touching `floors.json`: a lower score is a finding, and findings are what
this repository is for.

## Scope

The product is a measured pipeline around extractors other people wrote.
Contributions that improve the measurement, the repair passes, the fixtures
or the engine registry are welcome. Contributions that re-implement an
extractor, or that merge engines' outputs automatically, are not: the
archived experiment in `docs/experiments/ensemble` shows why (see
`docs/DESIGN.md` §3).

## Conduct

Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md).

## Licence

By contributing you agree that your contributions are licensed under the
Apache License 2.0, as in [`LICENSE`](LICENSE).
