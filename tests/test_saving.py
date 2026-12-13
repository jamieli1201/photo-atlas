"""Real ExifTool, generated media, no actual user folders or Photos access."""
from contextlib import closing
from pathlib import Path
import os
import subprocess
import time

import pytest
from PIL import Image

from photo_atlas import demo, library, metadata, saving, studio, writer
from test_desktop import Native, run

needs_writer = pytest.mark.skipif(not metadata.exiftool(), reason="Install ExifTool for save integration")


def media(folder):
    from imageio_ffmpeg import get_ffmpeg_exe

    folder.mkdir(parents=True)
    for ext, fmt in (("ARW", "TIFF"), ("HEIC", "HEIF"), ("jpg", "JPEG")):
        # Synthetic Sony TIFF layout, identified as ARW by ExifTool.
        tags = Image.Exif()
        tags[271], tags[272], tags[315], tags[274] = "SONY", "ILCE-7RM6", "Test User", 1
        tags[33432] = "Copyright 2026"
        tags[34665] = {36867: "2026:06:18 12:00:06", 36868: "2026:06:18 12:00:06", 34855: 400, 37521: "732"}
        image = Image.new("RGB", (80, 48), (71, 88, 34))
        image.paste((255, 0, 0), (20, 10, 55, 32))
        image.save(folder / ("shot." + ext), format=fmt, exif=tags.tobytes())
    for ext in ("mov", "mp4"):
        path = folder / ("clip." + ext)
        subprocess.run([get_ffmpeg_exe(), "-loglevel", "error", "-f", "lavfi",
                        "-i", "color=blue:size=80x48:rate=1", "-t", "2",
                        "-metadata", "creation_time=2026-06-18T12:00:06Z",
                        "-metadata", "title=Keep me", "-c:v", "mpeg4", str(path)], check=True)
        writer.run(path, "-overwrite_original", "-Keys:Model=ILCE-7RM6", "-Keys:Make=SONY")


def desktop(tmp_path, *, offline=True):
    host = Native(tmp_path)
    return studio.Studio(tmp_path / "Pictures" / "Photo Atlas", host, tmp_path / "legacy.json",
                         offline=offline, support=tmp_path / "support")


def add(app, *folders):
    handles = app.handles("folder", folders)
    data = run(app, "discover", keys=[h["key"] for h in handles])
    run(app, "import", scan=data["scan"], groups=[dict(start=0, name="One trip")])
    return library.review(app.root)


def hashes(folder):
    return {p.relative_to(folder): saving.digest(p) for p in folder.rglob("*") if p.is_file()}


def undo(app):
    return run(app, "undo-save", batch=app.info()["undo"]["batch"], confirmed=True)


