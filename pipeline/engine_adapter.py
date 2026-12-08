# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Run a built-in backend in the output directory assigned by the engine registry."""
import argparse
from pathlib import Path

from extract import interpreter_mineru_binary, run_direct


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("mineru", "quick"))
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    # The registered interpreter owns the console script, even when the caller has
    # another MinerU on PATH. Use the venv path itself, without resolving its symlink.
    binary = str(interpreter_mineru_binary()) if args.engine == "mineru" else None
    try:
        result = run_direct(args.pdf, args.out, quick=args.engine == "quick", mineru_binary=binary)
    except OSError as exc:
        parser.exit(2, f"{args.engine}: {exc}\n")
    if result.note:
        print(result.note)
    return 0 if result.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
