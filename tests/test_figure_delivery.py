# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
import json
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import extract
from engines import load_registry
from figure_links import image_urls
from run_storage import publish_links, start_run


class FigureDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pdf = self.root / 'paper name.pdf'
        self.pdf.write_text('fixture')
        self.raw = b'![plot](images/panel%20A.jpg "caption")\r\n'
        auto = self.root / 'native' / self.pdf.stem / 'auto'
        (auto / 'images').mkdir(parents=True)
        (auto / 'images' / 'panel A.jpg').write_bytes(b'image')
        (auto / (self.pdf.stem + '.md')).write_bytes(self.raw)
        (auto / (self.pdf.stem + '_content_list.json')).write_text(
            json.dumps([{'type': 'image', 'img_path': 'images/panel A.jpg', 'page_idx': 2}])
        )

    def test_native_draft_raw_copy_and_sidecar_open_the_same_image(self):
        out = self.root / 'out'
        with start_run(self.pdf, out, out / 'log') as run:
            self.assertTrue(extract.collect_mineru_output(run.pdf, self.root / 'native', run.directory))
            extract.postprocess_output(run.pdf, run.directory, keep_raw=True)
            publish_links(out, run, keep_raw=True)
            for folder in (run.directory, out):
                text = (folder / 'paper name.md').read_text()
                url = text.split('](')[1].split(' "')[0]
                self.assertEqual((folder / unquote(url)).read_bytes(), b'image')
                raw = folder / 'paper name.raw.md'
                self.assertEqual(raw.read_bytes(), self.raw)
                self.assertEqual((folder / 'images/panel A.jpg').read_bytes(), b'image')
                blocks = json.loads((folder / 'paper name.blocks.json').read_text())
                self.assertEqual((folder / blocks[0]['img_path']).read_bytes(), b'image')

    def test_nested_engine_images_open_from_both_markdown_copies(self):
        script = self.root / 'engine.py'
        script.write_text("from pathlib import Path\nimport sys\np = Path(sys.argv[1]); p.mkdir()\n"
                          "(p / 'fig.png').write_bytes(b'plot')\n"
                          "(p / 'paper name.md').write_text('![plot](fig.png)')\n")
        regpath = self.root / 'reg.toml'
        regpath.write_text(f'[python]\ntest = {json.dumps(sys.executable)}\n[[engines]]\n'
                           'key = "marker"\ndefault = true\nenv = "test"\n'
                           f'command = {json.dumps(["{python}", str(script), "{out}/{stem}"])}\n'
                           'output = "{out}/{stem}/{stem}.md"\n')
        reg = load_registry(regpath)
        target = self.root / 'result'
        extract.run_multi(self.pdf, target, reg.engines, reg, True)
        for path in (target / 'paper name.md', target / 'paper name.alt/marker.md',
                     target / 'paper name.alt/marker/paper name/paper name.md'):
            url = path.read_text().split('](')[1].rstrip(')')
            self.assertEqual((path.parent / unquote(url)).read_bytes(), b'plot')

    def test_raw_primary_and_conflicting_image_names(self):
        out = self.root / 'published'
        for name, content in [('first', b'one'), ('second', b'two')]:
            pdf = self.root / (name + '.pdf')
            pdf.write_bytes(content)
            with start_run(pdf, out, out / 'log') as run:
                (run.directory / (name + '.md')).write_bytes(self.raw)
                assets = run.directory / (name + '_assets')
                assets.mkdir()
                (assets / 'panel A.jpg').write_bytes(content)
                (run.directory / 'images').symlink_to(assets.name)
                if name == 'first':
                    publish_links(out, run, keep_raw=False, raw_primary=True)
                    self.assertEqual((out / 'first.md').read_bytes(), self.raw)
                else:
                    with self.assertRaisesRegex(FileExistsError, 'conflicting native image'):
                        publish_links(out, run, keep_raw=False, raw_primary=True)
                    self.assertFalse((out / 'second.md').exists())
                    self.assertEqual((run.directory / 'images/panel A.jpg').read_bytes(), b'two')
        self.assertEqual((out / 'images/panel A.jpg').read_bytes(), b'one')

    def test_rebase_only_local_images_outside_code(self):
        literal = ('`![example](image.png)`\n'
                   '    ![example](indented.png)\n'
                   '~~~md\n![example](fenced.png)\n~~~\n'
                   '![](data:image/png;base64,AAAA)\n![](https://example.org/image.png)\n')
        original = literal + '<img src="panel%20A.jpg"> ![plot](<p(a).png> "see panel")'
        expected = literal + '<img src="out/panel%20A.jpg"> ![plot](<out/p%28a%29.png> "see panel")'
        self.assertEqual(image_urls(original, lambda p: Path('out') / p), expected)
