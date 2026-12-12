"""Synthetic V2 and migration tests. No real photos or online services."""
import base64
from collections import Counter
from contextlib import closing
from datetime import timedelta
import hashlib
import io
import json
from pathlib import Path
import runpy
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree

from photo_atlas import demo, library, recovery, server


def photo(t, lat=None, lon=None, name="Phone"):
    return dict(name=name, camera=name, taken=(demo.START + timedelta(seconds=t)).isoformat(),
                lat=lat, lon=lon)


def estimates(points, t):
    record = {"confidence": "Unknown", "lat": None, "lon": None}
    recovery.Track(points).estimate(record, recovery.seconds(photo(t)))
    return record


class TimeTests(unittest.TestCase):
    def test_negative_fractional_zone_and_drift(self):
        starts = [0, 785, 3930, 6011, 8844, 12150, 14235, 17882]
        phone = [photo(t) for t in starts]
        camera = [photo(t - 19807 + round(t / 1800)) for t in starts]
        result = recovery.detect(camera, phone)
        self.assertLessEqual(abs(result["proposal"] + 19807), 2)
        self.assertAlmostEqual(result["slope"] * 3600, 2, delta=.4)
        for a, b in zip(camera, phone):
            t = recovery.seconds(a)
            correction = result["proposal"] + result["slope"] * (t - result["origin"])
            self.assertLess(abs(t - correction - recovery.seconds(b)), 2)

    def test_sparse_or_ambiguous(self):
        anchors = [photo(t) for t in (0, 671, 2212, 3649)]
        shots = [photo(t) for t in (7200, 7871, 9412, 10849)]
        self.assertIsNone(recovery.detect(shots[:2], anchors))
        repeat = [photo(t) for t in (14400, 15071, 16612, 18049)]
        self.assertIsNone(recovery.detect(shots, anchors + repeat))
        self.assertIsNone(recovery.detect([photo(t) for t in range(25)], anchors))

    def test_moving_track_and_dateline(self):
        for duration, label in [(100, "High"), (400, "Moderate"), (1000, "Low")]:
            result = estimates([photo(0, 37, -120), photo(duration, 37.0006, -119.999)], duration // 2)
            self.assertEqual(result["confidence"], label)
            self.assertGreater(result["radius"], 0)
            truth = dict(lat=37.0003, lon=-119.9995)
            self.assertLess(recovery.distance(result, truth), 1)
        crossing = estimates([photo(0, 10, 179.999), photo(100, 10, -179.999)], 50)
        self.assertAlmostEqual(abs(crossing["lon"]), 180)

    def test_guardrails(self):
        a, b = photo(0, 1, 1), photo(80, 1, 1)
        for points, moment in [([a], 0), ([a, b], 81), ([a, b], -1),
                               ([a, photo(1500, 1, 1)], 40),
                               ([a, photo(60, 33, 9)], 20),
                               ([a, photo(0, 4, 4), b], 15)]:
            result = estimates(points, moment)
            self.assertEqual(result["confidence"], "Unknown")
            self.assertIsNone(result["lat"])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "photos"
        self.root = self.base / "catalog"
        demo.generate(self.folder)
        self.before = self.hashes()
        reader = patch("photo_atlas.metadata.shutil.which", return_value=None)
        reader.start()
        self.addCleanup(reader.stop)
        library.import_files(self.root, library.scan(self.folder, self.root))
        self.state = library.review(self.root)

    def hashes(self):
        return {p.name: hashlib.sha256(p.read_bytes()).digest() for p in self.folder.iterdir()}

    def change(self, verb, **kwargs):
        self.state = library.review(self.root, dict(action=verb, revision=self.state["revision"], **kwargs))

    def item(self, name):
        return next(item for item in self.state["items"] if item["name"] == name)

    def approve(self):
        group = self.state["groups"][0]
        self.change("approve", trip=group["trip"], camera=group["camera"], seconds=group["proposal"])

    def test_clock_and_positions_within_two_metres(self):
        group, = self.state["groups"]
        self.assertLessEqual(abs(group["proposal"] - 10806), 10)
        self.assertEqual(group["matches"], 5)
        self.assertEqual(group["evidence"][0]["delta"], 10806)
        self.assertIsNone(self.item("Camera-1a.jpg")["lat"])
        self.approve()
        self.assertEqual(Counter(r["confidence"] for r in self.state["items"]),
                         {"Verified": 10, "High": 10, "Unknown": 3})
        for i, (lat, lon) in enumerate(demo.STOPS, 1):
            for key in "ab":
                estimate = self.item(f"Camera-{i}{key}.jpg")
                self.assertLess(recovery.distance(estimate, dict(lat=lat, lon=lon)), 2)
                self.assertGreater(estimate["radius"], 0)
        for i in range(1, 4):
            self.assertIsNone(self.item(f"Unknown-{i}.jpg")["lat"])
        self.assertEqual(self.item("Camera-1a.jpg")["taken"], demo.START.isoformat())
        self.assertEqual(self.hashes(), self.before)

    def test_confirm_revoke_edit_undo_and_reopen(self):
        self.approve()
        ident = self.item("Camera-2b.jpg")["id"]
        self.change("confirm", id=ident)
        self.change("revoke", trip=1, camera="Demo Camera")
        self.assertEqual(self.item("Camera-2b.jpg")["confidence"], "Verified")
        self.assertEqual(self.item("Camera-1a.jpg")["confidence"], "Unknown")
        self.change("locate", id=ident, lat=-2.3, lon=0)
        self.state = library.review(self.root)
        self.assertEqual(self.item("Camera-2b.jpg")["lat"], -2.3)
        self.change("reset", id=ident)
        self.assertIsNone(self.item("Camera-2b.jpg")["lat"])
        original = self.item("Phone-3a.jpg")
        self.change("locate", id=original["id"], lat=0, lon=0)
        self.change("reset", id=original["id"])
        self.assertEqual(self.item("Phone-3a.jpg")["lat"], original["lat"])
        self.assertEqual(self.hashes(), self.before)

    def test_trip_isolation_and_legacy_upgrade(self):
        with closing(sqlite3.connect(self.root / "atlas.sqlite3")) as db, db:
            for name in ("clocks", "membership", "fixes", "trips"):
                db.execute("DROP TABLE " + name)
        self.state = library.review(self.root)
        self.approve()
        other = self.base / "new"
        demo.generate(other)
        for device in ("Phone", "Camera"):
            library.import_files(self.root, other.glob(device + "*.jpg"), trip="Second trip")
        self.state = library.review(self.root)
        self.assertEqual(len(self.state["groups"]), 2)
        for row in self.state["items"]:
            if row["camera"] == "Demo Camera" and row["trip_label"] == "Second trip":
                self.assertEqual(row["confidence"], "Unknown")
        self.assertEqual(sum(r["confidence"] == "High" for r in self.state["items"]), 10)

    def test_sidecars_require_explicit_command_and_confirmation(self):
        self.approve()
        self.assertFalse((self.root / "xmp").exists())
        self.assertIn("No confirmed", library.write_sidecars(self.root))
        self.change("confirm", id=self.item("Camera-1b.jpg")["id"])
        self.assertFalse((self.root / "xmp").exists())
        library.write_sidecars(self.root)
        output, = (self.root / "xmp").rglob("*.xmp")
        doc = ElementTree.parse(output)
        tag = "{http://ns.adobe.com/exif/1.0/}GPSLongitude"
        self.assertTrue(doc.getroot()[0][0].attrib[tag].endswith("W"))
        self.assertEqual(self.hashes(), self.before)

    def test_invalid_and_stale_actions_do_not_commit(self):
        old = self.state["revision"]
        for request in [dict(action="approve", camera="Demo Camera", trip=1, seconds=999999),
                        dict(action="locate", id=1, lat=0, lon=181),
                        dict(action="confirm", id=self.item("Unknown-1.jpg")["id"]),
                        dict(action="locate", id=1, lat=float("nan"), lon=0)]:
            with self.assertRaises(ValueError):
                library.review(self.root, dict(request, revision=old))
        self.assertEqual(library.review(self.root)["revision"], old)
        self.approve()
        with self.assertRaises(recovery.StaleReview):
            library.review(self.root, dict(action="reset", id=1, revision=old))

    def test_review_http(self):
        with patch.object(server, "ThreadingHTTPServer") as listener:
            listener.return_value.server_port = 4100
            httpd, url = server.make_server(self.root)
            handler = listener.call_args.args[1]
        host = "127.0.0.1:4100"
        path = url.removeprefix("http://" + host) + "review"
        payload = json.dumps(dict(action="approve", trip=1, camera="Demo Camera",
                                  seconds=10806, revision=self.state["revision"])).encode()

        def post(origin):
            conn = Mock()
            headers = (f"POST {path} HTTP/1.0\r\nHost: {host}\r\nOrigin: {origin}\r\n"
                       f"Content-Type: application/json\r\nContent-Length: {len(payload)}\r\n\r\n")
            conn.makefile.return_value = io.BytesIO(headers.encode() + payload)
            handler(conn, ("127.0.0.1", 4500), httpd)
            return b"".join(call.args[0] for call in conn.sendall.call_args_list)

        self.assertIn(b"403 Forbidden", post("https://example.org"))
        self.assertIn(b"200 OK", post("http://" + host))
        self.assertIn(b"409 Conflict", post("http://" + host))


class VendorTests(unittest.TestCase):
    def test_integrity_and_local_asset_routes(self):
        helper = runpy.run_path(str(Path(__file__).resolve().parents[1] / "setup.py"))
        info = dict(name="maplibre-gl", version="6.17.0", license="BSD-3-Clause")
        data = {"dist/" + k: b"test fixture" for k in server.MAP_FILES}
        data.update({"LICENSE.txt": b"test license", "package.json": json.dumps(info).encode()})
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w:gz") as tar:
            for name, body in data.items():
                entry = tarfile.TarInfo("package/" + name)
                entry.size = len(body)
                tar.addfile(entry, io.BytesIO(body))
        payload = stream.getvalue()
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(payload).digest()).decode()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "vendor"
            with self.assertRaises(ValueError):
                helper["unpack"](payload, "wrong", dest)
            self.assertFalse(dest.exists())
            helper["unpack"](payload, integrity, dest)
            for name in server.MAP_FILES:
                self.assertEqual(server.resource(Path(tmp), dest, "vendor/" + name, False)[1],
                                 b"test fixture")
            self.assertIsNone(server.resource(Path(tmp), dest, "vendor/../setup.py", False))
            self.assertTrue((dest / "LICENSE.txt").exists())
