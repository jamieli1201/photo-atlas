"""Camera-clock tests with synthetic wall times and tiny generated JPEGs."""
from contextlib import closing
from datetime import timedelta
import hashlib
import random

from PIL import Image
import pytest

from photo_atlas import demo, library, recovery

STOPS = (0, 2221, 4964, 8733, 14186, 20917)
FAST = 3 * 3600 + 42


def frame(t, camera="Sony"):
    return {"taken": (demo.START + timedelta(seconds=t)).isoformat(),
            "camera": camera, "name": f"{camera}-{t}.jpg"}


def spread(error=FAST, stops=STOPS):
    phone, camera = [], []
    for i, t in enumerate(stops):
        phone.extend(frame(t + d, "Phone") for d in (0, 365, 715))
        camera.extend(frame(t + d + error) for d in (161 + 6 * i, 553 + (-1)**i * 15))
    return camera, phone


@pytest.mark.parametrize("error", [FAST, -19842, -20742, 42])
def test_six_stops_without_simultaneous_pairs(error):
    camera, phone = spread(error)
    assert min(abs(recovery.seconds(c) - error - recovery.seconds(p))
               for c in camera for p in phone) > 120
    result = recovery.detect(camera[::-1], phone[::-1])
    assert result["method"] == "sessions"
    assert result["matches"] == len(result["evidence"]) == 6
    assert result["refined"] == result["slope"] == 0
    assert all(pair["overlap"] > 0 for pair in result["evidence"])
    assert abs(result["proposal"] - error) <= 120


@pytest.mark.parametrize("error", [10800 + 157, -19800 - 157, -20700 + 150])
def test_search_several_minutes_either_side_of_a_zone(error):
    camera = [frame(t + d + error) for t in STOPS for d in (0, 450)]
    phone = [frame(t + d, "Phone") for t in STOPS for d in (0, 450)]
    result = recovery.detect(camera, phone)
    assert result["method"] == "sessions"
    assert result["proposal"] == error


def test_rival_corrections_in_one_zone():
    camera = [frame(t + d + 10800 + (150 if i % 2 else -150))
              for i, t in enumerate(STOPS) for d in (0, 170)]
    phone = [frame(t + d, "Phone") for t in STOPS for d in (0, 170)]
    assert recovery.detect(camera, phone) is None


def test_timing_margin_is_used_on_a_moving_track():
    from photo_atlas import gpx

    shot = dict(frame(45), kind="photo", trip=1, id=1, confidence="Unknown", timing_margin=180)
    t = recovery.seconds(shot)
    path = [dict(t=t-45, lat=42, lon=-83), dict(t=t+45, lat=42.01, lon=-83)]
    gpx.locate([shot], [(path, "Journey", 0)], {(1, "Sony"): (0, 0, 0)}, set(), [])
    assert shot["gpx"] and shot["confidence"] == "Low" and shot["radius"] > 2000
    assert "Approximate" in shot["reason"]


def test_refinement_uses_close_pairs_inside_bursts():
    camera, phone = spread()
    for i in (1, 4):
        # These common moments fall inside bursts, not at their start.
        camera.extend(frame(STOPS[i] + FAST + d) for d in (285 + 11 * i, 365))
    result = recovery.detect(camera, phone)
    assert result["method"] == "sessions" and result["refined"] == 2
    assert result["proposal"] == FAST


def test_six_clean_bursts_among_thirty_events_per_device():
    rng = random.Random(115)

    def pauses():
        t = 0
        yield t
        for _ in range(4):
            t += rng.randrange(120, 300)
            yield t

    phone = [frame(t + d, "Phone") for t in STOPS for d in pauses()]
    camera = [frame(t + d + FAST) for t in STOPS for d in pauses()]
    result = recovery.detect(camera, phone)
    assert result["proposal"] == FAST
    assert result["matches"] == 6
    assert len(phone) == len(camera) == 30


