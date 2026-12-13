"""Synthetic desktop integration, including platform substitutes for Photos and native dialogs."""

import json
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from photo_atlas import (
    apple,
    demo,
    desktop,
    jobs,
    library,
    model,
    packs,
    publisher,
    server,
    studio,
    trips,
)


class Native:
    def __init__(self, base):
        self.base = base
        self.opened = []
        self.choices = {}

    def pick(self, kind):
        return self.choices.get(kind, [])

    def reveal(self, folder):
        self.opened.append(folder)


@pytest.fixture
def app(tmp_path):
    host = Native(tmp_path)
    state = studio.Studio(tmp_path / "private", host, tmp_path / "preferences.json")
    yield state
    state.close()


def run(app, action, **params):
    token = app.call(dict(action=action, **params))
    app.job.worker.join(45)
    result = app.call({"action": "status"})
    assert result["id"] == token["id"] and result["status"] == "finished", result
    return result["result"]


def scan(app):
    folder = app.native.base / "camera"
    demo.generate(folder)
    app.native.choices["folder"] = [folder, folder]
    handles = app.call(dict(action="pick", kind="folder"))
    return run(app, "discover", keys=[h["key"] for h in handles])


def test_smoke(capsys):
    desktop.self_test()
    assert "PASS" in capsys.readouterr().out


def test_setup_privacy_and_reopen(app, tmp_path):
    assert app.info()["welcome"]
    folder = tmp_path / "external"
    folder.mkdir()
    (folder / "photo.txt").write_text("stay")
    (handle,) = app.handles("library", [folder])
    app.call(dict(action="library", **handle))
    assert app.root == folder / "Photo Atlas Library"
    zones = [dict(lat=42.1, lon=-83.7, radius_m=910)]
    app.call(dict(action="settings", grid=0.5, zones=zones, offline=True, enabled=False))
    other = studio.Studio(tmp_path / "unused", app.native, app.preferences)
    assert not other.welcome and other.offline and other.root == app.root
    assert other.info()["zones"] == zones
    assert other.ai is None
    for action in ("ai", "download", "regions"):
        with pytest.raises(ValueError, match="Offline"):
            other.call(dict(action=action))
    with pytest.raises(ValueError):
        studio.save_privacy(app.root, 0, [])
    with pytest.raises(ValueError):
        studio.save_privacy(app.root, 1, [dict(lat=300, lon=10, radius_m=1)])
    assert studio.privacy(app.root) == (0.5, zones)
    assert (folder / "photo.txt").read_text() == "stay"
    with pytest.raises(ValueError):
        app.call(dict(action="library", key=str(folder)))
    other.close()


def test_proposals_split_merge_rename_and_rescan(app, tmp_path):
    found = scan(app)
    assert len(found["dates"]) == 23
    assert [g["start"] for g in found["groups"]] == [0, 20]
    assert "Yosemite" in found["groups"][0]["name"]
    one = [dict(start=0, name="Summer")]
    assert "23 indexed" in run(app, "import", scan=found["scan"], groups=one)
    assert "+10806s" in run(app, "analyze")
    state = library.review(app.root)
    photos = state["items"]
    source = photos[0]["trip"]
    run(app, "edit", operation="split", source=source, name="Extra", at=photos[-3]["id"])
    rows = library.review(app.root)["items"]
    assert len([p for p in rows if p["trip_label"] == "Extra"]) == 3
    run(app, "edit", operation="rename", source=source, name="Valley")
    second = scan(app)
    assert second["unchanged"] == 23
    assert "23 unchanged" in run(app, "import", scan=second["scan"], groups=one)
    assert len({p["trip"] for p in library.review(app.root)["items"]}) == 2
    run(app, "edit", operation="merge", source=rows[-1]["trip"], target=source)
    assert {p["trip_label"] for p in library.review(app.root)["items"]} == {"Valley"}
    Image.new("RGB", (40, 32), "navy").save(tmp_path / "camera" / "Phone-1a.jpg")
    Image.new("RGB", (40, 32), "red").save(tmp_path / "camera" / "new.jpg")
    third = scan(app)
    result = run(app, "import", scan=third["scan"], groups=[dict(start=0, name="Valley")])
    assert "2 indexed" in result and "22 unchanged" in result
    assert len(library.catalog(app.root)) == 24


