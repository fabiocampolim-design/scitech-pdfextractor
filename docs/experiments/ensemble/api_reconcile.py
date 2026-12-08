# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Large-batch LLM reconciliation via the Anthropic API's Batch endpoint.

Used automatically by ensemble.py when a run is estimated at more than 50
articles AND an API key is available (ANTHROPIC_API_KEY, or `ant auth
login`). Below that threshold, reconciliation happens interactively in the
current Claude Code session instead -- see reconcile.py's docstring. This
script exists specifically for the "unattended, over months, more than a
handful of papers" case, where an interactive session isn't the point.

Uses the Batch API (POST /v1/messages/batches) rather than one-off calls:
this reconciliation work is not latency-sensitive (it runs after extraction,
which already took minutes per paper), and batching is 50% cheaper per
token -- the right tradeoff for "don't mind conversion spending" at volume,
not despite it.

Structured outputs (output_config.format) constrain every response to the
same decision schema reconcile.py's prompt asks for -- this doesn't relax
the hallucination guardrail (the prompt's select-or-refuse constraint still
does the real work), it just guarantees the response parses instead of
occasionally drifting from the requested JSON shape.

Model: claude-opus-5 (Anthropic's default recommendation as of this
writing -- see README for how to override). Adaptive thinking, effort
configurable (default "high"; this is a lot of small, low-stakes factual
picks, not a task that benefits from "max").

Usage:
    python api_reconcile.py submit  <manifest_dir>   # gather flagged blocks
                                                       # across all papers,
                                                       # submit one batch,
                                                       # save batch_id
    python api_reconcile.py poll    <manifest_dir>   # check status; on
                                                       # completion, write
                                                       # per-paper results
                                                       # files reconcile.py
                                                       # can apply

Resumable by design: submit writes the batch_id to
<manifest_dir>/api_batch_state.json before anything else, so a crash after
submission just means re-running `poll` later -- the batch keeps processing
on Anthropic's side regardless of whether this process is alive.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import anthropic
from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
from anthropic.types.messages.batch_create_params import Request

from reconcile import RECONCILE_SYSTEM_PROMPT

DECISION_SCHEMA = {
    "type": "object",
    "properties": {
        "decision": {"type": "string", "enum": ["mineru", "marker", "repaired", "uncertain"]},
        "final_text": {"type": "string", "description": "The reconciled LaTeX/text. Omit or empty if decision is 'uncertain'."},
        "rationale": {"type": "string", "description": "One short sentence."},
    },
    "required": ["decision", "final_text", "rationale"],
    "additionalProperties": False,
}

DEFAULT_MODEL = "claude-opus-5"


def find_state_path(manifest_dir: Path) -> Path:
    return manifest_dir / "api_batch_state.json"


def gather_all_requests(manifest_dir: Path) -> list[dict]:
    """Collect every <paper>_reconcile_requests.json in manifest_dir into
    one flat list, namespacing each block_id with its paper so they stay
    unique across the whole batch."""
    all_requests = []
    for req_file in sorted(manifest_dir.glob("*_reconcile_requests.json")):
        paper_name = req_file.stem.replace("_reconcile_requests", "")
        blocks = json.loads(req_file.read_text(encoding="utf-8"))
        for b in blocks:
            all_requests.append({**b, "paper": paper_name, "custom_id": f"{paper_name}::{b['block_id']}"})
    return all_requests


def build_request(block: dict, model: str, effort: str) -> Request:
    user_content = (
        f"Region: page {block['page']}, kind: {block['kind']}\n"
        f"Flagged because: {block['reason_flagged']}\n\n"
        f"Candidate A (mineru):\n{block['candidates']['mineru']!r}\n\n"
        f"Candidate B (marker):\n{block['candidates']['marker']!r}"
    )
    return Request(
        custom_id=block["custom_id"],
        params=MessageCreateParamsNonStreaming(
            model=model,
            max_tokens=1024,
            system=RECONCILE_SYSTEM_PROMPT,
            thinking={"type": "adaptive"},
            output_config={
                "effort": effort,
                "format": {"type": "json_schema", "schema": DECISION_SCHEMA},
            },
            messages=[{"role": "user", "content": user_content}],
        ),
    )


