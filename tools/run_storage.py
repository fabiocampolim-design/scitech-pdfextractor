# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Content-addressed document histories and Linux compatibility links."""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from figure_links import link_native_images


def unique_stamp() -> str:
    utc = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    return f"{utc}-{uuid.uuid4().hex}"


@dataclass
class DraftRun:
    directory: Path
    pdf: Path
    metadata: dict

    def save(self, **updates) -> None:
        self.metadata.update(updates)
        path = self.directory / "run.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(path)


@contextmanager
def start_run(source: Path, out: Path, log_path: Path):
    # Hash and extract the same snapshot, even if the input path changes mid-run.
    with tempfile.TemporaryDirectory(prefix="pdfextract-input-") as tmp:
        snapshot = Path(tmp) / source.name
        fingerprint = hashlib.sha256()
        with source.open("rb") as original, snapshot.open("xb") as saved:
            while block := original.read(1024 * 1024):
                fingerprint.update(block)
                saved.write(block)
        digest = fingerprint.hexdigest()
        directory = out / "documents" / digest / "runs" / unique_stamp()
        directory.mkdir(parents=True)
        run = DraftRun(directory, snapshot, {
            "source": str(source.absolute()), "sha256": digest, "run_id": directory.name,
            "audit_log": os.path.relpath(log_path, directory), "markdown": None,
            "review_status": None, "engine": None,
            "engines": [],
        })
        run.save(status="running")
        try:
            yield run
        except KeyboardInterrupt:
            if run.metadata["status"] == "running":
                run.save(status="interrupted")
            raise
        except Exception as exc:
            if run.metadata["status"] == "running":
                run.save(status="failed", note=str(exc))
            raise


def publish_links(out: Path, run: DraftRun, *, keep_raw: bool, raw_primary: bool = False) -> str | None:
    """Point legacy paths at one completed run. Return a notice for ambiguous names.

    All links for a stem pass through one atomically replaced directory link.
    Only publication holds the lock. Engines run independently in private directories.
    """
    index = out / ".pdfextract"
    index.mkdir(exist_ok=True)
    stem = run.pdf.stem
    pointer = index / hashlib.sha256(os.fsencode(stem)).hexdigest()
    target = Path(os.path.relpath(run.directory, index))
    # A dangling pointer records an ambiguous name permanently for this output root.
    ambiguous = Path("ambiguous")
    lock_fd = os.open(index, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        previous = pointer.readlink() if pointer.is_symlink() else None
        if previous is not None and previous.parent != target.parent:
            target = ambiguous

        aliases = {}
        for suffix in (".md", ".assembled.md", ".raw.md", ".raw.blocks.json", ".cleanup.json", ".blocks.json", "_assets", ".alt", ".compare.md", ".compare.json"):
            alias = out / (stem + suffix)
            link = pointer.relative_to(out) / alias.name
            if os.path.lexists(alias) and not (alias.is_symlink() and alias.readlink() == link):
                # This can be a run from the old layout, a user's edited file or a
                # different stem's artifact (e.g. paper.raw.pdf vs paper.pdf).
                raise FileExistsError(f"existing output {alias} was preserved; use {run.directory}")
            aliases[alias] = link

        assets = run.directory / (stem + "_assets")
        if target != ambiguous and (keep_raw or raw_primary) and (run.directory / "images").is_dir():
            # Native Markdown is byte-identical, including its original images/ URLs.
            # Reserve that namespace only when a flat native copy is exposed.
            pool = index / "raw-images"
            pool.mkdir(exist_ok=True)
            flat = out / "images"
            if not os.path.lexists(flat):
                flat.symlink_to(pool.relative_to(out))
            if not flat.is_symlink() or flat.readlink() != pool.relative_to(out):
                raise FileExistsError(f"existing output {flat} was preserved; use {run.directory}")
            link_native_images(assets, pool)
        obsolete = []
        for alias, link in aliases.items():
            available = target != ambiguous and (run.directory / alias.name).exists()
            if alias.name in (stem + ".raw.md", stem + ".raw.blocks.json") and not keep_raw:
                available = False
            if available and not alias.is_symlink():
                alias.symlink_to(link)
            elif not available and alias.is_symlink():
                obsolete.append(alias)
        pending = index / run.directory.name
        pending.symlink_to(target)
        pending.replace(pointer)
        for alias in obsolete:
            alias.unlink()
        if target == ambiguous:
            return f"{stem}.pdf refers to different documents; use their individual run paths"
        return None
    finally:
        os.close(lock_fd)
