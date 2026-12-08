# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Ensemble PDF extraction: run MinerU + Marker on the same document, merge
their structured output at the block level (never touching raw Markdown
text -- see blocks.py), and flag anything the deterministic rule can't
resolve confidently for either LLM reconciliation or manual review.

This is a lateral experiment alongside the main pipeline
(pipeline/extract.py, MinerU alone) -- not a replacement.
Compare their outputs before deciding whether the added cost and
complexity of running two tools is worth it for your papers.

Resumable: every stage (triage, each tool's extraction, merge, LLM pass) is
recorded in <out>/manifest.json. Re-running the same command after a crash
or a Ctrl-C picks up where it left off instead of redoing expensive
extraction work.

Usage:
    python ensemble.py paper.pdf --out results/
    python ensemble.py papers_dir/ --out results/
    python ensemble.py papers_dir/ --out results/ --llm-merge
    python ensemble.py paper.pdf --out results/ --force-marker-scanned

Env vars (only needed on a machine without Docker, matching the workaround
documented in the main pipeline's README):
    SURYA_INFERENCE_BACKEND=llamacpp
    LLAMA_CPP_BINARY=<path to llama-server.exe>
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from blocks import load_marker_blocks, load_mineru_blocks
from manifest import Manifest
from merge import MergedBlock, deterministic_merge, needs_review
from reconcile import apply_reconciliation_results, write_reconciliation_requests
from triage import classify


def find_pdfs(input_path: Path) -> list[Path]:
    if input_path.is_file():
        return [input_path]
    return sorted(input_path.rglob("*.pdf"))


def load_file_list(list_path: Path) -> list[Path]:
    """Explicit list of PDF paths (JSON array of strings), for cases where
    the corpus spans multiple directories or you've already deduped it --
    walking a single directory tree isn't always the shape the input comes
    in."""
    paths = json.loads(list_path.read_text(encoding="utf-8"))
    return [Path(p) for p in paths]


# Flat timeouts don't scale to this corpus: page counts range from 4 to 164
# in the same batch. A 21-page, 353-formula paper legitimately needed ~1000s
# for MinerU alone -- a flat 900s cap misclassified several genuinely large
# (not hung) papers as failures. Scale by page count instead, with a floor
# for the fixed per-paper overhead (model init, etc).
MINERU_SEC_PER_PAGE = 60
MINERU_TIMEOUT_FLOOR_S = 900
MARKER_SEC_PER_PAGE = 150   # marker's CPU equation OCR is the slower of the two
MARKER_TIMEOUT_FLOOR_S = 1800


def _timeout_for(n_pages: int, sec_per_page: int, floor_s: int) -> int:
    return max(floor_s, n_pages * sec_per_page)


def _run_with_hard_timeout(cmd: list[str], timeout_s: int, log_path: Path) -> tuple[int | None, str]:
    """subprocess.run(timeout=...) does not reliably fire on Windows when the
    child spawns its own grandchildren (mineru and marker both do, via local
    model-server workers): killing the immediate child doesn't release
    stdout/stderr pipe handles the grandchildren inherited, so Python's
    internal read-to-EOF blocks forever and the TimeoutExpired exception
    never actually gets raised. Confirmed live: a 900s timeout sat for 78+
    minutes with no exception. Two changes fix it -- redirect to a real file
    instead of PIPE (nothing to deadlock on), and on timeout kill the whole
    process TREE via `taskkill /T /F`, not just the immediate child."""
    # Both tools' first-run-of-a-model check-in with Hugging Face Hub over
    # the network. Confirmed live, twice: that check can hang indefinitely
    # (stdout stops right after the "unauthenticated requests" warning, near
    # -zero CPU for 35+ minutes) rather than timing out on its own. Since
    # every model here has already been downloaded in prior successful runs,
    # force offline mode -- nothing left that needs the network at this point.
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
    with open(log_path, "w", encoding="utf-8", errors="replace") as logf:
        proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT, env=env)
        try:
            returncode = proc.wait(timeout=timeout_s)
            return returncode, ""
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                            capture_output=True)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
            return None, f"timed out after {timeout_s}s (process tree killed)"


def run_mineru(pdf_path: Path, work_dir: Path, timeout_s: int) -> tuple[Path | None, str]:
    """Returns (path to <name>_content_list.json or None, error detail)."""
    mineru_bin = shutil.which("mineru") or str(Path(sys.executable).parent / "Scripts" / "mineru.exe")
    cmd = [mineru_bin, "-p", str(pdf_path), "-o", str(work_dir), "-b", "pipeline"]
    log_path = work_dir / "mineru_stdout.log"
    returncode, timeout_err = _run_with_hard_timeout(cmd, timeout_s, log_path)
    if timeout_err:
        return None, timeout_err
    if returncode != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-500:] if log_path.exists() else ""
        return None, f"exit {returncode}: {tail}"
    name = pdf_path.stem
    candidate = work_dir / name / "auto" / f"{name}_content_list.json"
    if not candidate.exists():
        return None, f"exit 0 but expected output missing: {candidate}"
    return candidate, ""


