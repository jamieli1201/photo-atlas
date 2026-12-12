"""V3 publishing checks use generated media, including deliberately private EXIF."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import ExifTags, Image

from photo_atlas import demo, library, publisher, recovery, server
from photo_atlas.__main__ import main


class PublisherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.site, self.folder = base / "db", base / "site", base / "sources"
        self.config = self.root / "publish.toml"
        self.folder.mkdir()
        self.source = self.folder / "private-owner.jpg"
        exif = Image.Exif()
        exif[272] = "Test camera"
        exif[274] = 6
        exif[315] = "private-owner"
        exif[34665] = {36867: "2026:10:11 12:34:56", 42036: "Test lens",
                       42032: "private-owner", 42033: "serial-private", 42037: "serial-private",
                       34855: 500, 33437: 4, 33434: .004, 37386: 70}
        exif[34853] = {1: "N", 2: demo.degrees(37.7156), 3: "W", 4: demo.degrees(119.6772)}
        Image.new("RGB", (3000, 1500)).save(self.source, exif=exif, comment=b"private-comment",
                                            xmp=b"<x>private-xmp</x>")
        self.original = self.source.read_bytes()
        demo.scene(2).save(self.folder / "unmapped.jpg")
        (self.folder / "movie.mp4").write_bytes(b"")
        reader = patch("photo_atlas.metadata.shutil.which", return_value=None)
        reader.start()
        self.addCleanup(reader.stop)
        library.import_files(self.root, library.scan(self.folder, self.root))
        self.warnings = io.StringIO()
        stderr = redirect_stderr(self.warnings)
        stderr.__enter__()
        self.addCleanup(stderr.__exit__, None, None, None)

    def change(self, action="publish", name="private-owner.jpg", **args):
        data = library.review(self.root)
        item = next(p for p in data["items"] if p["name"] == name)
        return library.review(self.root, dict(revision=data["revision"], action=action, id=item["id"], **args))

    def export(self, config=None):
        publisher.export(self.root, self.site, config)
        return json.loads((self.site / "photos.json").read_bytes())["photos"]

    def test_private_default_cli_revoke_and_cleanup(self):
        self.assertEqual(self.export(), [])
        self.assertIn("no exclusion zones", self.warnings.getvalue())
        self.change()
        with redirect_stdout(io.StringIO()) as text:
            main(["--library", str(self.root), "export", str(self.site)])
        self.assertIn("1 exported", text.getvalue())
        self.assertEqual(len(list(self.site.rglob("*.jpg"))), 1)
        self.change("unpublish")
        self.assertEqual(self.export(), [])
        self.assertEqual(list(self.site.rglob("*.jpg")), [])
        with self.assertRaises(ValueError):
            self.change(name="movie.mp4")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_exif_allowlist_orientation_and_static_assets(self):
        self.change()
        photo, = self.export()
        self.assertEqual(photo["date"], "2026-10-11")
        self.assertNotEqual(photo["lat"], 37.7156)
        self.assertNotEqual(photo["lon"], -119.6772)
        self.assertLess(recovery.distance(photo, dict(lat=37.7156, lon=-119.6772)), 710)
        path = self.site / photo["src"]
        with Image.open(path) as im:
            self.assertEqual(im.size, (1000, 2000))
            exif = im.getexif()
            self.assertEqual(set(exif), {272, 34665})
            self.assertEqual(exif[272], "Test camera")
            self.assertFalse(exif.get_ifd(ExifTags.IFD.GPSInfo))
            sub = exif.get_ifd(ExifTags.IFD.Exif)
            self.assertEqual(set(sub), {42036, 36867, 34855, 33437, 33434, 37386})
            self.assertEqual(sub[42036], "Test lens")
            self.assertAlmostEqual(float(sub[33434]), .004, places=5)
        payload = b"".join(p.read_bytes() for p in self.site.rglob("*") if p.is_file())
        for value in (b"private-owner", b"serial-private", b"private-comment", b"private-xmp",
                      b"12:34:56", b"37.7156", b"-119.6772", b"unmapped.jpg", str(self.root).encode()):
            self.assertNotIn(value, payload)
        self.assertIn('href="../">← Back to jamieli1201.github.io', (self.site / "index.html").read_text("utf8"))
        for name in (*server.MAP_FILES, "LICENSE.txt"):
            self.assertEqual((self.site / "vendor" / name).read_bytes(), (server.map_assets() / name).read_bytes())
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_tiny_zone_before_rounding_and_after_manual_move(self):
        self.change()
        self.change(name="unmapped.jpg")
        self.assertEqual(len(self.export()), 2)
        self.config.write_text("[[zones]]\nlat=37.7156\nlon=-119.6772\nradius_m=1\n")
        self.assertEqual(self.export(), [])
        self.change("locate", lat=10, lon=20)
        self.assertEqual(self.export(), [])
        self.assertEqual(list(self.site.rglob("*.jpg")), [])
        self.config.write_text("[[zones]]\nlat=10\nlon=20\nradius_m=1\n")
        self.assertEqual(self.export(), [])

    def test_approved_estimates_and_uncertainty(self):
        demo.generate(self.folder)
        library.import_files(self.root, library.scan(self.folder, self.root))
        state = library.review(self.root)
        library.review(self.root, dict(action="approve", trip=1, camera="Demo Camera",
                                       seconds=10806, revision=state["revision"]))
        self.change(name="Camera-1a.jpg")
        item, = self.export()
        self.assertIsNotNone(item["lat"])
        self.config.write_text("[[zones]]\nlat=37.7157\nlon=-119.6772\nradius_m=2\n")
        self.assertEqual(self.export(), [])

    def test_config_validation_and_custom_grid(self):
        self.change()
        original, = self.export()
        self.config.write_text("grid_km=10")
        custom, = self.export(self.config)
        self.assertNotEqual(custom["lon"], original["lon"])
        before = publisher.inventory(self.site)
        for bad in ["zone=[]", "grid_km=nan", "grid_km=true", "grid_km=0", "zones={}",
                    "[[zones]]\nlat=91\nlon=0\nradius_m=1", "[[zones]]\nlat=1\nlon=0\nradius_m=-1"]:
            self.config.write_text(bad)
            with self.assertRaises(ValueError):
                self.export()
        with self.assertRaises(FileNotFoundError):
            self.export(self.root / "missing.toml")
        self.assertEqual(before, publisher.inventory(self.site))

    def test_changed_source_and_reimport(self):
        self.change()
        stat = self.source.stat()
        self.source.write_bytes(self.original.replace(b"private-comment", b"changed-comment"))
        os.utime(self.source, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(self.export(), [])
        self.assertIn("skipped", self.warnings.getvalue())
        demo.scene(1).save(self.source)
        library.import_files(self.root, [self.source])
        self.assertFalse(any(p["public"] for p in library.review(self.root)["items"]))

    def test_size_limits_and_destination_guards(self):
        self.change()
        self.export()
        before = publisher.inventory(self.site)
        for limit in ("MAX_FILE", "MAX_TOTAL"):
            with patch.object(publisher, limit, 100), self.assertRaisesRegex(ValueError, "Warning"):
                self.export()
            self.assertEqual(before, publisher.inventory(self.site))
        for target in (self.folder, self.root, self.root / "public", self.root.parent):
            with self.assertRaises(ValueError):
                publisher.export(self.root, target)
        keep = self.site / "notes.txt"
        keep.write_text("keep me")
        with self.assertRaises(ValueError):
            self.export()
        self.assertEqual(keep.read_text(), "keep me")
        self.assertEqual(self.source.read_bytes(), self.original)

    def test_raw_preview_only(self):
        raw = self.folder / "synthetic.ARW"
        Image.new("RGB", (10, 10)).save(raw, "TIFF")
        with raw.open("ab") as f:
            f.write(self.original)
        library.import_files(self.root, [raw])
        self.change(name=raw.name)
        item, = self.export()
        with Image.open(self.site / item["src"]) as im:
            self.assertEqual(max(im.size), 2000)
            self.assertNotIn(34853, im.getexif())