def test_timezones_and_offline_names():
    rows = [
        dict(taken=f"2026-02-10T1{i}:00:00", offset=zone, lat=42.28, lon=-83.74)
        for i, zone in enumerate(("Z", "+00:00", None, "-05:00"))
    ]
    groups = trips.suggest(rows)["groups"]
    assert [s["start"] for s in groups] == [0, 3]
    assert groups[0]["name"].startswith("Ann Arbor")


def test_memory_card_survives_ejection(app, tmp_path, monkeypatch):
    folder = tmp_path / "SD" / "DCIM"
    folder.mkdir(parents=True)
    photo = folder / "DSC001.jpg"
    Image.new("RGB", (40, 32), "orange").save(photo)
    original = photo.read_bytes()
    monkeypatch.setattr(trips, "cards", lambda: [folder])
    (handle,) = app.call({"action": "cards"})

    def ingest():
        data = run(app, "discover", keys=[handle["key"]])
        return run(app, "import", scan=data["scan"], groups=data["groups"], copy=True)

    assert "1 indexed" in ingest()
    assert "1 unchanged" in ingest()
    assert original == photo.read_bytes()
    photo.unlink()
    with closing(library.connect(app.root)) as db:
        copy = Path(db.execute("SELECT path FROM media").fetchone()[0])
    assert copy.is_relative_to(app.root) and copy.read_bytes() == original
    assert library.large_preview(app.root, 1)


def test_fake_osxphotos_originals_cloud_and_dates(app, tmp_path, monkeypatch):
    path = tmp_path / "IMG.jpg"
    Image.new("RGB", (30, 20), "orange").save(path)
    original = path.read_bytes()

    def record(i):
        return SimpleNamespace(
            uuid=f"A{i}",
            path=str(path) if i == 1 else None,
            original_filename="IMG.jpg",
            location=(37.76, -122.2),
            date=datetime(2026, 6, i, 23, 40),
        )

    rows = [record(i) for i in [1, 2, 3]]
    fake = SimpleNamespace(
        albums=["Trip"], photos=lambda albums=None, movies=True: rows[:2] if albums else rows
    )
    monkeypatch.setitem(sys.modules, "osxphotos", SimpleNamespace(PhotosDB=lambda: fake))
    calls = []

    class Exporter:
        def __init__(self, photo):
            self.photo = photo

        def export(self, dest, filename, options):
            assert (
                options.download_missing
                and options.use_photokit
                and not options.edited
                and not options.exiftool
            )
            out = Path(dest) / filename
            out.write_bytes(original)
            calls.append(self.photo.uuid)
            return SimpleNamespace(exported=[out])

    monkeypatch.setitem(
        sys.modules, "osxphotos.exportoptions", SimpleNamespace(ExportOptions=SimpleNamespace)
    )
    monkeypatch.setitem(sys.modules, "osxphotos.photoexporter", SimpleNamespace(PhotoExporter=Exporter))
    assert run(app, "albums") == ["Trip"]
    assert trips.apple_selection(fake, start="2026-06-02", end="2026-06-02") == [rows[1]]
    groups = [dict(start=0, name="Phone")]
    assert "2 indexed" in run(app, "import", groups=groups, apple=dict(album="Trip"))
    assert calls == ["A2"]
    records = library.review(app.root)["items"]
    assert len(records) == 2 and all(i["confidence"] == "Verified" and i["lat"] == 37.76 for i in records)
    assert path.read_bytes() == original and all(
        p.read_bytes() == original for p in (app.root / "apple-originals").rglob("*.jpg")
    )
    assert "2 unchanged" in run(app, "import", groups=groups, apple=dict(album="Trip"))
    app.offline = True
    assert "1 Photos unavailable" in run(
        app, "import", groups=groups, apple=dict(start="2026-06-03", end="2026-06-03")
    )
    assert calls == ["A2"]


