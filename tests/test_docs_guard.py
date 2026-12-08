# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Playbook rule 15: the suite guards the docs.

Fails when a command-line flag of any script is missing from AGENTS.md or
docs/USER_MANUAL.md, when the README contradicts the selftest's honesty rule,
or when the SKILL.md copy claims a device the code cannot know.
"""
import os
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
    MODULES = ["extract", "postprocess", "build_manual", "watch_upstream", "engines", "compare", "private_regressions"]

    def test_every_flag_is_in_agents_and_manual(self):
        agents, manual = _read("AGENTS.md"), _read("docs", "USER_MANUAL.md")
        for name in self.MODULES:
            mod = __import__(name)
            flags = _flags(mod.build_parser())
            self.assertTrue(flags, name)
            for f in sorted(flags):
                self.assertIn(f, agents, f"{name}: {f} missing from AGENTS.md")
                self.assertIn(f, manual, f"{name}: {f} missing from docs/USER_MANUAL.md")

    def test_roundtrip_and_fixture_flags_are_documented(self):
        # roundtrip.py and the fixture scripts build their parsers inside main(); documented by hand
        agents, manual = _read("AGENTS.md"), _read("docs", "USER_MANUAL.md")
        for f in ("--pdf", "--content-list", "--dpi", "--threshold", "--work", "--md",
                  "--no-tex", "--check", "--score-only", "--refresh-golden", "--only", "--source"):
            self.assertIn(f, agents, f)
            self.assertIn(f, manual, f)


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
