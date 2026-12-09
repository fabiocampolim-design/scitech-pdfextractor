# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Playbook rule 15: the suite guards the docs.

Checks the public CLI inventory in its own AGENTS.md entry and manual section,
the README's selftest pointer, and device claims in the agent skill.
"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for sub in ("pipeline", "tools", "scripts", "docs", os.path.join("tests", "fixtures")):
    sys.path.insert(0, os.path.join(ROOT, sub))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _flags(parser):
    out = set()
    for a in parser._actions:
        for s in a.option_strings:
            if s.startswith("--") and s != "--help":
                out.add(s)
    return out


class FlagsDocumented(unittest.TestCase):
    COMMANDS = [
        ("pipeline/extract.py", "## 3. Extracting", ()),
        ("pipeline/review.py", "### Whole-paper review", ()),
        ("tools/postprocess.py", "## 4. Post-processing", ()),
        ("tools/engines.py", "### 5.3 The engine registry", ()),
        ("tools/marker_service.py", "### 5.3 The engine registry", ()),
        ("tools/compare.py", "### 5.3 The engine registry", ()),
        ("tools/score.py", "### 5.1 The fixture suite", ()),
        ("tools/roundtrip.py", "### 5.2 Round trips", ("elements",)),
        ("tools/roundtrip.py", "### 5.2 Round trips", ("document",)),
        ("tools/private_regressions.py", "### Private crop regressions", ()),
        ("docs/build_manual.py", "### 5.5 The manual itself", ()),
        ("scripts/watch_upstream.py", "### 5.6 Upstream watch", ()),
        ("tests/fixtures/build_fixtures.py", "### 5.1 The fixture suite", ()),
        ("tests/fixtures/run_fixtures.py", "### 5.1 The fixture suite", ()),
        ("bench/run.py", "### 5.4 The benchmark harness", ()),
        ("bench/review.py", "### 5.4 The benchmark harness", ()),
        ("bench/check_release.py", "### 5.4 The benchmark harness", ()),
    ]

    def test_public_cli_flags_are_in_their_own_documentation(self):
        agents, manual = _read("AGENTS.md"), _read("docs", "USER_MANUAL.md")
        for path, heading, arguments in self.COMMANDS:
            with self.subTest(command=path, arguments=arguments):
                proc = subprocess.run([sys.executable, os.path.join(ROOT, path), *arguments, "--help"],
                                      capture_output=True, text=True, timeout=30)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                option_lines = "\n".join(line for line in proc.stdout.splitlines() if line.lstrip().startswith("-"))
                flags = set(re.findall(r"--[a-z](?:[a-z-]*[a-z])?(?![\w-])", option_lines)) - {"--help"}
                entry = next((line for line in agents.splitlines() if line.startswith("|") and f"`{path}`" in line), "")
                if path.startswith("bench/") and path != "bench/check_release.py":
                    entry = next(line for line in agents.splitlines() if line.startswith("| `bench/`"))
                self.assertTrue(entry, f"{path}: missing AGENTS.md entry")
                start = next((m for m in re.finditer(r"(?m)^#{1,6} .+$", manual) if m[0].startswith(heading)), None)
                self.assertIsNotNone(start, heading)
                level = len(start[0].split()[0])
                following = re.search(r"(?m)^#{1," + str(level) + r"} ", manual[start.end():])
                section = manual[start.end():start.end() + following.start()] if following else manual[start.end():]
                for flag in flags:
                    pattern = re.escape(flag) + r"(?![\w-])"
                    self.assertRegex(entry, pattern, f"{path}: {flag} missing from its AGENTS.md entry")
                    self.assertRegex(section, pattern, f"{path}: {flag} missing from its manual section")


class HonestyRules(unittest.TestCase):
    def test_readme_and_skill_point_at_selftest(self):
        self.assertIn("--selftest", _read("README.md"))
        self.assertIn("--selftest", _read("SKILL.md"))

    def test_skill_makes_no_unconditional_gpu_claim(self):
        low = _read("SKILL.md").lower()
        self.assertNotIn("under 1 gb of vram", low)
        self.assertNotIn("beat five other", low)

    def test_skill_has_no_personal_paths(self):
        text = _read("SKILL.md")
        self.assertNotIn(":\\Users\\", text)
        self.assertNotIn("/Users/", text)

    def test_manual_lists_limitations(self):
        text = _read("docs", "USER_MANUAL.md")
        self.assertIn("## 6. Known limitations", text)
        for term in ("Greek", "Ligatures", "Accents", "bra-ket"):
            self.assertIn(term, text)


if __name__ == "__main__":
    unittest.main()