@needs_writer
@pytest.mark.parametrize("copy", [True, False])
def test_formats_and_exact_undo(tmp_path, copy, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    trip = tmp_path / "Trip 旅行"
    media(trip / "camera")
    (trip / "other").mkdir()
    (trip / "other" / "notes.txt").write_bytes(b"keep")
    Image.new("RGB", (24, 24)).save(trip / "unknown.jpg")
    initial = hashes(trip)
    tags = {p: writer.inspect(trip / p) for p in initial if p.parent == Path("camera")}
    with closing(desktop(tmp_path)) as app:
        state = add(app, trip)
        assert len(state["items"]) == 6
        g, = state["groups"]
        state = library.review(app.root, dict(action="approve", camera=g["camera"], trip=g["trip"],
                                               seconds=10806, revision=state["revision"]))
        for item in state["items"]:
            if item["name"] != "unknown.jpg":
                assert item["taken"] == "2026-06-18T09:00:00"
                state = library.review(app.root, dict(action="locate", id=item["id"], lat=-37.715513,
                                                       lon=119.553345, revision=state["revision"]))
        plan = app.call(dict(action="save-plan", clock=True))
        assert plan["count"] == plan["clock"] == 5
        assert not app.info()["remember"] and not (tmp_path / "Pictures").exists()
        assert set((tmp_path / "support").iterdir()) == {app.root}
        assert hashes(trip) == initial
        result = run(app, "save-files", token=plan["token"], count=5, confirmed=not copy,
                     mode="copy" if copy else "originals")
        assert not app.root.exists()
        target = saving.sibling(trip) if copy else trip
        assert result["folders"] == [str(target)]
        if copy:
            assert hashes(trip) == initial
        assert hashes(target).keys() == initial.keys()
        assert (target / "other" / "notes.txt").read_bytes() == b"keep"
        assert saving.digest(target / "unknown.jpg") == initial[Path("unknown.jpg")]
        for rel, before in tags.items():
            path = target / rel
            now = writer.inspect(path)
            for k in ("File:ImageDataHash", "Composite:ImageSize", "IFD0:Artist", "IFD0:Copyright",
                      "ExifIFD:ISO", "ExifIFD:SubSecTimeOriginal", "QuickTime:Duration",
                      "QuickTime:MediaDataSize", "ItemList:Title", "UserData:Title"):
                if k == "QuickTime:MediaDataSize" and path.suffix.lower() == ".heic":
                    continue  # HEIF stores EXIF itself inside mdat.
                assert now.get(k) == before.get(k)
            assert now["Composite:GPSLatitude"] == pytest.approx(-37.715513, abs=1e-6)
            assert now["Composite:GPSLongitude"] == pytest.approx(119.553345, abs=1e-6)
            if path.suffix in metadata.VIDEO:
                assert now["QuickTime:CreateDate"] == "2026:06:18 09:00:00"
                assert now["Keys:CreationDate"].startswith("2026:06:18 09:00:00")
                assert "Keep me" in now.values()
            else:
                assert now["ExifIFD:DateTimeOriginal"] == "2026:06:18 09:00:00"
                assert now["IFD0:Artist"] == "Test User"
        assert app.info()["undo"]["count"] == 5
    with closing(desktop(tmp_path)) as app:
        assert not app.root.exists() and not app.info()["resume"]
        assert undo(app)["count"] == 5
        assert hashes(target) == hashes(trip) == initial
        assert not app.info()["undo"] and not app.root.exists()


@needs_writer
def test_estimate_accuracy_and_disabled_time(tmp_path):
    media(tmp_path / "mixed")
    for path in (tmp_path / "mixed").iterdir():
        before = writer.inspect(path)
        writer.write(path, dict(position=[37.71, -119.5], time=None, radius=48.5))
        after = writer.inspect(path)
        key = "Keys:LocationAccuracyHorizontal" if path.suffix in metadata.VIDEO else "GPS:GPSHPositioningError"
        assert after[key] == 49
        assert after["File:ImageDataHash"] == before["File:ImageDataHash"]
        for key in ("ExifIFD:DateTimeOriginal", "QuickTime:CreateDate", "ExifIFD:CreateDate"):
            assert after.get(key) == before.get(key)


def test_cache_resume_expiry_and_opt_in(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    original = hashes(src)
    with closing(desktop(tmp_path)) as app:
        state = add(app, src)
        item = next(p for p in state["items"] if p["confidence"] == "High")
        library.review(app.root, dict(action="confirm", id=item["id"], revision=state["revision"]))
        cache = app.root
        assert app.info()["root"] == "" and cache.name == ".trip-cache"
        assert set(tmp_path.iterdir()) == {src, tmp_path / "support"}
        assert set(cache.parent.iterdir()) == {cache}
    with closing(desktop(tmp_path)) as app:
        assert app.info()["resume"]
        assert not app.call(dict(action="continue"))["resume"]
        assert {p["id"] for p in library.review(app.root)["items"] if p["manual"]} == {item["id"]}
        prefs = dict(action="settings", grid=1, zones=[], enabled=False, offline=True)
        assert app.call(dict(**prefs, remember=True))["remember"]
        assert app.root != cache
        saved = app.root
        add(app, src)
    with closing(desktop(tmp_path)) as app:
        assert app.root == saved and len(library.catalog(saved)) == 23
        assert app.call(dict(**prefs, remember=False))["resume"]
        assert app.root == cache
    old = time.time() - 31 * 86400
    for p in [*cache.rglob("*"), cache]:
        os.utime(p, (old, old))
    with closing(desktop(tmp_path)) as app:
        assert not cache.exists() and not app.info()["resume"]
        assert len(library.catalog(saved)) == 23
    assert hashes(src) == original


def test_unconfirmed_and_failed_writes_never_replace_files(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    initial = hashes(src)
    with closing(desktop(tmp_path)) as app:
        add(app, src)
        preview = app.call(dict(action="save-plan", clock=False))
        assert preview["count"] == 10 and preview["clock"] == 0
        req = dict(mode="originals", token=preview["token"], count=10)
        with pytest.raises(ValueError, match="Confirm"):
            app.work("save-files", req)
        with pytest.raises(ValueError, match="choices"):
            app.work("save-files", dict(req, confirmed=True))
        count = 0

        def broken(path, item):
            nonlocal count
            count += 1
            path.write_bytes(b"partial write on staging file")
            if count == 2:
                raise ValueError("simulated write failure")
            return {}

        monkeypatch.setattr(writer, "write", broken)
        for mode in ("copy", "originals"):
            count = 0
            plan = app.call(dict(action="save-plan", clock=True))
            with pytest.raises(ValueError, match="simulated"):
                app.work("save-files", dict(mode=mode, token=plan["token"], count=10, confirmed=True))
            assert hashes(src) == initial and app.root.exists()
            assert not app.info()["undo"] and not saving.sibling(src).exists()
        original_replace = os.replace
        monkeypatch.setattr(writer, "write", lambda path, _: (path.write_bytes(b"new") and {}))

        def fail_second(temp, target):
            if Path(target).name == "Camera-1b.jpg" and Path(target).parent == src:
                raise OSError("disk full")
            return original_replace(temp, target)

        monkeypatch.setattr(os, "replace", fail_second)
        with pytest.raises(OSError, match="disk full"):
            saving.save(saving.plan(app.root, app.sources), app.session.store, copy=False)
        assert hashes(src) == initial and not app.info()["undo"]


@needs_writer
def test_stale_files_collision_and_later_edits(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    with closing(desktop(tmp_path)) as app:
        add(app, src)
        plan = saving.plan(app.root, app.sources)
        plan["entries"] = plan["entries"][:2]
        target = Path(plan["entries"][0]["path"])
        old = target.read_bytes()
        target.write_bytes(b"x" * len(old))
        with pytest.raises(ValueError, match="changed"):
            saving.save(plan, app.session.store, copy=False)
        target.write_bytes(old)
        saving.sibling(src).mkdir()
        with pytest.raises(ValueError, match="already exists"):
            saving.save(plan, app.session.store, copy=True)
        info = saving.save(plan, app.session.store, copy=False)
        assert len(info["files"]) == 2
        Path(info["files"][1]["target"]).write_bytes(b"edited later")
        before = hashes(src)
        with pytest.raises(ValueError, match="since saving"):
            saving.undo(app.session.store)
        assert hashes(src) == before


def test_scope_filters_and_unknowns(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    with closing(desktop(tmp_path)) as app:
        state = add(app, src)
        first = next(p for p in state["items"] if p["confidence"] == "High")
        first["confidence"] = "Low"
        monkeypatch.setattr(library, "review", lambda _: state)
        assert len(saving.plan(app.root, app.sources)["entries"]) == 9
        all_estimates = saving.plan(app.root, app.sources, estimates=True)["entries"]
        assert len(all_estimates) == 10
        assert all("Unknown" not in p["path"] for p in all_estimates)


@needs_writer
def test_resume_in_place_verify_missing_file_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    before = hashes(src)
    with closing(desktop(tmp_path)) as app:
        state = add(app, src)
        queue = [p for p in state["items"] if p["confidence"] != "Verified"]
        for p in queue[:3]:
            state = library.review(app.root, dict(action="confirm", id=p["id"], revision=state["revision"]))
        app.call(dict(action="cursor", id=queue[5]["id"]))
    with closing(desktop(tmp_path)) as app:
        assert app.info()["resume"] and app.info()["cursor"] == queue[5]["id"]
        app.call(dict(action="continue"))
        req = app.call(dict(action="save-plan", clock=True))
        run(app, "save-files", token=req["token"], mode="originals", count=10, confirmed=True)
        assert not app.root.exists() and len(hashes(src)) == len(before)
        info = saving.last(app.session.store)
        saving.verify_batch(info["files"], "saved")
        # A missing target should be recoverable without overwriting later changes.
        for row in info["files"][3:6]:
            Path(row["target"]).unlink()
        undo(app)
        assert hashes(src) == before and not app.root.exists()


def test_silent_missing_destination_rolls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "photos"
    demo.generate(src)
    original = hashes(src)
    with closing(desktop(tmp_path)) as app:
        add(app, src)
        plan = saving.plan(app.root, app.sources)
        monkeypatch.setattr(writer, "write", lambda path, _: path.write_bytes(b"synthetic data") and {})
        replace = os.replace

        def missing(temp, path):
            replace(temp, path)
            if path == src / "Camera-2b.jpg":
                path.unlink()

        monkeypatch.setattr(os, "replace", missing)
        with pytest.raises(ValueError, match="missing"):
            saving.save(plan, app.session.store, copy=False)
        assert hashes(src) == original
        assert not app.info()["undo"]


def test_native_drop_only_accepts_host_folders(tmp_path):
    from photo_atlas.desktop import Native as Host
    host = Host()
    folder = tmp_path / "trip"
    folder.mkdir()
    note = tmp_path / "other.txt"
    note.write_text("unchanged", "utf8")
    host.drops = dict(paths=[("trip", str(folder)), ("note", str(note)), ("other", "relative")])
    with closing(desktop(tmp_path)) as app:
        app.native = host
        (handle,) = app.call(dict(action="dropped", paths=[str(tmp_path)]))
        assert app.paths("folder", [handle["key"]]) == [folder.resolve()]
        assert not host.drops["paths"] and not app.root.exists()
