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

from . import server
from .studio import Studio


class Native:
    window = None

    def pick(self):
        import webview
        return self.window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False) or ()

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


def launch(*, sample=None, smoke=False):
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
    native = Native()
    studio = Studio(native, online=not smoke)
    if sample:
        native.pick = lambda: [sample]
        studio.start("pick")
    httpd, url = server.make_server(studio)
    worker = Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        native.window = webview.create_window(
            "Photo Atlas", url, width=720, height=520, min_size=(360, 380), resizable=True
        )
        native.enable_drop()
        icon = "atlas.ico" if sys.platform == "win32" else "atlas.png"
        ready = []

        def check_window():
            import time

            try:
                for _ in range(100):
                    # run_js avoids eval, which the local content policy disallows.
                    state = native.window.run_js("document.body?.dataset.ready || 'waiting'")
                    if state == "atlas-ready":
                        ready.append(True)
                        return
                    time.sleep(0.2)
            finally:
                native.window.destroy()

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as storage:
            webview.start(func=check_window if smoke else None, icon=str(server.ASSETS / icon),
                          private_mode=True, storage_path=storage)
        if smoke and not ready:
            raise RuntimeError("The offline desktop did not open.")
    finally:
        httpd.shutdown()
        worker.join()
        httpd.server_close()
        if studio.worker:
            studio.worker.join()
        if hasattr(native, "drops"):
            native.drops["paths"].clear()
            native.drops["num_listeners"] -= 1


def self_test():
    """Exercise the real HTTP, drop, placement and export paths outside Downloads."""
    import time
    from . import demo, metadata

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source = root / "Trip"
        demo.generate(source)
        originals = {p.name: p.read_bytes() for p in source.iterdir()}
        opened = []

        class Host:
            def dropped(self):
                return [source]

            def reveal(self, path):
                opened.append(path)

        app = Studio(Host(), root / "Downloads", online=False)
        httpd, url = server.make_server(app)
        worker = Thread(target=httpd.serve_forever, daemon=True)
        worker.start()

        def call(route, post=False):
            request = Request(url + route, data=b"" if post else None,
                              headers={"Origin": "http://" + urlsplit(url).netloc})
            with urlopen(request, timeout=10) as response:
                return response.read()

        def step(action, screen):
            call(action, True)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                state = json.loads(call("status"))
                if state["screen"] == screen:
                    return state
                if state["screen"] not in ("reading", "saving"):
                    break
                time.sleep(.03)
            raise RuntimeError("Self-test failed at " + action)

        try:
            if b"Drop a folder of photos here" not in call("") or not call("app.js"):
                raise RuntimeError("Missing app assets")
            if len(step("drop", "ready")["pins"]) != 3:
                raise RuntimeError("Placement failed")
            output = root / "Downloads" / "Trip (with locations)"
            if step("export", "done")["missing"] or opened != [output]:
                raise RuntimeError("Export failed")
            gps = metadata.normalize(metadata.python_tags(output / "middle.jpg"))
            if abs(gps["lat"] - 37.74) > .000001 or abs(gps["lon"] + 119.63) > .000001:
                raise RuntimeError("Incorrect GPS data")
            if originals != {p.name: p.read_bytes() for p in source.iterdir()}:
                raise RuntimeError("Originals changed")
            if (output / "notes.txt").read_bytes() != originals["notes.txt"]:
                raise RuntimeError("Missing folder contents")
            print("Photo Atlas self-test passed.")
        finally:
            httpd.shutdown()
            worker.join()
            httpd.server_close()
