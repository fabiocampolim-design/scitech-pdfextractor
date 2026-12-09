# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Weekly upstream watch: MinerU releases, issues and PyPI versions.

    python scripts/watch_upstream.py --weekly            # write docs/watch/YYYY-WW.md
    python scripts/watch_upstream.py --snapshot          # first run: record the current state only
    python scripts/watch_upstream.py --weekly --quiet

Reads the GitHub REST API (no token needed at this rate; set GITHUB_TOKEN to
raise the limit) and pypi.org. Keeps only issue/PR number, title, state,
updated_at and URL, and release tag/name/date -- never comment bodies or
author identities. State between runs lives in --state-dir (default
docs/watch/.state, gitignored); reports in --outdir (default docs/watch);
an audit log per run in --log-dir (default <outdir>/logs). Exit 1 when the
network is unreachable (the scheduler surfaces it). Offline tests stub `_get`.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
try:
    VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
except OSError:  # pragma: no cover
    VERSION = "0.0.0"

REPO = "opendatalab/MinerU"
PYPI = ["mineru", "pymupdf4llm", "pymupdf"]
API = "https://api.github.com"


def objects(value, label):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise ValueError(f"Invalid {label}: expected a list of objects")
    return value


def validate_state(state):
    if (not isinstance(state, dict) or not isinstance(state.get("head"), dict)
            or not isinstance(state.get("pypi"), dict)):
        raise ValueError("Invalid saved state: expected head and pypi objects")
    for name, keys in (("releases", ("tag",)), ("issues", ("number", "updated"))):
        for item in objects(state.get(name), "saved " + name):
            if any(key not in item or not isinstance(item[key], (str, int)) for key in keys):
                raise ValueError("Invalid saved " + name + " fields")
    if not isinstance(state["head"].get("sha"), str):
        raise ValueError("Invalid saved head")


def atomic_text(path, text):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix="." + path.name, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _get(url: str) -> object:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "pdfextract-watch/" + VERSION})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok and "github" in url:
        req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch(get=_get) -> dict:
    releases = objects(get(f"{API}/repos/{REPO}/releases?per_page=20"), "releases response")
    issues = objects(get(f"{API}/repos/{REPO}/issues?state=all&sort=updated&per_page=50"), "issues response")
    head = get(f"{API}/repos/{REPO}/commits/master")
    if (not isinstance(head, dict) or not isinstance(head.get("sha"), str)
            or not isinstance(head.get("commit"), dict)
            or not isinstance(head["commit"].get("committer"), dict)):
        raise ValueError("Invalid commit response")
    state = {
        "fetched": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "head": {"sha": head.get("sha", "")[:12], "date": head.get("commit", {}).get("committer", {}).get("date", "")},
        "releases": [{"tag": r.get("tag_name"), "name": r.get("name"), "date": r.get("published_at"),
                      "url": r.get("html_url")} for r in releases],
        "issues": [{"number": i.get("number"), "title": i.get("title"), "state": i.get("state"),
                    "updated": i.get("updated_at"), "url": i.get("html_url"),
                    "kind": "pr" if "pull_request" in i else "issue"} for i in issues],
        "pypi": {},
    }
    for pkg in PYPI:
        info = get(f"https://pypi.org/pypi/{pkg}/json")
        if not isinstance(info, dict) or not isinstance(info.get("info"), dict) or not isinstance(info["info"].get("version"), str):
            raise ValueError(f"Invalid PyPI response for {pkg}")
        state["pypi"][pkg] = info.get("info", {}).get("version")
    return state


def diff(prev: dict | None, cur: dict) -> dict:
    if not prev:
        return {"first": True, "new_releases": cur["releases"], "changed_issues": cur["issues"],
                "pypi": {k: (None, v) for k, v in cur["pypi"].items()}, "head_moved": True}
    seen_rel = {r["tag"] for r in prev.get("releases", [])}
    seen_upd = {i["number"]: i["updated"] for i in prev.get("issues", [])}
    return {
        "first": False,
        "new_releases": [r for r in cur["releases"] if r["tag"] not in seen_rel],
        "changed_issues": [i for i in cur["issues"] if seen_upd.get(i["number"]) != i["updated"]],
        "pypi": {k: (prev.get("pypi", {}).get(k), v) for k, v in cur["pypi"].items()
                 if prev.get("pypi", {}).get(k) != v},
        "head_moved": prev.get("head", {}).get("sha") != cur["head"]["sha"],
    }


