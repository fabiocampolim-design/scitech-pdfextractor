# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Verified page-part checkpoints and assembly within a full-document run."""
from __future__ import annotations

import copy
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from engines import (DEFAULT_TIMEOUT, RunResult, _engine_environment, _values, effective_configuration,
                     engine_definition, has_markdown_content, render_template, run_engine)
from review_figures import TOKEN as FIGURE_TOKEN, definitions, images
from postprocess import HTML_ATTRIBUTE, _destination_end

SCHEMA = 1
ROOT = Path(__file__).resolve().parents[1]


def runtime_identity(interpreter, environment=None):
    """Generic dependency identity from the interpreter that actually runs the engine."""
    code = ("import importlib.metadata as m,json,sys; "
            "print(json.dumps({'python':sys.version,'distributions':"
            "sorted((d.metadata.get('Name',''),d.version) for d in m.distributions())}))")
    try:
        result = subprocess.run([str(interpreter), "-c", code], capture_output=True,
                                text=True, timeout=30, check=True, env=environment)
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        # The engine can still report its own availability; unverifiable runtimes
        # never qualify for reuse.
        return None


def launcher_pdf_identity():
    """The launcher, as well as the engine, determines sliced PDF bytes."""
    import pymupdf

    return dict(pymupdf=pymupdf.VersionBind, mupdf=pymupdf.VersionFitz)


def extraction_sources():
    return {name: digest_file(ROOT / name) for name in (
        "pipeline/extract.py", "pipeline/engine_adapter.py", "tools/engines.py",
        "tools/book_extract.py", "tools/book_cleanup.py", "tools/postprocess.py", "tools/latexnorm.py",
        "tools/figure_links.py", "tools/review_figures.py")}


def command_sources(engine, reg):
    values = _values(engine, reg)
    environment = _engine_environment(engine, values)
    result = {}
    for index, argument in enumerate(engine.command):
        if any(token in argument for token in ("{pdf}", "{out}", "{stem}")):
            continue
        rendered = render_template(argument, values)
        path = Path(rendered)
        if index == 0 and not path.is_file():
            resolved = shutil.which(rendered, path=environment["PATH"])
            path = Path(resolved) if resolved else path
        if path.is_file():
            result[str(path)] = digest_file(path)
    return result


def configuration_files(values):
    """Fingerprint recorded configuration files without reading whole model trees."""
    files = {}
    for value in values:
        if not isinstance(value, str) or not value:
            continue
        path = Path(value).expanduser()
        try:
            if path.is_file():
                files[str(path)] = digest_file(path)
        except (OSError, ValueError):
            # Keep an unreadable configuration distinct from a verified file.
            files["unreadable:" + hashlib.sha256(str(path).encode()).hexdigest()] = None
    return files


def plan_pages(pdf, pages=None, part_pages=None):
    """Validate the single PDF without writing; return inclusive physical ranges."""
    import pymupdf

    if not pdf.is_file() or pdf.suffix.lower() != ".pdf":
        raise ValueError("Page extraction requires a single PDF file")
    if part_pages is not None and part_pages < 1:
        raise ValueError("--part-pages must be positive")
    with pymupdf.open(pdf) as doc:
        if doc.needs_pass:
            raise ValueError("Page extraction requires an unlocked PDF")
        count = len(doc)
    start, end = 1, count
    if pages is not None:
        match = re.fullmatch(r"([1-9]\d*)-([1-9]\d*)", pages.strip())
        if not match:
            raise ValueError("--pages must be START-END using one-based inclusive pages")
        start, end = map(int, match.groups())
    if not 1 <= start <= end <= count:
        raise ValueError(f"Page range must satisfy 1 <= START <= END <= {count}")
    size = part_pages or end - start + 1
    return [[n, min(n + size - 1, end)] for n in range(start, end + 1, size)], count


def digest_file(path):
    fingerprint = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            fingerprint.update(chunk)
    return fingerprint.hexdigest()