def cmd_submit(manifest_dir: Path, model: str, effort: str) -> int:
    state_path = find_state_path(manifest_dir)
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        print(f"A batch is already in flight: {state['batch_id']} (submitted {state['submitted_at']}).")
        print("Run 'poll' to check it, or delete api_batch_state.json to submit a fresh one.")
        return 1

    requests = gather_all_requests(manifest_dir)
    if not requests:
        print("No *_reconcile_requests.json files found -- nothing to reconcile.")
        return 0

    print(f"{len(requests)} flagged blocks across "
          f"{len(set(r['paper'] for r in requests))} papers. Submitting batch (model={model}, effort={effort}) ...")

    client = anthropic.Anthropic()
    batch_requests = [build_request(r, model, effort) for r in requests]
    batch = client.messages.batches.create(requests=batch_requests)

    state_path.write_text(json.dumps({
        "batch_id": batch.id,
        "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "n_requests": len(requests),
        "model": model,
    }, indent=2), encoding="utf-8")

    print(f"Submitted: {batch.id}")
    print("Most batches finish within an hour (max 24h). Run 'poll' any time -- "
          "this is resumable, so it's safe to close this process now.")
    return 0


def cmd_poll(manifest_dir: Path) -> int:
    state_path = find_state_path(manifest_dir)
    if not state_path.exists():
        print("No batch in flight -- run 'submit' first.")
        return 1
    state = json.loads(state_path.read_text(encoding="utf-8"))

    client = anthropic.Anthropic()
    batch = client.messages.batches.retrieve(state["batch_id"])
    print(f"Status: {batch.processing_status} "
          f"(succeeded={batch.request_counts.succeeded}, errored={batch.request_counts.errored}, "
          f"processing={batch.request_counts.processing})")

    if batch.processing_status != "ended":
        print("Not done yet. Run 'poll' again later.")
        return 0

    by_paper: dict[str, list[dict]] = {}
    n_uncertain_parse = 0
    for result in client.messages.batches.results(state["batch_id"]):
        paper, block_id = result.custom_id.split("::", 1)
        if result.result.type != "succeeded":
            by_paper.setdefault(paper, []).append({
                "block_id": block_id, "decision": "uncertain",
                "rationale": f"batch request {result.result.type}",
            })
            continue
        text = next((b.text for b in result.result.message.content if b.type == "text"), "")
        try:
            decision = json.loads(text)
        except json.JSONDecodeError:
            n_uncertain_parse += 1
            decision = {"decision": "uncertain", "rationale": "response did not parse as JSON"}
        by_paper.setdefault(paper, []).append({"block_id": block_id, **decision})

    for paper, results in by_paper.items():
        out_path = manifest_dir / f"{paper}_reconcile_results.json"
        out_path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  {paper}: {len(results)} results -> {out_path}")

    if n_uncertain_parse:
        print(f"Note: {n_uncertain_parse} responses didn't parse and were marked uncertain for manual review.")

    state_path.unlink()
    print("Done. Run ensemble.py's merge step to apply these results.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["submit", "poll"])
    ap.add_argument("manifest_dir", type=Path)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--effort", default="high", choices=["low", "medium", "high", "xhigh", "max"])
    args = ap.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        print("error: no ANTHROPIC_API_KEY set (and no `ant auth login` profile detected by the SDK).", file=sys.stderr)
        print("This script is for the large-batch (>50 article) path -- see README.", file=sys.stderr)
        return 1

    args.manifest_dir.mkdir(parents=True, exist_ok=True)
    if args.command == "submit":
        return cmd_submit(args.manifest_dir, args.model, args.effort)
    else:
        return cmd_poll(args.manifest_dir)


if __name__ == "__main__":
    raise SystemExit(main())
