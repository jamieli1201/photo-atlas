"""Synthetic fixtures only. Also runnable with unittest when pytest isn't installed."""
import hashlib
import io
import json
import shutil
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from photo_atlas import demo, library, metadata, server
from photo_atlas.__main__ import main


def snapshot(folder):
    return {p.name: (hashlib.sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file()}


def block(key, data):
    return struct.pack(">I4s", 8 + len(data), key) + data


class AtlasTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.root = self.base / "library"
        self.folder = self.base / "trip 旅行"
        self.folder.mkdir()

    def ingest(self):
        return library.import_files(self.root, library.scan(self.folder, self.root))

    def run_cli(self, *args):
        text = io.StringIO()
        with redirect_stdout(text):
            main(["--library", str(self.root), *args])
        return text.getvalue()

    @patch("photo_atlas.metadata.shutil.which", return_value=None)
    def test_full_python_pipeline(self, unused):
        demo.generate(self.folder)
        original = snapshot(self.folder)
        self.assertIn("23 indexed", self.run_cli("import", str(self.folder)))
        self.assertIn("23 unchanged", self.run_cli("import", str(self.folder)))
        self.assertIn("10 geotagged", self.run_cli("analyze"))
        rows = library.catalog(self.root)
        self.assertEqual(len(rows), 23)
        self.assertEqual([r["taken"] for r in rows], sorted(r["taken"] for r in rows))
        named = {item["name"]: item for item in rows}
        for i, (lat, lon) in enumerate(demo.STOPS, 1):
            phone, camera = [named[f"{device}-{i}a.jpg"] for device in ("Phone", "Camera")]
            self.assertAlmostEqual(phone["lat"], lat, places=6)
            self.assertAlmostEqual(phone["lon"], lon, places=6)
            self.assertIsNone(camera["lat"])
            delta = datetime.fromisoformat(camera["taken"]) - datetime.fromisoformat(phone["taken"])
            self.assertEqual(delta.total_seconds(), 10806)
            self.assertEqual(camera["focal"], 70)
            self.assertEqual(camera["iso"], 100)
            self.assertAlmostEqual(camera["shutter"], .004)
        self.assertEqual(sum(r["lat"] is None for r in rows), 13)
        for row in rows:
            self.assertNotIn("path", row)
            with Image.open(io.BytesIO(library.preview(self.root, row["id"]))) as preview:
                self.assertEqual(len(preview.getexif()), 0)
                self.assertLessEqual(max(preview.size), 880)
        self.assertEqual(original, snapshot(self.folder))

    def test_demo_is_separate_repeatable_and_uncorrupted(self):
        self.assertIn("23 items", self.run_cli("demo", "--no-serve"))
        before = snapshot(self.root / "demo" / "sources")
        self.assertIn("23 items", self.run_cli("demo", "--no-serve"))
        self.assertEqual(before, snapshot(self.root / "demo" / "sources"))
        self.assertIn("0 items", self.run_cli("analyze"))
        self.assertEqual(len(library.catalog(self.root / "demo" / "library")), 23)

    def test_reimport_and_subfolders(self):
        sub = self.folder / "sub"
        sub.mkdir()
        path = sub / "file.JPEG"
        Image.new("RGB", (1500, 700)).save(path)
        Image.new("RGB", (50, 200)).save(self.folder / path.name)
        (sub / "ignore.txt").write_text("ignored")
        self.assertEqual(self.ingest()["indexed"], 2)
        before = library.catalog(self.root)
        Image.new("RGB", (190, 200), "red").save(path)
        counts = self.ingest()
        self.assertEqual((counts["indexed"], counts["unchanged"]), (1, 1))
        after = library.catalog(self.root)
        self.assertEqual([r["id"] for r in before], [r["id"] for r in after])
        self.assertIsNone(after[0]["taken"])
        self.assertEqual(self.run_cli("import", str(self.folder), "--refresh").count("2 indexed"), 1)

    def test_bad_photo_metadata_and_missing_gps(self):
        (self.folder / "broken.jpg").write_bytes(b"unreadable")
        self.assertEqual(self.ingest()["no preview"], 1)
        self.assertIsNone(library.catalog(self.root)[0]["lat"])
        for pair in [(None, 1), (94, 90), (44, -181), (float("nan"), 1)]:
            data = metadata.normalize(dict(GPSLatitude=pair[0], GPSLongitude=pair[1]))
            self.assertIsNone(data["lat"])
            self.assertIsNone(data["lon"])
        self.assertEqual(metadata.normalize(dict(GPSLatitude=0, GPSLongitude=0))["lat"], 0)
        self.assertAlmostEqual(metadata.gps_degrees([20, 30, 0], "S"), -20.5)
        self.assertEqual(metadata.capture({"DateTimeOriginal": "2026:06:10 18:30:10-04:00"}),
                         ("2026-06-10T18:30:10", "-04:00"))

    @patch("photo_atlas.metadata.shutil.which", return_value=None)
    def test_video_atoms_skip_payload(self, unused):
        seconds = int((demo.START - datetime(1904, 1, 1)).total_seconds())
        for ext, width in (("mp4", 4), ("MOV", 8)):
            header = bytes([int(width == 8), 0, 0, 0]) + seconds.to_bytes(width, "big") * 2
            header += (1000).to_bytes(4, "big") + (1500).to_bytes(width, "big")
            user = block(b"udta", block(b"\xa9xyz", b"+37.7156-119.6772/"))
            video = block(b"mdat", b"synthetic") + block(b"moov", block(b"mvhd", header) + user)
            (self.folder / ("film." + ext)).write_bytes(video)
        self.ingest()
        rows = library.catalog(self.root)
        self.assertEqual(len(rows), 2)
        for item in rows:
            self.assertEqual(item["taken"], demo.START.isoformat())
            self.assertEqual(item["kind"], "video")
            self.assertFalse(item["has_preview"])
            self.assertEqual(item["duration"], 1.5)
            self.assertAlmostEqual(item["lon"], -119.6772)

    @patch("photo_atlas.metadata.shutil.which", return_value=None)
    def test_tiff_based_arw_with_embedded_jpeg(self, unused):
        # TIFF directory plus a synthetic JPEG preview, without proprietary sensor data.
        path = self.folder / "sony.ARW"
        exif = Image.Exif()
        exif[272] = "Synthetic Sony"
        Image.new("RGB", (12, 10)).save(path, format="TIFF", exif=exif)
        with path.open("ab") as stream:
            demo.scene(4).save(stream, format="JPEG")
        self.ingest()
        row, = library.catalog(self.root)
        self.assertEqual(row["camera"], "Synthetic Sony")
        with Image.open(io.BytesIO(library.preview(self.root, row["id"]))) as image:
            self.assertEqual(image.size, (720, 480))

    @unittest.skipUnless(metadata.register_heif_opener, "requires pillow-heif")
    @patch("photo_atlas.metadata.shutil.which", return_value=None)
    def test_heic(self, unused):
        path = self.folder / "phone.HEIC"
        exif = Image.Exif()
        exif[272] = "Synthetic Phone"
        exif[34853] = {1: "N", 2: demo.degrees(51.2), 3: "E", 4: demo.degrees(12.1)}
        demo.scene(0).save(path, format="HEIF", exif=exif.tobytes())
        self.ingest()
        row, = library.catalog(self.root)
        self.assertEqual(row["camera"], "Synthetic Phone")
        self.assertAlmostEqual(row["lat"], 51.2)
        self.assertTrue(row["has_preview"])

    def test_exiftool_batch_and_partial_fallback(self):
        paths = [self.folder / f"x{i}.jpg" for i in range(2)]
        for path in paths:
            demo.scene(0).save(path)
        result = json.dumps([{"SourceFile": str(paths[0]), "Model": "Tool Camera",
                              "GPSLatitude": 38, "GPSLongitude": -120},
                             {"SourceFile": str(paths[1]), "Error": "Unreadable"}])
        with patch("photo_atlas.metadata.shutil.which", return_value="exiftool"), \
             patch("photo_atlas.metadata.subprocess.run") as run:
            run.return_value.stdout = result.encode()
            self.ingest()
            run.assert_called_once()
            self.assertIn("-n", run.call_args.args[0])
        rows = library.catalog(self.root)
        self.assertEqual(rows[0]["reader"], "ExifTool")
        self.assertEqual(rows[0]["lon"], -120)
        self.assertIn("Pillow", rows[1]["reader"])

    @unittest.skipUnless(shutil.which("exiftool"), "optional ExifTool missing")
    def test_exiftool_integration(self):
        demo.generate(self.folder)
        self.ingest()
        rows = library.catalog(self.root)
        self.assertEqual(rows[0]["reader"], "ExifTool")
        self.assertAlmostEqual(rows[0]["lon"], -119.6772, places=5)
        self.assertEqual(rows[0]["taken"], demo.START.isoformat())

    def test_http_resources_are_restricted(self):
        self.run_cli("demo", "--no-serve")
        def resource(url):
            return server.resource(self.root / "demo" / "library", None, url, True)
        for name in ("index.html", "style.css", "app.js"):
            self.assertTrue(resource(name)[1])
        for name in ("atlas.sqlite3", "../sources/Phone-1a.jpg", "thumb/../1.jpg", "thumb/999.jpg"):
            self.assertIsNone(resource(name))
        catalog = resource("catalog")[1]
        self.assertTrue(json.loads(catalog)["demo"])
        self.assertNotIn(str(self.root).encode(), catalog)
        self.assertEqual(resource("thumb/1.jpg")[0], "image/jpeg")

    def test_loopback_request_handler(self):
        # Exercise the actual HTTP handler through an in-memory transport.
        self.run_cli("demo", "--no-serve")
        with patch.object(server, "ThreadingHTTPServer") as listener:
            listener.return_value.server_port = 4000
            httpd, url = server.make_server(self.root / "demo" / "library", True)
            address, handler = listener.call_args.args
        self.assertEqual(address[0], "127.0.0.1")
        prefix = url.removeprefix("http://127.0.0.1:4000")

        def request(path, host="127.0.0.1:4000"):
            conn = Mock()
            data = f"GET {path} HTTP/1.0\r\nHost: {host}\r\n\r\n"
            conn.makefile.return_value = io.BytesIO(data.encode())
            handler(conn, ("127.0.0.1", 4500), httpd)
            return b"".join(call.args[0] for call in conn.sendall.call_args_list)

        self.assertIn(b"200 OK", request(prefix))
        self.assertIn(b"application/json", request(prefix + "catalog"))
        self.assertIn(b"image/jpeg", request(prefix + "thumb/1.jpg"))
        self.assertIn(b"404 Not Found", request("/catalog"))
        self.assertIn(b"404 Not Found", request(prefix + "catalog", "other.example"))