def test_photokit_permission_and_read_only_resource(tmp_path):
    api = Mock(
        PHAuthorizationStatusNotDetermined=0,
        PHAuthorizationStatusAuthorized=3,
        PHAuthorizationStatusLimited=4,
        PHAssetResourceTypePhoto=1,
    )
    api.PHPhotoLibrary.authorizationStatus.return_value = 2
    with pytest.raises(ValueError, match="Photos access"):
        apple.authorize(api)
    asset = Mock()
    asset.localIdentifier.return_value = "AA/0"
    asset.creationDate.return_value.timeIntervalSince1970.return_value = 1735112000
    info = Mock()
    info.type.return_value = 1
    info.originalFilename.return_value = "IMG.jpg"
    api.PHAssetResource.assetResourcesForAsset_.return_value = [info]
    manager = api.PHAssetResourceManager.defaultManager.return_value

    def retrieve(resource, options, write, done):
        assert resource == info
        options.setNetworkAccessAllowed_.assert_called_once_with(False)
        write(b"source")
        done(None)
        return 7

    manager.requestDataForAssetResource_options_dataReceivedHandler_completionHandler_.side_effect = (
        retrieve
    )
    item = apple.Original(api, asset)
    item.retrieve(tmp_path / item.original_filename, True)
    assert (tmp_path / "IMG.jpg").read_bytes() == b"source"


def test_task_pause_resume_and_cancel():
    started, go = threading.Event(), threading.Event()

    def work():
        started.set()
        go.wait(4)
        jobs.progress("Stage", 1, 2)
        return 33

    for command, expected in [("resume", "finished"), ("cancel", "cancelled")]:
        started.clear()
        go.clear()
        job = jobs.Job("test", work)
        assert started.wait(3)
        job.control("pause")
        go.set()
        for _ in range(200):
            if job.snapshot()["status"] == "paused":
                break
            time.sleep(0.01)
        assert job.snapshot()["status"] == "paused" and job.snapshot()["done"] == 1
        job.control(command)
        job.worker.join(4)
        assert job.snapshot()["status"] == expected


def test_map_pack_and_system_check(app, tmp_path, monkeypatch):
    pack = tmp_path / "Valley.pmtiles"
    pack.write_bytes(demo.map_bytes())
    (file,) = app.handles("pack", [pack])
    run(app, "pack", keys=[file["key"]])
    assert len(app.maps) == 1
    monkeypatch.setattr(packs, "regions", lambda: {"test": (pack.stat().st_size, "fake")})
    assert run(app, "regions") == [("test", pack.stat().st_size)]
    with pytest.raises(ValueError, match="size"):
        app.work("download", dict(region="test", size=10))
    with pack.open("rb") as data:
        data.status = 200
        data.headers = {}
        monkeypatch.setattr(packs, "fetch", lambda url: data)
        run(app, "download", region="test", size=pack.stat().st_size)
    assert len(app.maps) == 1
    assert any("Python" in line for line in run(app, "check")["lines"])


def test_ai_install_and_index_jobs(app, monkeypatch):
    fake = Mock()
    monkeypatch.setattr(model, "available", lambda: False)

    def install(cuda):
        assert cuda
        monkeypatch.setattr(model, "available", lambda: True)

    monkeypatch.setattr(studio, "install_ai", install)

    def download(root, progress):
        progress("Downloading", 1, 2)
        model.weights(root).parent.mkdir()
        model.weights(root).write_bytes(b"test")

    monkeypatch.setattr(model, "download", download)
    run(app, "ai", cuda=True)
    app.ai.net = fake
    from photo_atlas import intelligence

    index = Mock()
    monkeypatch.setattr(intelligence, "index", index)
    run(app, "index")
    index.assert_called_once_with(app.root, fake, jobs.progress)


