# pipeline/

The extractor CLI and its environment. Everything else (scoring, round
trips, the fixture suite, the manual) lives one level up.

The maintained platform is Linux. On a configured workstation, use Python
3.11 or newer; the registry selects each engine's interpreter and models.

```bash
python3 tools/engines.py
python3 pipeline/extract.py paper.pdf --engines mineru --out results
```

Run these commands from the repository root. From another project, supply
the absolute script path. See [Linux setup and agent prompts](../docs/LINUX_QUICKSTART.md)
for the user registry and first installation. `environment.yml` creates
the default engine environment with conda; a configured virtual environment
works through the registry as well.

The CLI prints a permanent draft under
`<out>/documents/<sha256>/runs/<run-id>/`. Read the adjacent `run.json`
before consuming Markdown, figures or block coordinates. Filename shortcuts
point to an unambiguous successful run. Each invocation preserves earlier
drafts and reviews. Audit logs live under `<out>/logs/`.

Direct MinerU mode requires its environment to be active. Omit `--engines`
or use `--engines 0`, then `--selftest` reports that interpreter's setup.
Direct-only flags include `--lang`, `--retries`, `--fallback`, `--no-blocks`,
`--raw`, `--verbose` and `--quick`; explicit engine selections reject them.
Use `--engines quick` for registered text-layer extraction and
`--engines mineru,docling` for a comparison. `--keep-raw` can expose the
primary MinerU raw shortcut.

Full flag list, limitations and installation notes (including the GPU pin
for Pascal cards): `docs/USER_MANUAL.md`. Measured quality on documents of
known content: `tests/fixtures/report.json` and the README table.

Files: `extract.py` (the CLI), `engine_adapter.py` (registered built-ins),
`environment.yml` (default environment), `setup.ps1` (historical Windows
installer; the current Linux run-storage implementation is Linux-only).
