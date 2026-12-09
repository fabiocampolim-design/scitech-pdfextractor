# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Run a built-in backend in the output directory assigned by the engine registry."""
from pathlib import Path
import sys

from extract import interpreter_mineru_binary, run_direct
from engines import ArgumentParser, inherited_timeout, validate_timeout


def build_parser():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=("mineru", "quick"))
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--lang", default="ch", help="MinerU OCR language hint (default: ch)")
    parser.add_argument("--retries", type=int, default=1, help="MinerU retries after a failed attempt (default: 1)")
    parser.add_argument("--no-blocks", action="store_true", help="omit the MinerU block sidecar")
    parser.add_argument("--timeout", type=float, default=inherited_timeout(), help="seconds per engine attempt (default: 3600)")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validate_timeout(args.timeout)
        if args.retries < 0:
            raise ValueError("--retries must be nonnegative")
        if args.engine == "quick" and (args.lang != "ch" or args.retries != 1 or args.no_blocks):
            raise ValueError("Quick cannot honor --lang, --retries or --no-blocks")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    # The registered interpreter owns the console script, even when the caller has
    # another MinerU on PATH. Use the venv path itself, without resolving its symlink.
    binary = str(interpreter_mineru_binary()) if args.engine == "mineru" else None
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        result = run_direct(args.pdf, args.out, quick=args.engine == "quick", mineru_binary=binary,
                            lang=args.lang, retries=args.retries, keep_blocks=not args.no_blocks,
                            timeout=args.timeout)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{args.engine}: {exc}\n")
    if result.note:
        print(result.note)
    return 0 if result.ok else 2


if __name__ == "__main__":
    raise SystemExit(main())
