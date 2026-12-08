# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Resumability: a small JSON manifest tracking per-file, per-stage progress
so a halted or crashed run can pick up where it left off instead of
redoing (expensive, GPU/CPU-bound) extraction work.

One manifest.json lives per output directory. Stages recorded per PDF:
  triage        -> which tools were selected and why
  extract:<tool>-> ok / failed, with timing
  merge         -> deterministic merge done
  llm_merge     -> LLM-assisted pass done (only for flagged blocks)

Nothing here assumes a specific pipeline shape beyond "stages complete in
order, and each stage is safe to skip once its status is 'ok'."
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any


class Manifest:
    def __init__(self, out_dir: Path):
        self.path = out_dir / "manifest.json"
        self.data: dict[str, Any] = {}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def _entry(self, pdf_name: str) -> dict:
        return self.data.setdefault(pdf_name, {"stages": {}})

    def stage_status(self, pdf_name: str, stage: str) -> str | None:
        return self._entry(pdf_name)["stages"].get(stage, {}).get("status")

    def is_done(self, pdf_name: str, stage: str) -> bool:
        return self.stage_status(pdf_name, stage) == "ok"

    def record(self, pdf_name: str, stage: str, status: str, **extra):
        entry = self._entry(pdf_name)
        entry["stages"][stage] = {
            "status": status,
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            **extra,
        }
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    def summary(self) -> str:
        lines = []
        for pdf_name, entry in self.data.items():
            stages = entry.get("stages", {})
            statuses = ", ".join(f"{k}={v['status']}" for k, v in stages.items())
            lines.append(f"{pdf_name}: {statuses}")
        return "\n".join(lines)
