# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Carry part-local cleanup evidence into an assembled MinerU reading."""
import copy
from collections import Counter
import json
import os
from pathlib import Path
import re

from postprocess import _furniture_lines


def _surviving_blocks(fragments, blocks):
    """Do not reassign already removed part occurrences to a different part."""
    if not blocks:
        return blocks
    retained = []
    for text, _ in fragments:
        marker = re.match(r"<!-- PDF pages (\d+)-(\d+) -->", text)
        if marker is None:
            # Without a part boundary the native occurrences cannot be anchored.
            continue
        start, end = map(int, marker.groups())
        local = [block for block in blocks if type(block.get("page_idx")) is int
                 and start - 1 <= block["page_idx"] < end]
        expected = Counter((block.get("text") or "").strip() for block in local)
        surviving = Counter(line.strip() for line in text.split("\n"))
        retained.extend(block for block in local
                        if surviving[(block.get("text") or "").strip()] ==
                        expected[(block.get("text") or "").strip()])
    return retained


def write_book_cleanup(destination, fragments, blocks):
    """Write an assembled draft and locate part and furniture proposals.

    Fragments are (published text including its page marker, native MD path).
    Each original proposal keeps its raw line and source file. Delivered line
    hints are separate from the original part offsets. Furniture remains in the
    reading until a reviewer decides its occurrence.
    """
    assembled = "\n\n".join(text for text, _ in fragments) + "\n"
    furniture_suggestions = []
    removed = _furniture_lines(assembled, _surviving_blocks(fragments, blocks), furniture_suggestions)
    lines = assembled.split("\n")
    line_map, kept = {}, []
    for number, line in enumerate(lines, 1):
        if number not in removed:
            kept.append(line)
            line_map[number] = len(kept)
    proposals = []
    offset = 0
    for text, source in fragments:
        source = Path(source)
        part_lines = text.split("\n")
        cleanup = source.with_suffix(".cleanup.json")
        if cleanup.is_file():
            payload = json.loads(cleanup.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not isinstance(payload.get("suggestions"), list):
                raise ValueError("A part has an invalid cleanup report.")
            raw = source.with_suffix(".raw.md")
            if not raw.is_file():
                raw = source
            raw_lines = raw.read_text(encoding="utf-8").split("\n")
            for original in payload["suggestions"]:
                if (not isinstance(original, dict) or not isinstance(original.get("original"), str)
                        or not original["original"] or type(original.get("line")) is not int):
                    raise ValueError("A part has an invalid cleanup proposal.")
                proposal = copy.deepcopy(original)
                choices = []
                for match in re.finditer(re.escape(proposal["original"]), text):
                    first = offset + text.count("\n", 0, match.start()) + 1
                    last = offset + text.count("\n", 0, match.end() - 1) + 1
                    if all(n in line_map for n in range(first, last + 1)):
                        choices.append((first, last))
                if not choices:
                    continue
                raw_line = proposal["line"]
                context = raw_lines[raw_line - 1].strip() if 0 < raw_line <= len(raw_lines) else ""
                narrowed = [span for span in choices if context and context in lines[span[0] - 1]]
                if narrowed:
                    choices = narrowed
                proposal["source_markdown"] = Path(os.path.relpath(raw, destination.parent)).as_posix()
                first = line_map[min(span[0] for span in choices)]
                last = line_map[max(span[1] for span in choices)]
                if len(choices) == 1 and first == last:
                    proposal["delivered_line"] = first
                else:
                    proposal["delivered_range"] = [first, last]
                    if len(choices) > 1:
                        proposal["position_uncertain"] = True
                proposals.append(proposal)
        offset += len(part_lines) + 1
    assembly = destination.with_suffix(".assembled.md")
    for proposal in furniture_suggestions:
        if proposal["line"] not in line_map:
            continue
        proposal = dict(proposal, source_markdown=assembly.name,
                        delivered_line=line_map[proposal["line"]])
        proposals.append(proposal)
    destination.parent.mkdir(parents=True, exist_ok=True)
    assembly.write_text(assembled, encoding="utf-8")
    destination.write_text("\n".join(kept), encoding="utf-8")
    destination.with_suffix(".cleanup.json").write_text(json.dumps(dict(
        source_markdown=assembly.name, suggestions=proposals,
        furniture=len(removed)), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
