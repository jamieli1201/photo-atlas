"""Loopback viewer. Only review decisions can be written, exclusively to SQLite."""
import json
import re
import secrets
import sqlite3
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import library, metadata, recovery, model

ASSETS = Path(__file__).parent / "static"
LOCAL = {"explorer.js": "text/javascript", "ai.js": "text/javascript", "map.js": "text/javascript", "index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css"}
MAP_FILES = {"maplibre-gl.mjs": "text/javascript", "maplibre-gl-worker.mjs": "text/javascript",
             "maplibre-gl.css": "text/css"}


def map_assets() -> Path | None:
    folder = ASSETS / "vendor"
    return folder if all((folder / name).is_file() for name in MAP_FILES) else None


def resource(root: Path, assets: Path | None, name: str, demo: bool):
    if name == "catalog":
        data = {**library.review(root), "reader": metadata.preferred_reader(),
                "map": assets is not None, "demo": demo, "ai": model.available()}
        return "application/json", json.dumps(data, allow_nan=False).encode()
    if name in LOCAL:
        return LOCAL[name] + "; charset=utf-8", (ASSETS / name).read_bytes()
    if name.startswith("vendor/") and assets:
        file = name.removeprefix("vendor/")
        if file in MAP_FILES:
            return MAP_FILES[file], (assets / file).read_bytes()
    match = re.fullmatch(r"thumb/([0-9]{1,18})\.jpg", name)
    if match:
        image = library.preview(root, int(match[1]))
        if image:
            return "image/jpeg", image
    return None


def make_server(root: Path, demo=False, port=0):
    prefix = "/" + secrets.token_urlsafe(24) + "/"
    assets = map_assets()
    ai = None
    if model.available():
        from .intelligence import Service
        cache = root.parent.parent if demo and root.parent.name in ("demo", "demo-ai", "demo-explorer", "demo-explorer-ai") else root
        ai = Service(root, cache)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or not path.startswith(prefix):
                self.send_error(404)
                return
            if ai and path == prefix + "ai":
                self.respond(200, "application/json", json.dumps(ai.status()).encode())
                return
            entry = resource(root, assets, path[len(prefix):] or "index.html", demo)
            if not entry:
                self.send_error(404)
                return
            self.respond(200, *entry)

        def do_POST(self):
            host = f"127.0.0.1:{self.server.server_port}"
            is_ai = ai is not None and self.path == prefix + "ai"
            if (self.headers.get("Host") != host or (self.path != prefix + "review" and not is_ai)
                    or self.headers.get("Origin") != "http://" + host):
                self.send_error(403)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 4096:
                    self.send_error(413)
                    return
                action = json.loads(self.rfile.read(size))
                if not isinstance(action, dict):
                    raise ValueError("Expected a review action.")
                result = ai.request(action) if is_ai else library.review(root, action)
                code = 200
            except recovery.StaleReview as exc:
                code, result = 409, {"error": str(exc)}
            except (ValueError, RecursionError) as exc:
                code, result = 400, {"error": str(exc)}
            except sqlite3.Error:
                code, result = 503, {"error": "Could not save. Reload and try again."}
            self.respond(code, "application/json", json.dumps(result, allow_nan=False).encode())

        def respond(self, code, mime, data):
            self.send_response(code)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                             "style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; "
                             "img-src 'self' blob: data: https://tiles.openfreemap.org; "
                             "connect-src 'self' https://tiles.openfreemap.org")
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return httpd, f"http://127.0.0.1:{httpd.server_port}{prefix}"


def serve(root: Path, demo=False, port=0, browser=True):
    httpd, url = make_server(root, demo, port)
    with httpd:
        print(f"Photo Atlas: {url}\nPress Ctrl+C to close.", flush=True)
        if browser:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
