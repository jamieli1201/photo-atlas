"""Automatic desktop trips. All media and routes are generated locally."""
from contextlib import closing
from datetime import timedelta
import json

from PIL import Image
import pytest

from photo_atlas import demo, gpx, library, publisher, recovery, saving, studio, trips, writer
from test_clock import FAST, STOPS, frame, spread
from test_desktop import serve
from test_explorer import track
from test_saving import add, desktop, hashes, needs_writer


def point(t, lat, lon):
    return dict(frame(t, "Phone"), lat=lat, lon=lon)


def guess(points, t):
    photo = dict(lat=None, lon=None, confidence="Unknown")
    recovery.Track(points, automatic=True).estimate(photo, recovery.seconds(frame(t)))
    return photo


def write(folder, name, t, position=None, camera="Sony"):
    folder.mkdir(exist_ok=True, parents=True)
    tags = Image.Exif()
    if position:
        lat, lon = position
        tags[34853] = {1: "N", 2: demo.degrees(lat), 3: "W", 4: demo.degrees(-lon)}
        tags[272] = "iPhone"
    elif camera:
        tags[272] = camera
    if t is not None:
        tags[34665] = {36867: (demo.START + timedelta(seconds=t)).strftime("%Y:%m:%d %H:%M:%S")}
    Image.new("RGB", (64, 48), (len(name), 90, 80)).save(folder / name, exif=tags)


@pytest.mark.parametrize("gap", [300, 1800, 7200, 3 * 86400])
def test_proportional_with_no_cutoff(gap):
    for f in (.25, .5, .75):
        p = guess([point(gap, 42, -83), point(0, 41, -85)], gap * f)
        assert (p["lat"], p["lon"]) == (41 + f, -85 + 2*f)
        assert p["radius"] > 0 and p["confidence"] == "Low"


@pytest.mark.parametrize("side", [-1, 1])
def test_edge_inclusive_and_no_timestamp_chaining(side):
    pts = [point(0, 41, -85), point(3600, 42, -84)]
    edge = pts[0] if side < 0 else pts[-1]
    for dt in (0, 3600, 5400, 5401, 7200):
        p = guess(pts, (0 if side < 0 else 3600) + side * dt)
        if dt <= 5400:
            assert (p["lat"], p["lon"]) == (edge["lat"], edge["lon"])
            assert p["radius"] > 0
        else:
            assert p["lat"] is None and p["lon"] is None and p["reason"] == recovery.UNPLACED


def confirm_right(root):
    """Exercise the same explicit zero correction as the desktop button."""
    state = library.review(root)
    pending = [g for g in state["groups"] if g["needs_clock"]]
    assert pending
    for group in pending:
        photos = [p for p in state["items"] if p.get("clock_pending") and p["camera"] == group["camera"]]
        assert photos and all(p["lat"] is None and p["lon"] is None for p in photos)
        state = library.review(root, dict(action="approve", seconds=0, trip=group["trip"],
                                          camera=group["camera"], revision=state["revision"]))
    return state


def test_midnight_single_reference_missing_camera_and_missing_time(tmp_path):
    root, src = tmp_path / "atlas", tmp_path / "trip"
    late = 14*3600 + 45*60  # 23:45
    write(src, "phone.jpg", late, (42, -83))
    write(src, "half-past.jpg", late+2700)
    write(src, "no-model.jpg", late+5400, camera=None)
    write(src, "late.jpg", late+5401)
    write(src, "undated.jpg", None)
    library.import_files(root, library.scan(src, root), trip="Valley")
    library.check_import(root, ["Valley"])
    state = library.review(root)
    assert state["groups"][0]["approved"] is None
    state = confirm_right(root)
    rows = {p["name"]:p for p in state["items"]}
    assert rows["half-past.jpg"]["taken"].endswith("19T00:30:00")
    for name in ("no-model.jpg", "half-past.jpg"):
        p = rows[name]
        assert (p["lat"], p["lon"]) == (42, -83) and p["radius"] > 0
    assert rows["late.jpg"]["reason"] == recovery.UNPLACED
    assert rows["undated.jpg"]["reason"] == "No capture time"
    assert rows["phone.jpg"]["confidence"] == "Verified"


