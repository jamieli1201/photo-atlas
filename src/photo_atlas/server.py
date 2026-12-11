"""Read-only, loopback-only viewer. Never serve arbitrary paths or original files."""
import json
import re
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from urllib.parse import urlsplit

from . import library, metadata

ASSETS = Path(__file__).parent / "static"
LOCAL = {"index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css"}
MAP_FILES = {"maplibre-gl.mjs": "text/javascript", "maplibre-gl-worker.mjs": "text/javascript",
             "maplibre-gl.css": "text/css"}


def map_assets() -> Path | None:
    # Use only the distribution's pinned JS, worker and CSS. Do not start Datasette.
    try:
        dist = distribution("datasette-maplibre")
    except PackageNotFoundError:
        return None
    folder = Path(dist.locate_file("datasette_maplibre/static"))
    return folder if all((folder / name).is_file() for name in MAP_FILES) else None


def resource(root: Path, assets: Path | None, name: str, demo: bool):
    if name == "catalog":
        data = {"items": library.catalog(root), "reader": metadata.preferred_reader(),
                "map": assets is not None, "demo": demo}
        return "application/json", json.dumps(data, allow_nan=False).encode()
    if name in LOCAL:
        return LOCAL[name] + "; charset=utf-8", (ASSETS / name).read_bytes()
    if name in MAP_FILES and assets:
        return MAP_FILES[name], (assets / name).read_bytes()
    match = re.fullmatch(r"thumb/([0-9]{1,18})\.jpg", name)
    if match:
        image = library.preview(root, int(match[1]))
        if image:
            return "image/jpeg", image
    return None


def make_server(root: Path, demo=False, port=0):
    prefix = "/" + secrets.token_urlsafe(24) + "/"
    assets = map_assets()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or not path.startswith(prefix):
                self.send_error(404)
                return
            entry = resource(root, assets, path[len(prefix):] or "index.html", demo)
            if not entry:
                self.send_error(404)
                return
            mime, data = entry
            self.send_response(200)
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
