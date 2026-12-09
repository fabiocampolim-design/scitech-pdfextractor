#!/usr/bin/env python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""
extract.py -- scientific PDF to Markdown.

Default mode runs MinerU (pipeline backend) and post-processes its output
(tools/postprocess.py: readable LaTeX, repaired accents, page furniture
removed). One automatic retry is built in for MinerU's occasional transient
server error. `--quick` skips MinerU and uses pymupdf4llm instead: no OCR,
no formula/table recognition, but near-instant.

Usage:
    python extract.py paper.pdf
    python extract.py papers_dir/ --out results/
    python extract.py paper.pdf --quick
    python extract.py paper.pdf --raw                # MinerU output untouched
    python extract.py paper.pdf --keep-raw           # both <name>.raw.md and <name>.md
    python extract.py paper.pdf --lang ch_server     # MinerU OCR language hint
    python extract.py --selftest                     # engine, backend, device, versions
    python extract.py --version
    python extract.py paper.pdf --engines all        # every engine that runs here, compared
    python extract.py paper.pdf --engines 1,3        # by position in engines.toml (0 = default)

Outputs in --out/documents/<sha256>/runs/<run-id>/ (default root ./extracted).
Unambiguous names also have shortcuts in --out. Run files:
    <name>.md            the Markdown (post-processed unless --raw)
    <name>_assets/       extracted images
    <name>.blocks.json   MinerU's block list: type, page_idx, bbox in per-mille
                         page coordinates -- how each block is located on its
                         page (see docs/ROUNDTRIP.md); --no-blocks to skip
    run.json             source, engine, draft path, status and audit log location
With several engines (--engines), additionally:
    <name>.alt/<engine>.md      every other engine's Markdown, untouched
    <name>.alt/<engine>/        that engine's full output and log
    <name>.compare.md / .json   spot-by-spot comparison, critical spots first
                                (tools/compare.py); the first selected engine
                                is the reference and is delivered as <name>.md

Known limitations are listed in docs/USER_MANUAL.md and measured by the
fixture suite (tests/fixtures/report.json).
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import shlex
import shutil
import signal
from contextlib import contextmanager
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
from figure_links import copy_markdown, image_urls, link_native_images, mineru_asset  # noqa: E402
from run_storage import publish_links, start_run, unique_stamp  # noqa: E402
from engines import ArgumentParser, DEFAULT_TIMEOUT, _run_command, has_markdown_content, validate_timeout  # noqa: E402

try:
    VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
except OSError:  # pragma: no cover - a copied script outside the repo
    VERSION = "0.0.0"

MINERU_BACKEND = "pipeline"   # the only MinerU backend that runs on CPU and on Windows


def interpreter_mineru_binary() -> Path:
    directory = Path(sys.executable).parent
    return directory / "Scripts" / "mineru.exe" if sys.platform == "win32" else directory / "mineru"


def find_mineru_binary() -> str:
    """Locate the mineru CLI whether or not this env is 'activated'."""
    on_path = shutil.which("mineru")
    if on_path:
        return on_path
    candidate = interpreter_mineru_binary()
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    raise FileNotFoundError(
        "Could not find the 'mineru' CLI. Activate the pdfextract env "
        "(`conda activate pdfextract`) or run this script with that env's python.")


def _pkg_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def environment_report() -> dict:
    """What actually runs: engine, backend, device, versions. Printed by
    --selftest and written to every audit log, so a doc claim can be checked
    against it."""
    rep = {
        "version": VERSION,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "engine": "mineru",
        "backend": MINERU_BACKEND,
        "mineru": _pkg_version("mineru"),
        "mineru_cli": None,
        "mineru_cli_owned": False,
        "pymupdf4llm": _pkg_version("pymupdf4llm"),
        "torch": _pkg_version("torch"),
        "device": "unknown",
        "cuda_device": None,
    }
    try:
        rep["mineru_cli"] = find_mineru_binary()
        rep["mineru_cli_owned"] = (Path(rep["mineru_cli"]).resolve() == interpreter_mineru_binary().resolve())
    except FileNotFoundError:
        pass
    try:
        import torch
        if torch.cuda.is_available():
            rep["device"] = "cuda"
            rep["cuda_device"] = torch.cuda.get_device_name(0)
        else:
            rep["device"] = "cpu"
    except Exception:  # torch missing or broken
        rep["device"] = "cpu (torch unavailable)"
    return rep


