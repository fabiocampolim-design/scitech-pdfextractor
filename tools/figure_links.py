# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Keep engine-generated image references usable when a Markdown file moves."""
import filecmp
import html
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from postprocess import HTML_ATTRIBUTE
from review_figures import HTML_TAGS, definitions, images as markdown_images


def image_urls(text, relocate):
    def moved_url(original):
        if original.lower().startswith("data:"):
            return original
        try:
            uri = urlsplit(original)
        except ValueError:
            return original
        if not uri.path or uri.scheme or uri.netloc or uri.path.startswith("/"):
            return original
        path = Path(unquote(re.sub(r"\\([()])", r"\1", uri.path)))
        moved = relocate(path)
        if moved == path:
            return original
        return urlunsplit(("", "", quote(moved.as_posix(), safe="/-._~"), uri.query, uri.fragment))

    def srcset(value):
        # A data URI can contain commas: URLs end at whitespace, and a
        # trailing comma ends a candidate without a descriptor.
        changes = []
        pos = 0
        while pos < len(value):
            while pos < len(value) and (value[pos].isspace() or value[pos] == ","):
                pos += 1
            start = pos
            while pos < len(value) and not value[pos].isspace():
                pos += 1
            end = pos
            while end > start and value[end - 1] == ",":
                end -= 1
            if end > start:
                replacement = moved_url(value[start:end])
                if replacement != value[start:end]:
                    changes.append((start, end, replacement))
            if end == pos:
                while pos < len(value) and value[pos] != ",":
                    pos += 1
        for a, b, replacement in reversed(changes):
            value = value[:a] + replacement + value[b:]
        return value

    changes = []
    for image in markdown_images(text, definitions([text])):
        if image.html_tag:
            for tag in HTML_TAGS.finditer(text, image.start, image.end):
                if (tag["name"] or "").lower() not in ("img", "source"):
                    continue
                for attribute in HTML_ATTRIBUTE.finditer(text, tag.start(), tag.end()):
                    name = attribute[1].lower()
                    group = next((n for n in (2, 3, 4) if attribute[n] is not None), None)
                    if name not in ("src", "srcset") or group is None:
                        continue
                    original = html.unescape(attribute[group])
                    replacement = srcset(original) if name == "srcset" else moved_url(original)
                    if replacement != original:
                        replacement = html.escape(replacement, quote=True)
                        if group == 4:
                            replacement = '"' + replacement + '"'
                        changes.append((*attribute.span(group), replacement))
        else:
            replacement = moved_url(image.url)
            if replacement == image.url:
                continue
            if image.dest:
                changes.append((*image.dest, replacement))
            else:
                # Expand this image occurrence only. A shared definition can
                # also serve an ordinary link whose destination must stay literal.
                changes.append((image.start, image.end, image.with_file(text, replacement)))
    for a, b, replacement in sorted(changes, reverse=True):
        text = text[:a] + replacement + text[b:]
    return text


def mineru_asset(path, stem):
    if path.parts[:1] == ("images",):
        return Path(stem + "_assets", *path.parts[1:])
    return path


def copy_markdown(source, destination, copied_assets=None):
    """Rebase relative URLs from the engine directory to this published copy."""
    def relocate(path):
        if copied_assets and path.parts[:1] == (copied_assets,):
            return path
        return Path(os.path.relpath(source.parent / path, destination.parent))
    text = source.read_text(encoding="utf-8")
    moved = image_urls(text, relocate)
    if text == moved:
        shutil.copyfile(source, destination)
    else:
        destination.write_text(moved, encoding="utf-8")


def link_native_images(assets, images):
    """Make raw images/ URLs usable without overwriting a different image."""
    for source in assets.rglob("*"):
        if not source.is_file():
            continue
        dest = images / source.relative_to(assets)
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.symlink_to(os.path.relpath(source, dest.parent))
        except FileExistsError:
            if not dest.is_file() or not filecmp.cmp(source, dest, shallow=False):
                raise FileExistsError(f"conflicting native image {dest}; use the permanent run directory")
