"""Synthetic travel evidence, private edits, segmentation and public boundaries."""
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json

from PIL import Image
import pytest

from photo_atlas import demo, explorer, gpx, library, publisher, recovery, visual
from photo_atlas.__main__ import main


def track(points):
    return ('<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>' + "".join(
        f'<trkpt lat="{lat}" lon="{lon}"><time>{t}</time></trkpt>' for lat, lon, t in points)
        + '</trkseg></trk></gpx>').encode()


def files(root):
    return {p.name: hashlib.sha256(p.read_bytes()).digest()
            for p in root.rglob("*") if p.suffix in (".jpg", ".gpx")}


@pytest.fixture
def db(tmp_path):
    main(["--library", str(tmp_path), "demo", "--explorer", "--no-serve"])
    return tmp_path / "demo-explorer" / "library"


def change(root, action, **kwargs):
    return library.review(root, dict(revision=library.review(root)["revision"], action=action, **kwargs))


def test_clock_precedence_and_originals(db, monkeypatch):
    original = files(db.parent)
    group, = library.review(db)["groups"]
    assert group["proposal"] == 10806
    assert not any(p.get("gpx") for p in library.review(db)["items"])
    clock = dict(trip=group["trip"], camera=group["camera"])

    def attach(conn, trips, fixes, revision):
        for row in trips[group["trip"]]:
            if row["name"] == "Camera-1b.jpg":
                row["visual"] = [dict(id=501, name="test", lat=0, lon=0, strong=True, dismissed=False,
                                      inliers=80, area=.3, ratio=.8, similarity=.9, scene="building")]
    monkeypatch.setattr(visual, "attach", attach)
    result = change(db, "approve", seconds=10806, **clock)
    assert len([p for p in result["items"] if p.get("gpx")]) == 10
    assert sum(p["confidence"] == "Unknown" for p in result["items"]) == 3
    assert sum(p["confidence"] == "Verified" for p in result["items"]) == 21

    def target(state):
        return next(p for p in state["items"] if p["name"] == "Camera-1b.jpg")
    p = target(result)
    assert p["confidence"] == "High" and p["radius"] > 0 and p["visual"]
    assert recovery.distance(p, dict(lat=demo.STOPS[0][0], lon=demo.STOPS[0][1])) < 1
    fixed = target(change(db, "locate", id=p["id"], lat=20, lon=30))
    assert fixed["confidence"] == "Verified" and fixed["lat"] == 20 and not fixed.get("gpx")
    assert target(change(db, "reset", id=p["id"]))["gpx"]
    change(db, "revoke", **clock)
    assert not any(p.get("gpx") for p in library.review(db)["items"])
    assert files(db.parent) == original


def test_track_zone_manual_zero_and_conflicts(tmp_path):
    # A naive camera clock requires approval. GPX is the only anchor here.
    folder = tmp_path / "source"
    folder.mkdir()
    exif = Image.Exif()
    exif[272] = "Test Camera"
    exif[34665] = {36867: "2026:06:18 09:00:30"}
    demo.scene(0).save(folder / "x.jpg", exif=exif)
    source = tmp_path / "walk.gpx"
    source.write_bytes(track([(1, 10, "2026-06-18T16:00:00Z"), (1, 10.002, "2026-06-18T16:01:00Z")]))
    root = tmp_path / "db"
    main(["--library", str(root), "import", str(folder), "--trip", "Day", "--gpx", str(source),
          "--offset=-07:00"])
    state = library.review(root)
    assert state["items"][0]["confidence"] == "Unknown"
    group, = state["groups"]
    state = change(root, "approve", trip=group["trip"], camera=group["camera"], seconds=0)
    assert state["items"][0]["lon"] == pytest.approx(10.001)
    gpx.ingest(root, [source], offset="-07:00")
    assert library.review(root)["revision"] == state["revision"]
    gpx.ingest(root, [source], offset="-08:00")
    assert library.review(root)["items"][0]["confidence"] == "Unknown"
    with pytest.raises(recovery.StaleReview):
        library.review(root, dict(action="confirm", id=1, revision=state["revision"]))
    gpx.ingest(root, [source], offset="-07:00")
    other = tmp_path / "second.gpx"
    other.write_bytes(source.read_bytes().replace(b'lat="1"', b'lat="2"'))
    gpx.ingest(root, [other], offset="-07:00")
    conflict, = library.review(root)["items"]
    assert conflict["confidence"] == "Unknown" and conflict["track_warning"]
    main(["--library", str(root), "gpx", "--clear"])
    assert not library.review(root)["tracks"]