def config_for(args, engine, reg, multi, direct_binary=None):
    settings = {"schema": SCHEMA, "source_pdf_runtime": launcher_pdf_identity()}
    if multi:
        settings.update(mode="registry", engine=engine_definition(engine), paths=reg.paths,
                        interpreter=str(reg.env_python(engine.env)))
        interpreter = reg.env_python(engine.env)
        environment = _engine_environment(engine, _values(engine, reg))
        settings["command_sources"] = command_sources(engine, reg)
        configured = [*_values(engine, reg).values()]
    else:
        settings.update(mode="direct", **{name: getattr(args, name) for name in
                        ("quick", "lang", "retries", "fallback", "no_blocks")},
                        interpreter=sys.executable, binary=direct_binary)
        interpreter = Path(sys.executable)
        environment = dict(os.environ)
        configured = []
    settings["interpreter_sha256"] = digest_file(interpreter) if interpreter.is_file() else None
    settings["runtime"] = runtime_identity(interpreter, environment)
    settings.update(effective_configuration(environment, configured,
                                            (*engine.environment, *engine.identity_environment) if multi else ()))
    settings["extraction_sources"] = extraction_sources()
    # Changing a direct executable at the same path must not reuse old output.
    if direct_binary:
        settings["binary_sha256"] = digest_file(Path(direct_binary))
    fingerprint = hashlib.sha256(json.dumps(settings, sort_keys=True).encode()).hexdigest()
    return settings, fingerprint


def contained_file(folder, value):
    """Validate an artifact name, including every directory in its path."""
    if folder.is_symlink():
        raise ValueError("Part cache directories cannot be symlinks")
    if not isinstance(value, str) or not value or "\0" in value:
        raise ValueError("Invalid part artifact path")
    relative = Path(value)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Part artifact path escapes its engine directory")
    path = folder / relative
    for candidate in (path, *path.parents):
        if candidate == folder:
            break
        if candidate.is_symlink():
            raise ValueError("Part cache artifacts cannot be symlinks")
    if not path.resolve().is_relative_to(folder.resolve()) or not path.is_file():
        raise ValueError(f"Missing or outside part artifact: {value}")
    return path


def inventory(folder):
    result = {}
    for directory, dirs, files in os.walk(folder, followlinks=False):
        root = Path(directory)
        if any((root / name).is_symlink() for name in dirs):
            raise ValueError("Part cache directories cannot be symlinks")
        for name in files:
            path = root / name
            relative = path.relative_to(folder).as_posix()
            if relative == "part.json":
                continue
            if not stat.S_ISREG(path.lstat().st_mode):
                raise ValueError("Part cache artifacts must be regular files")
            result[relative] = {"sha256": digest_file(path), "bytes": path.stat().st_size}
    return result


def materialize_native_links(folder):
    """Keep native image aliases usable while making saved evidence self-contained."""
    for path in folder.rglob("*"):
        if not path.is_symlink():
            continue
        target = path.resolve()
        if not target.is_relative_to(folder.resolve()) or not target.is_file():
            raise ValueError("Engine output contains an outside or directory symlink")
        data = target.read_bytes()
        path.unlink()
        path.write_bytes(data)


def local_image(folder, base, url, warnings=None):
    uri = urlsplit(url)
    if uri.scheme or uri.netloc:
        if uri.scheme == "file":
            raise ValueError("Local image URLs must belong to the part")
        return None
    if not uri.path:
        if warnings is not None:
            warnings.append(dict(url=url, reason="Image placeholder has no packaged file"))
        return None
    source = base / unquote(uri.path)
    try:
        relative = source.resolve().relative_to(folder.resolve()).as_posix()
    except ValueError as exc:
        raise ValueError("Image path escapes the part engine directory") from exc
    for candidate in (source, *source.parents):
        if candidate == folder:
            break
        if candidate.is_symlink():
            raise ValueError("Part cache image paths cannot be symlinks")
    if not source.exists():
        if warnings is not None:
            warnings.append(dict(url=url, reason="Image file is missing from the part"))
        return None
    return contained_file(folder, relative)