def test_spike_conflict_sustained_speed_and_dateline():
    spike = [point(0, 42, -83), point(60, 1, 2), point(120, 42, -82.999)]
    assert guess(spike, 60)["lon"] == pytest.approx(-82.9995)
    assert spike[1]["lat"] == 1
    fast = [point(0, 0, 0), point(60, 0, 1), point(120, 0, 2)]
    p = guess(fast, 90)
    assert p["lon"] == 1.5 and p["confidence"] == "Low" and p["radius"] > 100_000
    conflict = guess([point(0, 1, 2), point(0, 3, 4)], 0)
    assert conflict["lat"] is not None and conflict["confidence"] == "Low"
    assert abs(guess([point(0, 0, 179), point(7200, 0, -179)], 3600)["lon"]) == 180


def test_automatic_does_not_choose_between_rivals_or_misread_midpoints():
    camera, phone = spread()
    _, repeat = spread(stops=[t + 43200 for t in STOPS])
    assert recovery.detect(camera, phone + repeat, automatic=True) is None
    _, other = spread(stops=[0, 4150, 6580, 9900, 13630, 18300])
    assert recovery.detect(camera, other, automatic=True) is None
    assert recovery.detect([frame(900), frame(2700)], [frame(0), frame(1800)], automatic=True) is None
    assert recovery.detect([frame(3600)], [frame(0)], automatic=True) is None
    short = recovery.detect(*spread(stops=[0, 2723]), automatic=True)
    assert short["method"] == "sessions" and abs(short["proposal"] - FAST) <= 120


@pytest.mark.parametrize("n", [2, 3])
def test_short_outing_automatic_fix_manual_and_durable_undo(tmp_path, n):
    root, src = tmp_path / "atlas", tmp_path / "trip"
    for i, t in enumerate((0, 2437, 6014)[:n]):
        write(src, f"p{i}.jpg", t, (42+i/100, -83))
        write(src, f"c{i}.jpg", t+FAST)
    library.import_files(root, library.scan(src, root), trip="My trip")
    library.check_import(root, ["My trip"])
    state = library.review(root)
    group, = state["groups"]
    assert group["automatic"] and group["approved"] == FAST and not group["clear"]
    assert all(p["lat"] is not None for p in state["items"])
    assert all(p["taken"] != p["recorded"] for p in state["items"] if p["camera"] == "Sony")
    key = dict(trip=group["trip"], camera=group["camera"])
    library.review(root, dict(action="revoke", revision=state["revision"], **key))
    library.check_import(root, ["My trip"])
    state = library.review(root)
    assert state["groups"][0]["declined"]
    assert all(p["taken"] == p["recorded"] for p in state["items"])
    library.review(root, dict(action="approve", seconds=11, revision=state["revision"], **key))
    library.check_import(root, None)
    assert library.review(root)["groups"][0]["approved"] == 11


def test_sparse_gpx_and_recorded_route_priority(tmp_path):
    root, src = tmp_path / "atlas", tmp_path / "trip"
    write(src, "camera.jpg", 3600)
    library.import_files(root, library.scan(src, root), trip="Day")
    library.check_import(root, ["Day"])
    def shot():
        return next(p for p in library.review(root)["items"] if p["name"] == "camera.jpg")
    assert shot()["lat"] is None
    path = tmp_path / "walk.gpx"
    path.write_bytes(track([(40, -86, "2026-06-18T13:00:00Z"), (42, -84, "2026-06-18T15:00:00Z")]))
    gpx.ingest(root, [path], offset="-04:00")
    assert shot()["lat"] is None
    confirm_right(root)
    p = shot()
    assert (p["lat"], p["lon"]) == (41, -85) and p["confidence"] == "Low"
    assert not any(line["source"] == "GPX" for line in library.review(root)["lines"])
    write(src, "phone.jpg", 3600, (44, -87))
    library.import_files(root, library.scan(src, root), trip="Day")
    path.write_bytes(track([(41, -83.002, "2026-06-18T13:59:00Z"), (41, -83, "2026-06-18T14:01:00Z")]))
    gpx.ingest(root, [path], offset="-04:00")
    p = shot()
    assert p["gpx"] and p["lon"] == pytest.approx(-83.001)
    state = library.review(root)
    updated = library.review(root, dict(action="locate", id=p["id"], lat=2, lon=3, revision=state["revision"]))
    assert next(x for x in updated["items"] if x["id"] == p["id"])["lat"] == 2


