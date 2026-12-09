# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Locate images in engine Markdown so a reviewer can replace one occurrence."""

from dataclasses import dataclass
import html
from pathlib import PurePosixPath
import re
from urllib.parse import unquote, urlsplit

from postprocess import HTML_ATTRIBUTE, _destination_end, markdown_spans


TAG_BODY = r"""(?=[\s/>])(?:[^'"<>]|'[^']*'|"[^"]*")*>"""
PICTURE = r"<picture\b[^>]*>.*?</picture\s*>"
HTML_TAGS = re.compile(r"<!--.*?(?:-->|\Z)|<(?P<name>[a-z][\w:-]*)" + TAG_BODY, re.I | re.S)
TOKEN = re.compile(
    r"^ {0,3}(?P<fence>`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}(?P=fence)[`~]*[ \t]*\r?$|\Z)"
    r"|(?P<indent>^(?: {4}|\t)[^\n]*)|(?<![\\`])(?P<ticks>`+)(?!`)(?:(?!\n[ \t]*\n).)+?(?<!`)(?P=ticks)(?!`)"
    r"|<!--.*?(?:-->|\Z)|\\[^\n]"
    r"|^ {0,3}\[(?P<label>(?:\\.|[^\[\]\\\n])+)\]:[ \t]*(?:\n[ \t]*)?"
    r"|(?P<table><table\b[^>]*>.*?(?:</table\s*>|\Z))"
    r"|(?P<picture>" + PICTURE + r")|(?P<tag><(?:img|source)" + TAG_BODY + r")|(?P<image>!\[)",
    re.I | re.S | re.M,
)
END = re.compile(r"""(?:\s+(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\((?:\\.|[^()\\])*\)))?\s*\)""")
SPACE = re.compile(r"\s*")
REF = re.compile(r"\[((?:\\.|[^\[\]\\])*)\]")


def label_key(label):
    return " ".join(label.casefold().split())