def read_blocks(folder, record, length, warnings=None):
    if record.get("sidecar") is None:
        return None
    path = contained_file(folder, record["sidecar"])
    blocks = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(blocks, list):
        raise ValueError("A part sidecar must be a block list")
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("A part sidecar must contain block objects")
        page = block.get("page_idx")
        if "page_idx" in block and (type(page) is not int or not 0 <= page < length):
            raise ValueError("Part block page_idx falls outside the extracted range")
        if block.get("img_path"):
            if not isinstance(block["img_path"], str):
                raise ValueError("A block image path must be a string")
            local_image(folder, path.parent, block["img_path"], warnings)
    return blocks


def usable_part_content(folder, markdown, text):
    """Unresolved figure syntax alone cannot supply a whole-book reading."""
    ignored = []
    for image in images(text, definitions([text])):
        available = False
        for url in (image.url, *image.other_sources):
            uri = urlsplit(url)
            if uri.scheme or uri.netloc or local_image(folder, markdown.parent, url) is not None:
                available = True
        if not available:
            ignored.append((image.start, image.end))
    for match in FIGURE_TOKEN.finditer(text):
        if match["label"]:
            end = _destination_end(text, match.end())
            stop = text.find("\n", end)
            ignored.append((match.start(), len(text) if stop < 0 else stop))
    for start, end in sorted(ignored, reverse=True):
        text = text[:start] + text[end:]
    return has_markdown_content(text)


def verify_checkpoint(folder, source_hash, pages, config_hash):
    path = contained_file(folder, "part.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(record, dict) or record.get("schema") != SCHEMA or
            record.get("status") != "succeeded" or record.get("sha256") != source_hash or
            record.get("pages") != pages or record.get("config_hash") != config_hash or
            not isinstance(record.get("engine"), str) or not record["engine"] or
            not isinstance(record.get("producer_run_id"), str) or not record["producer_run_id"] or
            not isinstance(record.get("config"), dict) or "sidecar" not in record or
            not isinstance(record.get("artifacts"), dict)):
        raise ValueError("Part checkpoint identity does not match")
    recorded_config = hashlib.sha256(json.dumps(record["config"], sort_keys=True).encode()).hexdigest()
    if recorded_config != config_hash:
        raise ValueError("Part checkpoint settings do not match their fingerprint")
    if inventory(folder) != record["artifacts"]:
        raise ValueError("Part artifacts changed or are incomplete")
    md = contained_file(folder, record.get("markdown"))
    text = md.read_text(encoding="utf-8")
    if not has_markdown_content(text) and not (record.get("empty") is True and
                                               record.get("producer_kind") == "verified_blank_source"):
        raise ValueError("Empty part Markdown")
    warnings = []
    for image in images(text, definitions([text])):
        for url in (image.url, *image.other_sources):
            local_image(folder, md.parent, url, warnings)
    read_blocks(folder, record, pages[1] - pages[0] + 1, warnings)
    if record.get("warnings", []) != warnings:
        raise ValueError("Part image warnings do not match the retained reading")
    if record.get("usable", True) != usable_part_content(folder, md, text):
        raise ValueError("Part usability does not match the retained reading")
    return record


def reuse_part(history, destination, source_hash, pages, config_hash, expected_engine=None):
    pattern = f"*/parts/{destination.parent.name}/{destination.name}/part.json"
    for manifest in sorted(history.glob(pattern), reverse=True):
        source = manifest.parent
        if source == destination:
            continue
        try:
            current = source
            while current != history:
                if current.is_symlink():
                    raise ValueError("Part cache ancestors cannot be symlinks")
                current = current.parent
            if not source.resolve().is_relative_to(history.resolve()):
                raise ValueError("Part cache directory escapes its document history")
            checked = verify_checkpoint(source, source_hash, pages, config_hash)
            if expected_engine is not None and checked["engine"] != expected_engine:
                # A transient primary failure must remain retryable even when
                # that attempt retained a valid fallback reading.
                continue
            with tempfile.TemporaryDirectory(prefix=".reuse-", dir=destination.parent) as tmp:
                staged = Path(tmp) / "engine"
                shutil.copytree(source, staged, symlinks=True)
                record = verify_checkpoint(staged, source_hash, pages, config_hash)
                staged.rename(destination)
            return record
        except (OSError, ValueError, UnicodeError):
            # Saved evidence is optional: damaged or partially copied data is rerun.
            continue
    return None


