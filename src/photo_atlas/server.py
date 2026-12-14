"""Token-scoped loopback UI. The browser can never supply filesystem paths."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
from secrets import token_urlsafe
from urllib.parse import urlsplit

ASSETS = Path(__file__).parent / "static"
TYPES = {
    "index.html": "text/html; charset=utf-8", "style.css": "text/css",
    "app.js": "text/javascript", "map.js": "text/javascript",
    "favicon.ico": "image/x-icon", "mark.svg": "image/svg+xml",
    "PublicSans.ttf": "font/ttf", "vendor/maplibre-gl.css": "text/css",
    "vendor/maplibre-gl.mjs": "text/javascript", "vendor/maplibre-gl-worker.mjs": "text/javascript",
}
TILES = "https://tiles.openfreemap.org"
POLICY = ("default-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
          "style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; "
          f"img-src 'self' data: blob: {TILES}; connect-src 'self' {TILES}")


def resource(name):
    return TYPES[name], (ASSETS / name).read_bytes()


def make_server(studio):
    prefix = "/" + token_urlsafe(24) + "/"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def route(self):
            path = urlsplit(self.path).path
            if self.headers.get("Host") == address and path.startswith(prefix):
                return path[len(prefix):] or "index.html"

        def send(self, mime, data, code=200):
            try:
                self.send_response(code)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("Content-Security-Policy", POLICY)
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            name = self.route()
            if name in TYPES:
                return self.send(*resource(name))
            if name == "status":
                return self.send("application/json", json.dumps(studio.status()).encode())
            if name and re.fullmatch(r"photo/\d{1,10}", name):
                try:
                    data = studio.preview(int(name.split("/")[1]))
                    if data is None:
                        return self.send("text/plain", b"", 404)
                    if data:
                        return self.send("image/jpeg", data)
                except Exception:
                    pass
                return self.send("image/jpeg", b"", 204)
            self.send("text/plain", b"", 404)

        def do_POST(self):
            action = self.route()
            if (self.headers.get("Origin") != origin or self.headers.get("Content-Length", "0") != "0"
                    or action not in {"pick", "drop", "reset", "export"}):
                return self.send("text/plain", b"", 403)
            self.send("text/plain", b"", 204 if studio.start(action) else 409)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    address = "127.0.0.1:" + str(server.server_port)
    origin = "http://" + address
    return server, origin + prefix