def selftest() -> int:
    rep = environment_report()
    ok = rep["mineru"] is not None and rep["mineru_cli"] is not None and rep["mineru_cli_owned"]
    for k, v in rep.items():
        print(f"{k:14} {v}")
    print("selftest", "OK" if ok else "FAILED: install MinerU and use this interpreter's mineru executable")
    return 0 if ok else 1


@dataclass
class Result:
    name: str
    mode: str
    ok: bool
    elapsed: float
    note: str = ""
    postprocess: dict | None = None
    delivery_error: str = ""


def find_pdfs(input_path: Path, output_root: Path | None = None) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    pdfs = []
    for directory, subdirs, files in os.walk(input_path):
        folder = Path(directory)
        # An engine may retain a derived PDF among its run artifacts.
        if (folder.parent.name == "documents" and len(folder.name) == 64
                and all(char in "0123456789abcdef" for char in folder.name.lower())):
            subdirs[:] = [name for name in subdirs if name != "runs"]
        pdfs.extend(folder / name for name in files if name.endswith(".pdf"))
    return sorted(pdfs)


def run_mineru_once(pdf_path: Path, tmp_out: Path, lang: str, binary: str | None = None,
                    timeout=DEFAULT_TIMEOUT) -> tuple[bool, str]:
    cmd = [binary or find_mineru_binary(), "-p", str(pdf_path), "-o", str(tmp_out), "-b", MINERU_BACKEND, "-l", lang]
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        try:
            rc = _run_command(cmd, log, dict(os.environ), validate_timeout(timeout))
        except subprocess.TimeoutExpired:
            return False, f"timeout after {timeout} s"
        log.seek(0)
        return rc == 0, log.read()[-2000:]


def collect_mineru_output(pdf_path: Path, tmp_out: Path, out_dir: Path, keep_blocks: bool = True) -> bool:
    """MinerU writes <tmp_out>/<name>/auto/<name>.md plus an images/ folder and
    <name>_content_list.json (every block with page index, type and bbox in
    per-mille page coordinates). Flatten that into <out_dir>/<name>.md,
    <out_dir>/<name>_assets/ and, unless keep_blocks is False,
    <out_dir>/<name>.blocks.json."""
    name = pdf_path.stem
    src_md = tmp_out / name / "auto" / f"{name}.md"
    if not src_md.is_file() or not has_markdown_content(src_md.read_text(encoding="utf-8")):
        return False
    shutil.copyfile(src_md, out_dir / f"{name}.md")
    for kind in ("middle", "model"):
        evidence = src_md.parent / f"{name}_{kind}.json"
        if evidence.is_file() and evidence.resolve().is_relative_to(tmp_out.resolve()):
            shutil.copyfile(evidence, out_dir / f"{name}.{kind}.json")
    src_blocks = tmp_out / name / "auto" / f"{name}_content_list.json"
    if keep_blocks and src_blocks.exists():
        blocks = json.loads(src_blocks.read_text(encoding="utf-8"))
        changed = False
        for block in blocks:
            if block.get("img_path"):
                path = Path(block["img_path"])
                asset = mineru_asset(path, name)
                if asset != path:
                    block["img_path"] = asset.as_posix()
                    changed = True
        destination = out_dir / f"{name}.blocks.json"
        if changed:
            shutil.copyfile(src_blocks, out_dir / f"{name}.raw.blocks.json")
            destination.write_text(json.dumps(blocks, indent=4, ensure_ascii=False), encoding="utf-8")
        else:
            shutil.copyfile(src_blocks, destination)
    src_images = tmp_out / name / "auto" / "images"
    if src_images.exists():
        dst_assets = out_dir / f"{name}_assets"
        if dst_assets.exists():
            shutil.rmtree(dst_assets)
        shutil.copytree(src_images, dst_assets)
        link_native_images(dst_assets, out_dir / "images")
    return True


