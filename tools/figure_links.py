# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Keep engine-generated image references usable when a Markdown file moves."""
import filecmp
import os
from pathlib import Path
import re
import shutil
from urllib.parse import quote, unquote, urlsplit, urlunsplit


# Generated Markdown uses inline images, or HTML img elements. Keep the alt
# text, title, surrounding markup and literal Markdown examples untouched.
_IMAGE = re.compile(
    r"(?P<code>^(?: {0,3})(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}(?P=fence)[`~]*[ \t]*$|\Z)"
    r"|^(?: {4}|\t)[^\n]*|(?P<ticks>`+)[^\n]+?(?P=ticks))"
    r"|!\[(?:\\.|[^\]\\])*\]\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<bare>(?:[^\s()\\]|\\.|\([^()\s]*\))+))"
    r"|<img\b[^>]*?\bsrc\s*=\s*(?P<quote>[\"'])(?P<html>.*?)(?P=quote)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)


def image_urls(text, relocate):
    def replace(m):
        if m["code"]:
            return m[0]
        group = next(k for k in ("angle", "bare", "html") if m[k] is not None)
        original = m[group]
        if original.lower().startswith("data:"):
            return m[0]
        uri = urlsplit(original)
        if not uri.path or uri.scheme or uri.netloc or uri.path.startswith("/"):
            return m[0]
        path = Path(unquote(re.sub(r"\\([()])", r"\1", uri.path)))
        moved = relocate(path)
        if moved == path:
            return m[0]
        value = urlunsplit(("", "", quote(moved.as_posix(), safe="/-._~"), uri.query, uri.fragment))
        start = m.start(group) - m.start()
        return m[0][:start] + value + m[0][start + len(original):]
    return _IMAGE.sub(replace, text)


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
