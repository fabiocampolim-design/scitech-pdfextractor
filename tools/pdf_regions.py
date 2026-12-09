# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Build retry PDFs and identify their engine, crop and raster evidence."""
import hashlib
import json
import os
from pathlib import Path

import pymupdf

from book_extract import (command_sources, configuration_files, digest_file, inventory,
                          launcher_pdf_identity, runtime_identity)
from engines import _engine_environment, _values, effective_configuration, engine_definition

ROOT = Path(__file__).resolve().parents[1]
RETRY_SCHEMA = 1


def raster_settings(dpi=200, color_mode="rgb"):
    if type(dpi) is not int or not 36 <= dpi <= 600:
        raise ValueError("OCR resolution must be an integer from 36 to 600 dpi.")
    if color_mode not in ("rgb", "gray"):
        raise ValueError("OCR colour mode must be rgb or gray.")
    return {"dpi": dpi, "color_mode": color_mode}


def retry_identity(engine, registry, source_hash, locations, kind, *, force_ocr=False,
                   dpi=200, color_mode="rgb", full_pages=False, matching_text=""):
    values = _values(engine, registry)
    environment = _engine_environment(engine, values)
    python = registry.env_python(engine.env)
    identity = dict(
        schema=RETRY_SCHEMA, original_pdf_sha256=source_hash, locations=locations,
        kind=kind, force_ocr=force_ocr, full_pages=full_pages,
        matching_text=matching_text if full_pages else "",
        raster=raster_settings(dpi, color_mode) if force_ocr else None,
        engine=engine_definition(engine), paths=registry.paths, interpreter=str(python),
        interpreter_sha256=digest_file(python) if python.is_file() else None,
        runtime=runtime_identity(python, environment),
        source_pdf_runtime=launcher_pdf_identity(),
        command_sources={name: digest for name, digest in command_sources(engine, registry).items()
                         if Path(name).suffix.lower() in (".py", ".sh", ".ps1", ".json", ".toml", ".yaml", ".yml", ".ini", ".cfg")
                         or os.access(name, os.X_OK)},
        configuration_files=configuration_files([*values.values(),
                              *(environment[key] for key in engine.environment)]),
        sources={name: digest_file(ROOT / name) for name in (
            "tools/pdf_regions.py", "tools/review_state.py", "tools/review_document.py", "tools/engines.py",
            "tools/postprocess.py", "tools/latexnorm.py", "tools/figure_links.py",
            "pipeline/extract.py", "pipeline/engine_adapter.py")},
    )
    effective = effective_configuration(environment, values.values(),
                                        (*engine.environment, *engine.identity_environment))
    identity["effective_environment"] = effective["environment"]
    identity["configuration_files"].update(effective["configuration_files"])
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return key, identity


def _exterior_text_redactions(page, rect):
    """Choose exterior glyph slivers without touching any intersecting glyph.

    MuPDF removes a whole glyph when any part touches a text redaction. Image
    redactions therefore run separately. In the rare case that an exterior
    glyph is wholly covered by an intersecting glyph box, use a raster input.
    """
    raw = page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT &
                        ~pymupdf.TEXT_MEDIABOX_CLIP & ~pymupdf.TEXT_PRESERVE_IMAGES,
                        clip=pymupdf.INFINITE_RECT())
    boxes = [pymupdf.Rect(char["bbox"]) for block in raw["blocks"]
             for line in block.get("lines", []) for span in line["spans"] for char in span["chars"]]
    kept = [box for box in boxes if box.intersects(rect)]
    redactions = []
    for box in boxes:
        if box.intersects(rect) or box.is_empty:
            continue
        pieces = [box]
        for protected in kept:
            remaining = []
            for piece in pieces:
                overlap = piece & protected
                if overlap.is_empty:
                    remaining.append(piece)
                    continue
                remaining.extend(area for area in (
                    pymupdf.Rect(piece.x0, piece.y0, piece.x1, overlap.y0),
                    pymupdf.Rect(piece.x0, overlap.y1, piece.x1, piece.y1),
                    pymupdf.Rect(piece.x0, overlap.y0, overlap.x0, overlap.y1),
                    pymupdf.Rect(overlap.x1, overlap.y0, piece.x1, overlap.y1)) if not area.is_empty)
            pieces = remaining
        if not pieces:
            return None
        area = max(pieces, key=lambda p: p.get_area())
        # Stay clear of shared floating-point box boundaries.
        inset = min(area.width, area.height, 0.01) / 4
        redactions.append(area + (inset, inset, -inset, -inset))
    return redactions