def test_offset_fractional_dateline_and_gaps():
    data = track([(0, 179.999, "2026-01-01T05:30:00.250+05:30"),
                  (0, -179.999, "2026-01-01T00:01:00.250Z"),
                  (0, 0, "2026-01-01T00:02:00Z"),  # teleport
                  (0, 0, "2026-01-01T01:00:00Z"),  # gap
                  (0, .001, "2026-01-01T01:01:00Z")])
    a, b = gpx.parse(data)
    assert len(a) == len(b) == 2 and a[0]["t"] % 1 == .25
    assert gpx.zone_seconds("+05:45") == 20700
    rows = [dict(id=i, confidence="Unknown", camera="P", trip=1, offset="Z", kind="photo",
                 taken="2026-01-01T"+t) for i, t in enumerate(["00:00:30","00:31:00","01:01:01"])]
    gpx.locate(rows, [(a, "a", 0), (b, "b", 0)], {}, set(), [])
    assert abs(rows[0]["lon"]) > 179.9999
    assert all(p["confidence"] == "Unknown" for p in rows[1:])
    route = data.replace(b'<trk><trkseg>', b'<rte>').replace(b'</trkseg></trk>', b'</rte>').replace(b'trkpt', b'rtept')
    assert gpx.parse(route) == [a, b]


@pytest.mark.parametrize("data", [
    b'<!DOCTYPE gpx [<!ENTITY bad "bad">]><gpx/>', b"<gpx>", b"<gpx><wpt/></gpx>",
    track([(1, 1, "2026-01-01T00:00:00"), (1, 1, "2026-01-01T00:01:00")]),
    track([(1, 1, "2026-01-01T00:00:00Z"), (91, 1, "2026-01-01T00:00:01Z")]),
    track([(1, 1, "2026-01-01T00:00:00Z"), (1, 1, "2026-01-01T00:05:01Z")]),
])
def test_refuse_unsupported_track(data):
    with pytest.raises(ValueError):
        gpx.parse(data)


def test_trip_ownership_and_atomic_import(db):
    path = db.parent / "valley.gpx"
    with pytest.raises(ValueError, match="unique"):
        gpx.ingest(db, [path], offset="Z")
    with pytest.raises(ValueError, match="offset"):
        gpx.ingest(db, [path], "Demo trip")
    old = library.review(db)["revision"]
    bad = db.parent / "invalid.gpx"
    bad.write_bytes(b"junk")
    with pytest.raises(ValueError):
        gpx.ingest(db, [path, bad], "Demo trip", "+01:00")
    assert library.review(db)["revision"] == old
    gpx.ingest(db, [], "Autumn return", clear=True)
    assert len(library.review(db)["tracks"]) == 1


def test_activity_visits_and_ratings(db):
    state = library.review(db)
    assert len({p["place"] for p in state["items"] if "place" in p}) == 5
    assert {"Walk / hike", "Drive"} <= {s["mode"] for s in state["lines"]}
    assert {"Estimated", "GPX"} == {s["source"] for s in state["lines"]}
    assert all(l["radius"] > 0 and len(l["points"]) >= 2 for l in state["lines"])
    assert any(s["overnight"] and s["inferred"] for s in state["stops"])
    assert any(s["end"]-s["start"] == 480 and not s["inferred"] for s in state["stops"])
    first = state["items"][0]
    same = [p for p in state["items"] if p.get("place") == first["place"]]
    assert len({p["visit"] for p in same}) == 2 and len({p["trip"] for p in same}) == 2
    assert change(db, "rate", id=first["id"], stars=4)["items"][0]["rating"] == 4
    for value in (-1, 6, 2.2, True, None):
        with pytest.raises(ValueError):
            change(db, "rate", id=first["id"], stars=value)
    assert change(db, "rate", id=first["id"], stars=0)["items"][0]["rating"] == 0
    change(db, "rate", id=first["id"], stars=5)
    with closing(library.connect(db)) as conn, conn:
        conn.execute("UPDATE media SET modified=modified+1 WHERE id=?", (first["id"],))
    assert library.review(db)["items"][0]["rating"] == 0