def checkpoint(folder, run, pages, settings, config_hash, result, *, blank_source=False):
    materialize_native_links(folder)
    markdown = result.md_path.absolute().relative_to(folder.absolute()).as_posix()
    sidecar = result.sidecar_path.absolute().relative_to(folder.absolute()).as_posix() if result.sidecar_path else None
    record = dict(schema=SCHEMA, status="succeeded", sha256=run.metadata["sha256"], pages=pages,
                  config=settings, config_hash=config_hash, engine=result.engine,
                  producer_run_id=run.metadata["run_id"], markdown=markdown, sidecar=sidecar,
                  artifacts=inventory(folder), empty=not has_markdown_content(result.md_path.read_text(encoding="utf-8")),
                  producer_kind="verified_blank_source" if blank_source else "engine")
    warnings = []
    text = result.md_path.read_text(encoding="utf-8")
    for image in images(text, definitions([text])):
        for url in (image.url, *image.other_sources):
            local_image(folder, result.md_path.parent, url, warnings)
    read_blocks(folder, record, pages[1] - pages[0] + 1, warnings)
    record["warnings"] = warnings
    record["usable"] = usable_part_content(folder, result.md_path, text)
    temporary = folder / "part.tmp"
    temporary.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(folder / "part.json")
    try:
        verify_checkpoint(folder, run.metadata["sha256"], pages, config_hash)
    except (OSError, ValueError, UnicodeError):
        (folder / "part.json").unlink()
        raise
    return record


def packaged_image(source, folder, assets):
    if assets is None:
        return source
    destination = assets / source.resolve().relative_to(folder.resolve())
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    return destination


def rebase_url(url, source, destination, folder, assets):
    target = local_image(folder, source.parent, url)
    if target is None:
        return url
    target = packaged_image(target, folder, assets)
    uri = urlsplit(url)
    relative = Path(os.path.relpath(target, destination.parent)).as_posix()
    return urlunsplit(("", "", quote(relative, safe="/-._~"), uri.query, uri.fragment))


def rebase_html(fragment, source, destination, folder, assets):
    for attribute in reversed(list(HTML_ATTRIBUTE.finditer(fragment))):
        name = attribute[1].lower()
        if name not in ("src", "srcset"):
            continue
        group = next((n for n in (2, 3, 4) if attribute[n] is not None), None)
        if group is None:
            continue
        value = html.unescape(attribute[group])
        if name == "src":
            value = rebase_url(value, source, destination, folder, assets)
        else:
            candidates = []
            for candidate in value.split(","):
                fields = candidate.strip().split(maxsplit=1)
                if fields:
                    fields[0] = rebase_url(fields[0], source, destination, folder, assets)
                candidates.append(" ".join(fields))
            value = ", ".join(candidates)
        start, end = attribute.span(group)
        value = html.escape(value, quote=True)
        if group == 4:
            value = '"' + value + '"'
        fragment = fragment[:start] + value + fragment[end:]
    return fragment


def rebase_markdown(text, source, destination, folder, assets):
    for image in reversed(list(images(text, definitions([text])))):
        if image.html_tag:
            replacement = rebase_html(text[image.start:image.end], source, destination, folder, assets)
        else:
            url = rebase_url(image.url, source, destination, folder, assets)
            if url == image.url:
                continue
            replacement = image.with_file(text, url)
        text = text[:image.start] + replacement + text[image.end:]
    return text


