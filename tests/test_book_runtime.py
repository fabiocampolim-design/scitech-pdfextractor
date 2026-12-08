# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Cache fingerprints use the same effective paths as engine dispatch."""
import argparse
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from book_extract import config_for  # noqa: E402
from engines import Engine, Registry  # noqa: E402


class BookRuntimeTests(unittest.TestCase):
    def test_tilde_configured_script_changes_invalidate_resume(self):
        temporary = tempfile.TemporaryDirectory(prefix="pdfextract-runtime-", dir=Path.home())
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        worker = folder / "worker.py"
        worker.write_text("print('first engine')\n")
        relative = "~/" + worker.relative_to(Path.home()).as_posix()
        engine = Engine(1, "trial", "Trial", "test", ["{python}", "{worker}"], "{out}/{stem}.md")
        registry = Registry([engine], {"worker": relative}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        _, first = config_for(args, engine, registry, True)
        worker.write_text("print('second engine')\n")
        _, second = config_for(args, engine, registry, True)
        self.assertNotEqual(first, second)

    def test_changed_registered_model_configuration_invalidates_resume(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        config = Path(temporary.name) / "model.json"
        config.write_text('{"model": "first"}')
        engine = Engine(1, "trial", "Trial", "test", ["{python}"], "{out}/{stem}.md",
                        environment={"MODEL_CONFIG": str(config)})
        registry = Registry([engine], {}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        _, first = config_for(args, engine, registry, True)
        config.write_text('{"model": "second"}')
        _, second = config_for(args, engine, registry, True)
        self.assertNotEqual(first, second)

    def test_direct_model_configuration_in_environment_invalidates_resume(self):
        args = argparse.Namespace(keep_raw=False, quick=False, lang="ch", retries=1,
                                  fallback=False, no_blocks=False)
        with patch.dict("os.environ", MINERU_MODEL_SOURCE="local"):
            _, first = config_for(args, None, None, False)
        with patch.dict("os.environ", MINERU_MODEL_SOURCE="huggingface"):
            _, second = config_for(args, None, None, False)
        self.assertNotEqual(first, second)

    def test_engine_executable_on_configured_path_is_fingerprinted(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        worker = folder / "trial-extractor"
        worker.write_text("#!/bin/sh\nexit 0\n")
        worker.chmod(0o755)
        engine = Engine(1, "trial", "Trial", "test", [worker.name], "{out}/{stem}.md",
                        environment={"PATH": str(folder)})
        registry = Registry([engine], {}, {"test": sys.executable})
        args = argparse.Namespace(keep_raw=False)
        _, first = config_for(args, engine, registry, True)
        worker.write_text("#!/bin/sh\nexit 2\n")
        _, second = config_for(args, engine, registry, True)
        self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
