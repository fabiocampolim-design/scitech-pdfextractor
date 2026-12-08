# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""One self-contained HTML review page per document: the critical spots
first (disagree, extra, majority), each with the page crop from the
reference sidecar and every engine's text side by side; then every
engine's full Markdown, collapsed. For a human to check in detail.

    python bench/review.py                 # every document with a comparison
    python bench/review.py --only D4 --outdir somewhere/

Reads bench/local.toml for paths, <outputs>/compare/<id>.compare.json and
<outputs>/<engine>/<id>.md; writes <outputs>/review/<id>.html (images
embedded as data URIs, no external resources).
"""
from __future__ import annotations

import argparse
import base64
import fcntl
import html
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
from run import benchmark_lock, load_local, load_manifest, read_result  # noqa: E402
from compare import reference_message  # noqa: E402

CSS = """
:root{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6b66;--line:#ddd9d0;--dis:#b3261e;--ext:#8a5a00;--maj:#2f5f8a;--ok:#2e6b3c;--card:#fff}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#17171a;--fg:#ecebe6;--mut:#a3a29c;--line:#34343a;--card:#202024;--dis:#ff7b72;--ext:#e3b341;--maj:#79b8ff;--ok:#7ee787}}
:root[data-theme="dark"]{--bg:#17171a;--fg:#ecebe6;--mut:#a3a29c;--line:#34343a;--card:#202024;--dis:#ff7b72;--ext:#e3b341;--maj:#79b8ff;--ok:#7ee787}
body{background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;margin:0;padding:24px;max-width:1200px}
h1{font-size:22px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 8px}h3{font-size:14px;margin:0 0 6px;font-weight:600}
.meta{color:var(--mut);margin-bottom:12px}.counts span{display:inline-block;margin-right:14px}
.spot{border:1px solid var(--line);border-left:4px solid var(--line);border-radius:6px;padding:12px 14px;margin:10px 0;background:var(--card)}
.spot.disagree{border-left-color:var(--dis)}.spot.extra{border-left-color:var(--ext)}.spot.majority{border-left-color:var(--maj)}
.eng{display:grid;grid-template-columns:110px 1fr;gap:6px 12px;margin-top:8px}.eng b{color:var(--mut);font-weight:600}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:13px/1.4 ui-monospace,Consolas,monospace;background:transparent}
.crop{max-width:100%;border:1px solid var(--line);border-radius:4px;margin:6px 0;background:#fff}
.tag{font-size:12px;color:var(--mut)}.num{color:var(--dis);font-weight:600}.falter{color:var(--maj)}
details{margin:8px 0;border:1px solid var(--line);border-radius:6px;padding:6px 10px;background:var(--card)}summary{cursor:pointer;font-weight:600}
"""


def crop_png(pdf: Path, page: int, bbox: list, dpi: int = 110, pad: float = 12.0) -> str | None:
    try:
        import pymupdf
    except ImportError:
        return None
    if not pdf.exists() or bbox is None:
        return None
    doc = pymupdf.open(pdf)
    if page >= doc.page_count:
        return None
    pg = doc[page]
    w, h = pg.rect.width, pg.rect.height
    x0, y0, x1, y1 = bbox
    rect = pymupdf.Rect(max(0, x0 / 1000 * w - pad), max(0, y0 / 1000 * h - pad),
                        min(w, x1 / 1000 * w + pad), min(h, y1 / 1000 * h + pad))
    pix = pg.get_pixmap(dpi=dpi, clip=rect)
    return "data:image/png;base64," + base64.b64encode(pix.tobytes("png")).decode("ascii")


def render(doc: dict, rep: dict, mds: dict[str, str], pdf: Path) -> str:
    c = rep["counts"]
    out = [f"<title>{html.escape(doc['id'])}</title><style>{CSS}</style>",
           f"<h1>{html.escape(doc['title'])}</h1>",
           f"<div class=meta>{html.escape(doc['id'])} · {html.escape(doc['identifier'])} · {html.escape(doc['kind'])}<br>"
           f"why: {html.escape(doc['why'])}</div>",
           f"<div class=meta>engines: {html.escape(', '.join(rep['engines']))} (reference: {html.escape(rep['reference'])})"
           + (f" · structured readings only: {html.escape(', '.join(rep['structured_only']))}" if rep.get("structured_only") else "")
           + (f" · empty output, excluded: {html.escape(', '.join(rep['empty']))}" if rep.get("empty") else "") + "</div>",
           html.escape(reference_message(rep["reference"], rep["reference_candidates"])) if c is None else
           f"<div class='counts meta'><span style='color:var(--dis)'>disagree {c['disagree']}</span>"
           f"<span style='color:var(--ext)'>extra {c['extra']}</span><span style='color:var(--maj)'>majority {c['majority']}</span>"
           f"<span style='color:var(--ok)'>agree {c['agree']}</span></div>"]
    rank = {"disagree": 0, "extra": 1, "alone": 2, "majority": 3, "unchecked": 4, "agree": 5}
    spots = sorted(rep["spots"], key=lambda s: (rank[s["verdict"]], 0 if s["numbers_differ"] else 1, s["index"]))
    for verdict, title in (("agree", "Recorded agreements with conflicting numbers"),
                           ("disagree", "Disagree — no unique strict majority"), ("extra", "Extra — unmatched alternative readings"),
                           ("alone", "Alone — only the reference has this unit"),
                           ("majority", "Majority — most agree, some falter")):
        group = [s for s in spots if s["verdict"] == verdict and (verdict != "agree" or s["numbers_differ"])]
        if not group:
            continue
        out.append(f"<h2>{html.escape(title)} ({len(group)})</h2>")
        for s in group:
            loc = f" · page {s['page'] + 1}" if s.get("page") is not None else ""
            head = f"<h3>#{s['index']} {html.escape(s['kind'])}{loc}"
            if s["numbers_differ"]:
                head += f" <span class=num>numbers differ: {html.escape(', '.join(s['numbers_differ'][:12]))}</span>"
            if verdict == "majority" and s["faltering"]:
                head += f" <span class=falter>faltering: {html.escape(', '.join(s['faltering']))}</span>"
            head += "</h3>"
            out.append(f"<div class='spot {verdict}'>{head}")
            img = crop_png(pdf, s["page"], s["bbox"]) if s.get("page") is not None and s.get("bbox") else None
            if img:
                out.append(f"<img class=crop src='{img}' alt='page crop'>")
            out.append("<div class=eng>")
            engines = [s["engine"]] if verdict == "extra" else rep["engines"]
            for k in engines:
                if k not in s["per_engine"]:
                    continue
                txt = s["per_engine"][k]
                sim = f" <span class=tag>({s['sims'][k]:.2f})</span>" if k in s.get("sims", {}) else ""
                body = "<i class=tag>(missing)</i>" if txt is None else f"<pre>{html.escape(txt)}</pre>"
                out.append(f"<b>{html.escape(k)}{sim}</b><div>{body}</div>")
            out.append("</div></div>")
    if c is not None:
        out.append(f"<h2>Recorded agreements ({c['agree']})</h2>")
    out.append("<h2>Full Markdown per engine</h2>")
    for k in rep.get("reference_candidates", rep["engines"]):
        if k in mds:
            out.append(f"<details><summary>{html.escape(k)} ({len(mds[k]):,} characters)</summary><pre>{html.escape(mds[k])}</pre></details>")
    return "\n".join(out)


COMBINED_CSS = """
:root{--bg:#f4f6f8;--fg:#1b1f24;--mut:#5f6873;--line:#d6dbe1;--card:#ffffff;--acc:#1f6f8b;--acc-bg:#e2eef3;
 --dis:#b42318;--dis-bg:#fbeae7;--ext:#9a6700;--ext-bg:#fbf1dc;--maj:#2f5f8a;--maj-bg:#e4edf6;--ok:#2e7d4f;--ok-bg:#e3f1e8}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#15181c;--fg:#e8ebee;--mut:#9aa3ad;--line:#2c333b;--card:#1d2126;--acc:#6db3cc;--acc-bg:#16303a;
 --dis:#ff8a80;--dis-bg:#3a1f1d;--ext:#e3b341;--ext-bg:#3a3018;--maj:#79b8ff;--maj-bg:#1b2a3a;--ok:#7ee787;--ok-bg:#1b3324}}
:root[data-theme="dark"]{--bg:#15181c;--fg:#e8ebee;--mut:#9aa3ad;--line:#2c333b;--card:#1d2126;--acc:#6db3cc;--acc-bg:#16303a;
 --dis:#ff8a80;--dis-bg:#3a1f1d;--ext:#e3b341;--ext-bg:#3a3018;--maj:#79b8ff;--maj-bg:#1b2a3a;--ok:#7ee787;--ok-bg:#1b3324}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--fg);margin:0;font:15px/1.5 'Source Sans 3',system-ui,sans-serif}
header{padding:22px 28px 14px;border-bottom:1px solid var(--line)}
h1{font:600 24px/1.2 'IBM Plex Sans Condensed','Source Sans 3',sans-serif;margin:0 0 4px;text-wrap:balance}
.sub{color:var(--mut);max-width:70ch}
.layout{display:grid;grid-template-columns:270px 1fr;min-height:70vh}
nav{border-right:1px solid var(--line);padding:14px 10px;position:sticky;top:0;align-self:start;max-height:100vh;overflow:auto}
nav button{display:block;width:100%;text-align:left;background:none;border:0;border-radius:6px;padding:8px 10px;color:var(--fg);font:inherit;cursor:pointer}
nav button:hover{background:var(--acc-bg)}nav button.on{background:var(--acc-bg);color:var(--acc);font-weight:600}
nav button:focus-visible{outline:2px solid var(--acc);outline-offset:1px}
nav .id{font:600 12px/1 'IBM Plex Mono',ui-monospace,monospace;letter-spacing:.04em;color:var(--mut);display:block;margin-bottom:3px}
.chips{display:flex;gap:5px;margin-top:5px;flex-wrap:wrap}
.chip{font:600 11px/1 'IBM Plex Mono',ui-monospace,monospace;padding:4px 6px;border-radius:4px;font-variant-numeric:tabular-nums}
.chip.dis{background:var(--dis-bg);color:var(--dis)}.chip.ext{background:var(--ext-bg);color:var(--ext)}.chip.maj{background:var(--maj-bg);color:var(--maj)}.chip.ok{background:var(--ok-bg);color:var(--ok)}
main{padding:20px 28px 60px;max-width:1100px}
.doc{display:none}.doc.on{display:block}
h2{font:600 20px/1.25 'IBM Plex Sans Condensed','Source Sans 3',sans-serif;margin:0 0 6px;text-wrap:balance}
.meta{color:var(--mut);margin-bottom:6px;max-width:80ch}
.eng-table{border-collapse:collapse;margin:10px 0 18px;font-variant-numeric:tabular-nums}
.eng-table th,.eng-table td{text-align:left;padding:4px 14px 4px 0;border-bottom:1px solid var(--line);font-size:14px}
.eng-table th{font:600 11px/1.6 'IBM Plex Sans Condensed',sans-serif;letter-spacing:.06em;text-transform:uppercase;color:var(--mut)}
h3{font:600 12px/1.6 'IBM Plex Sans Condensed',sans-serif;letter-spacing:.08em;text-transform:uppercase;color:var(--mut);margin:26px 0 8px}
.spot{border-left:4px solid var(--line);padding:8px 0 8px 14px;margin:0 0 14px}
.spot.disagree{border-color:var(--dis)}.spot.extra{border-color:var(--ext)}.spot.majority{border-color:var(--maj)}
.head{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-bottom:6px}
.head .k{font:600 12px/1 'IBM Plex Mono',ui-monospace,monospace;color:var(--mut)}
.num{color:var(--dis);font-weight:600}.falter{color:var(--maj)}
.grid{display:grid;grid-template-columns:minmax(220px,380px) 1fr;gap:12px;align-items:start}
@media (max-width:820px){.grid{grid-template-columns:1fr}.layout{grid-template-columns:1fr}nav{position:static;max-height:none;border-right:0;border-bottom:1px solid var(--line)}}
.crop{width:100%;border:1px solid var(--line);border-radius:4px;background:#fff}
.eng{display:grid;grid-template-columns:82px 1fr;gap:4px 10px}
.eng b{font:600 12px/1.7 'IBM Plex Mono',ui-monospace,monospace;color:var(--mut)}
pre{white-space:pre-wrap;word-break:break-word;margin:0;font:13px/1.45 'IBM Plex Mono',ui-monospace,Consolas,monospace}
.miss{color:var(--mut);font-style:italic;font-size:13px}
details{margin:0 0 10px}summary{cursor:pointer;color:var(--mut);font-size:14px}
"""


def _spot_html(s: dict, engines: list, pdf: Path, with_crop: bool) -> str:
    verdict = s["verdict"]
    loc = f"p.{s['page'] + 1}" if s.get("page") is not None else ""
    head = [f"<span class=k>#{s['index']} {html.escape(s['kind'])} {loc}</span>"]
    if s["numbers_differ"]:
        head.append(f"<span class=num>numbers differ: {html.escape(', '.join(s['numbers_differ'][:10]))}</span>")
    if verdict == "majority" and s["faltering"]:
        head.append(f"<span class=falter>faltering: {html.escape(', '.join(s['faltering']))}</span>")
    if verdict == "extra":
        head.append(f"<span class=falter>only in {html.escape(s['engine'])}</span>")
    if verdict == "alone":
        head.append(f"<span class=falter>missing in {html.escape(', '.join(s['faltering']))}</span>")
    rows = []
    keys = [s["engine"]] if verdict == "extra" else ([engines[0]] if verdict == "alone" else engines)
    for k in keys:
        if k not in s["per_engine"]:
            continue
        txt = s["per_engine"].get(k)
        sim = f" {s['sims'][k]:.2f}" if k in s.get("sims", {}) else ""
        body = "<span class=miss>missing</span>" if txt is None else f"<pre>{html.escape(txt[:900])}</pre>"
        rows.append(f"<b>{html.escape(k)}{sim}</b><div>{body}</div>")
    img = crop_png(pdf, s["page"], s["bbox"], dpi=80) if with_crop and s.get("page") is not None and s.get("bbox") else None
    inner = f"<div class=eng>{''.join(rows)}</div>"
    if img:
        inner = f"<div class=grid><img class=crop src='{img}' alt='page crop'>{inner}</div>"
    return f"<div class='spot {verdict}'><div class=head>{''.join(head)}</div>{inner}</div>"


def render_combined(entries: list[tuple[dict, dict, dict, Path]], report: dict | None) -> str:
    """entries: (manifest doc, comparison json, engine records, pdf path)."""
    fonts = ("<link rel=\"stylesheet\" href=\"https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600"
             "&family=IBM+Plex+Sans+Condensed:wght@600&family=Source+Sans+3:wght@400;600&display=swap\">")
    out = ["<title>Difficult Set Review</title>", fonts, f"<style>{COMBINED_CSS}</style>",
           "<header><h1>Difficult set: where the engines agree, falter and disagree</h1>",
           "<div class=sub>Compare each engine’s reading with the source crop. Each document lists its reference "
           "engine and shows critical differences first.</div></header><div class=layout><nav>"]
    rank = {"disagree": 0, "extra": 1, "alone": 2, "majority": 3, "unchecked": 4, "agree": 5}
    for n, (doc, rep, _, _) in enumerate(entries):
        c = rep["counts"]
        chips = ("Choose a reference" if c is None else
                 f"<span class='chip dis'>{c['disagree']} dis</span><span class='chip ext'>{c['extra']} ext</span>"
                 f"<span class='chip maj'>{c['majority']} maj</span><span class='chip ok'>{c['agree']} ok</span>")
        out.append(f"<button class='{'on' if n == 0 else ''}' data-doc='{n}'><span class=id>{html.escape(doc['id'])}</span>"
                   f"{html.escape(doc['title'][:60])}<div class=chips>{chips}</div></button>")
    out.append("</nav><main>")
    for n, (doc, rep, recs, pdf) in enumerate(entries):
        c = rep["counts"]
        out.append(f"<section class='doc {'on' if n == 0 else ''}' id='doc{n}'><h2>{html.escape(doc['title'])}</h2>"
                   f"<div class=meta>{html.escape(doc['identifier'])} · {html.escape(doc['kind'])} · pages {doc['pages'][0] + 1}–{doc['pages'][1] + 1}<br>"
                   f"why it is hard: {html.escape(doc['why'])}</div>")
        if c is None:
            out.append("<p>" + html.escape(reference_message(rep["reference"], rep["reference_candidates"])) + "</p></section>")
            continue
        out.append("<table class=eng-table><tr><th>engine</th><th>ran</th><th>time</th><th>role</th></tr>")
        for k, r in (recs or {}).items():
            t = f"{r['elapsed'] / 60:.1f} min" if r.get("elapsed") else "–"
            role = "reference" if k == rep["reference"] else ("empty output" if k in rep.get("empty", []) else "compared")
            if not r.get("ok"):
                role = "excluded"
            elif k in rep.get("structured_only", []):
                role = "structured readings only"
            out.append(f"<tr><td>{html.escape(k)}</td><td>{'yes' if r.get('ok') else 'no'}</td><td>{t}</td><td>{role}</td></tr>")
        out.append("</table>")
        out.append(f"<div class=meta>spots: <b>{c['disagree']}</b> disagree · <b>{c['extra']}</b> extra · <b>{c['majority']}</b> majority · "
                   f"<b>{c['agree']}</b> agree" + (f" · {c['unchecked']} unchecked" if c.get("unchecked") else "") + "</div>")
        spots = sorted(rep["spots"], key=lambda s: (rank[s["verdict"]], 0 if s["numbers_differ"] else 1, s["index"]))
        for verdict, title, crop in (("agree", "Recorded agreements with conflicting numbers", True),
                                     ("disagree", "Disagree — no unique strict majority", True),
                                     ("extra", "Extra — unmatched alternative readings", False),
                                     ("alone", "Alone — only the reference has this unit", True),
                                     ("majority", "Majority — most agree, some falter", False)):
            group = [s for s in spots if s["verdict"] == verdict and (verdict != "agree" or s["numbers_differ"])]
            if not group:
                continue
            out.append(f"<h3>{html.escape(title)} · {len(group)}</h3>")
            shown = group if verdict != "majority" else group[:12]
            for s in shown:
                out.append(_spot_html(s, rep["engines"], pdf, crop))
            if len(group) > len(shown):
                out.append(f"<details><summary>{len(group) - len(shown)} more majority spots</summary>")
                for s in group[len(shown):]:
                    out.append(_spot_html(s, rep["engines"], pdf, False))
                out.append("</details>")
        out.append("</section>")
    out.append("</main></div><script>document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>{"
               "document.querySelectorAll('nav button').forEach(x=>x.classList.remove('on'));b.classList.add('on');"
               "document.querySelectorAll('.doc').forEach(d=>d.classList.remove('on'));"
               "document.getElementById('doc'+b.dataset.doc).classList.add('on');window.scrollTo(0,0);}));</script>")
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", help="document id prefix")
    ap.add_argument("--local", type=Path, default=HERE / "local.toml")
    ap.add_argument("--outdir", type=Path, help="default <outputs>/review")
    ap.add_argument("--combined", type=Path, help="also write one page with every document (critical spots, small crops) here")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    local = load_local(args.local)
    outputs = local["outputs"]
    outdir = args.outdir or outputs / "review"
    outdir.mkdir(parents=True, exist_ok=True)
    if outputs.is_dir():
        with benchmark_lock(outputs, fcntl.LOCK_SH):
            return write_review(args, local, outdir)
    return write_review(args, local, outdir)


def write_review(args, local, outdir: Path) -> int:
    outputs = local["outputs"]
    report_path = outputs / "report.json"
    report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
    entries = []
    for d in load_manifest():
        stem = d["id"]
        if args.only and not stem.startswith(args.only):
            continue
        cj = outputs / "compare" / f"{stem}.compare.json"
        page_path = outdir / f"{stem}.html"
        pdf = local["inputs"] / f"{stem}.pdf"
        entry = report.get("documents", {}).get(stem)
        rep = None
        if cj.is_file() and pdf.is_file() and (entry is None or entry.get("compare") is not None
                                               or entry.get("status") == "reference_required"):
            rep = json.loads(cj.read_text(encoding="utf-8"))
        if rep is None:
            page_path.unlink(missing_ok=True)
            print(f"{stem}: no current comparison")
            continue
        fingerprints = rep.get("benchmark_records", {})
        results = {k: read_result(outputs / k / f"{stem}.run.json") for k in fingerprints}
        if not results or any(r.markdown is None or r.fingerprint != fingerprints[k] for k, r in results.items()):
            page_path.unlink(missing_ok=True)
            print(f"{stem}: comparison inputs changed or unverified. Rebuild with --compare-only.")
            continue
        mds = {k: r.markdown.read_text(encoding="utf-8") for k, r in results.items()}
        page_path.write_text(render(d, rep, mds, pdf), encoding="utf-8")
        print(f"{stem}: {page_path}")
        recs = (entry or {}).get("engines") or {k: r.summary() for k, r in results.items()}
        entries.append((d, rep, recs, pdf))
    print(f"{len(entries)} review page(s)")
    if args.combined:
        combined = render_combined(entries, report) if entries else (
            "<!doctype html><meta charset=utf-8><title>Difficult set review</title><h1>No current comparison</h1>")
        args.combined.write_text(combined, encoding="utf-8")
        print(f"combined -> {args.combined} ({args.combined.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