def assemble(run, engine, parts, destination):
    texts, fragments, blocks, has_blocks = [], [], [], True
    for part in parts:
        evidence = next(item for item in part["engines"].values()
                        if item["ok"] and item["engine"] == engine)
        folder = run.directory / evidence["directory"]
        record = evidence["checkpoint"]
        md = folder / record["markdown"]
        start, end = part["pages"]
        assets = run.directory / (run.pdf.stem + "_assets") / folder.parent.name / engine
        text = rebase_markdown(md.read_text(encoding="utf-8"), md, destination, folder, assets)
        texts.append(f"<!-- PDF pages {start}-{end} -->\n\n" + text.rstrip())
        fragments.append((texts[-1], md))
        local_blocks = read_blocks(folder, record, end - start + 1)
        if local_blocks is None:
            has_blocks = False
            continue
        for original in local_blocks:
            block = copy.deepcopy(original)
            if "page_idx" in block:
                block["page_idx"] += start - 1
            if block.get("img_path"):
                source = folder / record["sidecar"]
                image = local_image(folder, source.parent, block["img_path"])
                if image is not None:
                    image = packaged_image(image, folder, assets)
                    block["img_path"] = Path(os.path.relpath(image, destination.parent)).as_posix()
            blocks.append(block)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if engine == "mineru":
        from book_cleanup import write_book_cleanup

        write_book_cleanup(destination, fragments, blocks if has_blocks else None)
    else:
        destination.write_text("\n\n".join(texts) + "\n", encoding="utf-8")
    if has_blocks:
        destination.with_suffix(".blocks.json").write_text(
            json.dumps(blocks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return blocks if has_blocks else None


def blank_source_part(pdf):
    """Require absent content objects and a white render before skipping a part."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        for page in doc:
            if (page.get_text().strip() or page.get_images(full=True) or page.get_drawings() or
                    page.first_annot is not None or page.first_widget is not None):
                return False
            # Shadings and patterns can paint a plate without appearing in the
            # text, image or drawing inventories.
            pix = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY, alpha=False)
            if not pix.is_unicolor or pix.samples[:1] != b"\xff":
                return False
        return True


def extract_book(run, args, selection, reg, multi, direct_runner, direct_binary=None):
    """Return (primary engine, aggregate RunResults, note), checkpointing each success."""
    import pymupdf

    ranges, count = plan_pages(run.pdf, args.pages, args.part_pages)
    book = {"schema": SCHEMA, "page_count": count, "parts": []}
    run.save(page_ranges=ranges, book=book)
    history = run.directory.parent
    configured = [(e.key, e, *config_for(args, e, reg, True)) for e in selection] if multi else [
        ("direct", None, *config_for(args, None, reg, False, direct_binary))]
    for pages in ranges:
        start, end = pages
        part_dir = run.directory / "parts" / f"{start:06d}-{end:06d}"
        part_dir.mkdir(parents=True)
        part = {"pages": pages, "engines": {}}
        book["parts"].append(part)
        run.save(book=book)
        pdf = part_dir / "part.pdf"
        blank_source = None
        for slot, engine, settings, config_hash in configured:
            folder = part_dir / slot
            saved = reuse_part(history, folder, run.metadata["sha256"], pages, config_hash,
                               engine.key if multi else ("quick" if args.quick else "mineru")) if (
                args.resume and settings["runtime"] is not None and
                all(value is not None for value in settings["configuration_files"].values())) else None
            reused = saved is not None
            elapsed, note = 0.0, "verified part reuse" if saved else ""
            if saved is None:
                if not pdf.exists():
                    with pymupdf.open(run.pdf) as source, pymupdf.open() as excerpt:
                        excerpt.insert_pdf(source, from_page=start - 1, to_page=end - 1)
                        excerpt.save(pdf)
                if blank_source is None:
                    blank_source = blank_source_part(pdf)
                folder.mkdir()
                if blank_source:
                    md = folder / "part.md"
                    md.write_text("", encoding="utf-8")
                    result = RunResult(engine.key if multi else ("quick" if args.quick else "mineru"),
                                       True, 0.0, md, "verified blank source pages; no engine extraction needed")
                elif multi:
                    result = run_engine(engine, pdf, folder, reg, timeout=getattr(args, "timeout", DEFAULT_TIMEOUT))
                else:
                    t0 = time.monotonic()
                    direct = direct_runner(pdf, folder, quick=args.quick, lang=args.lang,
                                           retries=args.retries, fallback=args.fallback,
                                           keep_blocks=not args.no_blocks, raw=False,
                                           mineru_binary=direct_binary,
                                           timeout=getattr(args, "timeout", DEFAULT_TIMEOUT))
                    sidecar = folder / "part.blocks.json"
                    result = RunResult(direct.mode, direct.ok, time.monotonic() - t0,
                                       folder / "part.md" if direct.ok else None, direct.note,
                                       sidecar if sidecar.is_file() else None)
                elapsed, note = result.elapsed, result.note
                if not result.ok and result.note == "empty or comment-only Markdown":
                    note += "; source pages contain content; no usable reading was delivered"
                if result.ok and result.md_path:
                    try:
                        saved = checkpoint(folder, run, pages, settings, config_hash, result,
                                           blank_source=blank_source)
                    except (OSError, ValueError, UnicodeError) as exc:
                        note = f"Part evidence is unusable: {exc}"
            evidence = dict(engine=saved["engine"] if saved else (engine.key if engine else result.engine),
                            ok=saved is not None, note=note, elapsed=elapsed,
                            directory=folder.relative_to(run.directory).as_posix(),
                            reused=reused)
            if saved:
                evidence.update(producer_run_id=saved["producer_run_id"], checkpoint=saved,
                                empty=saved.get("empty", False), producer_kind=saved.get("producer_kind", "engine"),
                                warnings=saved.get("warnings", []))
                if saved.get("warnings"):
                    evidence["note"] += f"; {len(saved['warnings'])} image packaging warning(s)"
            part["engines"][slot] = evidence
            run.save(book=book)
    complete = None
    for part in book["parts"]:
        engines = [e["engine"] for e in part["engines"].values() if e["ok"]]
        complete = engines if complete is None else [e for e in complete if e in engines]
    empty_engines = [key for key in complete if not any(
        e["ok"] and e["engine"] == key and e["checkpoint"].get("usable", True)
        for p in book["parts"] for e in p["engines"].values())]
    complete = [key for key in complete if key not in empty_engines]
    all_keys = list(dict.fromkeys(e["engine"] for p in book["parts"] for e in p["engines"].values()))
    records = [RunResult(key, key in complete,
                         sum(e["elapsed"] for p in book["parts"] for e in p["engines"].values() if e["engine"] == key),
                         None, "complete" if key in complete else "one or more parts failed") for key in all_keys]
    if not complete:
        if empty_engines:
            return None, records, "No usable whole-book reading: completed parts are empty or contain only unresolved image placeholders"
        producers = []
        if not multi:
            producers = [f"pages {p['pages'][0]}-{p['pages'][1]}: {e['engine']}"
                         for p in book["parts"] for e in p["engines"].values() if e["ok"]]
        note = "No engine succeeded for every page part"
        if len({e["engine"] for p in book["parts"] for e in p["engines"].values() if e["ok"]}) > 1 and producers:
            note += "; mixed part producers (" + "; ".join(producers) + "). Use --resume to retry fallback parts with the primary engine"
        return None, records, note
    primary = complete[0]
    primary_blocks = assemble(run, primary, book["parts"], run.directory / (run.pdf.stem + ".md"))
    mds = {}
    for key in complete:
        destination = run.directory / (run.pdf.stem + ".alt") / (key + ".md")
        assemble(run, key, book["parts"], destination)
        mds[key] = destination.read_text(encoding="utf-8")
        next(r for r in records if r.engine == key).md_path = destination
    note = f"{len(ranges)} page parts; complete engines: {', '.join(complete)}"
    warnings = sum(len(e.get("warnings", [])) for p in book["parts"]
                   for e in p["engines"].values() if e["ok"] and e["engine"] in complete)
    if warnings:
        note += f"; {warnings} image packaging warning(s); inspect part checkpoints"
    if len(complete) > 1:
        from compare import compare, render_report

        skip = {e.key: {"display"} for e in selection if not e.formulas}
        try:
            report = compare(mds, primary, primary_blocks if primary == "mineru" else None, skip)
            rendered = render_report(report, run.pdf.stem)
            serialized = json.dumps(report.as_dict(), indent=1, ensure_ascii=False) + "\n"
            (run.directory / (run.pdf.stem + ".compare.md")).write_text(rendered, encoding="utf-8")
            (run.directory / (run.pdf.stem + ".compare.json")).write_text(serialized, encoding="utf-8")
        except Exception as exc:
            note += f"; comparison unavailable: {exc}"
            for suffix in (".compare.md", ".compare.json"):
                (run.directory / (run.pdf.stem + suffix)).unlink(missing_ok=True)
    return primary, records, note
