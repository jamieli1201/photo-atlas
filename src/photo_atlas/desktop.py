"""Native host and GUI-free end-to-end smoke test."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Thread
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import server, runtime
from .studio import Studio


class Native:
    window = None

    def pick(self, kind):
        import webview

        patterns = {
            "gpx": "GPS tracks (*.gpx)",
            "pack": "Offline maps (*.pmtiles)",
            "config": "Privacy settings (*.toml)",
        }
        types = (patterns[kind],) if kind in patterns else ()
        mode = webview.FileDialog.OPEN if types else webview.FileDialog.FOLDER
        return (
            self.window.create_file_dialog(
                mode, allow_multiple=kind in ("folder", "gpx", "pack"), file_types=types
            )
            or ()
        )

    def reveal(self, folder):
        if sys.platform == "win32":
            os.startfile(str(folder))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])

    def enable_drop(self):
        # pywebview 6.2.1's Element.on uses eval, disabled by our content
        # policy. Consume the native WebKit/WebView2 drop queue directly.
        from webview.dom import _dnd_state
        self.drops = _dnd_state
        self.drops["num_listeners"] += 1

    def dropped(self):
        import time

        # WebView2 can deliver its native file objects after the DOM event.
        for _ in range(20):
            if self.drops["paths"]:
                break
            time.sleep(.025)
        dropped, self.drops["paths"] = self.drops["paths"], []
        return [Path(p) for _, p in dropped if Path(p).is_absolute() and Path(p).is_dir()]

    def menu(self):
        from webview.menu import Menu, MenuAction

        def action(title, key):
            return MenuAction(
                title,
                lambda: self.window.run_js("document.getElementById(" + json.dumps(key) + ")?.click()"),
            )

        return [
            Menu(
                "Trip",
                [
                    action("Add photos", "new-trip"),
                    action("Organize trips", "organize"),
                    action("Analyze", "analyze"),
                    action("Save", "save-open"),
                    action("Settings", "settings-open"),
                    MenuAction("Quit Photo Atlas", self.window.destroy),
                ],
            ),
            Menu(
                "View",
                [
                    action("Map", "show-map"),
                    action("Grid", "show-grid"),
                    action("Needs review", "queue-open"),
                    action("How it works", "help"),
                ],
            ),
        ]


def initial_library(root=None, *, explicit=False):
    """Keep previous libraries, even if the user hasn't chosen a folder in Settings."""
    legacy = Path.home() / ".photo-atlas"
    if explicit or (root and root != legacy.resolve()) or (legacy / "atlas.sqlite3").is_file():
        return root or legacy
    return Path.home() / "Pictures" / "Photo Atlas"


def launch(root=None, *, offline=False, explicit=False, smoke=False):
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf8"))
    try:
        import webview
    except ImportError as exc:
        raise ValueError("Use the desktop launcher or install photo-atlas[desktop].") from exc
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("JamieLi.PhotoAtlas")
    if sys.platform == "darwin":
        os.environ["PATH"] = os.environ.get("PATH", "/usr/bin:/bin") + ":/opt/homebrew/bin:/usr/local/bin"
        # The interpreter is the main bundle for a source install.
        from Foundation import NSBundle

        info = NSBundle.mainBundle().infoDictionary()
        if info is not None and not info.get("NSPhotosLibraryUsageDescription"):
            info["NSPhotosLibraryUsageDescription"] = (
                "Read selected originals to help locate your trip photos."
            )
    native = Native()
    base = Path.home() / ".photo-atlas"
    root = initial_library(root, explicit=explicit)
    studio = Studio(root, native, None if explicit else base / "desktop.json", offline, explicit,
                    support=None if explicit else runtime.support())
    httpd, url = server.make_server(studio.root, studio=studio)
    worker = Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        native.window = webview.create_window(
            "Photo Atlas", url, width=1420, height=910, min_size=(800, 600), text_select=True
        )
        native.enable_drop()
        icon = "atlas.ico" if sys.platform == "win32" else "atlas.png"
        ready = []

        def check_window():
            import time

            try:
                for _ in range(100):
                    # run_js avoids eval, which the local content policy disallows.
                    state = native.window.run_js(
                        "document.body?.classList.contains('studio') && "
                        "!document.getElementById('empty').hidden ? 'atlas-ready' : 'waiting'"
                    )
                    if state == "atlas-ready":
                        ready.append(True)
                        return
                    time.sleep(0.2)
            finally:
                native.window.destroy()

        webview.start(
            func=check_window if smoke else None,
            menu=native.menu(),
            icon=str(server.ASSETS / icon),
            private_mode=True,
        )
        if smoke and not ready:
            raise RuntimeError("The offline desktop did not open.")
    finally:
        httpd.shutdown()
        worker.join()
        httpd.server_close()
        studio.close()


def self_test():
    """Use the real loopback desktop API. Replace only OS pickers and presentation."""
    import time

    from PIL import Image

    from .studio import TERMINAL

    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)

        class Headless:
            def pick(self, kind):
                if kind == "destination":
                    return [base]
                return []

            def reveal(self, output):
                if not (output / "index.html").exists():
                    raise RuntimeError("Missing public gallery.")

        studio = Studio(base / "private", Headless(), offline=True, explicit=True)
        httpd, url = server.make_server(studio.root, studio=studio)
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()

        def call(endpoint, data=None):
            request = Request(
                url + endpoint,
                data=None if data is None else json.dumps(data).encode(),
                headers={"Content-Type": "application/json", "Origin": "http://" + urlsplit(url).netloc},
            )
            with urlopen(request, timeout=60) as response:
                return json.load(response)

        def run(action, **args):
            call("desktop", dict(action=action, **args))
            start = time.monotonic()
            while time.monotonic() - start < 120:
                state = call("desktop", {"action": "status"})
                if state["status"] in TERMINAL:
                    if state["status"] != "finished":
                        raise RuntimeError(state["phase"])
                    return state["result"]
                time.sleep(0.05)
            raise TimeoutError(action)

        try:
            for name in ("", "viewer.js", "style.css"):
                with urlopen(url + name, timeout=15) as res:
                    if not res.read():
                        raise RuntimeError("Empty desktop resource.")
            run("demo")
            result = run("analyze")
            data = call("catalog")
            if len(data["items"]) != 34 or not data["packs"] or "+10806s" not in result:
                raise RuntimeError("Demo import or clock analysis failed.")
            if not any(g.get("automatic") and g["approved"] == 10806 for g in data["groups"]):
                raise RuntimeError("Sample camera time was not corrected.")
            item = next(i for i in data["items"] if i["confidence"] == "Verified")
            call("review", dict(action="publish", id=item["id"], revision=data["revision"]))
            preview = run("preview", routes=False)
            (dest,) = call("desktop", dict(action="pick", kind="destination"))
            run("export", token=preview["token"], key=dest["key"])
            site = base / "photo-atlas"
            with Image.open(next((site / "photos").glob("*.jpg"))) as image:
                if 34853 in image.getexif() or len(preview["photos"]) != 1 or list(site.rglob("*.pmtiles")):
                    raise RuntimeError("Unexpected public output.")
            from . import metadata, writer
            if metadata.exiftool():
                photo = base / "roundtrip.jpg"
                Image.new("RGB", (32, 32)).save(photo)
                writer.write(photo, dict(position=[37.7, -119.55], time="2026-06-18T09:00:00", radius=50))
            print("PASS · 34 demo items · +03:00:06 detected · 1 public JPEG · no GPS or map packs")
        finally:
            httpd.shutdown()
            thread.join()
            httpd.server_close()
            studio.close()