def run_marker(pdf_path: Path, work_dir: Path, timeout_s: int) -> tuple[Path | None, str]:
    """Returns (path to <name>.json or None, error detail)."""
    marker_bin = shutil.which("marker_single")
    if not marker_bin:
        return None, "marker_single not found on PATH"
    cmd = [marker_bin, str(pdf_path), "--output_dir", str(work_dir), "--output_format", "json"]
    log_path = work_dir / "marker_stdout.log"
    returncode, timeout_err = _run_with_hard_timeout(cmd, timeout_s, log_path)
    if timeout_err:
        return None, timeout_err
    if returncode != 0:
        tail = log_path.read_text(encoding="utf-8", errors="replace")[-500:] if log_path.exists() else ""
        return None, f"exit {returncode}: {tail}"
    name = pdf_path.stem
    candidate = work_dir / name / f"{name}.json"
    if not candidate.exists():
        return None, f"exit 0 but expected output missing: {candidate}"
    return candidate, ""


def reassemble_markdown(merged: list[MergedBlock]) -> str:
    ordered = sorted(merged, key=lambda mb: (mb.page, mb.order))
    parts = []
    for mb in ordered:
        if mb.kind == "table":
            parts.append(mb.text)
        elif mb.kind == "equation":
            parts.append(mb.text)
        else:
            parts.append(mb.text)
    return "\n\n".join(p for p in parts if p and p.strip())


def write_review_report(pdf_name: str, merged: list[MergedBlock], out_path: Path):
    flagged = [mb for mb in merged if needs_review(mb)]
    lines = [f"# Review report: {pdf_name}", "", f"{len(flagged)} block(s) need a look:", ""]
    for mb in flagged:
        lines.append(f"## {mb.block_id} (page {mb.page}, {mb.kind}, confidence={mb.confidence})")
        lines.append(f"- reason: {mb.note}")
        lines.append(f"- mineru: `{mb.mineru_text[:200]}`")
        lines.append(f"- marker: `{mb.marker_text[:200]}`")
        lines.append(f"- chosen ({mb.chosen_source}): `{mb.text[:200]}`")
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return len(flagged)


