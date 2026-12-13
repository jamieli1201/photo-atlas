"""Loopback viewer. Desktop commands are enabled only by the native app."""
import json
import re
import secrets
import sys
import sqlite3
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer as _HTTPServer


from pathlib import Path
from urllib.parse import urlsplit

from . import library, metadata, recovery, model, packs

class ThreadingHTTPServer(_HTTPServer):
    # Overlapping reloads, tiles and lazy thumbnails can saturate the standard
    # queue of five on Windows before even the initial catalog is accepted.
    request_queue_size = 128


ASSETS = Path(__file__).parent / "static"
LOCAL = {"mark.svg": "image/svg+xml", "favicon.ico": "image/x-icon",
         "atlas.png":"image/png", "PublicSans.ttf":"font/ttf", "offline.js": "text/javascript", "explorer.js": "text/javascript", "ai.js": "text/javascript", "map.js": "text/javascript", "index.html": "text/html", "app.js": "text/javascript", "style.css": "text/css"}
MAP_FILES = {"maplibre-gl.mjs": "text/javascript", "maplibre-gl-worker.mjs": "text/javascript",
             "maplibre-gl.css": "text/css"}


def map_assets() -> Path | None:
    folder = ASSETS / "vendor"
    return folder if all((folder / name).is_file() for name in MAP_FILES) else None


def resource(root: Path, assets: Path | None, name: str, demo: bool, *, maps=(), offline=False, blank=False):
    if name == "catalog":
        state = dict(items=[], groups=[], revision="", lines=[], stops=[], tracks=[]) if blank else library.review(root)
        data = {**state, "mac": sys.platform == "darwin", "reader": metadata.preferred_reader(),
                "map": assets is not None, "packs": maps, "offline": offline, "demo": demo, "ai": model.available()}
        return "application/json", json.dumps(data, allow_nan=False).encode()
    if name == "offline/pmtiles.mjs":
        return "text/javascript", (ASSETS / name).read_bytes()
    if re.fullmatch(r"offline/marker(@2x)?\.(png|json)", name):
        mime = "image/png" if name.endswith("png") else "application/json"
        return mime, (ASSETS / name).read_bytes()
    glyph = re.fullmatch(r"offline/fonts/Noto(?:%20| )Sans(?:%20| )Regular/(\d{1,5}-\d{1,5}\.pbf)", name)
    if glyph:
        file = ASSETS / "offline" / glyph[1]
        return "application/x-protobuf", file.read_bytes() if file.is_file() else b""
    if name == "viewer.js":
        # One ordered script. A reload cannot leave a partial set of globals.
        parts = ("map.js", "ai.js", "explorer.js", "offline.js", "app.js", "desktop.js", "guide.js", "save.js", "satellite.js")
        return "text/javascript; charset=utf-8", b"\n;\n".join((ASSETS / p).read_bytes() for p in parts)
    if name in LOCAL:
        mime = LOCAL[name]
        return mime + ("; charset=utf-8" if mime.startswith("text/") else ""), (ASSETS / name).read_bytes()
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


def make_server(root: Path, demo=False, port=0, *, offline=False, studio=None):
    maps = {p["id"]: p for p in packs.installed(root)}
    online = "" if offline else " https://tiles.openfreemap.org"
    prefix = "/" + secrets.token_urlsafe(24) + "/"
    assets = map_assets()
    ai = None
    if studio is None and model.available():
        from .intelligence import Service
        sample = root.parent.name.removesuffix("-offline-v6")
        cache = root.parent.parent if demo and sample in (
            "demo", "demo-ai", "demo-explorer", "demo-explorer-ai") else root
        ai = Service(root, cache, offline=offline)

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            path = urlsplit(self.path).path
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or not path.startswith(prefix):
                self.send_error(404)
                return
            relative = path[len(prefix):]
            current = studio.root if studio else root
            service = studio.ai if studio else ai
            available = studio.maps if studio else maps
            if studio and relative.startswith("draft/"):
                content = studio.image(relative)
                if content:
                    return self.respond(200, "image/jpeg", content)
                return self.send_error(404)
            if studio and relative.startswith("large/"):
                found = re.fullmatch(r"large/([0-9]{1,18})\.jpg", relative)
                if found:
                    data = library.large_preview(current, int(found[1]))
                    if data:
                        return self.respond(200, "image/jpeg", data)
                return self.send_error(404)
            if relative.startswith("packs/"):
                pack = available.get(relative[6:])
                if pack is None:
                    self.send_error(404)
                    return
                return packs.serve_pack(self, current, pack)
            if service and path == prefix + "ai":
                self.respond(200, "application/json", json.dumps(service.status()).encode())
                return
            blank = studio and (studio.session.resume or not (current / "atlas.sqlite3").is_file())
            if blank and (relative.startswith(("thumb/", "large/"))):
                return self.send_error(404)
            entry = resource(current, assets, relative or "index.html", studio.sample if studio else demo,
                             maps=list(available.values()), offline=studio.offline if studio else offline, blank=blank)
            if studio and relative == "catalog":
                data = json.loads(entry[1])
                data.update(desktop=studio.info(), ai=service is not None)
                entry = entry[0], json.dumps(data, allow_nan=False).encode()
            if not entry:
                self.send_error(404)
                return
            self.respond(200, *entry)

        def do_POST(self):
            host = f"127.0.0.1:{self.server.server_port}"
            current = studio.root if studio else root
            service = studio.ai if studio else ai
            command = studio is not None and self.path == prefix + "desktop"
            is_align = service is not None and self.path == prefix + "align"
            is_ai = service is not None and self.path == prefix + "ai"
            if (self.headers.get("Host") != host or (self.path != prefix + "review" and not is_ai and not is_align and not command)
                    or self.headers.get("Origin") != "http://" + host):
                self.send_error(403)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_error(415)
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= (1_000_000 if command else 4096):
                    self.send_error(413)
                    return
                action = json.loads(self.rfile.read(size))
                if not isinstance(action, dict):
                    raise ValueError("Expected a review action.")
                if command:
                    result = studio.call(action)
                elif studio and is_ai and action.get("action") != "search":
                    raise ValueError("Use the desktop task manager.")
                elif is_align:
                    from .geometry import compare
                    result = compare(current, action)
                else:
                    if is_ai:
                        result = service.request(action)
                    elif studio:
                        with studio.lock:
                            if studio.busy() or studio.root != current or not (current / "atlas.sqlite3").is_file():
                                raise ValueError("Wait for the current task to finish before saving changes.")
                            result = library.review(current, action)
                            studio.session.touch()
                            studio.invalidate()
                    else:
                        result = library.review(root, action)
                code = 200
            except recovery.StaleReview as exc:
                code, result = 409, {"error": str(exc)}
            except (ValueError, RecursionError, TypeError, KeyError, OSError) as exc:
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
            connections = ("" if studio.offline else " https://tiles.openfreemap.org") if studio else online
            if studio and not studio.offline and studio.session.keyfile.is_file():
                connections += " https://api.maptiler.com"
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
                             "style-src 'self' 'unsafe-inline'; worker-src 'self' blob:; "
                             f"img-src 'self' blob: data:{connections}; connect-src 'self'{connections}")
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    return httpd, f"http://127.0.0.1:{httpd.server_port}{prefix}"


def serve(root: Path, demo=False, port=0, browser=True, *, offline=False):
    httpd, url = make_server(root, demo, port, offline=offline)
    with httpd:
        print(f"Photo Atlas: {url}\nPress Ctrl+C to close.", flush=True)
        if browser:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
