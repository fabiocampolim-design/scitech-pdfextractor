# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Portable figure choices in saved reviews and both reviewed downloads."""

import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

import pymupdf

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from review_state import Review
from run_storage import start_run


class PortableFiguresTests(unittest.TestCase):
    url = "https://example.invalid/plot.png"

    def paper(self, body):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        pdf = root / "paper.pdf"
        with pymupdf.open() as doc:
            page = doc.new_page()
            self.png = page.get_pixmap(matrix=pymupdf.Matrix(.1, .1)).tobytes("png")
            doc.save(pdf)
        with start_run(pdf, root / "out", root / "log") as run:
            self.source = run.directory / "paper.md"
            self.original = "# Paper\n\n" + body + "\n"
            self.source.write_text(self.original)
            run.save(status="succeeded", engine="mineru", markdown=self.source.name)
        self.review = Review(run.directory)
        for s in self.review.read()["sections"]:
            for item in s["items"]:
                if item.get("source_gap"):
                    self.review.act(dict(action="omit", section=s["id"], item=item["id"],
                                         revision=self.review.read()["revision"]))

    def act(self, action, section=None, item=None, file_data=None, **kw):
        return self.review.act(dict(action=action, section=section, item=item,
                                    revision=self.review.read()["revision"], **kw), file_data=file_data)

    def approve(self):
        for s in self.review.view()["sections"]:
            self.act("approve", s["id"])

    def issues(self):
        return [(s["id"], i["id"], f) for s in self.review.view()["sections"]
                for i in s["items"] for f in i.get("figure_issues", [])]

    def choose(self, choice, index=0, **kw):
        section, item, f = self.issues()[index]
        return self.act("resolve_figure", section, item, field=f["field"], offset=f["offset"],
                        choice=choice, **kw)

    def check_exports(self, assets=None):
        self.approve()
        md = self.review.export(True)
        with zipfile.ZipFile(io.BytesIO(self.review.export(True, True))) as z:
            self.assertEqual(z.read("reviewed.md"), md)
            self.assertEqual(set(z.namelist()), {"reviewed.md", *(assets or {})})
            for name, data in (assets or {}).items():
                self.assertEqual(z.read(name), data)
        self.assertEqual(self.source.read_text(), self.original)
        return md.decode()

    def test_old_approval_and_annotation_require_explicit_substitution(self):
        self.paper(f"![Result]({self.url})\n\nFigure 1. Measured current.")
        s = self.review.view()["sections"][0]
        item = next(i for i in s["items"] if i["kind"] == "image")
        description = "Current rises with temperature."
        self.act("describe", s["id"], item["id"], text=description)
        self.approve()
        rev = self.review.read()["revision"]
        self.review = Review(self.source.parent)
        for zipped in (False, True):
            with self.assertRaisesRegex(ValueError, "figure"):
                self.review.export(True, zipped)
        self.assertFalse((self.review.work / "reviewed.md").exists())
        self.assertEqual(self.review.read()["revision"], rev)
        self.assertIn(self.url.encode(), self.review.export(False))
        self.choose("description", description=description)
        self.assertEqual(self.review.view()["sections"][0]["status"], "pending")
        self.act("undo")
        self.assertEqual(len(self.issues()), 1)
        self.choose("description", description=description)
        self.review = Review(self.source.parent)
        md = self.check_exports()
        self.assertNotIn(self.url, md)
        self.assertEqual(md.count(description), 1)
        self.assertLess(md.index("Figure 1."), md.index(description))

    def test_file_replacement_in_prose_and_html_only_changes_selected_occurrence(self):
        self.paper(f'First ![A](<{self.url}> "Series A") and <img alt="B" src="//example.invalid/b"> last.')
        before = self.review.read()
        self.assertEqual(len(self.issues()), 2)
        with self.assertRaisesRegex(ValueError, "image"):
            self.choose("file", file_data=b"not an image")
        self.assertEqual(self.review.read(), before)
        self.choose("file", file_data=self.png)
        self.choose("description", description="Series B decreases.")
        path = "assets/" + hashlib.sha256(self.png).hexdigest() + ".png"
        md = self.check_exports({path: self.png})
        self.assertIn(f'First ![A](<{path}> "Series A") and Series B decreases. last.', md)

    def test_reference_images_share_definition_with_ordinary_links_and_ignore_code(self):
        self.paper(f"See ![Plot][src] and [dataset][src].\n\n[src]: {self.url}\n\n"
                   f"`![sample]({self.url})`\n\n```md\n![example]({self.url})\n```")
        self.assertEqual(len(self.issues()), 1)
        self.choose("description", description="The peak is at 5 K.")
        md = self.check_exports()
        self.assertIn("See The peak is at 5 K. and [dataset][src].", md)
        self.assertIn(f"[src]: {self.url}", md)
        self.assertIn(f"`![sample]({self.url})`", md)

    def test_indented_html_table_cell_and_referring_to_a_packaged_asset(self):
        self.paper(f"<table>\n    <tr><td><img src={self.url} alt='Signal'></td></tr>\n</table>")
        self.assertEqual(len(self.issues()), 1)
        self.choose("file", file_data=self.png)
        path = "assets/" + hashlib.sha256(self.png).hexdigest() + ".png"
        self.assertIn(f'<img src="{path}"', self.check_exports({path: self.png}))
        s = self.review.view()["sections"][0]
        table = next(i for i in s["items"] if i["kind"] == "table")
        self.assertIn("/asset/", table["preview"])
        self.act("edit", s["id"], table["id"], text=table["text"].replace(path, "./" + path))
        self.assertEqual(self.issues(), [])
        self.assertIn("./" + path, self.check_exports({path: self.png}))

    def test_remote_reference_inside_annotation_can_be_resolved_and_undone(self):
        self.paper(f"![Result]({self.url})\n\nFigure 1. Measured current.")
        self.choose("file", file_data=self.png)
        s = self.review.read()["sections"][0]
        fig = next(i for i in s["items"] if i["kind"] == "image")
        self.act("describe", s["id"], fig["id"], text=f"See ![detail]({self.url}).")
        self.assertEqual(self.issues()[0][2]["field"], "description")
        self.choose("description", description="peak B")
        self.assertEqual(self.issues(), [])
        self.assertEqual(self.review.read()["sections"][0]["items"][1]["description"], "See peak B.")
        self.act("undo")
        self.assertEqual(self.issues()[0][2]["field"], "description")

    def test_responsive_html_uses_packaged_images_or_explicit_replacement(self):
        name = hashlib.sha256(b"png").hexdigest() + ".png"
        path = "assets/" + name
        self.paper(f"<picture><source srcset='{self.url} 2x'><img src='{path}' alt='Peak'></picture>")
        (self.review.assets / name).write_bytes(self.png)
        self.assertEqual(len(self.issues()), 1)
        self.choose("description", description="Peak at 2 eV.")
        self.assertIn("Peak at 2 eV.", self.check_exports())
        self.assertNotIn("<picture>", self.review.export(True).decode())
        self.act("undo")  # approval
        self.act("undo")  # restore image
        sec, item, _ = self.issues()[0]
        self.act("edit", sec, item, text=f"<img src='{path}' srcset='{path} 2x' alt='Peak'>")
        self.assertEqual(self.issues(), [])
        self.check_exports({path: self.png})
