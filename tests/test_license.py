# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Playbook rule 17: the warranty disclaimer and limitation of liability must
survive every rewrite - in LICENSE, visibly in the README - and every source
file must carry the SPDX header. Also rule 16: VERSION, CHANGELOG and
CITATION.cff agree."""
import glob
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", errors="replace") as f:
        return f.read()


class LicenceTests(unittest.TestCase):
    def test_license_is_apache_2_with_disclaimers(self):
        text = _read("LICENSE")
        self.assertIn("Apache License", text)
        self.assertIn("Version 2.0", text)
        self.assertIn("WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND", text)
        self.assertIn("Limitation of Liability", text)

    def test_notice_names_project_and_third_party_terms(self):
        text = _read("NOTICE")
        self.assertIn("Apache License, Version 2.0", text)
        for name in ("MinerU", "PyMuPDF", "Marker", "not affiliated"):
            self.assertIn(name, text)

    def test_readme_carries_visible_disclaimer_under_licence(self):
        text = _read("README.md")
        self.assertIn("## Licence", text)
        self.assertIn("### Disclaimer", text)
        self.assertLess(text.index("## Licence"), text.index("### Disclaimer"))
        low = text.lower()
        self.assertIn("without warrant", low)
        self.assertIn("liable", low)
        self.assertIn("not affiliated", low)

    def test_skill_frontmatter_and_citation_match_licence(self):
        self.assertIn("license: Apache-2.0", _read("SKILL.md"))
        self.assertIn("license: Apache-2.0", _read("CITATION.cff"))

    def test_every_python_file_has_spdx_header(self):
        files = [f for pat in ("pipeline/*.py", "tools/*.py", "tests/*.py", "tests/fixtures/*.py",
                               "docs/*.py", "docs/experiments/ensemble/*.py", "scripts/*.py")
                 for f in glob.glob(os.path.join(ROOT, pat))]
        self.assertTrue(files)
        missing = [os.path.relpath(f, ROOT) for f in files
                   if "SPDX-License-Identifier: Apache-2.0" not in _read(f)[:400]]
        self.assertEqual(missing, [])


class VersionTests(unittest.TestCase):
    def test_version_changelog_citation_agree(self):
        version = _read("VERSION").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        self.assertIn(f"## [{version}]", _read("CHANGELOG.md"))
        self.assertIn(f'version: "{version}"', _read("CITATION.cff"))

    def test_extract_reports_the_version(self):
        src = _read("pipeline", "extract.py")
        self.assertIn("VERSION", src)
        self.assertRegex(src, r"--version")


if __name__ == "__main__":
    unittest.main()