def test_public_preview_integrity_and_exclusion(app, tmp_path):
    run(app, "demo")
    state = library.review(app.root)
    for p in state["items"][:3]:
        state = library.review(app.root, dict(action="publish", id=p["id"], revision=state["revision"]))
    draft = run(app, "preview", routes=True)
    assert draft["warnings"] and draft["photos"]
    path = draft["photos"][0]["src"].split("/")[-1]
    assert app.image("draft/" + draft["token"] + "/" + path)
    assert app.image("draft/" + draft["token"] + "/../publish.toml") is None
    (key,) = app.handles("destination", [tmp_path])
    run(app, "export", token=draft["token"], key=key["key"])
    out = tmp_path / "photo-atlas"
    assert app.native.opened == [out]
    manifest = (out / publisher.STAMP).read_bytes()
    assert manifest == app.preview["stamp"]
    assert json.loads((out / "photos.json").read_text())["photos"] == draft["photos"]
    studio.save_privacy(app.root, 1, [dict(lat=37.72, lon=-119.67, radius_m=10000)])
    with pytest.raises(ValueError, match="changed"):
        app.work("export", dict(token=draft["token"], key=key["key"]))
    assert (out / publisher.STAMP).read_bytes() == manifest
    assert run(app, "preview", routes=True)["photos"] == []
    assert not list(out.rglob("*.pmtiles"))


def test_native_window_menu_and_shutdown(tmp_path, monkeypatch):
    fake = Mock()
    monkeypatch.setitem(sys.modules, "webview.dom", SimpleNamespace(_dnd_state={"paths": [], "num_listeners": 0}))
    menu = SimpleNamespace(Menu=lambda label, actions: actions, MenuAction=lambda label, fn: fn)
    monkeypatch.setitem(sys.modules, "webview", fake)
    monkeypatch.setitem(sys.modules, "webview.menu", menu)
    if sys.platform == "darwin":
        foundation = Mock()
        foundation.NSBundle.mainBundle.return_value.infoDictionary.return_value = {}
        monkeypatch.setitem(sys.modules, "Foundation", foundation)

    def show(**kwargs):
        title, url = fake.create_window.call_args.args
        assert title == "Photo Atlas" and kwargs["private_mode"] and Path(kwargs["icon"]).exists()
        kwargs["menu"][0][0]()
        fake.create_window.return_value.run_js.assert_called_once()
        with urlopen(url + "catalog", timeout=4) as r:
            assert json.load(r)["desktop"]["offline"]
        with pytest.raises(HTTPError) as exc:
            urlopen(
                Request(url + "desktop", data=b"{}", headers={"Content-Type": "application/json"}),
                timeout=3,
            )
        assert exc.value.code == 403

    fake.start.side_effect = show
    desktop.launch(tmp_path, offline=True, explicit=True)
    fake.start.assert_called_once()
    with pytest.raises(OSError):
        urlopen(fake.create_window.call_args.args[1], timeout=2)


@contextmanager
def serve(app):
    httpd, url = server.make_server(app.root, studio=app)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield url
    finally:
        httpd.shutdown()
        t.join()
        httpd.server_close()