def run_mineru(pdf_path: Path, out_dir: Path, lang: str, retries: int, keep_blocks: bool = True,
               binary: str | None = None, timeout=DEFAULT_TIMEOUT) -> Result:
    t0 = time.time()
    attempts = retries + 1
    last_err = ""
    for attempt in range(1, attempts + 1):
        with tempfile.TemporaryDirectory(prefix=".mineru-", dir=out_dir) as tmp:
            tmp_out = Path(tmp)
            ok, last_err = run_mineru_once(pdf_path, tmp_out, lang, binary, timeout)
            if ok and collect_mineru_output(pdf_path, tmp_out, out_dir, keep_blocks):
                note = "" if attempt == 1 else f"succeeded on retry {attempt}"
                return Result(pdf_path.stem, "mineru", True, time.time() - t0, note)
    return Result(pdf_path.stem, "mineru", False, time.time() - t0,
                  "failed after retries: " + last_err.strip().splitlines()[-1] if last_err.strip() else "failed after retries")


def run_quick(pdf_path: Path, out_dir: Path, timeout=DEFAULT_TIMEOUT) -> Result:
    t0 = time.time()
    destination = out_dir / f"{pdf_path.stem}.md"
    code = ("import pathlib,pymupdf4llm,sys; "
            "pathlib.Path(sys.argv[2]).write_text(pymupdf4llm.to_markdown(sys.argv[1]),encoding='utf-8')")
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8", errors="replace") as log:
        try:
            rc = _run_command([sys.executable, "-c", code, str(pdf_path), str(destination)],
                              log, dict(os.environ), validate_timeout(timeout))
        except subprocess.TimeoutExpired:
            return Result(pdf_path.stem, "quick", False, time.time() - t0, f"timeout after {timeout} s")
        except OSError as exc:
            return Result(pdf_path.stem, "quick", False, time.time() - t0, str(exc))
        if rc:
            log.seek(0)
            return Result(pdf_path.stem, "quick", False, time.time() - t0, log.read()[-2000:])
    if not destination.is_file() or not has_markdown_content(destination.read_text(encoding="utf-8")):
        return Result(pdf_path.stem, "quick", False, time.time() - t0, "empty Markdown")
    return Result(pdf_path.stem, "quick", True, time.time() - t0)


def postprocess_output(pdf_path: Path, out_dir: Path, keep_raw: bool) -> dict:
    from postprocess import process, write_review

    md_path = out_dir / f"{pdf_path.stem}.md"
    blocks_path = out_dir / f"{pdf_path.stem}.blocks.json"
    if keep_raw:
        shutil.copyfile(md_path, out_dir / f"{pdf_path.stem}.raw.md")
    md = md_path.read_text(encoding="utf-8")
    blocks = json.loads(blocks_path.read_text(encoding="utf-8")) if blocks_path.exists() else None
    out, rep = process(md, blocks)
    out = image_urls(out, lambda path: mineru_asset(path, pdf_path.stem))
    md_path.write_text(out, encoding="utf-8", newline="\n")
    raw_name = f"{pdf_path.stem}.raw.md" if keep_raw else None
    write_review(out_dir / f"{pdf_path.stem}.cleanup.json", raw_name, rep)
    return {key: value for key, value in rep.items() if key != "suggestions"}


def fmt_time(s: float) -> str:
    if s < 60:
        return f"{s:.1f}s"
    m, sec = divmod(int(s), 60)
    return f"{m}m{sec:02d}s"