def address(raw):
    return html.unescape(re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", raw))


def definitions(parts):
    result = {}
    for text in parts:
        if "]:" not in text:
            continue
        for m in TOKEN.finditer(text):
            if m["label"]:
                end = _destination_end(text, m.end())
                if end > m.end():
                    result.setdefault(label_key(m["label"]), address(text[m.end():end].strip("<>")))
    return result


@dataclass(frozen=True)
class Image:
    start: int
    end: int
    url: str
    alt: str
    dest: tuple | None
    html_tag: bool = False
    other_sources: tuple = ()

    def with_file(self, text, path):
        if self.dest:
            a, b = self.dest
            if self.html_tag and text[a - 1] not in ("'", '"'):
                path = '"' + path + '"'
            return text[self.start:a] + path + text[b:self.end]
        if self.html_tag:
            return f'<img src="{path}" alt="{html.escape(self.alt, quote=True)}">'
        return f"![{self.alt}]({path})"


def markdown_image(text, m, refs):
    i = m.end()
    depth = 1
    while i < len(text) and depth:
        if text[i] == "\\":
            i += 2
            continue
        depth += (text[i] == "[") - (text[i] == "]")
        i += 1
    if depth:
        return None
    alt = text[m.end():i - 1]
    if text.startswith("(", i):
        start = SPACE.match(text, i + 1).end()
        stop = _destination_end(text, start)
        closing = END.match(text, stop)
        if closing:
            if text.startswith("<", start) and stop > start:
                start += 1
                stop -= 1
            return Image(m.start(), closing.end(), address(text[start:stop]), alt, (start, stop))
    ref = REF.match(text, i)
    name = label_key((ref[1] if ref else "") or alt)
    if name in refs:
        return Image(m.start(), ref.end() if ref else i, refs[name], alt, None)
    return None


def html_image(text, start, end):
    attrs = {}
    for a in HTML_ATTRIBUTE.finditer(text, start, end):
        group = next((n for n in (2, 3, 4) if a[n] is not None), None)
        if group:
            attrs.setdefault(a[1].lower(), (html.unescape(a[group]), a.span(group)))
    src, span = attrs.get("src", ("", None))
    candidates = [part.split()[0] for part in attrs.get("srcset", ("",))[0].split(",") if part.strip()]
    if not src and candidates:
        src = candidates.pop(0)
    return Image(start, end, src, attrs.get("alt", ("", None))[0],
                 None if "srcset" in attrs else span, True, tuple(candidates))


def html_images(text, start, end):
    consumed = start
    for tag in HTML_TAGS.finditer(text, start, end):
        if tag.start() < consumed:
            continue
        kind = (tag["name"] or "").lower()
        if kind == "picture":
            close = re.search(r"</picture\s*>", text[tag.end():end], re.I)
            if close:
                stop = tag.end() + close.end()
                children = list(html_images(text, tag.end(), stop))
                if children:
                    sources = [url for child in children for url in (child.url, *child.other_sources)]
                    alt = next((child.alt for child in children if child.alt), "")
                    yield Image(tag.start(), stop, sources[0], alt, None, True, tuple(sources[1:]))
                consumed = stop
        elif kind == "img" or (kind == "source" and re.search(r"\ssrcset\s*=", tag[0], re.I)):
            yield html_image(text, tag.start(), tag.end())


def images(text, refs):
    protected = iter((m.start(), m.end()) for m in markdown_spans(text)
                     if m.lastgroup in ("inline", "display", "bracket"))
    math_region = next(protected, None)
    pos = 0
    while match := TOKEN.search(text, pos):
        while math_region and math_region[1] <= match.start():
            math_region = next(protected, None)
        if math_region and math_region[0] <= match.start() < math_region[1]:
            pos = math_region[1]
            continue
        pos = match.end()
        if match["indent"]:
            # Four spaces continue a list paragraph; they do not necessarily
            # introduce a code block. Preserve offsets into the original text.
            preceding = next((line for line in reversed(text[:match.start()].splitlines())
                              if line.strip() and not line.startswith((" ", "\t"))), "")
            marker = re.match(r" {0,3}(?:[-*+]|\d{1,9}[.)])\s+", preceding)
            indent = len(match[0]) - len(match[0].lstrip(" \t"))
            if marker and indent < marker.end() + 4:
                pos = match.start() + indent
        elif match["image"]:
            image = markdown_image(text, match, refs)
            if image:
                pos = image.end
                yield image
        elif match["tag"] or match["table"] or match["picture"]:
            yield from html_images(text, match.start(), pos)


def asset_name(url):
    try:
        uri = urlsplit(url)
    except ValueError:
        return None
    if uri.scheme or uri.netloc:
        return None
    parts = PurePosixPath(unquote(uri.path)).parts
    if len(parts) == 2 and parts[0] == "assets" and re.fullmatch(r"[\w.-]+", parts[1]):
        return parts[1]
    return None


def packaged(image, assets):
    names = [asset_name(url) for url in (image.url, *image.other_sources)]
    return names if all(name and (assets / name).is_file() for name in names) else []


def preview(text, refs=None):
    refs = definitions([text]) if refs is None else refs
    parts = []
    start = 0
    for image in images(text, refs):
        if name := asset_name(image.url):
            parts.extend((text[start:image.start], image.with_file(text, "/asset/" + name)))
            start = image.end
    return "".join(parts) + text[start:]


def review_definitions(state):
    return definitions(item[field] for section in state["sections"] for item in section["items"]
                       if item.get("included", True) for field in ("text", "description"))


def missing(item, refs, assets):
    if item.get("included", True):
        for field in ("text", "description"):
            for image in images(item[field], refs):
                if not packaged(image, assets):
                    yield field, image


def upload_suffix(data):
    if not isinstance(data, bytes):
        raise ValueError("Choose a local image file.")
    for prefix, suffix in ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"),
                           (b"GIF87a", "gif"), (b"GIF89a", "gif"), (b"BM", "bmp")):
        if data.startswith(prefix):
            return suffix
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "webp"
    raise ValueError("Choose a PNG, JPEG, GIF, WebP or BMP image.")
