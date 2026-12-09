# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Public documentation must not link to private or missing local evidence."""
from pathlib import Path
import re
import subprocess
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class DocumentationLinksTests(unittest.TestCase):
    def test_tracked_markdown_local_targets_exist(self):
        if (ROOT / ".git").exists():
            files = subprocess.check_output(["git", "ls-files", "-z", "--", "*.md"], cwd=ROOT)
            names = files.decode().split("\0")
        else:
            # Release archives have no Git metadata.
            names = [str(path.relative_to(ROOT)) for path in
                     [*ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), ROOT / "bench/README.md"]]
        for name in names:
            if not name:
                continue
            source = ROOT / name
            # Fixture image files are retained in extraction evidence, rather
            # than bundled alongside the committed Markdown score baselines.
            if source.parent in (ROOT / "tests/fixtures/golden", ROOT / "tests/fixtures/golden_raw"):
                continue
            body = source.read_text(encoding="utf-8")
            body = re.sub(r"(?ms)^ *(`{3,}|~{3,})[^\n]*\n.*?^ *\1 *$", "", body)
            body = re.sub(r"(`+)(?!`).*?(?<!`)\1(?!`)", "", body)
            for match in re.finditer(r"\]\(<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\)|^\[[^\]]+\]:\s*<?([^>\s]+)>?", body, re.M):
                link = match[1] or match[2]
                parsed = urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path:
                    continue
                with self.subTest(source=name, link=link):
                    self.assertTrue((source.parent / unquote(parsed.path)).exists(),
                                    "Local documentation target is missing: " + link)


if __name__ == "__main__":
    unittest.main()