def region_requires_raster(page, bbox, *, full_pages=False):
    """Predict the actual derived input so retry selection can require OCR."""
    if full_pages:
        return False
    rect = pymupdf.Rect(*[c * n / 1000 for c, n in
                         zip(bbox, (page.rect.width, page.rect.height) * 2)])
    return bool(page.rotation) or _exterior_text_redactions(page, rect) is None


def prepare_regions(source, destination, locations, *, force_ocr=False, dpi=200,
                    color_mode="rgb", full_pages=False):
    """Keep displayed source coordinates; forced inputs contain only page images."""
    if force_ocr:
        raster_settings(dpi, color_mode)
    pages, cues, sent = [], [], set()
    with pymupdf.open(source) as doc, pymupdf.open() as clipped:
        if not isinstance(locations, list) or not locations:
            raise ValueError("Choose at least one source region.")
        for loc in locations:
            box = loc.get("bbox") if isinstance(loc, dict) else None
            if (not isinstance(loc, dict) or type(loc.get("page")) is not int or
                    not 1 <= loc["page"] <= len(doc) or not isinstance(box, list) or len(box) != 4 or
                    not all(type(n) in (float, int) and 0 <= n <= 1000 for n in box) or
                    box[0] >= box[2] or box[1] >= box[3]):
                raise ValueError("Choose a valid, nonempty source region inside its page.")
        for loc in locations:
            page = doc[loc["page"] - 1]
            width, height = page.rect.width, page.rect.height
            requested = pymupdf.Rect(*[c * n / 1000 for c, n in
                                      zip(loc["bbox"], (width, height, width, height))])
            cues.append(page.get_text("text", clip=requested * page.derotation_matrix))
            if full_pages and page.number in sent:
                continue
            rect = page.rect if full_pages else requested
            rasterized = force_ocr or (page.rotation != 0 and not full_pages)
            text_redactions = None
            if not rasterized and not full_pages:
                text_redactions = _exterior_text_redactions(page, rect)
                rasterized = text_redactions is None
            translation = pymupdf.Matrix(1, 0, 0, 1, -rect.x0, -rect.y0)
            detail = dict(source_page=loc["page"], source_rotation=page.rotation,
                          source_rect=list(rect), source_space="displayed PDF points",
                          requested_regions=[entry for entry in locations if entry["page"] == loc["page"]]
                          if full_pages else [loc],
                          input_page=len(clipped) + 1, source_to_input=list(translation),
                          pdf_to_input=list(page.rotation_matrix * translation), rasterized=rasterized)
            if rasterized:
                resolution = dpi if force_ocr else 144
                colorspace = pymupdf.csGRAY if force_ocr and color_mode == "gray" else pymupdf.csRGB
                pix = page.get_pixmap(clip=rect, dpi=resolution, colorspace=colorspace, alpha=False)
                scale = resolution / 72
                target = clipped.new_page(width=rect.width if force_ocr else max(1, rect.width),
                                          height=rect.height if force_ocr else max(1, rect.height))
                if force_ocr:
                    # Pixel bounds are rounded outwards by the renderer. Place
                    # those pixels at their source scale; the PDF page clips the
                    # fractional edge rather than stretching the selected crop.
                    image_rect = pymupdf.Rect(pix.x / scale - rect.x0, pix.y / scale - rect.y0,
                                             (pix.x + pix.width) / scale - rect.x0,
                                             (pix.y + pix.height) / scale - rect.y0)
                    target.insert_image(image_rect, stream=pix.tobytes("png"), keep_proportion=False)
                    detail["raster_to_input"] = [1 / scale, 0, 0, 1 / scale, image_rect.x0, image_rect.y0]
                else:
                    target.insert_image(target.rect, stream=pix.tobytes("png"))
                pixels = pymupdf.Matrix(scale, 0, 0, scale, -pix.x, -pix.y)
                detail.update(dpi=resolution, color_mode="gray" if pix.n == 1 else "rgb",
                              pixel_width=pix.width, pixel_height=pix.height,
                              source_to_raster=list(pixels), pdf_to_raster=list(page.rotation_matrix * pixels))
            elif full_pages:
                clipped.insert_pdf(doc, from_page=page.number, to_page=page.number)
            else:
                target = clipped.new_page(width=max(1, rect.width), height=max(1, rect.height))
                if page.get_contents():
                    # show_pdf_page clips rendering, but imports the complete
                    # source text layer. Remove exterior text and image pixels
                    # in a disposable page before handing it to other backends.
                    with pymupdf.open() as native:
                        native.insert_pdf(doc, from_page=page.number, to_page=page.number)
                        selected = native[0]
                        w, h = selected.rect.width, selected.rect.height
                        outside = ([0, 0, w, rect.y0], [0, rect.y1, w, h],
                                   [0, rect.y0, rect.x0, rect.y1], [rect.x1, rect.y0, w, rect.y1])
                        for bounds in outside:
                            area = pymupdf.Rect(bounds)
                            if not area.is_empty:
                                selected.add_redact_annot(area, fill=False, cross_out=False)
                        selected.apply_redactions(images=2, graphics=0, text=1)
                        for area in text_redactions:
                            selected.add_redact_annot(area, fill=False, cross_out=False)
                        selected.apply_redactions(images=0, graphics=0, text=0)
                        with pymupdf.open(stream=native.tobytes(garbage=4), filetype="pdf") as cleaned:
                            target.show_pdf_page(target.rect, cleaned, 0, clip=rect)
            pages.append(detail)
            sent.add(page.number)
        clipped.save(destination)
    return dict(pages=pages), cues