def test_desktop_viewer(app, tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    demo.generate(tmp_path / "photos")
    app.native.choices.update(folder=[tmp_path / "photos"], destination=[tmp_path])
    app.offline = True
    app.enabled = False
    app.refresh()
    monkeypatch.setattr(trips, "cards", lambda: [])
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    with serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 850})
            q = page.locator
            page.set_default_timeout(20_000)
            errors, external = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))

            def only_local(route):
                if route.request.url.startswith(url):
                    route.continue_()
                else:
                    external.append(route.request.url)
                    route.abort()

            page.route("**/*", only_local)
            page.goto(url)
            expect(q("#empty h1")).to_have_text("Drop your trip folder here")
            expect(q("#panel")).to_be_hidden()
            expect(q("#first-trip")).to_be_visible()
            q("#settings-open").click()
            expect(q("#storage")).to_be_visible()
            q('[data-tab="privacy"]').click()
            q("#zone-lat").fill("42")
            q("#zone-lon").fill("-83")
            q("#add-zone").click()
            expect(q("#zones button")).to_have_count(2)
            q("#zones button").last.click()
            q('[data-tab="extras"]').click()
            expect(q("#extras")).to_be_visible()
            q('[data-tab="tools"]').click()
            expect(q("#tools")).to_be_visible()
            q('[data-tab="health"]').click()
            q("#check").click()
            expect(q("#check-report")).to_contain_text("Python", timeout=45000)
            q("#save-settings").click()
            expect(q("#notice")).to_contain_text("Settings saved")
            expect(q("#empty")).to_be_visible()
            q("#first-trip").click()
            expect(q("#sources button")).to_have_count(1)
            expect(q("#proposals input")).to_have_count(2, timeout=30000)
            page.get_by_text("Merge with previous", exact=True).click()
            q("#proposals input").fill("My valley")
            q("#begin-import").click()
            film = q("#strip button")
            q("#check-spots").click(timeout=45000)
            expect(q("#checked")).to_have_text("0 of 13 checked", timeout=45000)
            expect(q("#clock-banners")).to_contain_text("Fixed.")
            q("#clock-banners").get_by_text("See why").click()
            expect(q("#evidence > div")).to_have_count(5)
            q("#done-panel").click()
            q("#clock-banners").get_by_text("Undo").click()
            expect(q("#clock-banners")).to_contain_text("removed")
            expect(q("#right-pin")).to_be_disabled()
            q("#done-check").click()
            expect(film).to_have_count(23, timeout=45000)
            q("#options").click()
            q("#show-grid").click()
            expect(q("#grid button")).to_have_count(23)
            assert q("#grid button").evaluate_all("""buttons => {
                const first = buttons[0].getBoundingClientRect();
                return buttons.some(b=>b.getBoundingClientRect().top>first.top) &&
                  buttons.every(b => {
                    const r = b.getBoundingClientRect();
                    return r.top === first.top || r.top >= first.bottom-1;
                  });
            }""")
            q("#grid button").nth(1).dblclick()
            expect(q("#light")).to_be_visible()
            q("#zoom-more").click()
            expect(q("#zoom-fit")).to_have_text("150%")
            q("#zoom-less").click()
            q("#exit-light").click()
            q("#show-map").click()
            q("#clock-open").click()
            q("#manual-clock summary").click()
            q("#approve").click()
            expect(q("#revoke")).to_be_visible()
            q("#done-panel").click()
            q("#queue-open").click()
            expect(film).to_have_count(13)
            for _ in range(3):
                expect(q("#right-pin")).to_be_disabled()
                page.keyboard.press("s")
            expect(q("#filename")).to_have_text("Camera-1a.jpg")
            page.keyboard.press("s")
            expect(q("#filename")).to_have_text("Camera-1b.jpg")
            page.keyboard.press("Enter")
            expect(film).to_have_count(12)
            page.keyboard.press("m")
            expect(q("#position")).to_be_visible()
            expect(q("#pin-actions")).to_be_hidden()
            q("#latitude").fill("37.71791")
            q("#longitude").fill("-119.66511")
            expect(q("#pins button")).to_have_attribute("aria-label", "Show 1 at 37.7179, -119.6651")
            q("#cancel").click()
            expect(q("#pin-actions")).to_be_visible()
            q("#options").click()
            q("#all-trips").click()
            q("#search-open").click()
            q("#find").fill("Phone-")
            q("#find-form button").click()
            expect(film).to_have_count(10)
            q("#reset").click()
            q("#public").click()
            expect(q("#marked")).to_have_text("1")
            q("#public-open").click()
            expect(film).to_have_count(1)
            q("#save-open").click()
            q("#publish-open").click()
            expect(q("#pick-grid [aria-pressed=true]")).to_have_count(1)
            q("#next-share").click()
            q("#skip-home").click()
            expect(q("#public-grid img")).to_have_count(1)
            expect(q("#risks")).to_contain_text("No privacy zones")
            q("#include-routes").check()
            expect(q("#write-export")).to_be_enabled()
            q("#include-routes").uncheck()
            expect(q("#write-export")).to_be_enabled()
            q("#write-export").click()
            expect(q("#notice")).to_contain_text("1 saved for your website", timeout=30000)
            assert app.native.opened == [tmp_path / "photo-atlas"]
            q("#organize").click()
            q("#rename-value").fill("Updated")
            q("#rename").click()
            expect(q("#trip-list")).to_contain_text("Updated")
            page.emulate_media(color_scheme="dark")
            page.set_viewport_size({"width": 390, "height": 844})
            page.reload()
            expect(film).to_have_count(23)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert not errors and not external
        finally:
            browser.close()


