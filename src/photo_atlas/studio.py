"""Desktop session. Paths come from native pickers, never from page strings."""

import importlib
import json
import os
import platform
import re
import shutil
import sys
import tempfile
from contextlib import closing
from importlib.metadata import requires
from pathlib import Path
from threading import RLock
from uuid import uuid4

from . import __version__, saving, demo, gpx, library, model, packs, publisher, recovery, trips, runtime, updates
from .jobs import Job, progress
from .sessions import Trips

TERMINAL = {"finished", "cancelled", "failed"}


def atomic(path, data, check=None):
    if path.is_symlink():
        raise ValueError("Cannot save to a linked file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as folder:
        staged = Path(folder) / path.name
        staged.write_text(data, encoding="utf8")
        if check:
            check(staged)
        os.replace(staged, path)


def privacy(root):
    config = root / "publish.toml"
    if config.is_symlink():
        raise ValueError("Use a regular publish.toml file.")
    return publisher.settings(config) if config.exists() else (1, [])


def save_privacy(root, grid, zones):
    if type(grid) not in (int, float) or not isinstance(zones, list):
        raise ValueError("Check grid and privacy settings.")
    text = f"grid_km = {grid}\n"
    for zone in zones:
        text += "\n[[zones]]\n"
        for key in ("lat", "lon", "radius_m"):
            value = zone.get(key)
            if type(value) not in (int, float):
                raise ValueError("Set the center and radius of each circle.")
            text += f"{key} = {value}\n"
    path = root / "publish.toml"
    if path.exists():
        publisher.settings(path)
        atomic(root / "publish.previous.toml", path.read_text("utf8"))
    atomic(path, text, publisher.settings)


def install_ai(cuda):
    if not runtime.app_dir and (sys.prefix == sys.base_prefix or getattr(sys, "frozen", False)):
        raise ValueError("Use the included launcher to install AI in a private environment.")
    # Install only the declared optional extra into this isolated environment.
    options = (
        ["--index-url", "https://download.pytorch.org/whl/" + ("cu126" if cuda else "cpu")]
        if sys.platform == "win32"
        else []
    )
    extra = [
        r.split(";")[0].strip()
        for r in requires("photo-atlas")
        if re.search(r"""extra\s*==\s*['"]ai['"]""", r)
    ]
    if not extra:
        raise ValueError("Relaunch from the extracted Photo Atlas folder to install AI.")
    commands = [["torch==2.10.0", "torchvision==0.25.0", *options], extra]
    if runtime.app_dir:
        runtime.install(commands)
    else:
        for i, args in enumerate(commands):
            progress(["Installing the local AI runtime", "Installing photo search"][i], i, 2)
            runtime.execute(
                ["-m", "pip", "install", "--disable-pip-version-check", *args],
                "AI installation failed. Check disk space and internet, then retry with Python 3.12.",
            )
    importlib.invalidate_caches()
    if not model.available():
        raise ValueError("Restart once to finish installing AI.")


def check(root):
    progress("Checking this computer")
    location = root
    while not location.exists() and location.parent != location:
        location = location.parent
    report = model.doctor(root).splitlines()
    lines = [
        f"Python {platform.python_version()} · ready",
        next(
            (s.split(" · ")[0] + " · ready" for s in report if re.match(r"ExifTool \d", s)),
            "Built-in reader active. Use the installer for saving files.",
        ),
    ]
    lines += [s for s in report if s.startswith("Torch ")]
    for s in report:
        if s.startswith("CUDA · "):
            lines.append(
                "NVIDIA · unavailable" if "unavailable" in s else s.replace("CUDA · ", "NVIDIA · ")
            )
        if s.startswith("MPS · "):
            lines.append("Apple graphics · " + ("unavailable" if "unavailable" in s else "available"))
    if not any(s.startswith("Torch ") for s in report):
        lines.append("CPU available. Install AI to check NVIDIA and Apple acceleration.")
    ready = any(s.startswith("AI · OpenCLIP") for s in report)
    cached = any("SHA-256 verified" in s for s in report)
    lines += [
        "Photo search installed" if ready else "Optional AI tools missing or unavailable",
        "Search model verified" if cached else "Search model missing or incomplete",
        f"{len(packs.installed(root))} offline maps · {shutil.disk_usage(location).free / 1e9:.1f} GB free",
    ]
    return dict(lines=lines, fix=not (ready and cached))


def photos_access():
    """Check an existing grant without opening Photos or requesting access."""
    if sys.platform != "darwin":
        return False
    try:
        import Photos
        status = Photos.PHPhotoLibrary.authorizationStatus()
        return status == Photos.PHAuthorizationStatusAuthorized or status == getattr(
            Photos, "PHAuthorizationStatusLimited", -1
        )
    except Exception:
        return False


class Studio:
    def __init__(self, root, native, preferences=None, offline=False, explicit=False, *, support=None):
        self.native = native
        self.preferences = preferences
        self.pinned = offline
        self.lock = RLock()
        self.job = self.preview = self.temp = None
        self.selected = {}
        self.rows = []
        self.sample = False
        self.regions = {}
        self.folders = []
        self.saved_preferences = preferences
        self.session = Trips(root, support or root / ".app", support is not None)
        if self.session.managed:
            self.session.open(self)
        else:
            self.configure(root, preferences, explicit)

    def configure(self, root, preferences, explicit):
        config = {}
        if preferences and preferences.is_file() and not explicit:
            try:
                config = json.loads(preferences.read_text("utf8"))
                requested = Path(config["root"])
                if self.session.temporary and requested != root:
                    config = {}
                elif requested.is_absolute() and (self.session.temporary or (requested / "atlas.sqlite3").is_file()):
                    root = requested
                else:
                    config = {}
            except (ValueError, TypeError, OSError, KeyError):
                config = {}
        self.welcome = not config and not explicit
        self.allow_updates = config.get("updates") is True
        self.release = None
        self.saved_offline = config.get("offline", False)
        self.offline = self.pinned or self.saved_offline
        self.enabled = config.get("enabled", False)
        self.home = root.resolve()
        self.activate(self.home)

    def activate(self, root):
        root = runtime.check_library(root)
        if not self.session.temporary or root.exists():
            with closing(library.connect(root)):
                pass
        self.invalidate()
        self.root = root
        self.rows = []
        self.recent = []
        self.scan_id = None
        self.session.attach(self)
        self.selected.clear()
        self.refresh()

    def refresh(self):
        self.maps = {p["id"]: p for p in packs.installed(self.root)}
        self.ai = None
        if self.enabled and model.available():
            from .intelligence import Service

            self.ai = Service(self.root, self.home, offline=True)

    def remember(self):
        if self.preferences and not self.welcome:
            atomic(
                self.preferences,
                json.dumps(
                    dict(
                        root=str(self.home),
                        updates=self.allow_updates,
                        enabled=self.enabled,
                        offline=self.saved_offline if self.pinned else self.offline,
                    )
                ),
            )

    def invalidate(self):
        self.session.plan = None
        self.preview = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def close(self):
        if self.job:
            self.job.control("cancel")
            self.job.worker.join()
        if self.session.temporary and self.sources.get("recent") and not self.session.resume:
            self.session.touch()
        self.invalidate()

    def busy(self):
        return self.job and self.job.snapshot()["status"] not in TERMINAL

    def info(self):
        try:
            grid, zones = privacy(self.root)
            error = ""
        except (ValueError, OSError) as exc:
            grid, zones, error = 1, [], "Cannot read privacy settings. " + str(exc)
        return dict(
            **self.session.info(self),
            welcome=self.welcome,
            recent=self.recent,
            version=__version__,
            updates=self.allow_updates,
            root="" if self.session.temporary else str(self.root),
            offline=self.offline,
            locked=self.pinned,
            grid=grid,
            zones=zones,
            configError=error,
            demo=self.sample,
            mac=sys.platform == "darwin",
            windows=sys.platform == "win32",
            enabled=self.enabled,
            tools=model.available(),
            weights=model.weights(self.home).is_file(),
            maps=[dict(name=p["name"], size=p["size"]) for p in self.maps.values()],
        )

    def handles(self, kind, paths):
        result = []
        for path in paths:
            p = Path(path).expanduser().resolve()
            key = uuid4().hex
            self.selected[key] = (kind, p)
            result.append(dict(key=key, name=str(p)))
        return result

    def paths(self, kind, keys):
        result = []
        for key in keys:
            selected = self.selected.get(key)
            if not selected or selected[0] != kind:
                raise ValueError("Choose the file or folder again.")
            if selected[1] not in result:
                result.append(selected[1])
        return result

    def call(self, request):
        action = request["action"]
        if action == "status":
            return self.job.snapshot() if self.job else {}
        if action == "control":
            if self.job and self.job.snapshot()["id"] == request.get("id"):
                self.job.control(request["command"])
            return {}
        if action == "pick":
            kind = request["kind"]
            if kind not in ("folder", "library", "destination", "gpx", "pack", "config"):
                raise ValueError("Unknown picker.")
            return self.handles(kind, self.native.pick(kind))
        if action == "cards":
            return self.handles("folder", trips.cards())
        if action == "info":
            return self.info()
        with self.lock:
            if self.busy():
                raise ValueError("Finish or cancel the current task first.")
            if action == "cursor":
                key = request.get("id")
                if (self.session.temporary and not self.session.resume and not self.sample
                        and self.sources.get("recent") and isinstance(key, int) and key != self.cursor):
                    self.cursor = key
                    saving.record(self.root / ".review-position", key)
                    self.session.touch()
                return {}
            if action == "show-log":
                if saving.log_path(self.session.store).is_file():
                    self.native.reveal(self.session.store)
                return {}
            if action == "satellite-key":
                if self.offline or not self.session.keyfile.is_file():
                    raise ValueError("Satellite needs a saved key and an internet connection.")
                return json.loads(self.session.keyfile.read_text("utf8"))
            if action == "set-key":
                self.session.set_key(request["key"])
                return self.info()
            if action == "continue":
                self.session.resume = False
                if self.sources.get("recent"):
                    self.session.touch()
                return self.info()
            if action == "discard-trip":
                if not self.session.temporary or request.get("confirmed") is not True:
                    raise ValueError("Confirm before clearing your review.")
                self.invalidate()
                self.session.clear()
                self.session.open(self)
                return self.info()
            if action == "dropped":
                return self.handles("folder", self.native.dropped())
            if action == "save-plan":
                return self.session.review(self, request)
            if self.session.temporary and action in ("ai", "index", "library"):
                raise ValueError("Turn on Remember my trips across sessions in Settings first.")
            if action in ("share-privacy", "settings", "update-consent") and self.session.temporary:
                # A settings-only visit need not create an empty photo database.
                if action != "settings" or request.get("remember") is not True:
                    self.session.touch()
            if action == "library":
                (path,) = self.paths("library", [request["key"]])
                runtime.check_library(path)
                if any(p.suffix.lower() == ".photoslibrary" for p in [path, *path.parents]):
                    raise ValueError("Choose a location outside Apple Photos.")
                if not (path / "atlas.sqlite3").is_file() and any(path.iterdir()):
                    path = path / "Photo Atlas Library"
                if path.is_symlink() or (
                    path.exists() and any(path.iterdir()) and not (path / "atlas.sqlite3").is_file()
                ):
                    raise ValueError("Choose an empty folder or an existing Atlas library.")
                self.sample = False
                self.activate(path.resolve())
                self.home = self.root
                self.welcome = False
                self.remember()
                return self.info()
            if action == "share-privacy":
                grid, current = privacy(self.root)
                if current != request.get("previous"):
                    raise ValueError("Privacy circles changed. Reload before continuing.")
                save_privacy(self.root, grid, request["zones"])
                self.invalidate()
                return self.info()
            if action == "settings":
                memory = request.get("remember", not self.session.temporary)
                if memory != (not self.session.temporary):
                    self.session.switch(self, memory)
                    return self.info()
                if privacy(self.root) != (request["grid"], request["zones"]):
                    save_privacy(self.root, request["grid"], request["zones"])
                self.welcome = False
                self.offline = self.pinned or bool(request["offline"])
                self.enabled = not self.session.temporary and bool(request["enabled"])
                if self.offline:
                    self.release = None
                self.invalidate()
                self.refresh()
                self.remember()
                return self.info()
            if action == "update-consent":
                if type(request.get("allow")) is not bool:
                    raise ValueError("Choose whether to allow update checks.")
                if self.offline and request["allow"]:
                    raise ValueError("Offline only is on.")
                self.allow_updates = request["allow"]
                self.release = None
                self.remember()
                return {"updates": self.allow_updates}
            if action == "home":
                self.sample = False
                self.activate(self.home)
                return self.info()
            if action == "config":
                (path,) = self.paths("config", [request["key"]])
                grid, zones = publisher.settings(path)
                return dict(grid=grid, zones=zones)
            names = {
                "save-files": "Saving files",
                "undo-save": "Undoing saved changes",
                "discover": "Finding photos",
                "import": "Import",
                "analyze": "Analysis",
                "index": "Photo search",
                "ai": "AI setup",
                "check": "System check",
                "demo": "Demo",
                "albums": "Apple Photos",
                "tracks": "GPS tracks",
                "edit": "Organize trips",
                "regions": "Map catalog",
                "download": "Offline map",
                "pack": "Offline map",
                "xmp": "Sidecars",
                "check-update": "Updates",
                "download-update": "Update download",
                "select-public": "Saving your picks",
                "preview": "Website preview",
                "export": "Website folder",
            }
            if action not in names:
                raise ValueError("Unknown desktop action.")
            if action in ("check-update", "download-update"):
                if self.offline:
                    raise ValueError("Offline only is on.")
                if not self.allow_updates:
                    raise ValueError("Allow update checks first.")
                if action == "check-update":
                    self.release = None
                elif self.release is None or self.release.tag != request.get("tag"):
                    raise ValueError("Check for updates again.")
            if self.offline and action in ("download", "regions", "ai"):
                raise ValueError("Turn off Offline only in Settings to download files.")
            if action in ("import", "edit", "tracks", "index", "demo", "preview", "select-public"):
                self.invalidate()
            self.job = Job(action, lambda: self.work(action, request))
            return dict(id=self.job.snapshot()["id"], title=names[action])

    def work(self, action, req):
        root = self.root
        if self.session.temporary and action in (
            "discover", "import", "demo", "download", "pack", "preview", "analyze", "edit", "tracks",
            "select-public", "xmp",
        ):
            self.session.touch()
        if action == "save-files":
            return self.session.finish(self, req)
        if action == "undo-save":
            return self.session.undo(self, req)
        if action == "check-update":
            self.release = updates.check()
            return self.release.summary() if self.release else {}
        if action == "download-update":
            folder = runtime.support() / "Updates"
            if folder.resolve().is_relative_to(self.home) or self.home.is_relative_to(folder.resolve()):
                raise ValueError("Keep your photo library separate from application downloads.")
            path = updates.download(self.release, folder)
            try:
                self.native.reveal(path.parent)
            except OSError:
                return f"SHA-256 verified. Find the installer in {path.parent}."
            return "SHA-256 verified. Quit Photo Atlas and open the installer when you’re ready."
        if action == "discover":
            self.rows = []
            self.scan_id = None
            self.folders = self.paths("folder", req["keys"])
            if self.session.temporary and self.sources.get("recent"):
                raise ValueError("Finish the current trip or clear this review before starting another.")
            if any(root.is_relative_to(folder) or self.session.store.is_relative_to(folder)
                   for folder in self.folders):
                raise ValueError("Select only the trip folder, outside Photo Atlas data.")
            rows, summary = trips.discover(root, self.folders)
            self.rows = rows
            self.scan_id = uuid4().hex
            return dict(summary, scan=self.scan_id, photosAccess=photos_access())
        if action == "import":
            scan = req.get("scan")
            if scan and scan != getattr(self, "scan_id", None):
                raise ValueError("Check the date range again.")
            rows = self.rows if scan else []
            if not rows and not req.get("apple"):
                raise ValueError("Choose a folder or Apple Photos.")
            sources = self.session.selection(self, rows, bool(req.get("copy")))
            report = trips.ingest(
                root,
                rows,
                req["groups"],
                apple=req.get("apple"),
                offline=self.offline,
                refresh=bool(req.get("refresh")),
                copy=bool(req.get("copy")),
            )
            self.recent = library.check_import(root, [g["name"] for g in req["groups"]])
            self.session.commit_import(self, sources)
            self.welcome = False
            self.remember()
            return report
        if action == "albums":
            return sorted(set(trips.photos_db().albums))
        if action == "edit":
            result = trips.edit(
                root,
                req["operation"],
                req["source"],
                name=req.get("name"),
                target=req.get("target"),
                at=req.get("at"),
            )
            if req["operation"] in ("merge", "split"):
                library.check_import(root, None)
            return result
        if action == "tracks":
            return gpx.ingest(
                root,
                self.paths("gpx", req.get("keys", [])),
                trips.title(req["trip"]),
                req.get("offset") or None,
                clear=bool(req.get("clear")),
            )
        if action == "analyze":
            return library.analyze(root)
        if action == "xmp":
            if self.session.temporary:
                (dest,) = self.paths("destination", [req["key"]])
                return library.write_sidecars(root, dest)
            return library.write_sidecars(root)
        if action == "check":
            result = check(self.home)
            if self.session.temporary:
                result = dict(lines=result["lines"][:2] + result["lines"][-1:], fix=False)
            return result
        if action == "ai":
            if not model.available():
                install_ai(req.get("cuda", False))
            model.download(self.home, progress)
            progress()
            self.enabled = True
            self.refresh()
            self.remember()
            return "Local search is ready. Choose Index photos to scan your previews."
        if action == "index":
            from . import intelligence

            service = self.ai
            if service is None or not model.weights(self.home).is_file():
                raise ValueError("Enable and download AI in Settings first.")
            if not service.lock.acquire(False):
                raise ValueError("Wait for search to finish.")
            try:
                if not service.net:
                    service.net = model.OpenCLIP(self.home, progress, offline=True)
                intelligence.index(root, service.net, progress)
            finally:
                service.lock.release()
            library.check_import(root, None)
            return "Photo search updated."
        if action == "regions":
            self.regions = packs.regions()
            return sorted((k, n) for k, (n, _) in self.regions.items())
        if action == "download":
            size, url = self.regions[req["region"]]
            if size != req["size"]:
                raise ValueError("Check the download size again.")
            with packs.fetch(url) as response:
                if response.status != 200 or int(response.headers.get("Content-Length", size)) != size:
                    raise ValueError("Map size changed. Refresh the list.")
                result = packs.transfer(root, req["region"], response, size)
            self.refresh()
            return result
        if action == "pack":
            files = self.paths("pack", req["keys"])
            result = [packs.import_pack(root, path) for path in files]
            self.refresh()
            return "\n".join(result)
        if action == "demo":
            base = self.home / ("sample-v7-ai" if req.get("signs") else "sample-v7")
            if base.is_symlink():
                raise ValueError("Choose a library without linked demo folders.")
            progress("Creating sample trip", 0, 3)
            demo.generate(base / "sources", explorer=True, ai=bool(req.get("signs")))
            db = base / "library"
            progress("Importing sample trip", 1, 3)
            library.import_files(db, library.scan(base / "sources", db), trip="Demo trip")
            progress("Adding return visit", 2, 3)
            demo.explorer(base)
            demo.offline(db)
            self.activate(db)
            self.sample = True
            self.recent = library.check_import(db, ["Demo trip", "Autumn return"])
            self.welcome = False
            self.remember()
            return "Sample trip imported."
        if action == "select-public":
            return library.select_public(root, req["ids"], req["revision"])
        if action == "preview":
            return self.prepare(bool(req.get("routes")))
        if action == "export":
            (dest,) = self.paths("destination", [req["key"]])
            if not self.preview or req["token"] != self.preview["token"]:
                raise ValueError("Refresh the website preview before saving.")
            target = dest / "photo-atlas"
            report = publisher.export(
                root, target, routes=self.preview["routes"], expected=self.preview["stamp"]
            )
            try:
                self.native.reveal(target)
            except OSError:
                report += " · Could not open the folder."
            return report

    def prepare(self, routes):
        step, zones = privacy(self.root)
        self.temp = tempfile.TemporaryDirectory(dir=self.root, prefix=".atlas-stage-")
        stage = Path(self.temp.name)
        with closing(library.connect(self.root)) as db, db:
            db.execute("BEGIN")
            report = publisher.build(db, stage, step, zones, routes)
        data = json.loads((stage / "photos.json").read_text("utf8"))
        warnings = []
        if not zones:
            warnings.append("No privacy zones. Your home is not hidden.")
        size = sum(f.stat().st_size for f in stage.rglob("*") if f.is_file())
        if size >= publisher.MAX_TOTAL * 0.85:
            warnings.append("Close to the 300 MB limit. Consider fewer photos.")
        near = [
            i + 1
            for i, p in enumerate(data["photos"])
            if p["lat"] is not None
            and any(recovery.distance(p, z) <= z["radius_m"] + max(1000, step * 1000) for z in zones)
        ]
        if near:
            warnings.append("Near a private zone · photo " + ", ".join(map(str, near)))
        token = uuid4().hex
        self.preview = dict(token=token, routes=routes, stamp=(stage / publisher.STAMP).read_bytes())
        return dict(data, token=token, warnings=warnings, report=report)

    def image(self, path):
        match = re.fullmatch(r"draft/([a-f0-9]{32})/([a-f0-9]{24}\.jpg)", path)
        with self.lock:
            if match and self.preview and self.preview["token"] == match[1]:
                file = Path(self.temp.name) / "photos" / match[2]
                if file.is_file() and not file.is_symlink():
                    return file.read_bytes()