def build_parser() -> argparse.ArgumentParser:
    ap = ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", nargs="?", type=Path, help="PDF file or a directory to search recursively for *.pdf")
    ap.add_argument("--out", type=Path, default=Path("extracted"), help="output directory (default: ./extracted)")
    ap.add_argument("--quick", action="store_true", help="use pymupdf4llm directly; use --engines quick to run its registered command")
    ap.add_argument("--lang", default="ch", help="MinerU OCR language hint (default: ch, which covers English; see the manual for the Greek-letter caveat)")
    ap.add_argument("--retries", type=int, default=1, help="automatic retries for MinerU on failure (default: 1)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per engine attempt (finite positive; default: 3600)")
    ap.add_argument("--fallback", action="store_true", help="if MinerU fails after retries, fall back to --quick mode instead of leaving that file unprocessed")
    ap.add_argument("--no-blocks", action="store_true", help="do not write <name>.blocks.json (the per-block page/bbox sidecar; needed by tools/roundtrip.py and the furniture pass)")
    ap.add_argument("--raw", action="store_true", help="skip post-processing: deliver MinerU's Markdown untouched")
    ap.add_argument("--keep-raw", action="store_true", help="also link the run's original <name>.raw.md in the output root")
    ap.add_argument("--pages", help="extract physical PDF pages START-END (one-based, inclusive; single PDF only)")
    ap.add_argument("--part-pages", type=int, help="extract a single PDF in parts of N pages (positive)")
    ap.add_argument("--resume", action="store_true", help="reuse verified page parts from previous runs (requires --pages or --part-pages)")
    ap.add_argument("--log-dir", type=Path, help="where the audit log goes (default: <out>/logs)")
    ap.add_argument("--quiet", action="store_true", help="print the permanent draft paths and final summary")
    ap.add_argument("--verbose", action="store_true", help="also print the post-processing counts per file")
    ap.add_argument("--selftest", action="store_true", help="print engine, backend, device and versions, then exit")
    ap.add_argument("--engines", default="0",
                    help="which engines to run: 0 = the default (direct for MinerU), mineru = registered MinerU, 1,3 = by position in "
                         "engines.toml, keys (mineru,quick,docling), or all = every engine available here; the first "
                         "one is delivered as <name>.md, the others as <name>.alt/<engine>.md, plus <name>.compare.md. "
                         "Registry runs reject --quick, --lang, --retries, --fallback, --no-blocks, --raw and --verbose. "
                         "--keep-raw requires MinerU in the selection.")
    ap.add_argument("--registry", type=Path, help="override PDFEXTRACT_REGISTRY, the user registry or the shipped engines.toml")
    ap.add_argument("--version", action="version", version=f"extract.py {VERSION}")
    return ap


def run_multi(pdf: Path, out_dir: Path, engines: list, reg, quiet: bool,
              timeout=None, progress=None) -> tuple[list, dict | None]:
    """Run several engines on one PDF. The first engine is the reference:
    its Markdown (and, for MinerU, sidecar and assets) lands in out_dir as
    usual; every engine's full output stays under <stem>.alt/<key>/ and its
    Markdown is copied to <stem>.alt/<key>.md; then tools/compare.py writes
    <stem>.compare.md and .json. Returns (run records, comparison counts)."""
    from compare import compare, render_report
    from engines import DEFAULT_TIMEOUT, run_engine

    stem = pdf.stem
    alt = out_dir / f"{stem}.alt"
    alt.mkdir(parents=True, exist_ok=True)
    records, mds, sidecar_blocks = [], {}, None
    for e in engines:
        if not quiet:
            print(f"    [{e.id}] {e.key} ...", end=" ", flush=True)
        r = run_engine(e, pdf, alt / e.key, reg, timeout=DEFAULT_TIMEOUT if timeout is None else timeout)
        records.append(r)
        if not quiet:
            print(("ok" if r.ok else "FAILED") + f" in {fmt_time(r.elapsed)}" + (f" ({r.note})" if r.note else ""))
        if r.ok and r.md_path:
            try:
                mds[e.key] = r.md_path.read_text(encoding="utf-8")
                copy_markdown(r.md_path, alt / f"{e.key}.md")
            except (OSError, ValueError, UnicodeError) as exc:
                r.ok, r.note = False, f"Unusable delivered Markdown: {exc}"
                mds.pop(e.key, None)
        if progress:
            progress(records, None)
    ref = None
    delivered = [stem + suffix for suffix in (".md", ".blocks.json", ".cleanup.json", ".raw.md",
                 ".raw.blocks.json", ".middle.json", ".model.json", "_assets")] + ["images"]
    for candidate in (e.key for e in engines if e.key in mds):
        ref_run = next(r for r in records if r.engine == candidate)
        try:
            assets = ref_run.md_path.parent / f"{stem}_assets"
            if assets.is_dir():
                dst = out_dir / f"{stem}_assets"
                shutil.copytree(assets, dst)
                if candidate == "mineru":
                    link_native_images(dst, out_dir / "images")
            if candidate == "mineru":
                for suffix in (".cleanup.json", ".raw.md", ".raw.blocks.json", ".middle.json", ".model.json"):
                    artifact = ref_run.md_path.parent / (stem + suffix)
                    if artifact.is_file() and artifact.resolve().is_relative_to(ref_run.md_path.parent.resolve()):
                        shutil.copyfile(artifact, out_dir / artifact.name)
            if ref_run.sidecar_path:
                try:
                    sidecar_blocks = json.loads(ref_run.sidecar_path.read_text(encoding="utf-8"))
                    if not isinstance(sidecar_blocks, list) or any(not isinstance(block, dict) for block in sidecar_blocks):
                        raise ValueError("expected a block list")
                    shutil.copyfile(ref_run.sidecar_path, out_dir / f"{stem}.blocks.json")
                except (OSError, ValueError, UnicodeError) as exc:
                    sidecar_blocks = None
                    ref_run.note += f"; sidecar unavailable: {exc}"
            copy_markdown(ref_run.md_path, out_dir / f"{stem}.md", copied_assets=f"{stem}_assets")
        except (OSError, ValueError, UnicodeError) as exc:
            ref_run.ok, ref_run.note = False, f"Primary delivery failed: {exc}"
            mds.pop(candidate, None)
            sidecar_blocks = None
            for name in delivered:
                path = out_dir / name
                if path.is_dir() and not path.is_symlink():
                    shutil.rmtree(path)
                else:
                    path.unlink(missing_ok=True)
            if progress:
                progress(records, None)
            continue
        ref = candidate
        if progress:
            progress(records, ref)
        break
    if ref is None:
        return records, None
    if len(mds) < 2:
        return records, None
    skip = {e.key: {"display"} for e in engines if not e.formulas}
    try:
        rep = compare(mds, ref, sidecar_blocks if ref == "mineru" else None, skip)
        rendered = render_report(rep, stem)
        serialized = json.dumps(rep.as_dict(), indent=1, ensure_ascii=False) + "\n"
        (out_dir / f"{stem}.compare.md").write_text(rendered, encoding="utf-8", newline="\n")
        (out_dir / f"{stem}.compare.json").write_text(serialized, encoding="utf-8")
    except Exception as exc:
        ref_run.note += f"; comparison unavailable: {exc}"
        for suffix in (".compare.md", ".compare.json"):
            (out_dir / (stem + suffix)).unlink(missing_ok=True)
        return records, None
    return records, rep.counts