def test_interrupted_reload_retries_first_catalog_without_losing_items(app):
    from playwright.sync_api import expect, sync_playwright

    data = scan(app)
    run(app, "import", groups=[dict(start=0, name="Reload")], scan=data["scan"])
    app.welcome = False
    app.offline = True
    with serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport=dict(width=1280, height=850))
            page.goto(url)
            film = page.locator("#strip button")
            expect(film).to_have_count(23, timeout=20_000)
            page.locator("#options").click()
            page.locator("#scope").select_option("Unknown")
            expect(film).to_have_count(3)
            page.set_viewport_size(dict(width=390, height=844))
            page.route(url + "catalog", lambda r: r.abort("connectionreset"), times=1)
            page.reload()
            expect(film).to_have_count(23, timeout=20_000)
            expect(page.locator("#scope")).to_have_value("all")
        finally:
            browser.close()


def test_keep_privacy_comments_when_only_changing_offline(app):
    path = app.root / "publish.toml"
    path.write_text("# family exclusions\ngrid_km=1\n", encoding="utf8")
    app.call(dict(action="settings", grid=1, zones=[], enabled=False, offline=True))
    assert "family exclusions" in path.read_text("utf8")


def test_library_handles_and_track_actions(app, tmp_path):
    run(app, "demo")
    root = app.root
    first = library.review(root)
    assert first["tracks"]
    track = root.parent / "valley.gpx"
    (handle,) = app.handles("gpx", [track])
    run(app, "tracks", trip="Demo trip", clear=True)
    assert len(library.review(root)["tracks"]) == len(first["tracks"]) - 1
    run(app, "tracks", trip="Demo trip", keys=[handle["key"]], offset="-07:00")
    assert len(library.review(root)["tracks"]) == len(first["tracks"])
    state = library.review(root)
    library.review(
        root,
        dict(action="locate", id=state["items"][0]["id"], lat=42, lon=-83, revision=state["revision"]),
    )
    assert "1 sidecars" in run(app, "xmp")
    assert len(list((root / "xmp").rglob("*.xmp"))) == 1
    app.call(dict(action="home"))
    assert app.root == app.home and not library.catalog(app.root)
    with pytest.raises(ValueError):
        app.paths("gpx", [handle["key"]])


