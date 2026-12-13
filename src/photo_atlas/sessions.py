"""Desktop-only trip lifetime and write capabilities. The CLI keeps its chosen path."""
import json
from pathlib import Path
import shutil
import time
from contextlib import closing
from uuid import uuid4

from . import library, metadata, packs, saving
from .jobs import progress


class Trips:
    def __init__(self, default, support, managed):
        support = support.resolve()
        self.managed = managed
        self.default = default
        self.cache = support / ".trip-cache"
        self.keyfile = support / ".satellite-key"
        self.setting = support / "remember.json"
        self.store = support / ".last-save"
        self.temporary = managed and not self.setting.is_file()
        self.plan = None
        self.resume = False
        if packs.linked(self.store) or packs.linked(self.cache):
            raise ValueError("Photo Atlas cannot use a linked working folder.")
        if managed and self.cache.exists():
            marker = self.cache / ".atlas-session"
            if not marker.is_file() or packs.linked(marker):
                raise ValueError("A different folder is using the Photo Atlas temporary path.")
            modified = marker.stat().st_mtime
            if modified < time.time() - 30 * 86400:
                self.clear()
        saving.interrupted(self.store)

    def touch(self):
        if self.temporary:
            self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            marker = self.cache / ".atlas-session"
            if packs.linked(self.cache) or packs.linked(marker):
                raise ValueError("Choose a working folder without links.")
            marker.touch()

    def clear(self):
        if self.cache.is_dir() and not packs.linked(self.cache) and (self.cache / ".atlas-session").is_file():
            shutil.rmtree(self.cache)
        self.plan = None
        self.resume = False

    def open(self, app):
        self.resume = False
        app.enabled = False
        app.sample = False
        app.welcome = True
        app.preferences = self.cache / "session.json" if self.temporary else app.saved_preferences
        root = self.cache if self.temporary else self.default
        app.configure(root, app.preferences, False)
        if self.temporary:
            app.enabled = False
            app.ai = None
            self.resume = bool(app.recent)

    def switch(self, app, enabled):
        if not self.managed or not isinstance(enabled, bool):
            raise ValueError("Restart without a fixed folder to change this setting.")
        if enabled == (not self.temporary):
            return
        if enabled:
            saving.record(self.setting, True)
        else:
            self.setting.unlink(missing_ok=True)
        self.temporary = not enabled
        self.open(app)

    def attach(self, app):
        self.plan = None
        app.sources = {"folders": [], "files": {}}
        app.cursor = None
        path = app.root / ".selected-trip.json"
        if path.is_file() and not packs.linked(path):
            app.sources = json.loads(path.read_text("utf8"))
            app.recent = app.sources["recent"]
            cursor = app.root / ".review-position"
            if self.temporary and cursor.is_file() and not packs.linked(cursor):
                app.cursor = json.loads(cursor.read_text("utf8"))

    def selection(self, app, rows, card):
        files = {}
        folders = [str(f) for f in saving.roots(app.folders)] if rows else []
        for i, row in enumerate(rows):
            progress("Checking originals", i, len(rows))
            path = row["path"]
            saving.regular(path)
            digest = saving.digest(path)
            target = app.root / "card-originals" / digest / path.name if card else path
            files[str(target)] = dict(path=str(path), sha=digest)
        return dict(files=files, folders=folders)

    def commit_import(self, app, sources):
        sources["recent"] = app.recent
        if self.temporary:
            sources["queue"] = [p["id"] for p in library.review(app.root)["items"]
                                if p["confidence"] != "Verified" and p["trip"] in app.recent]
            (app.root / ".review-position").unlink(missing_ok=True)
            app.cursor = None
        app.sources = sources
        saving.record(app.root / ".selected-trip.json", sources)
        self.resume = False

    def set_key(self, value):
        import re
        if not value:
            self.keyfile.unlink(missing_ok=True)
        else:
            if not re.fullmatch(r"[a-zA-Z0-9_-]{6,128}", value):
                raise ValueError("Paste only the key from MapTiler.")
            saving.record(self.keyfile, value)

    def info(self, app):
        previous = saving.last(self.store)
        undo = None
        if previous and not previous.get("undone"):
            undo = dict(count=len(previous["files"]), copy=previous["copy"], batch=previous["batch"],
                        interrupted=previous.get("interrupted", False), folders=previous["folders"])
        return dict(cursor=app.cursor, queue=app.sources.get("queue", []),
                    hasKey=self.keyfile.is_file(), remember=not self.temporary, managed=self.managed, resume=self.resume,
                    undo=undo, canWrite=bool(metadata.exiftool()), folders=app.sources["folders"])

    def review(self, app, req):
        if self.resume or app.sample or not app.sources["folders"]:
            raise ValueError("Add the original trip folder to save photo files.")
        data = saving.plan(app.root, app.sources, clock=req.get("clock") is True,
                           estimates=req.get("estimates", True) is True)
        self.plan = dict(data, token=uuid4().hex)
        return dict(token=self.plan["token"], count=len(data["entries"]),
                    clock=sum(bool(p["time"]) for p in data["entries"]))

    def finish(self, app, request):
        plan, self.plan = self.plan, None
        if (not plan or request.get("token") != plan["token"] or self.resume or app.sample
                or library.review(app.root)["revision"] != plan["revision"]):
            raise ValueError("Your choices changed. Review the file count again.")
        copy = request.get("mode") == "copy"
        if not copy and (request.get("mode") != "originals" or request.get("confirmed") is not True
                         or request.get("count") != len(plan["entries"])):
            raise ValueError("Confirm the number of originals to edit first.")
        app.invalidate()
        info = saving.save(plan, self.store, copy=copy)
        result = dict(count=len(info["files"]), folders=info["folders"], copy=copy)
        if self.temporary:
            self.clear()
            app.activate(self.cache)
            app.welcome = True
        elif not copy:
            app.sources = {"folders": [], "files": {}}
            (app.root / ".selected-trip.json").unlink(missing_ok=True)
            self.refresh_saved(app, info)
        saving.verify_batch(info["files"], "saved")
        return result

    def refresh_saved(self, app, info):
        if self.temporary or info["copy"]:
            return
        # Only update rows already in this collection. Never add a different
        # trip when Undo is used after switching storage.
        with closing(library.connect(app.root)) as db:
            known = {r[0] for r in db.execute("SELECT path FROM media")}
        paths = [Path(r["target"]) for r in info["files"] if r["target"] in known]
        if paths:
            library.import_files(app.root, paths, force=True, move=False)

    def undo(self, app, req):
        previous = saving.last(self.store)
        if not previous or req.get("batch") != previous["batch"] or req.get("confirmed") is not True:
            raise ValueError("Review the last save before undoing it.")
        info = saving.undo(self.store)
        self.refresh_saved(app, info)
        return dict(count=len(info["files"]), copy=info["copy"])