def extract_file(pdf: Path, out_dir: Path, args, selection, reg, multi: bool, progress=None):
    """Return the extraction result, producing engine and individual registry attempts."""
    if multi and not args.quick:
        t0 = time.time()
        records, counts = run_multi(pdf, out_dir, selection, reg, args.quiet,
                                    timeout=getattr(args, "timeout", None), progress=progress)
        primary = next((rec.engine for rec in records if rec.ok), None)
        note = "; ".join(f"{rec.engine}={'ok' if rec.ok else 'FAILED'} {fmt_time(rec.elapsed)}" for rec in records)
        warnings = [rec.note for rec in records if rec.note]
        if warnings:
            note += "; " + "; ".join(warnings)
        if counts:
            note += f"; compare: {counts['disagree']} disagree, {counts['extra']} extra, {counts['majority']} majority, {counts['agree']} agree"
        return Result(pdf.stem, "multi", primary is not None, time.time() - t0, note), primary, records
    result = run_direct(pdf, out_dir, quick=args.quick, lang=args.lang, retries=args.retries,
                        keep_blocks=not args.no_blocks, fallback=args.fallback, raw=args.raw,
                        timeout=getattr(args, "timeout", DEFAULT_TIMEOUT))
    return result, result.mode, []


def run_direct(pdf: Path, out_dir: Path, *, quick: bool, lang="ch", retries=1,
               keep_blocks=True, fallback=False, raw=False, mineru_binary=None, timeout=DEFAULT_TIMEOUT) -> Result:
    if quick:
        return run_quick(pdf, out_dir, timeout)
    result = run_mineru(pdf, out_dir, lang, retries, keep_blocks=keep_blocks, binary=mineru_binary, timeout=timeout)
    if not result.ok and fallback:
        result = run_quick(pdf, out_dir, timeout)
        result.note = "mineru failed, fell back to quick" + (f": {result.note}" if result.note else "")
    if result.ok and result.mode == "mineru" and not raw:
        result.postprocess = postprocess_output(pdf, out_dir, keep_raw=True)
    return result