def test_desktop_optional_flows(app, tmp_path, monkeypatch):
    """Drive native selection, optional packs and Photos without real services."""
    from playwright.sync_api import expect, sync_playwright

    folder = tmp_path / "volume" / "DCIM"
    demo.generate(folder)
    pack = tmp_path / "Valley.pmtiles"
    pack.write_bytes(demo.map_bytes())
    target = tmp_path / "chosen"
    target.mkdir()
    app.native.choices.update(library=[target], pack=[pack])
    monkeypatch.setattr(trips, "cards", lambda: [folder])
    old_info = app.info
    monkeypatch.setattr(studio, "photos_access", lambda: True)
    monkeypatch.setattr(app, "info", lambda: dict(old_info(), mac=True))
    iphone = SimpleNamespace(
        uuid="abc",
        path=str(folder / "Phone-1a.jpg"),
        original_filename="Phone-1a.jpg",
        date=datetime(2026, 6, 18),
        location=(37.7, -119.6),
    )
    db = SimpleNamespace(albums=["Summer"], photos=lambda **kw: [iphone])
    monkeypatch.setattr(trips, "photos_db", lambda: db)
    monkeypatch.setattr(packs, "regions", lambda: {"valley": (pack.stat().st_size, "fake")})

    def get_map(url):
        file = pack.open("rb")
        file.headers = {}
        file.status = 200
        return file

    monkeypatch.setattr(packs, "fetch", get_map)

    def fake_install(cuda):
        monkeypatch.setattr(model, "available", lambda: True)

    monkeypatch.setattr(model, "available", lambda: False)
    monkeypatch.setattr(studio, "install_ai", fake_install)

    def download(root, progress):
        for i in range(200):
            progress("Downloading", i, 200)
            time.sleep(0.03)

    monkeypatch.setattr(model, "download", download)
    app.enabled = False
    app.refresh()
    with serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            page.set_default_timeout(20000)
            q = page.locator
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(
                "https://tiles.openfreemap.org/**",
                lambda r: r.fulfill(json={"version": 8, "sources": {}, "layers": []}),
            )
            page.goto(url)
            q("#settings-open").click()
            with page.expect_navigation(wait_until="domcontentloaded"):
                q("#pick-library").click()
            q("#settings-open").click()
            expect(q("#current-path")).to_contain_text("chosen")
            q('[data-tab="extras"]').click()
            q("#get-regions").click()
            expect(q("#regions")).to_contain_text("MB")
            q("#download-region").click()
            expect(q("#pack-list")).to_contain_text("valley")
            with page.expect_response(lambda r: r.url == url + "catalog" and r.status == 200):
                q("#pick-map").click()
            expect(q("#task")).to_be_hidden()
            q("#download-ai").click()
            expect(q("#task-label")).to_contain_text("Downloading")
            q("#pause-task").click()
            expect(q("#pause-task")).to_have_text("Resume")
            q("#pause-task").click()
            expect(q("#pause-task")).to_have_text("Pause")
            q("#stop-task").click()
            expect(q("#panel-error")).to_contain_text("Cancelled")
            q("#save-settings").click()
            expect(q("#notice")).to_contain_text("Settings saved")
            q("#first-trip").click()
            q("#devices button").click()
            q("#import-more summary").click()
            expect(q("#copy-source")).to_be_checked()
            expect(q("#proposals input")).to_have_count(2, timeout=30000)
            page.get_by_text("Merge with previous", exact=True).click()
            expect(q("#apple")).to_be_checked()
            q("#apple").uncheck()
            expect(q("#apple-options")).to_be_hidden()
            q("#apple").check()
            expect(q("#apple-from")).to_have_value("2026-06-18")
            q("#albums").click()
            q("#album").select_option("Summer")
            q("#begin-import").click()
            q("#check-spots").click(timeout=45000)
            expect(q("#done-check")).to_be_visible(timeout=45000)
            q("#done-check").click()
            expect(q("#strip button")).to_have_count(24, timeout=45000)
            q("#settings-open").click()
            q('[data-tab="privacy"]').click()
            q("#zone-map canvas").click()
            q("#add-zone").click()
            expect(q("#zones button")).to_have_count(2)
            q("#save-settings").click()
            expect(q("#notice")).to_contain_text("Settings saved")
            assert len(studio.privacy(target)[1]) == 1
            assert not errors
        finally:
            browser.close()
