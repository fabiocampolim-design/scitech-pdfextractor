# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""One-off: seed manifest.json with cached extraction results from the
original benchmark, so the demo run of ensemble.py exercises the merge
logic without re-running 3-15 minute extraction jobs we already have.
"""
import json
import sys
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "ensemble_out")
OUT.mkdir(exist_ok=True)

SCRATCH = Path(sys.argv[2] if len(sys.argv) > 2 else "scratch")

data = {
    "Finite_difference_pseudopotential_method": {
        "stages": {
            "triage": {"status": "ok", "is_scanned": False, "run_marker": True, "reason": "native text -- both tools run, merged."},
            "extract:mineru": {"status": "ok", "path": str(SCRATCH / "out_mineru" / "Finite_difference_pseudopotential_method" / "auto" / "Finite_difference_pseudopotential_method_content_list.json")},
            "extract:marker": {"status": "ok", "path": str(SCRATCH / "out_marker_json" / "Finite_difference_pseudopotential_method" / "Finite_difference_pseudopotential_method.json")},
        }
    },
    "guantes_farantos_2000": {
        "stages": {
            "triage": {"status": "ok", "is_scanned": False, "run_marker": True, "reason": "native text -- both tools run, merged."},
            "extract:mineru": {"status": "ok", "path": str(SCRATCH / "out_mineru" / "guantes_farantos_2000" / "auto" / "guantes_farantos_2000_content_list.json")},
            "extract:marker": {"status": "ok", "path": str(SCRATCH / "out_marker_json" / "guantes_farantos_2000" / "guantes_farantos_2000.json")},
        }
    },
}

(OUT / "manifest.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
print("seeded", OUT / "manifest.json")
