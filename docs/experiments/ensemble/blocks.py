# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Common block representation for merging structured output from
multiple PDF extraction tools.

The whole point of this module: never touch raw Markdown strings when
merging. Markdown text-diffing is exactly how you break a LaTeX formula or
a table apart mid-command. Instead, each tool's *structured* export (which
already has page number + bounding box + block type) gets normalized into
the same `Block` shape, in fractional page coordinates (0..1) so tools
that render at different internal resolutions are still comparable.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import fitz  # pymupdf


@dataclass
class Block:
    source: str          # "mineru" | "marker"
    page: int             # 0-indexed
    bbox: tuple[float, float, float, float]  # fractional (x0,y0,x1,y1)
    kind: str              # normalized: "text" | "equation" | "table" | "other"
    text: str              # the actual content (markdown/LaTeX/HTML snippet)
    raw_type: str = ""     # the tool's own label, kept for debugging
    order: int = 0         # position in that tool's reading order


MINERU_KIND_MAP = {
    "equation": "equation",
    "interline_equation": "equation",
    "inline_equation": "equation",
    "table": "table",
    "text": "text",
    "header": "text",
    "list": "text",
}
MARKER_KIND_MAP = {
    "Equation": "equation",
    "Table": "table",
    "TableCell": "table",
    "Text": "text",
    "SectionHeader": "text",
}


def _page_sizes(pdf_path: Path) -> list[tuple[float, float]]:
    doc = fitz.open(pdf_path)
    sizes = [(p.rect.width, p.rect.height) for p in doc]
    doc.close()
    return sizes


def load_mineru_blocks(content_list_path: Path, pdf_path: Path) -> list[Block]:
    """Parse MinerU's <name>_content_list.json. bbox is in that document's
    internal raster pixel space, not PDF points -- normalize per-page using
    the max extent actually seen on that page (MinerU renders each page at
    a fixed raster size we don't otherwise get told, so back it out from
    the data itself: the page's own blocks won't exceed its raster bounds
    by more than a rounding pixel or two)."""
    data = json.loads(content_list_path.read_text(encoding="utf-8"))

    # First pass: find each page's max raster extent from its own blocks.
    page_extent: dict[int, list[float]] = {}
    for b in data:
        p = b.get("page_idx", 0)
        bbox = b.get("bbox")
        if not bbox:
            continue
        ext = page_extent.setdefault(p, [0.0, 0.0])
        ext[0] = max(ext[0], bbox[2])
        ext[1] = max(ext[1], bbox[3])

    blocks = []
    for i, b in enumerate(data):
        bbox = b.get("bbox")
        if not bbox:
            continue
        p = b.get("page_idx", 0)
        w, h = page_extent.get(p, [1.0, 1.0])
        if w <= 0 or h <= 0:
            continue
        raw_type = b.get("type", "text")
        kind = MINERU_KIND_MAP.get(raw_type, "other")
        text = b.get("text", "")
        blocks.append(Block(
            source="mineru",
            page=p,
            bbox=(bbox[0] / w, bbox[1] / h, bbox[2] / w, bbox[3] / h),
            kind=kind,
            text=text,
            raw_type=raw_type,
            order=i,
        ))
    return blocks


def load_marker_blocks(marker_json_path: Path) -> list[Block]:
    """Parse Marker's --output_format json tree. Marker gives bbox in real
    PDF points per page, and each Page node carries its own bbox (0,0,W,H),
    so normalization is exact rather than inferred."""
    data = json.loads(marker_json_path.read_text(encoding="utf-8"))
    blocks: list[Block] = []
    order = [0]

    def walk(node: dict, page_idx: int, page_wh: tuple[float, float] | None):
        bt = node.get("block_type")
        if bt == "Page":
            pb = node.get("bbox") or [0, 0, 612, 792]
            page_wh = (pb[2] - pb[0], pb[3] - pb[1])
            page_idx = node.get("page_number", page_idx) or page_idx
        elif bt and page_wh:
            bbox = node.get("bbox")
            html = node.get("html", "") or ""
            if bbox and html.strip():
                w, h = page_wh
                kind = MARKER_KIND_MAP.get(bt, "other" if bt not in ("PageHeader", "PageFooter") else "skip")
                if kind != "skip":
                    blocks.append(Block(
                        source="marker",
                        page=page_idx,
                        bbox=(bbox[0] / w, bbox[1] / h, bbox[2] / w, bbox[3] / h),
                        kind=kind,
                        text=html,
                        raw_type=bt,
                        order=order[0],
                    ))
                    order[0] += 1
        for child in node.get("children") or []:
            walk(child, page_idx, page_wh)

    page_counter = [0]

    def walk_top(node: dict):
        for child in node.get("children") or []:
            if child.get("block_type") == "Page":
                walk(child, page_counter[0], None)
                page_counter[0] += 1
            else:
                walk_top(child)

    walk_top(data)
    return blocks


LATEX_ENV_RE = re.compile(r"\\(?:frac|sum|int|sqrt|left|right|partial|hbar)")


def strip_latex(text: str) -> str:
    """Pull inline/display LaTeX out of Marker's <math> HTML wrapper, or
    MinerU's $$...$$ wrapper, down to the bare LaTeX for comparison."""
    m = re.search(r"<math[^>]*>(.*?)</math>", text, re.DOTALL)
    if m:
        return m.group(1).strip()
    stripped = text.strip()
    stripped = re.sub(r"^\${1,2}|\${1,2}$", "", stripped).strip()
    stripped = re.sub(r"\\tag\{[^}]*\}", "", stripped)
    return stripped