def test_photo_only_stops_repeat_and_no_long_jump():
    rows = [dict(trip=1, id=i+1, kind="photo", confidence="Verified", lat=0, lon=lon,
                 radius=None, taken=(datetime(2026,1,1,18)+timedelta(seconds=t)).isoformat())
            for i,(t,lon) in enumerate([(0,179.9999),(360,-179.9999),(660,179.996),
                                         (960,179.9999),(12*3600,179.9999)])]
    state = explorer.journeys(rows, {})
    assert rows[0]["place"] == rows[1]["place"] == rows[3]["place"]
    assert rows[0]["visit"] != rows[3]["visit"] != rows[4]["visit"]
    assert [s["overnight"] for s in state["stops"]] == [False, True]
    assert all(l["source"] == "Estimated" and l["meters"] < 1000 for l in state["lines"])


def test_public_routes_require_written_photos_and_remove_cleanly(db, tmp_path):
    site = tmp_path / "public"
    def export(enabled=True):
        publisher.export(db, site, routes=enabled)
        return json.loads((site / "photos.json").read_text("utf-8"))
    assert export()["routes"] == []
    for name in ("Phone-1a.jpg", "Phone-5b.jpg"):
        p = next(p for p in library.review(db)["items"] if p["name"] == name)
        change(db, "publish", id=p["id"])
        if name == "Phone-1a.jpg":
            assert export()["routes"] == []
    data = export()
    assert len(data["photos"]) == 2 and data["routes"]
    for line in data["routes"]:
        assert set(line) == {"points", "source"} and line["source"] == "GPX"
        assert 2 <= len(line["points"]) < 50
        for p in line["points"]:
            assert set(p) == {"lat","lon"} and publisher.rounded(p, 1) == p
    for file in (site / "photos").iterdir():
        with Image.open(file) as photo:
            assert 34853 not in photo.getexif()
    assert "routes" not in export(False)
    (db / "publish.toml").write_text("[[zones]]\nlat=37.72\nlon=-119.6\nradius_m=50000\n")
    assert export() == {"grid_km":1,"photos":[],"routes":[]}


def test_clips_both_raw_and_snapped_edges_and_shortcuts():
    zone = [dict(lat=0,lon=0,radius_m=50)]
    def p(x,y=0):
        return dict(lat=y,lon=x)
    rows = [{**p(lon),"trip":1,"taken":f"2026-01-01T00:{minute:02}:00"}
            for lon,minute in [(-.04,0),(.04,10)]]
    assert not publisher.public_routes(rows, {}, 1, zone)
    assert publisher.public_routes(rows, {}, 1, [])[0]["source"] == "Estimated"
    a,b = p(-.01,.003),p(.01,.003)
    assert publisher.safe_edge(a,b,zone)
    assert not publisher.safe_edge(publisher.rounded(a,1), publisher.rounded(b,1), zone)
    assert not publisher.safe_edge(p(179.999),p(-179.999),zone)
    bent = [p(-.02),p(0,.005),p(.02)]
    assert publisher.simplify(bent,1,zone) == bent
    start = recovery.seconds(rows[0])
    pts = [dict(p(x),t=start+i*120) for i,x in enumerate([-.04,-.03,-.01,.01,.03,.04])]
    paths = publisher.public_routes(rows, {1:[(pts, "secret",0)]}, 1, zone)
    assert len(paths) == 2
    for line in paths:
        assert all(publisher.safe_edge(a,b,zone) for a,b in zip(line["points"],line["points"][1:]))
    assert not publisher.public_routes(rows,{1:[([{**v,"lat":50} for v in pts],"other",0)]},1,[])


def test_embedded_rating_local_override_and_clean_export(tmp_path, monkeypatch):
    from photo_atlas import metadata
    source = tmp_path / "rated.jpg"
    tags = Image.Exif()
    tags[18246] = 5
    demo.scene(0).save(source, exif=tags)
    monkeypatch.setattr(metadata, "preferred_reader", metadata.python_reader)
    root = tmp_path / "library"
    library.import_files(root, [source])
    p, = library.review(root)["items"]
    assert p["rating"] == 5
    change(root, "rate", id=p["id"], stars=0)
    library.import_files(root, [source], force=True)
    assert library.review(root)["items"][0]["rating"] == 0
    change(root, "publish", id=p["id"])
    publisher.export(root, tmp_path / "output")
    with Image.open(next((tmp_path / "output/photos").glob("*.jpg"))) as photo:
        assert 18246 not in photo.getexif()
    assert "rating" not in (tmp_path / "output/photos.json").read_text("utf-8")