def render(cur: dict, d: dict, week: str) -> str:
    lines = [f"# Upstream watch {week} - {REPO}", "", f"Fetched {cur['fetched']}; head `{cur['head']['sha']}` "
             f"({cur['head']['date']}){' - moved' if d['head_moved'] else ''}.", ""]
    lines.append("## Releases" + (" (first snapshot)" if d["first"] else " (new since last run)"))
    lines += [f"- {r['tag']} {r['name'] or ''} - {r['date']} - {r['url']}" for r in d["new_releases"]] or ["- none"]
    lines += ["", "## PyPI"]
    lines += [f"- {k}: {a} -> {b}" for k, (a, b) in d["pypi"].items()] or ["- no change"]
    lines += ["", "## Issues and pull requests updated"]
    lines += [f"- #{i['number']} [{i['kind']}, {i['state']}] {i['title']} - {i['updated']} - {i['url']}"
              for i in d["changed_issues"]] or ["- none"]
    lines += ["", "## Our open findings to re-check against upstream",
              "- formula model output tokenised (`0 . 2`): does a newer pipeline formula model change it?",
              "- lost delimiters (`\\left. ... \\right.` for bra-kets): fixed upstream?",
              "- OCR `-l` options: has an English/Latin model returned (Greek -> CJK misreads)?",
              "- `hybrid`/`vlm` backends: changes to Linux CPU support or GPU requirements?", ""]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weekly", action="store_true", help="fetch, diff against the stored state, write the report")
    ap.add_argument("--snapshot", action="store_true", help="fetch and store the state without diffing")
    ap.add_argument("--state-dir", type=Path, default=ROOT / "docs" / "watch" / ".state")
    ap.add_argument("--outdir", type=Path, default=ROOT / "docs" / "watch")
    ap.add_argument("--log-dir", type=Path, help="audit log directory (default <outdir>/logs)")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--version", action="version", version=f"watch_upstream.py {VERSION}")
    return ap


def main(argv=None, get=_get) -> int:
    args = build_parser().parse_args(argv)
    if not (args.weekly or args.snapshot):
        build_parser().print_usage()
        return 1
    args.state_dir.mkdir(parents=True, exist_ok=True)
    args.outdir.mkdir(parents=True, exist_ok=True)
    log_dir = args.log_dir or args.outdir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    week = now.strftime("%G-W%V")
    log = log_dir / f"watch-{now.strftime('%Y%m%dT%H%M%SZ')}.log"
    state_path = args.state_dir / "state.json"
    try:
        cur = fetch(get)
        validate_state(cur)
        prev = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else None
        if prev is not None:
            validate_state(prev)
    except (urllib.error.URLError, OSError, ValueError) as e:
        log.write_text(f"{now.isoformat()} FAILED: {e}\n", encoding="utf-8")
        if not args.quiet:
            print(f"upstream watch failed: {e}", file=sys.stderr)
        return 1
    if args.weekly:
        d = diff(prev, cur)
        report = args.outdir / f"{week}.md"
        changed = d["first"] or d["head_moved"] or d["new_releases"] or d["changed_issues"] or d["pypi"]
        wrote = changed or not report.exists()
        if wrote:
            previous = report.read_text(encoding="utf-8") + "\n---\n\n" if report.exists() else ""
            atomic_text(report, previous + render(cur, d, week))
        if not args.quiet:
            outcome = "wrote" if wrote else "unchanged"
            print(f"{outcome} {report} ({len(d['new_releases'])} new releases, {len(d['changed_issues'])} issues updated)")
    atomic_text(state_path, json.dumps(cur, indent=1) + "\n")
    log.write_text(f"{now.isoformat()} ok weekly={args.weekly} snapshot={args.snapshot} head={cur['head']['sha']}\n",
                   encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
