# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 PDFEXTRACTOR contributors
"""Open the local whole-paper reader for a completed extraction run."""

import argparse
import json
import mimetypes
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from review_state import Conflict, Review, atomic  # noqa: E402

STATIC = ROOT / "review_ui"


def make_server(review, port):
    class Handler(BaseHTTPRequestHandler):
        def send(self, body, content="application/json; charset=utf-8", status=200, filename=None):
            self.send_response(status)
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'none'",
            )
            if filename:
                self.send_header("Content-Disposition", 'attachment; filename="' + filename + '"')
            self.end_headers()
            self.wfile.write(body)

        def error(self, msg, status):
            self.send(json.dumps(dict(error=msg)).encode(), status=status)

        def local(self):
            host = self.headers.get("Host", "")
            hosts = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
            navigation = (self.command == "GET" and urlsplit(self.path).path == "/" and
                          self.headers.get("Sec-Fetch-Mode") == "navigate" and
                          self.headers.get("Sec-Fetch-Dest") == "document")
            return (host in hosts and self.headers.get("Origin", "http://" + host) == "http://" + host
                    and (self.headers.get("Sec-Fetch-Site") in (None, "none", "same-origin") or navigation))

        def do_GET(self):
            if not self.local():
                return self.error("Use the local review URL.", 403)
            path = urlsplit(self.path).path
            try:
                target = None
                if path == "/":
                    target = STATIC / "index.html"
                elif path.startswith("/static/"):
                    relative = path.removeprefix("/static/")
                    if relative in ("reader.css", "reader.js") or relative.startswith("vendor/"):
                        target = (STATIC / relative).resolve()
                        if not target.is_relative_to(STATIC):
                            target = None
                elif path == "/source.pdf":
                    target = review.pdf
                elif re.fullmatch(r"/asset/[a-f0-9]{64}\.(?:png|jpeg|jpg|webp|gif|bmp)", path):
                    target = review.assets / Path(path).name
                elif path == "/api/review":
                    return self.send(json.dumps(review.view(), ensure_ascii=False).encode())
                elif match := re.fullmatch(r"/page/([1-9]\d*)\.png", path):
                    page_no = int(match[1])
                    cache = review.work / "pages"
                    cache.mkdir(exist_ok=True)
                    target = cache / f"{page_no}.png"
                    if not target.exists():
                        with pymupdf.open(review.pdf) as doc:
                            if page_no > len(doc):
                                return self.error("Source page unavailable.", 404)
                            page = doc[page_no - 1]
                            scale = min(2.25, 3200 / max(page.rect.width, page.rect.height))
                            atomic(
                                target,
                                page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes(
                                    "png"
                                ),
                            )
                elif match := re.fullmatch(r"/export/(draft|reviewed)\.(md|zip)", path):
                    data = review.export(match[1] == "reviewed", match[2] == "zip")
                    return self.send(
                        data,
                        "application/zip" if match[2] == "zip" else "text/markdown; charset=utf-8",
                        filename=f"{match[1]}.{match[2]}",
                    )
                if target and target.is_file():
                    content = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                    return self.send(target.read_bytes(), content)
                self.error("File unavailable.", 404)
            except (ValueError, OSError, RuntimeError) as exc:
                self.error(str(exc), 400)

        def do_POST(self):
            if not self.local() or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self.error("Cross-origin requests are disabled.", 403)
            url = urlsplit(self.path)
            upload = url.path == "/api/figure"
            if not upload and self.path != "/api/action":
                return self.error("Unknown action endpoint.", 404)
            content_type = "application/octet-stream" if upload else "application/json"
            if self.headers.get_content_type() != content_type:
                return self.error(f"Expected {content_type}.", 415)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= (64 if upload else 8) * 1024 * 1024:
                    return self.error("Invalid request size.", 413)
                if upload:
                    params = parse_qs(url.query, strict_parsing=True)
                    req = {key: params[key][0] for key in ("revision", "section", "item", "field", "offset")}
                    req.update(action="resolve_figure", choice="file",
                               revision=int(req["revision"]), offset=int(req["offset"]))
                    result = review.act(req, file_data=self.rfile.read(n))
                else:
                    req = json.loads(self.rfile.read(n))
                    if not isinstance(req, dict):
                        raise ValueError("Invalid action.")
                    result = review.act(req)
                self.send(json.dumps(result, ensure_ascii=False).encode())
            except Conflict as exc:
                self.error(str(exc), 409)
            except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                self.error(str(exc), 400)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="run directory, run.json or published Markdown")
    parser.add_argument("--pdf", type=Path, help="original PDF if it has moved")
    parser.add_argument("--ref", help="choose an available engine reading when the primary draft is empty")
    parser.add_argument(
        "--alternative-run",
        type=Path,
        action="append",
        default=[],
        help="additional completed run of the same PDF (repeat before first review)",
    )
    parser.add_argument("--registry", type=Path, help="engine registry for retries")
    parser.add_argument(
        "--validation", type=Path, help="optional elements report bound to this PDF and Markdown"
    )
    parser.add_argument("--port", type=int, default=0, help="loopback port, defaults to an available port")
    args = parser.parse_args()
    try:
        review = Review(args.run, args.pdf, args.alternative_run, args.registry, args.validation, reference=args.ref)
        with make_server(review, args.port) as server:
            print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
            print(f"Review decisions: {review.path}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(1, f"Review unavailable: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