def process_one(pdf_path: Path, out_dir: Path, manifest: Manifest, force_marker_scanned: bool) -> dict:
    name = pdf_path.stem
    work_dir = out_dir / ".work" / name
    work_dir.mkdir(parents=True, exist_ok=True)
    stats = {"name": name}

    if not manifest.is_done(name, "triage"):
        tri = classify(pdf_path, force_marker_scanned)
        manifest.record(name, "triage", "ok", is_scanned=tri.is_scanned,
                         run_marker=tri.run_marker, reason=tri.reason, n_pages=tri.n_pages)
        print(f"  triage: {tri.reason}")
    triage_data = manifest.data[name]["stages"]["triage"]
    run_marker_flag = triage_data["run_marker"]
    n_pages = triage_data.get("n_pages")
    if n_pages is None:
        # Manifest entries recorded before n_pages was added to triage --
        # silently defaulting to 1 here previously defeated the whole
        # page-scaled timeout (confirmed live: every such paper's timeout
        # computed to the 900s floor regardless of actual size, and 4
        # genuinely large papers failed repeatedly, ~900s apart, as a
        # result). Cheap enough to just re-read the real page count.
        import fitz
        with fitz.open(pdf_path) as doc:
            n_pages = len(doc)
        triage_data["n_pages"] = n_pages
        manifest.save()
    mineru_timeout = _timeout_for(n_pages, MINERU_SEC_PER_PAGE, MINERU_TIMEOUT_FLOOR_S)
    marker_timeout = _timeout_for(n_pages, MARKER_SEC_PER_PAGE, MARKER_TIMEOUT_FLOOR_S)

    if not manifest.is_done(name, "extract:mineru"):
        t0 = time.time()
        content_list, err = run_mineru(pdf_path, work_dir, mineru_timeout)
        if content_list is None:
            manifest.record(name, "extract:mineru", "failed", error=err)
            stats["error"] = f"mineru extraction failed: {err}"
            return stats
        manifest.record(name, "extract:mineru", "ok", path=str(content_list), elapsed=time.time() - t0)
    stage = manifest.data[name]["stages"]["extract:mineru"]
    if stage["status"] != "ok":
        stats["error"] = f"mineru extraction failed (recorded): {stage.get('error', '')}"
        return stats
    mineru_json_path = Path(stage["path"])

    marker_json_path = None
    if run_marker_flag:
        if not manifest.is_done(name, "extract:marker"):
            t0 = time.time()
            mjson, err = run_marker(pdf_path, work_dir, marker_timeout)
            if mjson is None:
                manifest.record(name, "extract:marker", "failed", error=err)
            else:
                manifest.record(name, "extract:marker", "ok", path=str(mjson), elapsed=time.time() - t0)
        stage = manifest.data[name]["stages"].get("extract:marker", {})
        if stage.get("status") == "ok":
            marker_json_path = Path(stage["path"])

    mineru_blocks = load_mineru_blocks(mineru_json_path, pdf_path)
    marker_blocks = load_marker_blocks(marker_json_path) if marker_json_path else []

    merged = deterministic_merge(mineru_blocks, marker_blocks)
    manifest.record(name, "merge", "ok", n_blocks=len(merged), n_flagged=sum(needs_review(m) for m in merged))

    reconcile_dir = out_dir / ".reconcile"
    reconcile_dir.mkdir(exist_ok=True)
    write_reconciliation_requests(merged, reconcile_dir / f"{name}_reconcile_requests.json")

    results_path = reconcile_dir / f"{name}_reconcile_results.json"
    if results_path.exists():
        merged = apply_reconciliation_results(merged, results_path)
        manifest.record(name, "llm_merge", "ok")

    md = reassemble_markdown(merged)
    (out_dir / f"{name}.md").write_text(md, encoding="utf-8")
    n_review = write_review_report(name, merged, out_dir / f"{name}_review.md")

    stats.update(n_blocks=len(merged), n_flagged_for_review=n_review, marker_used=marker_json_path is not None)
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input", type=Path, nargs="?", help="a PDF file or a directory to search recursively")
    ap.add_argument("--file-list", type=Path, help="JSON array of PDF paths, as an alternative to 'input' "
                                                     "when the corpus spans multiple directories")
    ap.add_argument("--out", type=Path, default=Path("ensemble_out"))
    ap.add_argument("--force-marker-scanned", action="store_true")
    ap.add_argument("--llm-merge", action="store_true",
                     help="After the deterministic pass, prepare flagged blocks for LLM reconciliation "
                          "(writes .reconcile/<name>_reconcile_requests.json for each paper). "
                          "For >50 papers with ANTHROPIC_API_KEY set, follow up with api_reconcile.py. "
                          "Otherwise, hand the request files to a live Claude Code session.")
    ap.add_argument("--large-batch-threshold", type=int, default=50)
    args = ap.parse_args()

    if args.file_list:
        pdfs = load_file_list(args.file_list)
    elif args.input:
        pdfs = find_pdfs(args.input)
    else:
        print("error: provide either an input path or --file-list", file=sys.stderr)
        return 1
    if not pdfs:
        print("error: no PDFs found", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    manifest = Manifest(args.out)

    all_stats = []
    for i, pdf in enumerate(pdfs, 1):
        print(f"[{i}/{len(pdfs)}] {pdf.name}")
        all_stats.append(process_one(pdf, args.out, manifest, args.force_marker_scanned))

    if args.llm_merge:
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))
        if len(pdfs) > args.large_batch_threshold and has_key:
            print(f"\n{len(pdfs)} papers > {args.large_batch_threshold}-paper threshold, API key found:")
            print(f"  python api_reconcile.py submit {args.out / '.reconcile'}")
            print(f"  python api_reconcile.py poll   {args.out / '.reconcile'}   # (repeat until done)")
            print(f"  python ensemble.py {args.input} --out {args.out} --llm-merge   # re-run to apply results")
        else:
            print(f"\n{len(pdfs)} papers (threshold {args.large_batch_threshold}) or no API key: "
                  "reconciling in the current session.")
            print(f"  Request files are in {args.out / '.reconcile'}/*_reconcile_requests.json")
            print("  Ask Claude Code to read and resolve them per reconcile.py's prompt, "
                  "then re-run this command to apply the results.")

    n_ok = sum(1 for s in all_stats if "error" not in s)
    print(f"\n{n_ok}/{len(all_stats)} succeeded -> {args.out}/")
    for s in all_stats:
        if "error" in s:
            print(f"  FAILED {s['name']}: {s['error']}")
        else:
            print(f"  {s['name']}: {s['n_blocks']} blocks, {s['n_flagged_for_review']} flagged, "
                  f"marker={'yes' if s['marker_used'] else 'no'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