def retry_inventory(folder):
    return {key: value for key, value in inventory(folder).items() if key != "attempt.json"}


def cached_attempt(work, key, assets):
    """An atomic manifest and every retained file must agree before reuse."""
    root = work / "retries"
    for path in sorted(root.glob("*/*/attempt.json"), reverse=True):
        try:
            folder = path.parent
            if any(p.is_symlink() for p in (path, folder, folder.parent)):
                continue
            attempt = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(attempt, dict) or not attempt.get("ok") or
                    attempt.get("cache_key") != key or not attempt.get("cacheable") or
                    type(attempt.get("selectable")) is not bool or
                    not isinstance(attempt.get("result_note"), str) or
                    not isinstance(attempt.get("cache_identity"), dict) or
                    not isinstance(attempt.get("assets"), dict) or
                    attempt.get("artifacts") != retry_inventory(folder)):
                continue
            identity = attempt["cache_identity"]
            if hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest() != key:
                continue
            if (attempt.get("engine") != identity.get("engine", {}).get("key") or
                    attempt.get("locations") != identity.get("locations") or
                    attempt.get("force_ocr") != identity.get("force_ocr") or
                    attempt.get("original_pdf_sha256") != identity.get("original_pdf_sha256")):
                continue
            if attempt.get("input_sha256") != digest_file(folder / "region.pdf"):
                continue
            if any(not isinstance(name, str) or Path(name).name != name or
                   Path(name).stem != digest or
                   not (assets / name).is_file() or (assets / name).is_symlink() or
                   digest_file(assets / name) != digest for name, digest in attempt.get("assets", {}).items()):
                continue
            candidate = (folder / "candidate.md").read_text(encoding="utf-8")
            if not candidate.strip():
                continue
            return folder, attempt, candidate
        except (OSError, ValueError, UnicodeError):
            continue
    return None