def extract_to_history(pdf: Path, args, selection, reg, multi: bool, log_path: Path, log_lines: list[str]) -> Result:
    with start_run(pdf, args.out, log_path) as run:
        log_lines.append(f"source={pdf.absolute()} run={run.directory}")
        if args.pages is not None or args.part_pages is not None:
            from book_extract import SCHEMA, extract_book, plan_pages

            t0 = time.monotonic()
            ranges, count = plan_pages(run.pdf, args.pages, args.part_pages)
            run.save(page_ranges=ranges, book={"schema": SCHEMA, "page_count": count, "parts": []})
            binary = find_mineru_binary() if not multi and not args.quick else None
            engine, records, note = extract_book(run, args, selection, reg, multi, run_direct, binary)
            result = Result(pdf.stem, "book", engine is not None, time.monotonic() - t0, note)
        else:
            def progress(records, primary):
                updates = dict(engines=[dict(engine=rec.engine, ok=rec.ok, note=rec.note,
                                            markdown=os.path.relpath(rec.md_path, run.directory) if rec.md_path else None)
                                        for rec in records])
                if primary:
                    updates.update(engine=primary, markdown=f"{pdf.stem}.md")
                run.save(**updates)
            result, engine, records = extract_file(run.pdf, run.directory, args, selection, reg, multi, progress)
        md_name = f"{pdf.stem}.md"
        if result.ok and not has_markdown_content((run.directory / md_name).read_text(encoding="utf-8")):
            result.ok, result.note = False, "empty Markdown"
        for rec in records:
            log_lines.append(f"{pdf.name}: engine={rec.engine} ok={rec.ok} elapsed={rec.elapsed:.1f}s note={rec.note!r}")
        run.save(status="succeeded" if result.ok else "failed", engine=engine if result.ok else None,
                 markdown=md_name if result.ok else None, review_status="unreviewed" if result.ok else None,
                 note=result.note, engines=[{"engine": rec.engine, "ok": rec.ok, "note": rec.note}
                                            for rec in records])
        if result.ok:
            print(f"draft: {run.directory / md_name}")
            try:
                notice = publish_links(args.out, run, keep_raw=args.keep_raw, raw_primary=args.raw)
            except OSError as exc:
                result.delivery_error = str(exc)
                notice = f"Could not publish shortcuts: {exc}"
                run.save(shortcut_error=result.delivery_error)
            if notice:
                print(notice, file=sys.stderr)
                log_lines.append(notice)
        return result


@contextmanager
def interruption_signals():
    """Translate terminal hangups and supervisor stops into normal cleanup."""
    previous = {}
    def interrupted(signum, _frame):
        raise KeyboardInterrupt(f"signal {signum}")
    try:
        for name in ("SIGTERM", "SIGHUP"):
            if hasattr(signal, name):
                sig = getattr(signal, name)
                previous[sig] = signal.signal(sig, interrupted)
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(argv=None) -> int:
    with interruption_signals():
        return _main(argv)