def test_independent_stops_and_rivals():
    # Many perfect matches within each of two stops still count only twice.
    a = [t + d for t in STOPS[:2] for d in range(0, 1500, 130)]
    assert recovery.detect([frame(t + FAST) for t in a], [frame(t) for t in a]) is None
    assert recovery.detect(*spread(stops=STOPS[:2])) is None
    assert recovery.detect(*spread(stops=STOPS[:3]))["matches"] == 3
    camera, phone = spread()
    _, repeat = spread(stops=[t + 43200 for t in STOPS])
    assert recovery.detect(camera, phone + repeat) is None
    assert recovery.detect(camera, phone + repeat[:-3]) is None
    assert recovery.detect(camera, phone + repeat, hint=10800)["proposal"] == 10800


def test_no_common_trip_or_independent_schedule():
    camera, _ = spread()
    for starts in ([t + 172800 for t in STOPS], [0, 4150, 6580, 9900, 13630, 18300]):
        _, phone = spread(stops=starts)
        assert recovery.detect(camera, phone) is None
    # Different phones cannot jointly create a long session that never occurred.
    refs = [frame(t + d, model) for t in STOPS for d, model in ((0, "iPhone"), (715, "Pixel"))]
    assert recovery.detect(camera, refs) is None


def write_trip(folder):
    folder.mkdir()
    camera, phone = spread()
    for n, item in enumerate(camera + phone):
        exif = Image.Exif()
        exif[272] = item["camera"]
        exif[34665] = {36867: item["taken"].replace("T", " ").replace("-", ":")}
        if item["camera"] == "Phone":
            index = (n - len(camera)) // 3
            exif[34853] = {1: "N", 2: demo.degrees(42 + .01 * index),
                           3: "W", 4: demo.degrees(83)}
        Image.new("RGB", (36, 24), (n, 120, 90)).save(folder / item["name"], exif=exif)


def hashes(folder):
    return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in folder.iterdir()}


def change(root, verb, group, **kwargs):
    return library.review(root, dict(action=verb, trip=group["trip"], camera=group["camera"],
                                      revision=library.review(root)["revision"], **kwargs))


