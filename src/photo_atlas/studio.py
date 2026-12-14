"""One job at a time. Nothing is persisted between folders."""
from pathlib import Path
from threading import Lock, Thread

from . import metadata, saving


class Studio:
    def __init__(self, native, downloads=None, online=True):
        self.native = native
        self.downloads = downloads
        self.online = online
        self.folder = None
        self.worker = None
        self.lock = Lock()
        self.state = {"screen": "home"}

    def status(self):
        with self.lock:
            return self.state.copy()

    def _show(self, screen, **data):
        with self.lock:
            self.state = dict(screen=screen, **data)

    def _progress(self, fraction):
        with self.lock:
            self.state["progress"] = round(fraction * 100)

    def preview(self, index):
        with self.lock:
            if not self.folder or self.state["screen"] != "ready" or not 0 <= index < len(self.folder.photos):
                return None
            photo = self.folder.photos[index]
        if photo.path.resolve() != photo.path or not photo.path.is_file():
            return None
        return metadata.thumbnail(photo.path, photo.orientation) or b""

    def start(self, action):
        with self.lock:
            screen = self.state["screen"]
            if screen in ("reading", "saving"):
                return False
            if action == "reset":
                self.folder = None
                self.state = {"screen": "home"}
                return True
            if action == "export" and screen == "ready":
                self.state = {"screen": "saving", "progress": 0}
            elif action in ("pick", "drop") and screen in ("home", "ready", "done"):
                self.folder = None
                self.state = {"screen": "reading", "progress": 0}
            else:
                return False
            self.worker = Thread(target=self._work, args=(action,), daemon=False)
            self.worker.start()
            return True

    def _work(self, action):
        if action == "export":
            try:
                result = saving.export(self.folder, self.downloads, self._progress)
            except Exception:
                self._ready("Couldn’t save the folder. Check space and access to Downloads.")
                return
            self.folder = None
            try:
                self.native.reveal(result.path)
            except Exception:
                pass
            self._show("done", name=result.path.name, missing=result.missing, skipped=result.skipped)
            return
        try:
            paths = self.native.pick() if action == "pick" else self.native.dropped()
            if not paths and action == "pick":
                self._show("home")
                return
            if len(paths) != 1 or not Path(paths[0]).is_dir():
                self._show("home", message="Choose one folder of photos.")
                return
            root = Path(paths[0]).resolve()
            if (self.downloads or Path.home() / "Downloads").resolve().is_relative_to(root):
                self._show("home", message="Choose a photo folder that doesn’t contain Downloads.")
                return
            self.folder = saving.scan(root, self._progress)
            if not self.folder.directories:
                raise PermissionError
            self._ready()
        except Exception:
            self.folder = None
            self._show("home", message="Couldn’t open this folder. Check that you can read it.")

    def _ready(self, message=""):
        photos = self.folder.photos
        pins = [dict(id=i, lat=p.position[0], lon=p.position[1], name=p.path.name)
                for i, p in enumerate(photos) if p.position]
        self._show("ready", total=len(photos), pins=pins, online=self.online,
                   existing=sum(p.original for p in photos), message=message)
