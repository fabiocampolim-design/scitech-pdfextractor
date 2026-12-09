# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""scripts/watch_upstream.py, offline: the fetch is stubbed, the diff and the
report are checked, a network failure exits 1 with a log line."""
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import watch_upstream as w  # noqa: E402


def fake_get(url):
    if "/releases" in url:
        return [{"tag_name": "3.4.5", "name": "MinerU 3.4.5", "published_at": "2026-08-20T00:00:00Z",
                 "html_url": "https://example.invalid/r/3.4.5"}]
    if "/issues" in url:
        return [{"number": 1, "title": "formula spacing", "state": "open", "updated_at": "2026-08-30T00:00:00Z",
                 "html_url": "https://example.invalid/i/1", "user": {"login": "someone"}},
                {"number": 2, "title": "a pr", "state": "closed", "updated_at": "2026-08-29T00:00:00Z",
                 "html_url": "https://example.invalid/p/2", "pull_request": {}}]
    if "/commits/" in url:
        return {"sha": "abcdef1234567890", "commit": {"committer": {"date": "2026-08-31T00:00:00Z"}}}
    if "pypi.org" in url:
        return {"info": {"version": "3.4.5"}}
    raise AssertionError(url)


class WatchTests(unittest.TestCase):
    def test_fetch_keeps_only_public_metadata(self):
        st = w.fetch(fake_get)
        self.assertEqual(st["head"]["sha"], "abcdef123456")
        self.assertEqual(st["issues"][1]["kind"], "pr")
        self.assertNotIn("user", st["issues"][0])          # no identities
        self.assertEqual(st["pypi"]["mineru"], "3.4.5")

    def test_diff_first_run_and_no_change(self):
        st = w.fetch(fake_get)
        first = w.diff(None, st)
        self.assertTrue(first["first"])
        again = w.diff(st, st)
        self.assertFalse(again["head_moved"])
        self.assertEqual(again["new_releases"], [])
        self.assertEqual(again["changed_issues"], [])
        self.assertEqual(again["pypi"], {})

    def test_every_fetched_change_is_reported_before_state_advances(self):
        state = w.fetch(fake_get)
        state["issues"] = [{**state["issues"][0], "number": i, "title": f"Changed issue {i}"}
                           for i in range(40)]
        for previous in (None, {**state, "issues": []}):
            with self.subTest(first=previous is None):
                changes = w.diff(previous, state)
                self.assertEqual(len(changes["changed_issues"]), 40)
                report = w.render(state, changes, "2026-W50")
                self.assertIn("Changed issue 39", report)

    def test_weekly_writes_report_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rc = w.main(["--weekly", "--quiet", "--outdir", str(out), "--state-dir", str(out / ".state")], get=fake_get)
            self.assertEqual(rc, 0)
            reports = list(out.glob("*-W*.md"))
            self.assertEqual(len(reports), 1)
            text = reports[0].read_text(encoding="utf-8")
            self.assertIn("3.4.5", text)
            self.assertIn("Our open findings", text)
            self.assertTrue((out / ".state" / "state.json").exists())
            self.assertTrue(list((out / "logs").glob("watch-*.log")))

    def test_network_failure_exits_one_and_logs(self):
        def down(url):
            raise urllib.error.URLError("no route")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            rc = w.main(["--weekly", "--quiet", "--outdir", str(out), "--state-dir", str(out / ".state")], get=down)
            self.assertEqual(rc, 1)
            log = next((out / "logs").glob("watch-*.log")).read_text(encoding="utf-8")
            self.assertIn("FAILED", log)

    def test_same_week_rerun_preserves_previous_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            args = ["--weekly", "--quiet", "--outdir", str(out), "--state-dir", str(out / ".state")]
            self.assertEqual(w.main(args, get=fake_get), 0)
            report, = out.glob("*-W*.md")
            original = report.read_bytes()
            self.assertEqual(w.main(args, get=fake_get), 0)
            self.assertEqual(report.read_bytes(), original)

    def test_corrupt_saved_state_and_bad_api_shapes_fail_with_a_log(self):
        for corrupt in ("{", "[]", '{"head": 3}'):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                (out / "state.json").write_text(corrupt)
                self.assertEqual(w.main(["--weekly", "--quiet", "--outdir", str(out),
                                         "--state-dir", str(out)], get=fake_get), 1)
                self.assertEqual((out / "state.json").read_text(), corrupt)
                self.assertIn("FAILED", next((out / "logs").glob("*.log")).read_text())
        for bad in ({"message": "rate limited"}, [None], "wrong"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(w.main(["--snapshot", "--quiet", "--outdir", tmp,
                                         "--state-dir", tmp], get=lambda url: bad), 1)


if __name__ == "__main__":
    unittest.main()