def _main(argv=None) -> int:
    effective_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    direct_settings = ("lang", "retries", "fallback", "no_blocks", "raw", "verbose")
    # A prepopulated argparse namespace distinguishes omission from e.g. --retries 1.
    args = parser.parse_args(effective_argv, namespace=argparse.Namespace(**dict.fromkeys(direct_settings)))
    explicit_direct = []
    for name in direct_settings:
        if getattr(args, name) is None:
            setattr(args, name, parser.get_default(name))
        else:
            explicit_direct.append("--" + name.replace("_", "-"))
    if args.selftest:
        return selftest()
    try:
        validate_timeout(args.timeout)
        if args.retries < 0:
            raise ValueError("--retries must be nonnegative")
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    if args.input is None:
        parser.print_usage()
        print("error: input is required (or use --selftest)", file=sys.stderr)
        return 1
    if not args.input.exists():
        print(f"error: {args.input} does not exist", file=sys.stderr)
        return 1
    book_mode = args.pages is not None or args.part_pages is not None
    if args.resume and not book_mode:
        print("error: --resume requires --pages or --part-pages", file=sys.stderr)
        return 1
    pdfs = find_pdfs(args.input, args.out)
    if not pdfs:
        print(f"error: no PDFs found under {args.input}", file=sys.stderr)
        return 1

    from engines import load_registry, parse_selection, registry_path
    try:
        path = registry_path(args.registry)
        reg = load_registry(path)
        selection = parse_selection(args.engines, reg)
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    if not selection:
        print("error: no engine available for that selection", file=sys.stderr)
        return 1

    default_selection = args.engines.strip() in ("", "0")
    multi = not (default_selection and (args.quick or selection[0].key == "mineru"))
    if multi:
        if args.quick:
            explicit_direct.append("--quick")
        if args.keep_raw and not any(e.key == "mineru" for e in selection):
            explicit_direct.append("--keep-raw")
        if explicit_direct:
            engines = ", ".join(e.key for e in selection)
            print(f"error: engine selection ({engines}) cannot honor {', '.join(explicit_direct)}. "
                  "Remove the listed options to run this selection.", file=sys.stderr)
            return 1

    if book_mode:
        try:
            from book_extract import plan_pages

            if args.raw:
                raise ValueError("Page extraction cannot honor --raw; use --keep-raw for original part files")
            plan_pages(args.input, args.pages, args.part_pages)
        except (OSError, ValueError, ImportError, RuntimeError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 1

    args.out.mkdir(parents=True, exist_ok=True)
    log_dir = args.log_dir or (args.out / "logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = unique_stamp()
    log_path = log_dir / f"extract-{stamp}.log"
    log_lines = [f"extract.py {VERSION} {stamp}",
                 "command: " + shlex.join([sys.executable, str(Path(__file__).resolve()), *map(str, effective_argv)]),
                 "registry: " + str(path.resolve()),
                 "launcher environment: " + json.dumps(environment_report()),
                 "engines: " + ", ".join(f"{e.id}={e.key}" for e in selection)]
    if multi:
        from engines import registered_environment_report

        for e in selection:
            log_lines.append(f"registered interpreter: {e.key}={reg.env_python(e.env)}")
            log_lines.append("registered environment: " + json.dumps(registered_environment_report(e, reg)))

    log_path.write_text("\n".join(log_lines) + "\n", encoding="utf-8")

    results: list[Result] = []
    for i, pdf in enumerate(pdfs, 1):
        if not args.quiet:
            print(f"[{i}/{len(pdfs)}] {pdf.name} ...", end=" " if not multi else "\n", flush=True)
        log_lines = []
        t0 = time.time()
        try:
            r = extract_to_history(pdf, args, selection, reg, multi, log_path, log_lines)
        except KeyboardInterrupt:
            with log_path.open("a", encoding="utf-8") as log:
                log.write("\n".join(log_lines) + "\noutcome: interrupted\n")
            raise
        except (OSError, ValueError, ImportError, RuntimeError, subprocess.SubprocessError) as err:
            print(f"{pdf}: {err}", file=sys.stderr)
            r = Result(pdf.stem, "extract", False, time.time() - t0, str(err))
        results.append(r)
        r.name = str(pdf.absolute())
        status = "ok" if r.ok else "FAILED"
        extra = f" ({r.note})" if r.note else ""
        if args.verbose and r.postprocess:
            extra += " " + json.dumps(r.postprocess)
        if not args.quiet:
            print(f"{status} in {fmt_time(r.elapsed)}{extra}")
        log_lines.append(f"{pdf.name}: mode={r.mode} ok={r.ok} elapsed={r.elapsed:.1f}s note={r.note!r} "
                         f"postprocess={json.dumps(r.postprocess) if r.postprocess else None}")
        # written after every file: a run killed by the system keeps the lines it earned
        with log_path.open("a", encoding="utf-8") as log:
            log.write("\n".join(log_lines) + "\n")

    n_ok = sum(1 for r in results if r.ok)
    print(f"\n{n_ok}/{len(results)} succeeded -> {args.out}/")
    failed = [r for r in results if not r.ok]
    if failed:
        print("Failed:")
        for r in failed:
            print(f"  - {r.name}: {r.note}")
    with log_path.open("a", encoding="utf-8") as log:
        print(f"outcome: {n_ok}/{len(results)} succeeded", file=log)
    return 2 if failed or any(r.delivery_error for r in results) else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Extraction interrupted.", file=sys.stderr)
        raise SystemExit(130)
