"""End-to-end desktop tests with generated originals and temporary libraries."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from photo_atlas import library, recovery, studio
from test_desktop import app, run, scan, serve


@pytest.mark.parametrize("seed", [7, 11, 23])
def test_natural_yosemite_day(tmp_path, monkeypatch, seed):
    fixture = Path(__file__).with_name("fixtures") / "natural_trip.py"
    source, root = tmp_path / "day", tmp_path / "atlas"
    subprocess.run([sys.executable, str(fixture), str(source), str(seed)], check=True)
    monkeypatch.setattr("photo_atlas.metadata.shutil.which", lambda *_: None)
    originals = {}
    for folder in ("iPhone", "Sony a7R VI"):
        files = list(library.scan(source / folder, root))
        originals.update((p, sha256(p.read_bytes()).digest()) for p in files)
        library.import_files(root, files, trip="Yosemite")
    library.analyze(root)
    before = library.review(root)
    assert len(before["items"]) == len(originals)
    group, = before["groups"]
    assert group["method"] == "sessions" and group["matches"] >= 3
    assert abs(group["proposal"] - 10842) <= 120
    assert group["approved"] is None  # CLI still waits for review.
    assert library.check_import(root, ["Yosemite"]) == [group["trip"]]
    current = library.review(root)
    fixed, = current["groups"]
    assert fixed["automatic"] and fixed["approved"] == group["proposal"]
    assert fixed["timing_margin"] > 0
    sony = [p for p in current["items"] if p["camera"] == group["camera"]]
    assert sum(p["lat"] is not None for p in sony) > len(sony) / 2
    sunrise = [p for p in sony if p["taken"].startswith("2026-06-15")]
    assert len(sunrise) == 4 and all(p["confidence"] == "Unknown" for p in sunrise)
    # Evaluate against the independent stop coordinates, not just a pin count.
    with (source / "answer-key.csv").open(encoding="utf8") as stream:
        key = {row["sony_file"]: row for row in csv.DictReader(stream)}
    errors = []
    for p in sony:
        row = key[p["name"]]
        if not row["true_lat"]:
            assert p["reason"] == recovery.UNPLACED and p["lat"] is None
            continue
        assert p["lat"] is not None and p["radius"] > 0
        truth = dict(lat=float(row["true_lat"]), lon=float(row["true_lon"]))
        errors.append(recovery.distance(p, truth))
    assert len(errors) == len(key) - len(sunrise)
    assert sorted(errors)[int(.9 * len(errors))] < 80
    assert max(errors) < 300
    assert all(sha256(p.read_bytes()).digest() == digest for p, digest in originals.items())


def test_import_undo_rescan_and_manual_choice(app, monkeypatch):
    assert not app.enabled and not app.offline and not app.info()["zones"]
    monkeypatch.setattr(studio, "photos_access", lambda: True)
    data = scan(app)
    assert data["photosAccess"]
    groups = [dict(start=0, name="Valley")]
    run(app, "import", groups=groups, scan=data["scan"])
    first = library.review(app.root)
    camera, = first["groups"]
    assert camera["automatic"] and camera["approved"] == 10806
    assert app.info()["recent"] == [camera["trip"]]
    key = dict(trip=camera["trip"], camera=camera["camera"])
    target = next(p for p in first["items"] if p["confidence"] == "High")
    confirmed = library.review(app.root, dict(action="confirm", id=target["id"], revision=first["revision"]))
    undone = library.review(app.root, dict(action="revoke", revision=confirmed["revision"], **key))
    assert undone["groups"][0]["declined"]
    kept = next(p for p in undone["items"] if p["id"] == target["id"])
    assert kept["confidence"] == "Verified" and kept["lat"] == target["lat"]
    handles = app.call(dict(action="pick", kind="folder"))
    data = run(app, "discover", keys=[h["key"] for h in handles])
    run(app, "import", groups=groups, scan=data["scan"])
    state = library.review(app.root)
    assert state["groups"][0]["approved"] is None
    library.review(app.root, dict(action="approve", seconds=10802, revision=state["revision"], **key))
    library.check_import(app.root, ["Valley"])
    manual, = library.review(app.root)["groups"]
    assert manual["approved"] == 10802 and not manual["automatic"]


def test_share_picks_are_explicit_atomic_and_zone_checked(app):
    run(app, "demo")
    before = library.review(app.root)
    assert not any(p["public"] for p in before["items"])
    favorites = [p["id"] for p in before["items"] if p["rating"] >= 4]
    assert len(favorites) == 3
    run(app, "select-public", ids=favorites, revision=before["revision"])
    with pytest.raises(recovery.StaleReview):
        library.select_public(app.root, favorites[:1], before["revision"])
    now = library.review(app.root)
    for bad in ([], [True], [-1], "1"):
        with pytest.raises(ValueError):
            library.select_public(app.root, bad, now["revision"])
    other = [p for p in now["items"] if not p["public"] and p["has_preview"] and p["kind"] == "photo"]
    root = app.root.parent
    missing = next(root.rglob(other[-1]["name"]))
    missing.rename(missing.with_suffix(".unavailable"))
    with pytest.raises(ValueError, match="unavailable"):
        library.select_public(app.root, [other[0]["id"], other[-1]["id"]], now["revision"])
    assert library.review(app.root)["revision"] == now["revision"]
    draft = run(app, "preview")
    assert len(draft["photos"]) == 3
    zone = dict(lat=37.72, lon=-119.67, radius_m=10000)
    info = app.call(dict(action="share-privacy", previous=[], zones=[zone]))
    assert info["zones"] == [zone]
    with pytest.raises(ValueError, match="changed"):
        app.call(dict(action="share-privacy", previous=[], zones=[]))
    assert run(app, "preview")["photos"] == []
    assert not studio.privacy(app.home)[1]


def test_first_use_sample_to_export_in_ten_clicks(app, tmp_path):
    from playwright.sync_api import expect, sync_playwright

    app.offline = True
    app.refresh()
    app.native.choices["destination"] = [tmp_path]
    errors, clicks = [], []
    with serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 850})
            page.set_default_timeout(30_000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            q = page.locator

            def click(selector):
                clicks.append(selector)
                q(selector).click()

            page.goto(url)
            expect(q("#first-trip")).to_be_visible()
            expect(q("#panel")).to_be_hidden()
            expect(q("#empty h1")).to_have_text("Drop your trip folder here")
            click("#first-demo")
            expect(q("#result")).to_be_visible(timeout=45000)
            click("#check-spots")
            expect(q("#right-pin")).to_be_visible(timeout=45000)
            for _ in range(3):
                expect(q("#right-pin")).to_be_disabled()
                page.keyboard.press("s")
            expect(q("#right-pin")).to_be_enabled()
            expect(q("#steps [aria-current=step]")).to_contain_text("Check")
            expect(q("#clock-banners")).to_contain_text("3 hours 6 seconds ahead. Fixed.")
            expect(q("#checked")).to_have_text("0 of 13 checked")
            assert app.sample and len(library.catalog(app.root)) == 34
            seen = set()
            for n in range(1, 4):
                seen.add(q("#filename").inner_text())
                q("#right-pin").press("Enter")
                expect(q("#checked")).to_have_text(f"{n} of 13 checked")
            state = library.review(app.root)
            assert len(seen) == 3
            assert {p["name"] for p in state["items"] if p["manual"]} == seen
            assert not any(p["public"] for p in state["items"])
            page.set_viewport_size(dict(width=390, height=844))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            click("#sample-website")
            expect(q("#panel-steps [aria-current=step]")).to_contain_text("Save")
            expect(q("#next-share")).to_be_disabled()
            click("#favorites")
            expect(q("#pick-grid [aria-pressed=true]")).to_have_count(3)
            click("#next-share")
            expect(q("#zone-map")).to_be_visible()
            click("#skip-home")
            expect(q("#public-grid img")).to_have_count(3, timeout=45000)
            expect(q("#risks")).to_contain_text("No privacy zones")
            expect(q("#include-routes")).not_to_be_checked()
            draft = json.loads((Path(app.temp.name) / "photos.json").read_text("utf8"))
            click("#write-export")
            expect(q("#notice")).to_contain_text("3 saved for your website", timeout=45000)
            out = tmp_path / "photo-atlas"
            assert app.native.opened == [out]
            exported = json.loads((out / "photos.json").read_text("utf8"))
            assert exported["photos"] == draft["photos"]
            assert len(clicks) + 1 <= 10  # Allow one click to accept the native destination.
            assert not errors
        finally:
            browser.close()


def test_library_default_preserves_existing_and_explicit_roots(tmp_path, monkeypatch):
    from photo_atlas.desktop import initial_library

    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    legacy = tmp_path / ".photo-atlas"
    pictures = tmp_path / "Pictures" / "Photo Atlas"
    assert initial_library() == initial_library(legacy) == pictures
    assert initial_library(legacy, explicit=True) == legacy
    assert initial_library(tmp_path / "Elsewhere") == tmp_path / "Elsewhere"
    library.connect(legacy).close()
    assert initial_library() == legacy


def test_automatic_fixes_only_cover_imported_trips(tmp_path):
    from photo_atlas import demo

    root = tmp_path / "library"
    for label in ["First", "Second"]:
        folder = tmp_path / label
        demo.generate(folder)
        library.import_files(root, library.scan(folder, root), trip=label)
    state = library.review(root)
    assert len(state["groups"]) == 2 and not any(g["approved"] for g in state["groups"])
    library.check_import(root, ["Second"])
    clocks = {g["label"]: g["approved"] for g in library.review(root)["groups"]}
    assert clocks == {"First": None, "Second": 10806}


def test_photos_permission_is_checked_without_requesting(monkeypatch):
    from types import SimpleNamespace

    photo = SimpleNamespace(PHAuthorizationStatusAuthorized=3, PHAuthorizationStatusLimited=4)
    monkeypatch.setitem(sys.modules, "Photos", photo)
    monkeypatch.setattr(sys, "platform", "darwin")
    for value in range(5):
        photo.PHPhotoLibrary = SimpleNamespace(authorizationStatus=lambda: value)
        assert studio.photos_access() is (value in (3, 4))


def test_yosemite_2026_zone_sweep_and_manual_pair(tmp_path, monkeypatch):
    from datetime import datetime
    from statistics import median

    fixture = Path(__file__).with_name("fixtures") / "natural_trip.py"
    source, root = tmp_path / "day", tmp_path / "atlas"
    subprocess.run([sys.executable, str(fixture), str(source), "2026"], check=True)
    monkeypatch.setattr("photo_atlas.metadata.exiftool", lambda: None)
    with (source / "answer-key.csv").open(encoding="utf8") as stream:
        truth = {r["sony_file"]: r for r in csv.DictReader(stream)}

    def check_accuracy(state):
        distances = []
        for photo in state["items"]:
            row = truth.get(photo["name"])
            if not row:
                continue
            if not row["true_lat"]:
                assert photo["lat"] is None
                continue
            assert photo["lat"] is not None
            position = dict(lat=float(row["true_lat"]), lon=float(row["true_lon"]))
            distances.append(recovery.distance(photo, position))
        assert len(distances) == len(truth) - 4 and median(distances) < 100

    library.import_files(root, library.scan(source, root), trip="Yosemite")
    library.check_import(root, ["Yosemite"])
    state = library.review(root)
    group, = state["groups"]
    assert group["automatic"] and group["zone_sweep"] and group["approved"] == 10800
    check_accuracy(state)

    # Reproduce the original detector miss. Nothing may consume raw camera
    # time until the user has answered, including after reopening the trip.
    monkeypatch.setattr(recovery, "_zone_sweep", lambda *_: None)
    root = tmp_path / "unresolved"
    library.import_files(root, library.scan(source, root), trip="Yosemite")
    library.check_import(root, ["Yosemite"])
    state = library.review(root)
    group, = state["groups"]
    assert group["needs_clock"] and group["approved"] is None
    shots = [p for p in state["items"] if p["name"] in truth]
    assert len(shots) == len(truth)
    assert all(p["clock_pending"] and p["lat"] is None and p["lon"] is None for p in shots)
    phones = [p for p in state["items"] if p.get("clock_reference")]
    assert phones and all(p["confidence"] == "Verified" for p in phones)
    # Pick the closest actual moment in the independent answer key.
    candidates = ((p, s) for p in phones for s in shots if truth[s["name"]]["true_lat"])
    phone, shot = min(candidates, key=lambda pair: abs(
        datetime.fromisoformat(pair[0]["taken"]) -
        datetime.fromisoformat(truth[pair[1]["name"]]["true_local_time_PDT"])))
    fixed = library.review(root, dict(action="pair", trip=group["trip"], camera=group["camera"],
                                    phone=phone["id"], shot=shot["id"], revision=state["revision"]))
    assert not fixed["groups"][0]["needs_clock"]
    check_accuracy(library.review(root))
