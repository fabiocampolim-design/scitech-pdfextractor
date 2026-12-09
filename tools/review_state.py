# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Durable human decisions for a single extraction run."""

import copy
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

import pymupdf

import review_figures
import review_undo
from engines import availability, load_registry, render_template, run_engine
from figure_links import image_urls
from compare import align, has_reference_content
from review_document import (
    _native_blocks,
    _valid_location,
    build_document,
    chunks,
    collect_assets,
    excerpt_locations,
    json_file,
    margin_lines,
    new_item,
    new_section,
    prepare_units,
    preview,
    source_locations,
    source_pages,
)

RETRY_PENDING = "Looking for an independent reading."


class Conflict(ValueError):
    pass


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def fingerprint(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def manifest(path):
    p = Path(path).resolve()
    if not p.is_dir():
        p = p.parent
    return p, json_file(p / "run.json", {})


def checked_file(root, filename):
    p = (root / filename).resolve()
    if not p.is_relative_to(root) or not p.is_file():
        raise ValueError("The run is missing its declared file.")
    return p


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def region(req, pages):
    p, box = req.get("page"), req.get("bbox")
    if type(p) is not int or not 1 <= p <= len(pages) or not isinstance(box, list) or len(box) != 4:
        raise ValueError("Choose a region on a source page.")
    if (
        not all(type(x) in (int, float) and 0 <= x <= 1000 for x in box)
        or box[0] >= box[2]
        or box[1] >= box[3]
    ):
        raise ValueError("The selected box is outside the page or empty.")
    return dict(page=p, bbox=box)


def events(target, action, **data):
    target.setdefault("history", []).append(dict(action=action, at=stamp(), **data))


def needs_number_choice(item):
    """An explicit choice of this reading counts until the reviewer undoes it."""
    if not item.get("numbers_differ"):
        return False
    if "number_choice_made" in item:
        return not item["number_choice_made"]
    # Excerpt histories are append-only, including in reviews saved before this rule.
    undone = 0
    for entry in reversed(item.get("history", ())):
        if entry["action"] == "undo" and entry.get("undone") in ("select", "edit"):
            undone += 1
        elif entry["action"] in ("select", "edit"):
            if not undone:
                return False
            undone -= 1
    return True


def invalidate(item):
    item["validation"] = {"status": "unavailable", "error": "This reading has no matching automated check."}


def formula_crop(item):
    locations = item["locations"]
    if len(locations) == 1:
        return {key: locations[0][key] for key in ("page", "bbox")}
    return None


def placed_formula(item):
    # Legacy scores had no crop. A placement still in effect makes them unverified.
    moves = 0
    for event in item.get("history", ()):
        if event["action"] in ("locate", "region"):
            moves += 1
        elif event["action"] == "undo" and event.get("undone") in ("locate", "region"):
            moves -= 1
    return moves > 0


def stale_check():
    return dict(status="stale", error="The source region changed. Check the formula against its current crop.")


def adjacent_item(sections, item, step):
    ordered = [(s, i) for s in sections for i in s["items"]]
    target = next(j for j, (_, i) in enumerate(ordered) if i is item) + step
    if not 0 <= target < len(ordered):
        raise ValueError("Excerpt is already at the edge of the paper.")
    return ordered[target]


def restore_index(ids, entry):
    if entry["following"] in ids:
        return ids.index(entry["following"])
    if entry["previous"] in ids:
        return ids.index(entry["previous"]) + 1
    return min(entry["index"], len(ids))


def restore_deleted(state, item_id):
    deleted = state.get("deleted_items", [])
    if not deleted or deleted[-1]["item"]["id"] != item_id:
        raise ValueError("Choose the most recently deleted excerpt.")
    entry = deleted.pop()
    section = next(s for s in state["sections"] if s["id"] == entry["section"])
    ids = [i["id"] for i in section["items"]]
    section["items"].insert(restore_index(ids, entry), entry["item"])
    section["status"] = "pending"
    return section, entry["item"]


def absorb_deleted(state, source, destination):
    """Keep undo positions when a join or merge consumes an entire section."""
    prefix = [i["id"] for i in destination["items"]]
    for entry in reversed(state.get("deleted_items", [])):
        if entry["section"] == destination["id"]:
            # These earlier undos will have restored the left side of the join.
            prefix.insert(restore_index(prefix, entry), entry["item"]["id"])
        elif entry["section"] == source["id"]:
            entry["section"] = destination["id"]
            entry["index"] += len(prefix)
            if not entry["previous"] and prefix:
                entry["previous"] = prefix[-1]


def choose_order(kind, scan=False, registry=None, *, force_ocr=False):
    if kind == "display":
        order = ["marker", "mineru"]
    elif kind == "table":
        order = ["docling", "mineru", "marker"] + ([] if scan else ["quick"])
    elif kind == "image":
        order = ["mineru", "docling", "marker"]
    else:
        order = ["mineru", "marker", "docling"] if scan else ["quick", "mineru", "docling", "marker"]
    if registry is None:
        return order
    order += [e.key for e in registry.engines if e.key not in order]
    return [key for key in order if (engine := registry.get(key)) and
            (not (scan or force_ocr) or engine.ocr) and (kind != "display" or engine.formulas)]


def joined_reading(first, second):
    """Join repeated table headers without deduplicating any measurement rows."""
    a, b = first.splitlines(), second.splitlines()

    def pipe_header(lines):
        return (
            len(lines) >= 2
            and lines[0].lstrip().startswith("|")
            and all(re.fullmatch(r":?-{2,}:?", c.strip()) for c in lines[1].strip().strip("|").split("|"))
        )

    if pipe_header(a) and pipe_header(b) and a[0].strip() == b[0].strip():
        return "\n".join(a + b[2:])
    if re.search(r"</table>\s*$", first, re.I) and re.match(r"^\s*<table\b", second, re.I):
        body = re.sub(r"^\s*<table\b[^>]*>", "", second, count=1, flags=re.I)
        header = r"^\s*(<thead\b[^>]*>.*?</thead>|<tr\b[^>]*>\s*<th\b.*?</tr>)"
        left = re.match(header, re.sub(r"^\s*<table\b[^>]*>", "", first, count=1, flags=re.I), re.I | re.S)
        right = re.match(header, body, re.I | re.S)
        if left and right and left[1] == right[1]:
            body = body[right.end() :]
        return re.sub(r"</table>\s*$", "", first, flags=re.I) + "\n" + body
    return first + "\n\n" + second


def merge_number_choices(item, other):
    """Carry each numeric decision and its supporting readings onto a joined excerpt."""
    if not (item.get("numbers_differ") or other.get("numbers_differ")):
        return {}
    item["number_choice_made"] = not (needs_number_choice(item) or needs_number_choice(other))
    values = set(item.get("numbers_differ", ()))
    item["numbers_differ"] = sorted(values.union(other.get("numbers_differ", ())))

    complete, context = {}, {}
    first, second = item["alternatives"], other["alternatives"]
    left_context, right_context = item.get("context_candidates", {}), other.get("context_candidates", {})
    for engine in sorted(first.keys() | second.keys() | left_context.keys() | right_context.keys()):
        if first.get(engine) and second.get(engine):
            complete[engine] = joined_reading(first[engine], second[engine])
        else:
            # A partial reading is evidence for an edit, never a full replacement.
            left = first.get(engine) or left_context.get(engine)
            right = second.get(engine) or right_context.get(engine)
            if left or right:
                context[engine] = "\n\n".join(dict.fromkeys(filter(None, (left, right))))
    item["context_candidates"] = context
    return complete


def candidate_sources(item):
    return dict(id=item["id"], readings={**item.get("context_candidates", {}), **item["alternatives"]},
                metadata=copy.deepcopy(item.get("candidate_metadata", {})))


def merged_candidate_metadata(sources, complete, context, registry):
    """Joined alternatives describe all their inputs, rather than one old crop."""
    result = {}
    for key in complete.keys() | context.keys():
        present = [source for source in sources if key in source["readings"]]
        if not any(key in source["metadata"] for source in present):
            continue
        components = []
        for source in present:
            metadata = source["metadata"].get(key, {
                "engine": key if ":ocr:" not in key else "reviewer", "force_ocr": False,
            })
            for component in copy.deepcopy(metadata.get("components", [metadata])):
                component.setdefault("source_item", source["id"])
                component.setdefault("reading_key", key)
                components.append(component)
        engines = {part["engine"] for part in components}
        engine = next(iter(engines)) if len(engines) == 1 else "reviewer"
        forced = all(part.get("force_ocr") for part in components)
        if engine == "reviewer":
            label = "Joined forced OCR readings" if forced else "Joined readings"
        else:
            registered = registry.get(engine)
            label = (registered.name if registered else engine) + (" · forced OCR" if forced else "")
            label += " · joined readings" if key in complete else " · partial reading"
        result[key] = dict(engine=engine, force_ocr=forced, label=label, components=components)
    return result


def matching_tables(candidate, region_texts, original):
    """Identify the requested tables in a page-based engine's output; withhold ties."""
    tables = [body for kind, body, _ in chunks(candidate) if kind == "table"]

    def tokens(text):
        clean = re.sub(r"<[^>]*>", " ", text).casefold().replace("−", "-")
        return Counter(re.findall(r"[-+]?\d+(?:\.\d+)?(?:e[-+]?\d+)?|[^\W\d_]+", clean))

    def score(left, right):
        return 2 * sum((left & right).values()) / max(1, left.total() + right.total())

    table_tokens = [tokens(t) for t in tables]
    selected = []
    for source in region_texts:
        cues = [tokens(source)]
        if len(region_texts) == 1:
            cues.append(tokens(original))
        ranks = sorted(
            (
                (max(score(cue, cell) for cue in cues), j)
                for j, cell in enumerate(table_tokens)
                if j not in selected
            ),
            reverse=True,
        )
        if not ranks or ranks[0][0] < 0.45 or (len(ranks) > 1 and ranks[0][0] - ranks[1][0] < 0.12):
            return None
        selected.append(ranks[0][1])
    if not selected:
        return None
    joined = tables[selected[0]]
    for index in selected[1:]:
        joined = joined_reading(joined, tables[index])
    return joined


class Review:
    def __init__(self, run, pdf=None, alternatives=(), registry=None, validation=None, reference=None):
        self.run, rec = manifest(run)
        if not rec.get("run_id") or not rec.get("sha256"):
            raise ValueError("Open a permanent extraction run, its run.json, or its published Markdown.")
        self.work = self.run / "review"
        self.work.mkdir(exist_ok=True)
        self.assets = self.work / "assets"
        self.assets.mkdir(exist_ok=True)
        self.pdf = self.work / "source.pdf"
        self.path = self.work / "state.json"
        self.excerpt_boxes = {}
        self.registry = load_registry(registry)
        with self.lock():
            source = Path(pdf or (self.pdf if self.pdf.exists() else rec["source"]))
            if not source.is_file():
                raise ValueError("Source PDF unavailable. Supply its current location with --pdf.")
            if fingerprint(source) != rec["sha256"]:
                raise ValueError("Source PDF fingerprint differs from the extraction run.")
            if not self.pdf.exists():
                with tempfile.NamedTemporaryFile(dir=self.work, delete=False) as f:
                    tmp = Path(f.name)
                    with source.open("rb") as fp:
                        shutil.copyfileobj(fp, f)
                if fingerprint(tmp) != rec["sha256"]:
                    tmp.unlink()
                    raise ValueError("Source PDF fingerprint changed during copy.")
                tmp.replace(self.pdf)
            if fingerprint(self.pdf) != rec["sha256"]:
                raise ValueError("Review PDF fingerprint differs from the source record.")
            resuming = self.path.exists()
            state = self.read() if resuming else {}
            if state and (state["sha256"], state["run_id"]) != (rec["sha256"], rec["run_id"]):
                raise ValueError("Saved decisions belong to a different extraction.")
            pending = "reference_candidates" in state
            # An untouched review from an older reader may consist entirely of
            # a placeholder and apparent extras. Preserve every human decision.
            if resuming and not pending and state["revision"] == 0 and rec.get("markdown"):
                original = (self.run / rec["markdown"]).resolve()
                if original.is_relative_to(self.run) and original.is_file():
                    pending = not has_reference_content(original.read_text(encoding="utf-8"))
            if not resuming or pending:
                paths = [*state.get("alternative_runs", []), *alternatives]
                md = checked_file(self.run, rec["markdown"]) if rec.get("status") == "succeeded" else None
                needs_reference = pending or (md is not None and not has_reference_content(md.read_text(encoding="utf-8")))
                choices, sources = self.readings(rec, paths, replacing=needs_reference)
                if md is not None:
                    if needs_reference:
                        candidates = self.usable_choices(choices)
                        if not state or "reference_candidates" not in state:
                            with pymupdf.open(self.pdf) as doc:
                                pages = [dict(number=p.number + 1, width=p.rect.width, height=p.rect.height) for p in doc]
                            state = dict(title=Path(rec["source"]).stem, run_id=rec["run_id"], sha256=rec["sha256"],
                                         engine=rec["engine"], pages=pages, sections=[], revision=0, history=[],
                                         attempts=rec.get("engines", []))
                        elif (list(candidates) != state["reference_candidates"]
                              or sources["candidate_runs"] != state.get("candidate_runs")
                              or sources["external_sources"] != state.get("external_sources")):
                            state["revision"] += 1
                        state["reference_candidates"] = list(candidates)
                    else:
                        state = build_document(rec, self.pdf, md, choices, self.assets)
                elif rec.get("status") == "failed":
                    state = self.fallback(rec)
                    # Fallback builds its document from a new reading in this review.
                    sources["candidate_runs"] = {state["engine"]: rec["run_id"]} if state["engine"] else {}
                    sources["external_sources"] = {}
                else:
                    raise ValueError("This extraction has not finished.")
                state.update(sources)
            elif alternatives:
                expected = {Path(p) for p in state.get("alternative_runs", [])}
                incoming = [Path(p).resolve() for p in alternatives]
                if any(p not in expected and p.parent not in expected for p in incoming):
                    raise ValueError(
                        "This review already has saved decisions. Open a fresh extraction run to add whole-document alternatives."
                    )
            if reference is not None:
                if "reference_candidates" in state:
                    state = self.choose_reference(state, reference, rec)
                elif reference != state["engine"]:
                    raise ValueError(f"This review already uses {state['engine']} as its reference.")
            changed = not resuming or pending
            if resuming:
                with (self.work / "retry.lock").open("a+b") as retry_lock:
                    try:
                        fcntl.flock(retry_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        retry_active = False
                    except BlockingIOError:
                        retry_active = True
                for item in self.saved_items(state):
                    if item.get("retry_status") != RETRY_PENDING:
                        continue
                    if not retry_active:
                        item["retry_status"] = "The previous retry was interrupted. Request another reading."
                        item.pop("retry_batch", None)
                        changed = True
                changed |= self.correct_legacy_sources(state, rec)
                changed |= self.refresh_crop_checks(state)
            if validation:
                if "reference_candidates" in state:
                    raise ValueError("Choose a reference before importing its validation report.")
                md = self.reference_path(state, rec)
                report = json_file(Path(validation), {})
                if (
                    not md.is_file()
                    or report.get("md_sha256") != fingerprint(md)
                    or report.get("pdf_sha256") != rec["sha256"]
                ):
                    raise ValueError(
                        "Validation report does not match the source PDF and delivered Markdown."
                    )
                blocks = self.reference_path(state, rec, native=True).with_suffix(".blocks.json")
                if blocks.is_file() and report.get("content_list_sha256") != fingerprint(blocks):
                    raise ValueError("Validation report does not match this run's source regions.")
                changed |= self.add_checks(state, report, md)
            if changed:
                self.save(state)
            if resuming:
                self.excerpt_boxes = self.saved_excerpt_boxes(state, rec)

    def readings(self, rec, alternatives, *, replacing):
        choices = {}
        owners = {self.run: rec["run_id"]}
        alt_runs = {}
        with pymupdf.open(self.pdf) as pdf:
            page_count = len(pdf)
        covered = source_pages(rec, page_count)
        for path in alternatives:
            folder, ar = manifest(path)
            if (ar.get("sha256") != rec["sha256"] or ar.get("status") != "succeeded"
                    or not ar.get("run_id") or not ar.get("engine")):
                raise ValueError("Alternative must be a successful run with the same PDF fingerprint.")
            if source_pages(ar, page_count) != covered:
                raise ValueError("Alternative must cover the same source page range.")
            # Remember the last occurrence even when the same folder was supplied twice.
            alt_runs.pop(folder, None)
            alt_runs[folder] = ar
        for folder, ar in alt_runs.items():
            choices[ar["engine"]] = (checked_file(folder, ar["markdown"]), folder)
            owners[folder] = ar["run_id"]
        if rec.get("status") == "succeeded":
            md = checked_file(self.run, rec["markdown"])
            for path in sorted(md.with_suffix(".alt").glob("*.md")):
                if path.stem != rec["engine"] and path.stem not in choices:
                    choices[path.stem] = (checked_file(self.run, path), self.run)
            # The primary draft is pinned until the reviewer chooses a replacement.
            if not replacing or rec["engine"] not in choices:
                choices[rec["engine"]] = (md, self.run)
        sources = dict(
            alternative_runs=[str(folder) for folder in alt_runs],
            candidate_runs={key: owners[folder] for key, (_, folder) in choices.items()},
            external_sources={key: str(folder) for key, (_, folder) in choices.items() if folder != self.run},
        )
        return choices, sources

    def correct_legacy_sources(self, state, rec):
        """The old loader always used the bundled copy when a saved alternative collided."""
        if ("external_sources" in state or state.get("reference_reading") or not state.get("alternative_runs")
                or rec.get("status") != "succeeded" or not rec.get("markdown")):
            return False
        bundled = (self.run / rec["markdown"]).with_suffix(".alt")
        bundled_keys = {p.stem for p in bundled.glob("*.md") if p.is_file()}
        bundled_keys.add(rec["engine"])
        runs = state.get("candidate_runs", {})
        corrections = {key: runs[key] for key in runs.keys() & bundled_keys if runs[key] != rec["run_id"]}
        if not corrections:
            return False
        # Keep the original audit events. The public history applies this correction
        # to cached readings, including deleted excerpts if the reviewer restores them.
        state.setdefault("corrected_run_ids", {}).update(corrections)
        runs.update(dict.fromkeys(corrections, rec["run_id"]))
        return True

    @staticmethod
    def usable_choices(choices):
        return {k: value for k, value in choices.items()
                if has_reference_content(value[0].read_text(encoding="utf-8"))}

    def choose_reference(self, state, engine, rec):
        choices, sources = self.readings(rec, state["alternative_runs"], replacing=True)
        if "external_sources" in state and any(
            state[k] != sources[k] for k in ("candidate_runs", "external_sources")
        ):
            raise Conflict("The available reference runs changed. Reopen the reader before choosing.")
        usable = self.usable_choices(choices)
        if engine not in state["reference_candidates"] or engine not in usable:
            raise ValueError("Choose an available reference reading.")
        path, folder = usable[engine]
        source = dict(markdown=str(path.relative_to(folder)))
        if folder != self.run:
            source["folder"] = str(folder)
        elif path.parent == (self.run / rec["markdown"]).with_suffix(".alt"):
            # Delivered copies rebase figure URLs. Use retained engine evidence
            # only when republishing its original Markdown reproduces this copy.
            config = self.registry.get(engine)
            if config:
                out = path.parent / engine
                native = Path(render_template(config.output, {"stem": Path(rec["source"]).stem, "out": out})).resolve()
                if native.is_relative_to(out) and native.is_file():
                    original = native.read_text(encoding="utf-8")
                    published = image_urls(original, lambda p: Path(os.path.relpath(native.parent / p, path.parent)))
                    if published == path.read_text(encoding="utf-8"):
                        path = native
                        source["native"] = str(native.relative_to(folder))
                        usable[engine] = (native, folder)
        result = build_document({**rec, "engine": engine}, self.pdf, path, usable, self.assets)
        result.update(sources, revision=state["revision"] + 1, reference_reading=source)
        events(result, "choose_reference", engine=engine)
        return result

    def reference_path(self, state, rec, *, native=False):
        selected = state.get("reference_reading")
        if selected:
            folder = Path(selected.get("folder", self.run))
            if folder != self.run and str(folder) not in state["alternative_runs"]:
                raise ValueError("Unknown reference run.")
            return checked_file(folder, selected.get("native", selected["markdown"]) if native else selected["markdown"])
        return self.run / (rec.get("markdown") or "missing.md")

    def saved_excerpt_boxes(self, state, rec):
        """Recover derived geometry from the original readings, independently of section order."""
        items = {
            i["id"]: i
            for i in self.saved_items(state)
            if not i["locations"] and i["kind"] in ("para", "heading")
        }
        if not items:
            return {}
        runs = state.get("candidate_runs", {})
        external = state.get("external_sources")
        paths = {}
        engines = {id_[1:].rsplit("-", 1)[0] for id_ in items if id_.startswith("x")}
        for engine in engines:
            if rec.get("markdown") and runs.get(engine) == rec["run_id"] and engine not in (external or {}):
                folder = self.run / (Path(rec["markdown"]).stem + ".alt")
                paths[engine] = folder / f"{engine}.md"
        primary = state.get("engine")
        if rec.get("markdown"):
            try:
                paths[primary] = self.reference_path(state, rec, native=True)
            except (OSError, ValueError):
                pass
        for alternative in state.get("alternative_runs", []):
            try:
                folder, ar = manifest(alternative)
                engine = ar.get("engine") if isinstance(ar, dict) else None
                if (
                    isinstance(engine, str)
                    and engine in engines
                    and (external is None or external.get(engine) == str(folder))
                    and ar.get("sha256") == rec["sha256"]
                    and ar.get("status") == "succeeded"
                    and runs.get(engine) == ar.get("run_id")
                    and isinstance(ar.get("markdown"), str)
                ):
                    paths[engine] = checked_file(folder, ar["markdown"])
            except (OSError, ValueError):
                # Geometry is optional. The saved readings and decisions stand on their own.
                continue
        recovered = {}
        sidecars = {}
        for engine, path in paths.items():
            try:
                sidecar = json_file(path.with_suffix(".blocks.json"), [])
            except (OSError, ValueError):
                sidecar = []
            sidecars[engine] = sidecar if isinstance(sidecar, list) else []
        with pymupdf.open(self.pdf) as doc:
            native = _native_blocks(doc)
            lines = margin_lines(doc, sidecars.values())
            for engine, path in paths.items():
                try:
                    markdown = path.read_bytes().decode("utf-8")
                except (OSError, UnicodeError):
                    continue
                sidecar = sidecars[engine]
                parts = list(chunks(markdown))
                reference = sidecars.get(primary, []) if engine != primary else []
                _, margins = source_locations(parts, sidecar, doc, native, lines, reference)
                boxes = excerpt_locations(doc, engine, markdown, items.values(), sidecar)
                for index, (_, body, _) in enumerate(parts):
                    id_ = f"i{index}" if engine == primary else f"x{engine}-{index}"
                    item = items.get(id_)
                    if not item or item["alternatives"].get(engine) != body:
                        continue
                    hit = margins.get(index)
                    if hit:
                        recovered[id_] = engine, body, dict(page=hit[0], bbox=list(hit[1])), True
                    elif id_ in boxes and (index not in margins or boxes[id_].get("method")):
                        recovered[id_] = engine, body, boxes[id_], False
        return recovered

    @staticmethod
    def saved_items(state):
        for section in state["sections"]:
            yield from section["items"]
        for deleted in state.get("deleted_items", []):
            yield deleted["item"]

    def refresh_crop_checks(self, state):
        changed = False
        for item in self.saved_items(state):
            check = item.get("validation", {})
            if item["kind"] != "display" or check.get("status") not in ("completed", "failed"):
                continue
            if "source_region" in check:
                moved = check["source_region"] != formula_crop(item)
            else:
                moved = placed_formula(item)
            if moved:
                item["validation"] = stale_check()
                changed = True
        return changed

    @contextmanager
    def lock(self):
        with (self.work / "review.lock").open("a+b") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def read(self):
        state = json.loads(self.path.read_text(encoding="utf-8"))
        return self.apply_excerpt_boxes(state)

    def apply_excerpt_boxes(self, state):
        if self.excerpt_boxes:
            for item in self.saved_items(state):
                entry = self.excerpt_boxes.get(item["id"])
                if entry and not item["locations"]:
                    engine, body, loc, margin = entry
                    same_reading = item["text"] == body and item["engine"] == engine
                    if item["alternatives"].get(engine) == body and (margin or same_reading):
                        item.update(locations=[loc.copy()], position_uncertain=False, anchor_page=loc["page"])
        return state

    def save(self, data):
        atomic(self.path, (json.dumps(data, ensure_ascii=False, indent=1) + "\n").encode())

    @staticmethod
    def add_checks(state, report, md):
        def body(s):
            return re.sub(r"^(?:\$\$|\\\[)|(?:\$\$|\\\])$", "", s.strip()).strip()

        readings = [body(t) for k, t, _ in chunks(md.read_text()) if k == "display"]
        by_latex = {}
        for check in report.get("items", []):
            ix = check.get("markdown_index")
            if (
                isinstance(ix, int)
                and 0 <= ix < len(readings)
                and check.get("latex", "").strip() == readings[ix]
            ):
                by_latex.setdefault(readings[ix], []).append(check)
        changed = False
        for s in state["sections"]:
            for item in s["items"]:
                matches = by_latex.get(body(item["text"]), [])
                if item["kind"] == "display" and item["engine"] == state["engine"] and len(matches) == 1:
                    check = matches[0]
                    validation = {
                        k: check.get(k) for k in ("status", "flag", "error", "similarity", "compiles")
                    }
                    crop = formula_crop(item)
                    prior = item.get("validation", {})
                    source = dict(page_idx=check.get("page"), bbox=check.get("bbox_permille"))
                    tested = None
                    if _valid_location(source, len(state["pages"])):
                        tested = dict(page=source["page_idx"] + 1, bbox=source["bbox"])
                    elif "page" not in check and "bbox_permille" not in check and not placed_formula(item):
                        # Older reports omitted coordinates. They only apply at the untouched location.
                        tested = crop
                    if tested is not None and tested == crop:
                        validation["source_region"] = tested
                    elif crop is not None and prior.get("source_region") == crop:
                        # Keep the existing check of this crop when importing one for another location.
                        continue
                    elif validation["status"] in ("completed", "failed") or prior.get("status") == "stale":
                        validation = stale_check()
                    if item.get("validation") != validation:
                        item["validation"] = validation
                        changed = True
        return changed

    def fallback(self, rec):
        attempts = list(rec.get("engines", []))
        failed = {a["engine"] for a in attempts if "engine" in a}
        if not failed:
            failed.add(rec.get("engine") or "mineru")
            attempts.append(
                dict(engine=next(iter(failed)), ok=False, note=rec.get("note", "Extraction failed"))
            )
        with pymupdf.open(self.pdf) as doc:
            pages = [dict(number=p.number + 1, width=p.rect.width, height=p.rect.height) for p in doc]
            scan = not any(p.get_text().strip() for p in doc)
        # An incomplete segmented job must be resumed through its verified
        # parts; opening the reader must not launch an entire book at once.
        key = None if "book" in rec else next(
            (
                k
                for k in choose_order("para", scan)
                if k not in failed
                and self.registry.get(k)
                and availability(self.registry.get(k), self.registry)[0]
            ),
            None,
        )
        if key:
            out = self.work / "fallback" / uuid.uuid4().hex
            result = run_engine(self.registry.get(key), self.pdf, out, self.registry, timeout=900)
            attempts.append(dict(engine=key, ok=result.ok, note=result.note))
            if result.ok:
                rec = {**rec, "engine": key, "engines": attempts}
                return build_document(
                    rec, self.pdf, result.md_path, {key: (result.md_path, out.resolve())}, self.assets
                )
        return dict(
            title=Path(rec["source"]).stem,
            run_id=rec["run_id"],
            sha256=rec["sha256"],
            engine="",
            attempts=attempts,
            pages=pages,
            sections=[],
            revision=0,
            history=[],
        )

    def view(self, state=None):
        saved = self.read() if state is None else state
        deleted = saved.get("deleted_items", [])
        public = {k: v for k, v in saved.items() if k not in ("deleted_items", "undo_stack", "undo_revision")}
        state = copy.deepcopy(public) if state is not None else public
        state["last_undo"] = review_undo.latest(saved)
        state["last_deleted"] = (
            dict(id=deleted[-1]["item"]["id"], section=deleted[-1]["section"]) if deleted else None
        )
        figure_refs = review_figures.review_definitions(state)
        for s in state["sections"]:
            for item in s["items"]:
                item["figure_issues"] = [
                    dict(field=field, offset=image.start, label=image.alt or "Figure", url=image.url[:250])
                    for field, image in review_figures.missing(item, figure_refs, self.assets)
                ]
                if s["status"] != "approved" and needs_number_choice(item):
                    item.update(needs_decision=True, number_choice_required=True)
                item["preview"] = preview(item["text"], figure_refs)
                item["alternative_previews"] = {k: preview(t) for k, t in item["alternatives"].items()}
                item["context_previews"] = {
                    k: preview(t) for k, t in item.get("context_candidates", {}).items()
                }
        if corrections := state.get("corrected_run_ids"):
            histories = [state["history"], *(i["history"] for i in self.saved_items(state))]
            for history in histories:
                for entry in history:
                    key = entry.get("engine")
                    if (key in corrections and entry.get("run_id") == corrections[key] and not entry.get("artifact")
                            and entry["action"] in ("retry result", "superseded retry")):
                        entry["recorded_run_id"] = entry["run_id"]
                        entry["run_id"] = state["candidate_runs"][key]
        return state

    def save_decision(self, state):
        state["revision"] += 1
        state["undo_revision"] = state["revision"]
        self.save(state)

    def act(self, req, *, file_data=None):
        if req.get("action") == "retry":
            with (self.work / "retry.lock").open("a+b") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise Conflict(
                        "This paper already has a retry in progress. You can continue reviewing other items."
                    )
                return self.retry(req)
        with self.lock():
            st = self.read()
            if req.get("revision") != st["revision"]:
                raise Conflict("A newer decision was saved. Reload this review.")
            action = req.get("action")
            if "reference_candidates" in st:
                if action != "choose_reference":
                    raise ValueError("Choose a reference before reviewing excerpts.")
                _, rec = manifest(self.run)
                selected = self.choose_reference(st, req.get("engine"), rec)
                self.save(selected)
                return self.view(selected)
            if action == "undo":
                return self.undo(st)
            before = review_undo.checkpoint(st)
            sections = st["sections"]
            sec = next((s for s in sections if s["id"] == req.get("section")), None)
            if sec is None and action == "region" and not sections:
                sec = new_section("s0", f"Page {req.get('page')}")
                sections.append(sec)
            if not sec:
                raise ValueError("Section is unavailable.")
            items = sec["items"]
            item = next((i for i in items if i["id"] == req.get("item")), None)
            affected = None
            provenance = {}
            n = sections.index(sec)
            if action == "approve":
                if any(needs_number_choice(i) for i in items):
                    raise ValueError("Check each disputed number and choose or edit its reading before approving.")
                if any(i.get("optional") and not i.get("resolved") or i.get("needs_decision") for i in items):
                    raise ValueError(
                        "Resolve flagged and alternative-only items before approving this section."
                    )
                sec["status"] = "approved"
            elif action in ("defer", "reopen"):
                sec["status"] = "deferred" if action == "defer" else "pending"
            elif action == "join":
                if n + 1 >= len(sections):
                    raise ValueError("Select a section with a following section.")
                following = sections.pop(n + 1)
                absorb_deleted(st, following, sec)
                items.extend(following["items"])
                sec["status"] = "pending"
            elif action == "restore_item":
                sec, item = restore_deleted(st, req.get("item"))
                affected = item["id"]
                events(item, action, revision=st["revision"])
            elif action == "move":
                if req.get("direction") not in ("up", "down"):
                    raise ValueError("Choose a direction.")
                j = n + (-1 if req["direction"] == "up" else 1)
                if not 0 <= j < len(sections):
                    raise ValueError("Section is already at the edge.")
                sections[n], sections[j] = sections[j], sections[n]
            elif action == "region" and not req.get("append"):
                loc = region(req, st["pages"])
                kind = req.get("kind", "para")
                if kind not in ("para", "image", "display", "table", "heading"):
                    raise ValueError("Unknown item kind.")
                added = new_item(uuid.uuid4().hex, kind, "", "reviewer")
                added.update(
                    locations=[loc], position_uncertain=False, anchor_page=loc["page"], needs_decision=True
                )
                items.insert(items.index(item) + 1 if item else len(items), added)
                affected = added["id"]
                sec["status"] = "pending"
            elif item is None:
                raise ValueError("Select an item first.")
            else:
                affected = item["id"]
                sec["status"] = "pending"
                if action == "move_item":
                    if req.get("direction") not in ("up", "down"):
                        raise ValueError("Choose a direction.")
                    step = -1 if req["direction"] == "up" else 1
                    dest, neighbor = adjacent_item(sections, item, step)
                    items.remove(item)
                    to = dest["items"].index(neighbor) + (step == 1)
                    dest["items"].insert(to, item)
                    dest["status"] = "pending"
                elif action == "delete_item":
                    at = items.index(item)
                    st.setdefault("deleted_items", []).append(
                        dict(
                            item=item,
                            section=sec["id"],
                            index=at,
                            previous=items[at - 1]["id"] if at else None,
                            following=items[at + 1]["id"] if at + 1 < len(items) else None,
                        )
                    )
                    items.pop(at)
                    if item.get("retry_status") == RETRY_PENDING:
                        item.pop("retry_batch", None)
                        item["retry_status"] = "The retry was superseded when this excerpt was deleted."
                elif action in ("region", "locate"):
                    loc = region(req, st["pages"])
                    check = item.get("validation", {})
                    if item["kind"] == "display" and check.get("status") in ("completed", "failed"):
                        if req.get("append") or formula_crop(item) != loc:
                            item["validation"] = stale_check()
                        else:
                            check["source_region"] = loc
                    item["locations"] = [*item["locations"], loc] if req.get("append") else [loc]
                    item.update(position_uncertain=False, anchor_page=item["locations"][0]["page"])
                    dest = next((s for s in sections if s["id"] == req.get("target_section")), None)
                    if dest and dest != sec:
                        items.remove(item)
                        dest["items"].append(item)
                        dest["status"] = "pending"
                elif action == "split":
                    at = items.index(item)
                    if at == 0:
                        raise ValueError("Choose an item after the start of the section.")
                    new = new_section(uuid.uuid4().hex, item["text"].lstrip("# ")[:90] or "Continuation")
                    new["items"] = items[at:]
                    del items[at:]
                    sections.insert(n + 1, new)
                elif action == "merge":
                    other_sec, other = adjacent_item(sections, item, 1)
                    if other["id"] != req.get("other"):
                        raise ValueError("Select the next item in reading order.")
                    pending = (item.get("needs_decision") or other.get("needs_decision") or
                               item.get("optional") and not item.get("resolved") or
                               other.get("optional") and not other.get("resolved"))
                    inclusion_changed = item.get("included", True) != other.get("included", True)
                    reasons = list(dict.fromkeys(filter(None, (item.get("reason"), other.get("reason")))))
                    events(item, "merge", original=item["text"], other=copy.deepcopy(other))
                    sources = [candidate_sources(item), candidate_sources(other)]
                    alternatives = merge_number_choices(item, other)
                    metadata = merged_candidate_metadata(sources, alternatives, item.get("context_candidates", {}), self.registry)
                    item["text"] = joined_reading(item["text"], other["text"])
                    item["locations"].extend(l for l in other["locations"] if l not in item["locations"])
                    item["engine"] = "reviewer"
                    item.pop("reading_key", None)
                    if metadata:
                        item["candidate_metadata"] = metadata
                    else:
                        item.pop("candidate_metadata", None)
                    item["alternatives"] = {**alternatives, "reviewer": item["text"]}
                    item["attempted"] = []
                    item["retry_status"] = ""
                    item["cleanup"] = []
                    item["description"] = "\n\n".join(
                        filter(None, (item["description"], other["description"]))
                    )
                    item["included"] = item.get("included", True) or other.get("included", True)
                    item["optional"] = bool(item.get("optional") and other.get("optional"))
                    item["needs_decision"] = bool(pending or inclusion_changed)
                    if item["needs_decision"]:
                        item["resolved"] = False
                        item["reason"] = "\n\n".join(reasons) or "Choose whether to keep this joined reading."
                    invalidate(item)
                    other_sec["items"].remove(other)
                    other_sec["status"] = "pending"
                    if not other_sec["items"]:
                        absorb_deleted(st, other_sec, sec)
                        sections.remove(other_sec)
                elif action == "resolve_figure":
                    self.resolve_figure(st, item, req, file_data)
                elif action in ("select", "edit", "describe", "cleanup", "omit"):
                    if action == "edit" and "description" in req and req.get("text") == item["text"]:
                        action = "describe"
                        req = {**req, "text": req["description"]}
                    self.change(item, action, req)
                else:
                    raise ValueError("Unknown review action.")
                if action == "select":
                    provenance = dict(engine=item["engine"], reading_key=item.get("reading_key", item["engine"]))
                events(item, action, revision=st["revision"], **provenance)
            events(st, action, section=sec["id"], item=affected, revision=st["revision"], **provenance)
            review_undo.remember(st, before, action, sec["id"], affected)
            self.save_decision(st)
            return self.view(st)

    def undo(self, st):
        target = review_undo.latest(st)
        if not target:
            raise ValueError("There is no saved change to undo.")
        previous = next((i for i in self.saved_items(st) if i["id"] == target["item"]), None)
        audit = dict(undone=target["action"], revision=st["revision"])
        reading = {}
        if previous and target["action"] in ("edit", "cleanup", "select", "merge"):
            reading = dict(text=previous["text"], engine=previous["engine"])
            if target["action"] == "edit" and previous["kind"] in ("image", "figure"):
                reading["description"] = previous.get("description", "")
        elif previous and target["action"] == "describe":
            reading = dict(text=previous["description"])
        review_undo.prepare(st)
        entry = st["undo_stack"].pop()
        if "changes" in entry:
            pending = {
                (i["id"], i.get("retry_batch"))
                for s in st["sections"]
                for i in s["items"]
                if i.get("retry_status") == RETRY_PENDING
            }
            review_undo.revert(st, entry["changes"])
            for section in st["sections"]:
                for item in section["items"]:
                    job = (item["id"], item.get("retry_batch"))
                    if item.get("retry_status") == RETRY_PENDING and job not in pending:
                        item.pop("retry_batch", None)
                        item["retry_status"] = "This earlier retry was superseded."
        else:
            # A pre-upgrade tombstone has no record of the prior approval status.
            restore_deleted(st, entry["item"])
        restored = next((i for i in self.saved_items(st) if i["id"] == target["item"]), None)
        if restored:
            events(restored, "undo", **audit, **reading)
        elif previous and previous["history"]:
            # Undoing creation removes the last copy of the excerpt.
            audit["item_history"] = previous["history"]
        events(st, "undo", section=target["section"], item=target["item"], **audit)
        self.refresh_crop_checks(st)
        self.apply_excerpt_boxes(st)
        self.save_decision(st)
        return self.view(st)

    @staticmethod
    def change(item, action, req):
        if action == "omit":
            if not item.get("optional") and item["text"]:
                raise ValueError("Omission applies to additional readings or empty source regions.")
            item.update(included=False, resolved=True, needs_decision=False)
            return
        if action == "describe" or (action == "edit" and "description" in req):
            if item["kind"] not in ("image", "figure"):
                raise ValueError("Choose a figure for a description.")
            description = req.get("text" if action == "describe" else "description", "")
            if not isinstance(description, str):
                raise ValueError("Enter a text description for the figure.")
            description = description.strip()
            if description != item.get("description", ""):
                events(item, "previous description", text=item.get("description", ""))
            item["description"] = description
        if action == "describe":
            if description:
                item.update(needs_decision=False, resolved=True, included=True)
            elif not item["text"] and item.get("included", True):
                item.update(needs_decision=True, resolved=False)
            return
        previous = item["text"]
        if action == "select":
            reading_key = req.get("engine")
            if reading_key not in item["alternatives"]:
                raise ValueError("Choose an available reading.")
            text = item["alternatives"][reading_key]
            metadata = item.get("candidate_metadata", {}).get(reading_key, {})
            engine = metadata.get("engine", reading_key)
        elif action == "cleanup":
            ix = req.get("index")
            if type(ix) is not int or not 0 <= ix < len(item["cleanup"]):
                raise ValueError("Choose a current cleanup proposal.")
            p = item["cleanup"][ix]
            if not p["original"] or previous.count(p["original"]) != 1:
                raise ValueError("Edit the source to resolve this ambiguous occurrence.")
            text = previous.replace(p["original"], p["proposed"], 1)
            engine = "reviewer"
        else:
            text = req.get("text")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("A corrected reading needs text.")
            engine = "reviewer"
        if text != previous:
            events(item, "previous reading", text=previous, engine=item["engine"],
                   reading_key=item.get("reading_key", item["engine"]))
            invalidate(item)
        if action == "select" and reading_key != engine:
            item["reading_key"] = reading_key
        else:
            item.pop("reading_key", None)
        item.update(text=text, engine=engine, needs_decision=False, resolved=True, included=True)
        if item.get("numbers_differ") and action in ("select", "edit"):
            item["number_choice_made"] = True

    def resolve_figure(self, state, item, req, file_data):
        refs = review_figures.review_definitions(state)
        field = req.get("field")
        image = next((img for key, img in review_figures.missing(item, refs, self.assets)
                      if key == field and img.start == req.get("offset")), None)
        if image is None:
            raise ValueError("Select a figure that still needs a local image or description.")
        before = item[field]
        choice = req.get("choice")
        if choice == "file":
            suffix = review_figures.upload_suffix(file_data)
            name = hashlib.sha256(file_data).hexdigest() + "." + suffix
            atomic(self.assets / name, file_data)
            replacement = image.with_file(before, "assets/" + name)
        elif choice == "description":
            description = req.get("description")
            if not isinstance(description, str) or not description.strip():
                raise ValueError("Enter the text to use in place of this figure.")
            replacement = description.strip()
            if any(review_figures.images(replacement, refs)):
                raise ValueError("Use a text description in place of the image.")
            if (field == "text" and item["kind"] in ("image", "figure")
                    and before.strip() == before[image.start:image.end]):
                events(item, "previous description", text=item["description"])
                item["description"] = replacement
                replacement = ""
        else:
            raise ValueError("Choose a local image or a text description.")
        events(item, "figure replacement", field=field, text=before, engine=item["engine"], choice=choice)
        item[field] = before[:image.start] + replacement + before[image.end:]
        if field == "text":
            item["engine"] = "reviewer"
            invalidate(item)

    def export(self, reviewed, zip_assets=False):
        with self.lock():
            st = self.read()
            if "reference_candidates" in st:
                raise ValueError("Choose a reference before exporting Markdown.")
            if not st["sections"] or (reviewed and any(s["status"] != "approved" for s in st["sections"])):
                raise ValueError("Approve all sections before exporting reviewed Markdown.")
            parts = []

            previous_id = None

            def append(text, separator="\n\n", source_id=None):
                nonlocal previous_id
                if not text:
                    return
                # A single source newline can join distinct paragraphs after an excerpt moves.
                if separator in ("\r", "\n", "\r\n") and source_id:
                    primary = re.fullmatch(r"i(\d+)", source_id)
                    if primary and previous_id != "i" + str(int(primary[1]) - 1):
                        separator *= 2
                parts.append((separator if parts else "") + text)
                previous_id = source_id

            for s in st["sections"]:
                if not reviewed and s["status"] != "approved":
                    pages = sorted(
                        {
                            p
                            for i in s["items"]
                            for p in ([l["page"] for l in i["locations"]] or [i["anchor_page"]])
                        }
                    )
                    note = " · Source pages " + ", ".join(map(str, pages)) if pages else ""
                    append("> **Needs review**" + note)
                pending_description = ""
                for item in s["items"]:
                    if not item.get("included", True):
                        continue
                    is_caption = re.match(
                        r"^\s*(?:\**Fig(?:ure)?\.?\s*[\dA-Z]|<figcaption\b)", item["text"], re.I
                    )
                    if pending_description and not is_caption:
                        append(pending_description)
                        pending_description = ""
                    append(item["text"], item.get("source_separator") or "\n\n", item["id"])
                    if item["description"]:
                        pending_description = item["description"]
                append(pending_description)
            document = "".join(parts) + st.get("source_suffix", "\n")
            data = document.encode()
            name = ("reviewed" if reviewed else "draft") + ".md"
            assets = set()
            if reviewed or zip_assets:
                refs = review_figures.review_definitions(st)
                inventory = (image for section in st["sections"] for item in section["items"]
                             if item.get("included", True)
                             for field in ("text", "description")
                             for image in review_figures.images(item[field], refs))
                for image in inventory:
                    filenames = review_figures.packaged(image, self.assets)
                    if filenames:
                        assets.update(filenames)
                    elif reviewed:
                        raise ValueError("Reviewed Markdown still has a missing figure. Open Export and "
                                         "choose a local image or a description for " + (image.alt or "the figure") + ".")
            if not zip_assets:
                return data
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
                out.writestr(name, data)
                for filename in sorted(assets):
                    out.write(self.assets / filename, "assets/" + filename)
            return buf.getvalue()

    def retry(self, req):
        reason = req.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Choose a reason for requesting another reading.")
        force_ocr = req.get("force_ocr", False)
        if type(force_ocr) is not bool:
            raise ValueError("force_ocr must be a boolean.")
        options = {}
        if force_ocr:
            from pdf_regions import raster_settings

            settings = raster_settings(req.get("raster_dpi", 200), req.get("raster_color_mode", "rgb"))
            options = dict(force_ocr=True, raster_dpi=settings["dpi"], color_mode=settings["color_mode"])
        with self.lock():
            st = self.read()
            if req.get("revision") != st["revision"]:
                raise Conflict("A newer decision was saved. Reload this review.")
            section = next((s for s in st["sections"] if s["id"] == req.get("section")), None)
            if not section:
                raise ValueError("Select the section to retry.")
            wanted = req.get("item")
            targets = [i for i in section["items"] if i["id"] == wanted] if wanted else list(section["items"])
            if not targets:
                raise ValueError("Select an item to retry.")
            before = review_undo.checkpoint(st)
            batch = uuid.uuid4().hex
            jobs = []
            for item in targets:
                item.update(
                    needs_decision=True,
                    reason=reason,
                    retry_batch=batch,
                    retry_owner=os.getpid(),
                    retry_status=RETRY_PENDING,
                )
                events(item, "flag", reason=reason, revision=st["revision"], force_ocr=force_ocr)
                jobs.append(copy.deepcopy(item))
            section["status"] = "pending"
            section["retry_status"] = "Review requested."
            events(st, "retry", section=section["id"], item=wanted, revision=st["revision"], force_ocr=force_ocr)
            review_undo.remember(st, before, "retry", section["id"], wanted, batch=batch)
            self.save_decision(st)
            source_signature = [i["id"] for i in section["items"]]
        try:
            results = [self.next_reading(jobs[0], batch, **options)] if wanted else self.section_readings(jobs, batch, **options)
        except Exception as exc:
            # The engine boundary includes third-party adapters. Every ordinary
            # failure must finish its pending state; process interrupts propagate.
            results = [(None, None, "Retry failed: " + str(exc), None) for _ in jobs]
        with self.lock():
            st = self.read()
            before = review_undo.checkpoint(st)
            for old, (key, text, note, artifact) in zip(jobs, results):
                sec = next((s for s in st["sections"] if any(i["id"] == old["id"] for i in s["items"])), None)
                item = next((i for i in sec["items"] if i["id"] == old["id"]), None) if sec else None
                current = (
                    item
                    and item.get("retry_batch") == batch
                    and sec["id"] == section["id"]
                    and [i["id"] for i in sec["items"]] == source_signature
                    and item["text"] == old["text"]
                    and item["locations"] == old["locations"]
                    and len(item["history"]) == len(old["history"])
                    and item.get("needs_decision")
                    and sec["status"] != "approved"
                )
                entry = dict(engine=key, reason=reason, note=note, artifact=artifact, item_id=old["id"], force_ocr=force_ocr)
                if artifact:
                    entry["extraction"] = json_file(self.work / artifact / "attempt.json", {})
                else:
                    entry["run_id"] = st.get("candidate_runs", {}).get(key, st["run_id"])
                if not current:
                    events(st, "superseded retry", candidate=text, **entry)
                    if item:
                        events(item, "superseded retry", candidate=text, **entry)
                    if item and item.get("retry_batch") == batch:
                        item["retry_status"] = (
                            "Section changed during retry. Previous result retained in history."
                        )
                    continue
                candidate_key = key
                if force_ocr and key and artifact and (text or (self.work / artifact / "candidate.md").is_file()):
                    extraction = entry.get("extraction", {})
                    metadata = item.setdefault("candidate_metadata", {})
                    candidate_key = next((k for k, value in metadata.items()
                                          if value.get("cache_key") == extraction.get("cache_key") and
                                          value.get("engine") == key and
                                          item["alternatives"].get(k) == text), None)
                    if candidate_key is None:
                        index = 1
                        while f"{key}:ocr:{index}" in metadata or f"{key}:ocr:{index}" in item["alternatives"]:
                            index += 1
                        candidate_key = f"{key}:ocr:{index}"
                        name = self.registry.get(key).name
                        label = name + " · forced OCR" + (f" {index}" if index > 1 else "")
                        metadata[candidate_key] = dict(engine=key, force_ocr=True, label=label,
                                                       cache_key=extraction.get("cache_key"), artifact=artifact)
                    entry["reading_key"] = candidate_key
                if key:
                    item["attempted"].append(candidate_key)
                if text:
                    item["alternatives"][candidate_key] = text
                elif artifact and (self.work / artifact / "candidate.md").is_file():
                    item.setdefault("context_candidates", {})[candidate_key] = (
                        self.work / artifact / "candidate.md"
                    ).read_text()
                item["retry_status"] = note
                events(item, "retry result", candidate=text, **entry)
                sec["retry_status"] = (
                    note if wanted else "Section retry finished. Inspect each item’s returned reading."
                )
            review_undo.finish_retry(st, before, batch)
            self.save_decision(st)
            return self.view(st)

    def section_readings(self, jobs, batch, *, force_ocr=False, raster_dpi=200, color_mode="rgb"):
        # One request for the whole section. Keep split/joined alternatives for manual
        # comparison in the retry artifact rather than duplicating them into neighbours.
        if len(jobs) == 1:
            return [self.next_reading(jobs[0], batch, force_ocr=True, raster_dpi=raster_dpi,
                                      color_mode=color_mode)] if force_ocr else [self.next_reading(jobs[0], batch)]
        anchor = (min(jobs, key=lambda i: {"display": 0, "table": 1, "image": 2}.get(i["kind"], 3))
                  if force_ocr else next((i for i in jobs if i["kind"] in ("display", "table", "image")), jobs[0]))
        whole = copy.deepcopy(anchor)
        whole.update(id="section", locations=[], alternatives={}, attempted=[])
        for job in jobs:
            whole["locations"].extend(loc for loc in job["locations"] if loc not in whole["locations"])
        order = choose_order(whole["kind"], registry=self.registry, force_ocr=force_ocr)
        used = set.intersection(*[{i["engine"], *i["attempted"]} for i in jobs])
        for k in order:
            if not force_ocr and k not in used and all(k in i["alternatives"] for i in jobs):
                return [
                    (k, i["alternatives"][k], f"{k} reading from this PDF is ready to compare.", None)
                    for i in jobs
                ]
        whole["attempted"] = list(used)
        key, reading, note, artifact = self.next_reading(whole, batch, force_ocr=True, raster_dpi=raster_dpi,
                                                      color_mode=color_mode) if force_ocr else self.next_reading(whole, batch)
        if not reading:
            return [(key, None, note, artifact) for i in jobs]
        refs, owners = [], []
        for j, i in enumerate(jobs):
            _, us, _ = prepare_units(i["text"])
            for u in us:
                u.index = len(refs)
                refs.append(u)
                owners.append(j)
        parts, others, other_owners = prepare_units(reading)
        results = [
            (key, None, "No unique passage aligned. Check the returned section in history.", artifact)
            for i in jobs
        ]
        for group in align(refs, others):
            left = {owners[n] for n in group.ref}
            right = sorted({other_owners[n] for n in group.other})
            if len(left) == 1 and right:
                results[left.pop()] = (key, "\n\n".join(parts[n][1] for n in right), note, artifact)
        return results

    def next_reading(self, item, batch, *, force_ocr=False, raster_dpi=200, color_mode="rgb"):
        from book_extract import materialize_native_links
        from pdf_regions import cached_attempt, prepare_regions, region_requires_raster, retry_identity, retry_inventory

        used = {item["engine"], *item["attempted"]}
        boxes = item["locations"]
        with pymupdf.open(self.pdf) as doc:
            page_ids = [loc["page"] for loc in boxes] or [item["anchor_page"]]
            # Both rotated crops and inseparable overlapping glyph boxes need
            # raster inputs. Native text elsewhere cannot make them suit Quick.
            rasterized = any(region_requires_raster(doc[loc["page"] - 1], loc["bbox"])
                             for loc in boxes)
            scan = rasterized or not any(doc[n - 1].get_text().strip() for n in page_ids)
        order = choose_order(item["kind"], scan or force_ocr, self.registry, force_ocr=force_ocr)
        for key in order:
            if not force_ocr and key not in used and key in item["alternatives"]:
                return (
                    key,
                    item["alternatives"][key],
                    f"{key} reading from this PDF is ready to compare. Remember to choose a reading.",
                    None,
                )
        if not boxes:
            return None, None, "Mark the source region on the PDF to run another engine.", None
        key = next(
            (
                k
                for k in order
                if (force_ocr or k not in used)
                and self.registry.get(k)
                and availability(self.registry.get(k), self.registry)[0]
            ),
            None,
        )
        if key is None:
            return (
                None,
                None,
                "No suitable OCR-capable engine is available for this reading. "
                "Correct the text or keep the current reading." if force_ocr else
                "No further suitable engine is available. Correct the text or keep the current reading.",
                None,
            )
        engine = self.registry.get(key)
        page_table = key == "docling" and item["kind"] == "table" and (force_ocr or item["id"] != "section")
        source_hash = fingerprint(self.pdf)
        if source_hash != self.read()["sha256"]:
            raise ValueError("The review's original PDF changed; restore its verified source before retrying.")
        cache_key, identity = retry_identity(engine, self.registry, source_hash, boxes, item["kind"],
                                             force_ocr=force_ocr, dpi=raster_dpi, color_mode=color_mode,
                                             full_pages=page_table, matching_text=item["text"])
        cacheable = identity["runtime"] is not None and all(
            digest is not None for digest in identity["configuration_files"].values())
        cached = cached_attempt(self.work, cache_key, self.assets) if cacheable else None
        if cached:
            folder, attempt, candidate = cached
            return key, candidate if attempt["selectable"] else None, (
                "Reused verified " + ("forced OCR" if force_ocr else "engine") + " reading. " + attempt["result_note"]
            ), str(folder.relative_to(self.work))
        folder = self.work / "retries" / batch / item["id"]
        folder.mkdir(parents=True)
        cut = folder / "region.pdf"
        raster, cues = prepare_regions(self.pdf, cut, boxes, force_ocr=force_ocr, dpi=raster_dpi,
                                      color_mode=color_mode, full_pages=page_table)
        result = run_engine(self.registry.get(key), cut, folder / "output", self.registry, timeout=900)
        artifact = str(folder.relative_to(self.work))
        package = {"quick": "pymupdf4llm", "marker": "marker-pdf"}.get(key, key)
        package_version, version_error = None, None
        try:
            version = subprocess.run(
                [str(self.registry.env_python(engine.env)), "-c",
                 "import importlib.metadata as m,sys; print(m.version(sys.argv[1]))", package],
                capture_output=True, text=True, timeout=10,
            )
            package_version = version.stdout.strip() if version.returncode == 0 else None
        except (OSError, subprocess.SubprocessError) as exc:
            version_error = str(exc)
        attempt = dict(
            engine=key,
            package_version=package_version,
            package_version_error=version_error,
            input_scope="source pages" if page_table else "selected regions",
            source_sha256=fingerprint(cut),
            original_pdf_sha256=source_hash,
            input_sha256=fingerprint(cut),
            force_ocr=force_ocr,
            dpi=raster_dpi if force_ocr else None,
            color_mode=color_mode if force_ocr else None,
            raster=raster,
            cache_key=cache_key,
            cacheable=cacheable,
            cache_identity=identity,
            locations=boxes,
            ok=result.ok,
            note=result.note,
            command_template=engine.command,
        )
        atomic(folder / "attempt.json", json.dumps(attempt, ensure_ascii=False, indent=2).encode())
        if not result.ok:
            return (
                key,
                None,
                f"{key}" + (" · forced OCR" if force_ocr else "") + f": {result.note or 'no readable extraction'}. " +
                ("Retry OCR or use an ordinary retry for another reading." if force_ocr else
                 "Flag again to try the next engine."),
                artifact,
            )
        if not result.md_path.resolve().is_relative_to(folder.resolve()):
            raise ValueError("The retry engine returned an output outside its own attempt.")
        candidate = collect_assets(
            result.md_path.read_text(encoding="utf-8"), result.md_path, folder.resolve(), self.assets
        ).strip()
        selectable = True
        note = f"{key}" + (" · forced OCR" if force_ocr else "") + (
            f" processed {len(boxes)} selected source region(s). Check the candidate before accepting."
        )
        if page_table:
            selected = matching_tables(candidate, cues, item["text"])
            if not selected:
                selectable = False
                note = "No unique table matched the selected region. Compare the full-page reading and edit the item."
            else:
                candidate = selected
        atomic(folder / "candidate.md", candidate.encode())
        materialize_native_links(folder / "output")
        names = {review_figures.asset_name(image.url) for image in review_figures.images(
            candidate, review_figures.definitions([candidate]))}
        attempt.update(selectable=selectable, result_note=note, artifacts=retry_inventory(folder),
                       assets={name: fingerprint(self.assets / name) for name in names if name})
        atomic(folder / "attempt.json", json.dumps(attempt, ensure_ascii=False, indent=2).encode())
        return (
            key,
            candidate if selectable else None,
            note,
            artifact,
        )