def test_import_spread_trip_approval_reopen_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr("photo_atlas.metadata.shutil.which", lambda *_: None)
    root, folder = tmp_path / "library", tmp_path / "photos"
    write_trip(folder)
    before = hashes(folder)
    library.import_files(root, library.scan(folder, root))
    assert "6 matching stops" in library.analyze(root)
    state = library.review(root)
    group, = state["groups"]
    assert group["approved"] is None and abs(group["proposal"] - FAST) <= 120
    assert all(p["lat"] is None for p in state["items"] if p["camera"] == "Sony")
    change(root, "approve", group, seconds=group["proposal"])
    state = library.review(root)
    assert state["groups"][0]["timing_margin"] == 180
    shots = [p for p in state["items"] if p["camera"] == "Sony"]
    assert len(shots) == 12
    for i, shot in enumerate(shots):
        assert shot["confidence"] in ("Low", "Moderate")
        assert shot["radius"] >= 270
        assert recovery.distance(shot, {"lat": 42 + .01 * (i // 2), "lon": -83}) < 2
    undone = change(root, "revoke", group)
    assert all(p["taken"] == p["recorded"] for p in undone["items"])
    assert hashes(folder) == before


@pytest.fixture
def sparse(tmp_path, monkeypatch):
    monkeypatch.setattr("photo_atlas.metadata.shutil.which", lambda *_: None)
    root, folder = tmp_path / "library", tmp_path / "photos"
    demo.generate(folder)
    before = hashes(folder)
    library.import_files(root, [p for p in folder.iterdir() if "-1" in p.name or "-2" in p.name])
    state = library.review(root)
    group, = state["groups"]
    assert group["proposal"] is None
    ids = {p["name"]: p["id"] for p in state["items"]}
    pair = dict(phone=ids["Phone-1a.jpg"], shot=ids["Camera-1a.jpg"])
    yield root, group, pair, ids
    assert hashes(folder) == before


def test_pair_persists_uses_raw_time_and_can_be_undone(sparse):
    root, group, pair, ids = sparse
    change(root, "approve", group, seconds=100)
    change(root, "locate", group, id=ids["Camera-1b.jpg"], lat=1, lon=2)
    change(root, "pair", group, **pair, seconds=-123)
    change(root, "approve", group, seconds=10806)
    state = library.review(root)
    saved, = state["groups"]
    assert saved["approved"] == 10806 and saved["active_slope"] == 0
    assert saved["selected_pair"] == pair and "timing_margin" not in saved
    shots = {p["name"]: p for p in state["items"]}
    assert shots["Camera-1a.jpg"]["taken"] == shots["Phone-1a.jpg"]["taken"]
    assert shots["Camera-1a.jpg"]["confidence"] == "High"
    assert shots["Camera-1b.jpg"]["lat"] == 1
    assert shots["Unknown-1.jpg"]["lat"] is None
    result = change(root, "revoke", group)
    assert "selected_pair" not in result["groups"][0]
    assert all(p["taken"] == p["recorded"] for p in result["items"])


def test_reject_wrong_stale_and_cross_trip_photos(sparse, tmp_path):
    root, group, pair, ids = sparse
    old = library.review(root)["revision"]
    demo.generate(tmp_path / "other")
    library.import_files(root, [tmp_path / "other" / "Phone-2a.jpg"], trip="Other")
    current = library.review(root)
    other = next(p for p in current["items"] if p["trip_label"] == "Other")
    with pytest.raises(recovery.StaleReview):
        library.review(root, dict(action="pair", trip=1, camera="Demo Camera", revision=old, **pair))
    for wrong in [dict(phone=True), dict(shot=pair["phone"]), dict(phone=pair["shot"]),
                  dict(shot=ids["Unknown-1.jpg"]), dict(phone=other["id"]), dict(shot=-4)]:
        with pytest.raises(ValueError):
            change(root, "pair", group, **(pair | wrong))
    assert library.review(root)["revision"] == current["revision"]
    with closing(library.connect(root)) as db, db:
        db.execute("UPDATE media SET preview=NULL WHERE id=?", (pair["shot"],))
    with pytest.raises(ValueError):
        change(root, "pair", group, **pair)


def test_replaced_source_invalidates_pair(sparse):
    root, group, pair, _ = sparse
    change(root, "pair", group, **pair)
    with closing(library.connect(root)) as db, db:
        db.execute("UPDATE media SET modified=modified+1 WHERE id=?", (pair["phone"],))
    assert library.review(root)["groups"][0]["approved"] is None


def test_two_click_clock_in_desktop_and_narrow_view(sparse, tmp_path):
    from playwright.sync_api import expect, sync_playwright
    from test_desktop import Native, serve
    from photo_atlas import studio

    root, _, _, _ = sparse
    with closing(studio.Studio(root, Native(tmp_path), tmp_path / "config.json")) as app:
        app.call(dict(action="settings", grid=1, zones=[], offline=True, enabled=False))
        with serve(app) as url, sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page()
                page.set_default_timeout(20_000)
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(url)
                q = page.locator
                for width in (1280, 390):
                    page.set_viewport_size(dict(width=width, height=844))
                    q("#options").click()
                    q("#clock-open").click()
                    expect(q("#delta")).to_have_value("")
                    first = q("#clock-phones button").filter(has_text="Phone-1a.jpg")
                    second = q("#clock-shots button").filter(has_text="Camera-1a.jpg")
                    if width == 390:
                        first, second = second, first
                    first.click()
                    expect(first).to_have_attribute("aria-pressed", "true")
                    expect(q("#revoke")).to_be_hidden()
                    second.click()
                    expect(q("#delta")).to_have_value("+03:00:06")
                    expect(q("#clock-picker img")).to_have_count(2)
                    expect(q("#revoke")).to_be_visible()
                    page.reload()
                    q("#options").click()
                    q("#clock-open").click()
                    expect(q("#clock-phones")).to_contain_text("Phone-1a.jpg")
                    expect(q("#clock-shots")).to_contain_text("Camera-1a.jpg")
                    expect(q("#clock-picker button")).to_have_count(0)
                    assert q("#clock-columns").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                    q("#revoke").click()
                    expect(q("#delta")).to_have_value("")
                    expect(q("#clock-phones button")).to_have_count(4)
                    q("#done-panel").click()
                    q("#options").click()
                assert not errors
            finally:
                browser.close()