def test_website_blurs_low_guess_and_respects_home(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "originals"
    write(src, "a.jpg", 0, (41, -85))
    write(src, "b.jpg", 7200, (42, -84))
    write(src, "camera.jpg", 3600)
    with closing(desktop(tmp_path)) as app:
        add(app, src)
        state = confirm_right(app.root)
        p = next(x for x in state["items"] if x["name"] == "camera.jpg")
        assert p["confidence"] == "Low" and p["lat"] == 41.5
        library.select_public(app.root, [p["id"]], state["revision"])
        out = tmp_path / "site"
        publisher.export(app.root, out)
        pin, = json.loads((out / "photos.json").read_text())["photos"]
        assert 0 < recovery.distance(p, pin) < 1000
        assert not {"confidence", "radius", "reason", "automatic_locations"} & pin.keys()
        studio.save_privacy(app.root, 1, [dict(lat=p["lat"], lon=p["lon"], radius_m=100)])
        publisher.export(app.root, out)
        assert not json.loads((out / "photos.json").read_text())["photos"]


@needs_writer
def test_drop_to_copy_three_clicks_without_review(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(studio, "photos_access", lambda: False)
    monkeypatch.setattr(trips, "cards", lambda: [])
    src = tmp_path / "originals"
    write(src, "start.jpg", 0, (41, -85))
    write(src, "end.jpg", 7200, (42, -84))
    write(src, "camera.jpg", 3600)
    write(src, "outside.jpg", 7200 + 5401)
    initial = hashes(src)
    with closing(desktop(tmp_path)) as app, serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            errors, clicks = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.expose_function("recordClick", lambda name: clicks.append(name))
            page.add_init_script("""document.addEventListener('click', e => {
              if (e.isTrusted) window.recordClick(e.target.closest('button')?.id);
            },true);""")
            page.set_default_timeout(45_000)
            page.goto(url)
            q = page.locator
            expect(q("#first-trip")).to_be_visible()
            app.native.dropped = lambda: [src]
            page.dispatch_event("body", "drop", {"bubbles": True})
            expect(q("#clock-right")).to_be_visible(timeout=45000)
            expect(q("#panel-title")).to_contain_text("couldn't tell if your Sony's clock was right")
            expect(q("#clock-prompt")).to_contain_text("taken at the same moment")
            expect(q("#clock-skip")).to_be_visible()
            expect(q("#clock-phones button")).to_have_count(2)
            expect(q("#clock-shots button")).to_have_count(2)
            q("#clock-right").click()
            expect(q("#panel")).to_be_hidden()
            expect(q("#trip-summary")).to_contain_text("3 photos placed")
            expect(q("#trip-summary")).to_contain_text("1 couldn't be placed")
            expect(q("#strip button")).to_have_count(4)
            expect(q("#queue-tip")).to_be_hidden()
            q("#export-copy").click()
            expect(q("#last-undo")).to_be_visible(timeout=120000)
            assert clicks == ["clock-right", "export-copy"]
            assert not errors and not app.root.exists()
            assert hashes(src) == initial
            dest = saving.sibling(src)
            tags = writer.inspect(dest / "camera.jpg")
            assert tags["Composite:GPSLatitude"] == 41.5
            assert tags["Composite:GPSLongitude"] == -84.5
            assert tags["GPS:GPSHPositioningError"] > 1000
            assert all((dest / name).read_bytes() == (src / name).read_bytes()
                       for name in ("start.jpg", "end.jpg", "outside.jpg"))
        finally:
            browser.close()


def test_reachable_visual_match_wins_and_earlier_zone_still_protects(tmp_path, monkeypatch):
    from photo_atlas import visual

    root, src = tmp_path / "atlas", tmp_path / "trip"
    write(src, "p1.jpg", 0, (41, -85))
    write(src, "p2.jpg", 7200, (42, -84))
    write(src, "camera.jpg", 3600)
    library.import_files(root, library.scan(src, root), trip="Valley")
    library.check_import(root, ["Valley"])
    match = dict(id=101, strong=True, dismissed=False, name="Building", lat=41.6, lon=-84.5,
                 scene="building", inliers=80, ratio=.9, area=.4, similarity=.95)

    def attach(db, groups, fixes, revision):
        for rows in groups.values():
            for p in rows:
                if p["name"] == "camera.jpg":
                    p["visual"] = [match.copy()]

    monkeypatch.setattr(visual, "attach", attach)
    blocked = next(p for p in library.review(root)["items"] if p["name"] == "camera.jpg")
    assert blocked["visual"] and blocked["clock_pending"] and blocked["lat"] is None
    state = confirm_right(root)
    shot = next(p for p in state["items"] if p["name"] == "camera.jpg")
    assert shot["lat"] == 41.6 and shot["visual_only"]
    library.select_public(root, [shot["id"]], state["revision"])
    out = tmp_path / "site"
    publisher.export(root, out)
    pin, = json.loads((out / "photos.json").read_text())["photos"]
    assert recovery.distance(pin, match) < 1000
    studio.save_privacy(root, 1, [dict(lat=41.5, lon=-84.5, radius_m=100)])
    publisher.export(root, out)
    assert not json.loads((out / "photos.json").read_text())["photos"]
    match.update(lat=0, lon=0)
    shot = next(p for p in library.review(root)["items"] if p["name"] == "camera.jpg")
    assert (shot["lat"], shot["lon"]) == (41.5, -84.5) and shot["conflict"]


def test_multiple_dates_unplaced_filter_and_scope_round_trip(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(studio, "photos_access", lambda: False)
    monkeypatch.setattr(trips, "cards", lambda: [])
    src = tmp_path / "photos"
    write(src, "p1.jpg", 0, (41, -85))
    write(src, "p2.jpg", 4*86400, (42, -84))
    write(src, "middle.jpg", 2*86400)
    write(src, "outside.jpg", 4*86400 + 7200)
    with closing(desktop(tmp_path)) as app, serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport=dict(width=390, height=844))
            page.set_default_timeout(45000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            q = page.locator
            expect(q("#first-trip")).to_be_visible()
            app.native.choices["folder"] = [src]
            q("#first-trip").click()
            expect(q("#proposals input")).to_have_count(3, timeout=45000)
            expect(q("#separate-trips")).not_to_be_checked()
            q("#separate-trips").check()
            expect(q("#proposals input").last).to_be_enabled()
            q("#separate-trips").uncheck()
            q("#begin-import").click()
            q("#clock-right").click()
            q("#check-spots").click()
            expect(q("#checked")).to_have_text("0 of 2 checked")
            expect(q("#filename")).to_have_text("outside.jpg")
            expect(q("#clock-banners")).to_contain_text(recovery.UNPLACED, timeout=45000)
            assert len(app.recent) == 1
            rows = {p["name"]: p for p in library.review(app.root)["items"]}
            assert rows["middle.jpg"]["lat"] == 41.5
            q("#clock-banners").get_by_text("Show unplaced photos").click()
            expect(q("#filename")).to_have_text("outside.jpg")
            expect(q("#right-pin")).to_be_disabled()
            q("#clock-banners").get_by_text("Show all pins").click()
            expect(q("#strip button")).to_have_count(2)
            q("#skip").click()
            expect(q("#filename")).to_have_text("middle.jpg")
            expect(q("#right-pin")).to_be_enabled()
            if app.info()["canWrite"]:
                q("#save-open").click()
                expect(q("#save-scope")).to_have_value("all")
                expect(q("#save-summary")).to_contain_text("1 file to update")
                q("#save-scope").select_option("likely")
                expect(q("#save-summary")).to_contain_text("No files need changes")
                q("#save-scope").select_option("all")
                expect(q("#save-summary")).to_contain_text("1 file to update")
            page.reload()
            expect(q("#strip button")).to_have_count(4, timeout=45000)
            assert not errors
        finally:
            browser.close()


def test_cli_automatic_trip_confirming_an_edge_does_not_extend_it(tmp_path):
    from photo_atlas.__main__ import main

    root, src = tmp_path / "atlas", tmp_path / "trip"
    write(src, "original.jpg", 0, (42, -83))
    write(src, "edge.jpg", -3600)
    write(src, "earlier.jpg", -7200)
    main(["--library", str(root), "import", str(src), "--auto"])
    state = confirm_right(root)
    a, b, c = state["items"]
    assert a["lat"] is None and b["lat"] == c["lat"] == 42
    result = library.review(root, dict(action="confirm", id=b["id"], revision=state["revision"]))
    assert result["items"][1]["manual"]
    assert result["items"][0]["reason"] == recovery.UNPLACED
    assert result["items"][0]["lat"] is None


@pytest.mark.parametrize("shift", [-43200, -19800, 0, 1800, 50400])
def test_last_resort_half_hour_grid_and_bounds(shift):
    camera, phone = spread(shift)
    result = recovery._zone_sweep(recovery.sessions(camera), [recovery.sessions(phone, reference=True)])
    assert result["proposal"] == shift and result["matches"] == 6


def test_skipped_clock_isolated_from_other_camera_files_and_website(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "originals"
    write(src, "phone.jpg", 0, (41, -85))
    write(src, "second.jpg", 600, (41.01, -85))
    write(src, "sony.jpg", 180)
    write(src, "sony2.jpg", 215)
    write(src, "canon.jpg", 300, camera="Canon")
    with closing(desktop(tmp_path)) as app:
        state = add(app, src)
        assert len(state["groups"]) == 2 and all(g["needs_clock"] for g in state["groups"])
        for group in state["groups"]:
            state = library.review(app.root, dict(action="approve" if group["camera"] == "Canon" else "revoke",
                                   seconds=0, camera=group["camera"], trip=group["trip"], revision=state["revision"]))
        library.check_import(app.root, None)
        state = library.review(app.root)
        sony = [p for p in state["items"] if p["camera"] == "Sony"]
        assert len(sony) == 2 and all(p["lat"] is None and p["lon"] is None for p in sony)
        assert next(g for g in state["groups"] if g["camera"] == "Sony")["declined"]
        entry, = saving.plan(app.root, app.sources, estimates=True)["entries"]
        assert entry["path"].endswith("canon.jpg") and entry["position"]
        library.select_public(app.root, [sony[0]["id"]], state["revision"])
        out = tmp_path / "website"
        publisher.export(app.root, out)
        pin, = json.loads((out / "photos.json").read_text())["photos"]
        assert pin["lat"] is None and pin["lon"] is None
        state = library.review(app.root)
        fixed = library.review(app.root, dict(action="locate", id=sony[0]["id"], lat=41, lon=-86,
                                              revision=state["revision"]))
        by_id = {p["id"]: p for p in fixed["items"]}
        assert by_id[sony[0]["id"]]["lon"] == -86 and by_id[sony[1]["id"]]["lat"] is None


@needs_writer
def test_drop_detected_clock_single_export_click(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(studio, "photos_access", lambda: False)
    monkeypatch.setattr(trips, "cards", lambda: [])
    src = tmp_path / "Trip"
    demo.generate(src)
    initial = hashes(src)
    with closing(desktop(tmp_path)) as app, serve(app) as url, sync_playwright() as pw:
        app.native.dropped = lambda: [src]
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            errors, clicks = [], []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.expose_function("trackClick", lambda name: clicks.append(name))
            page.add_init_script("""document.addEventListener("click", e=>{
                if(e.isTrusted) window.trackClick(e.target.closest("button")?.id);
            },true)""")
            page.goto(url)
            q = page.locator
            expect(q("#first-trip")).to_be_visible()
            page.dispatch_event("body", "drop", {"bubbles": True})
            expect(q("#trip-summary")).to_contain_text("20 photos placed", timeout=45000)
            expect(q("#trip-summary")).to_contain_text("3 h ahead, fixed")
            expect(q("#panel")).to_be_hidden()
            expect(q("#map-shell")).to_be_visible()
            expect(q("#strip button")).to_have_count(23)
            q("#export-copy").click()
            expect(q("#last-undo")).to_be_visible(timeout=120000)
            assert clicks == ["export-copy"] and not errors
            copied = hashes(saving.sibling(src))
            assert copied.keys() == initial.keys() and initial == hashes(src)
            assert sum(initial[k] != copied[k] for k in initial) == 10
        finally:
            browser.close()


def test_pending_question_skip_pair_undo_and_original_warning(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "trip"
    write(src, "phone.jpg", 0, (41, -85))
    write(src, "camera.jpg", 3600)
    with closing(desktop(tmp_path)) as app, serve(app) as url, sync_playwright() as pw:
        add(app, src)
        initial = hashes(src)
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport=dict(width=390, height=844))
            page.goto(url)
            q = page.locator
            expect(q("#clock-right")).to_be_visible()
            expect(q("#result")).to_be_hidden()
            page.keyboard.press("Escape")
            expect(q("#clock-skip")).to_be_visible()
            q("#clock-skip").click()
            expect(q("#trip-summary")).to_contain_text("1 couldn't be placed")
            page.reload()
            expect(q("#result")).to_be_visible()
            expect(q("#panel")).to_be_hidden()
            q("#trip-summary").get_by_text("Check Sony clock").click()
            q("#clock-shots button").click()
            q("#clock-phones button").click()
            expect(q("#revoke")).to_be_visible()
            q("#done-panel").click()
            expect(q("#trip-summary")).to_contain_text("2 photos placed")
            if app.info()["canWrite"]:
                q("#update-folder").click()
                expect(q("#file-warning")).to_contain_text("This edits 1 file")
                q("#cancel-files").click()
            q("#trip-summary").get_by_text("Undo").click()
            expect(q("#trip-summary")).to_contain_text("1 couldn't be placed")
            assert hashes(src) == initial
        finally:
            browser.close()
