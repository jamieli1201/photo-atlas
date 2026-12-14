from pathlib import Path
import subprocess

import pytest
from PIL import Image

from photo_atlas import demo, metadata, saving, writer


def media(folder):
    from imageio_ffmpeg import get_ffmpeg_exe

    folder.mkdir(parents=True)
    for ext, fmt in (("ARW", "TIFF"), ("HEIC", "HEIF"), ("HIF", "HEIF"), ("jpg", "JPEG")):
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
        writer._run(["-overwrite_original", "-Keys:Model=ILCE-7RM6", "-Keys:Make=SONY", str(path)])


def faces(path):
    regions = "".join(f"""<rdf:li rdf:parseType="Resource"><mwg-rs:Type>Face</mwg-rs:Type>
    <mwg-rs:Extensions rdf:parseType="Resource"><apple-fi:ConfidenceLevel>{n}</apple-fi:ConfidenceLevel>
    </mwg-rs:Extensions></rdf:li>""" for n in [84, 97])
    xml = f"""<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Apple XMP Core 1.0">
    <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
    <rdf:Description rdf:about="" xmlns:mwg-rs="http://www.metadataworkinggroup.com/schemas/regions/"
    xmlns:apple-fi="http://ns.apple.com/faceinfo/1.0/">
    <mwg-rs:Regions rdf:parseType="Resource"><mwg-rs:RegionList><rdf:Bag>{regions}</rdf:Bag>
    </mwg-rs:RegionList></mwg-rs:Regions></rdf:Description></rdf:RDF></x:xmpmeta>""".encode()
    exif = Image.Exif()
    exif[271], exif[272] = "Apple", "iPhone 12 Pro"
    exif[34665] = {36867: "2026:06:18 12:00:06"}
    Image.new("RGB", (80, 64), "blue").save(path, format="HEIF", exif=exif.tobytes(), xmp=xml)


def snapshot(folder):
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_iphone_faces_and_formats(tmp_path):
    source = tmp_path / "旅行 photos"
    media(source)
    faces(source / "phone.HEIC")
    before = writer.inspect(source / "phone.HEIC")
    regions = {k: v for k, v in before.items() if k.endswith(":RegionExtensionsConfidenceLevel")}
    assert sorted(regions.values()) == [84, 97]
    assert before["XMP-x:XMPToolkit"] == "Apple XMP Core 1.0"
    demo.shot(source / "location.jpg", "2026:06:18 12:00:00", (-33.27713, 18.121305))
    original = snapshot(source)
    result = saving.export(saving.scan(source), tmp_path / "Downloads")
    assert not result.skipped and not result.missing
    assert original == snapshot(source)
    assert snapshot(result.path).keys() == original.keys()
    after = writer.inspect(result.path / "phone.HEIC")
    assert all(after[k] == v for k, v in regions.items())
    assert before["XMP-x:XMPToolkit"] == after["XMP-x:XMPToolkit"]
    for file in sorted(original):
        pre = writer.inspect(source / file)
        post = writer.inspect(result.path / file)
        assert post["File:ImageDataHash"] == pre["File:ImageDataHash"]
        assert post["Composite:GPSLatitude"] == pytest.approx(-33.27713, abs=.000001)
        assert post["Composite:GPSLongitude"] == pytest.approx(18.121305, abs=.000001)
        for key, value in pre.items():
            if key.startswith(("XMP-", "ExifIFD:", "IFD0:Artist", "Keys:")):
                assert post[key] == value
        if file.suffix.lower() in {".jpg", ".heic"}:
            with Image.open(source / file) as a, Image.open(result.path / file) as b:
                assert a.tobytes() == b.tobytes()
    assert (result.path / "location.jpg").read_bytes() == original[Path("location.jpg")]


def test_one_failed_write_inside_batch_keeps_going(tmp_path, monkeypatch):
    src = tmp_path / "Trip"
    demo.generate(src)
    demo.shot(src / "b.jpg", "2026:06:18 23:59:59")
    demo.shot(src / "z.jpg", "2026:06:19 00:00:01")
    original = snapshot(src)
    run = writer._run

    def fail_one(args):
        if "-o" in args:
            args = [a + ".missing" if a.endswith("middle.jpg") else a for a in args]
        return run(args)

    monkeypatch.setattr(writer, "_run", fail_one)
    result = saving.export(saving.scan(src), tmp_path / "Downloads")
    assert result.missing == 1 and not result.skipped
    assert (result.path / "middle.jpg").read_bytes() == (src / "middle.jpg").read_bytes()
    assert "GPSLatitude" in metadata.python_tags(result.path / "b.jpg")
    assert "GPSLatitude" in metadata.python_tags(result.path / "z.jpg")
    assert original == snapshot(src)
    assert not list(result.path.glob(".gps-*"))


def test_damaged_output_and_stale_sources(tmp_path, monkeypatch):
    src = tmp_path / "Trip"
    demo.generate(src)
    demo.shot(src / "later.jpg", "2026:06:19 00:00:04")
    folder = saving.scan(src)
    demo.shot(src / "later.jpg", "2026:06:21 00:00:03", model="Different")
    original = snapshot(src)
    inspect = writer.inspect_many

    def corrupt(paths):
        rows = inspect(paths)
        for path, row in rows.items():
            if path.parent.name.startswith(".gps-"):
                row["File:ImageDataHash"] = "0" * 64
        return rows

    monkeypatch.setattr(writer, "inspect_many", corrupt)
    result = saving.export(folder, tmp_path / "Downloads")
    assert result.missing == 2
    assert snapshot(result.path) == original == snapshot(src)


def test_whole_folder_collisions_and_no_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    src = tmp_path / "Trip"
    demo.generate(src)
    (src / "Sony" / "empty").mkdir(parents=True)
    (src / "Sony" / ".sidecar.xmp").write_bytes(b"keep")
    demo.shot(src / "Sony" / "no time.jpg", None)
    (src / "unreadable.jpg").write_bytes(b"not a photo")
    before = snapshot(src)
    downloads = tmp_path / "Downloads"
    for suffix in ("", " 2", " 3"):
        result = saving.export(saving.scan(src))
        assert result.path == downloads / ("Trip (with locations)" + suffix)
        assert result.missing == 2 and not result.skipped
        assert (result.path / "Sony" / "empty").is_dir()
        assert before.keys() == snapshot(result.path).keys()
        for name, data in before.items():
            if name.name != "middle.jpg":
                assert (result.path / name).read_bytes() == data
    assert snapshot(src) == before
    assert set(tmp_path.iterdir()) == {src, downloads}
    assert len(list(downloads.iterdir())) == 3


def test_missing_exiftool_and_no_gps(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "exiftool", lambda: None)
    folder = tmp_path / "Trip"
    demo.generate(folder)
    data = saving.scan(folder)
    assert len([p for p in data.photos if p.position]) == 3
    result = saving.export(data, tmp_path / "Downloads")
    assert result.missing == 1
    assert snapshot(folder) == snapshot(result.path)
    (folder / "first.jpg").unlink()
    (folder / "last.jpg").unlink()
    data = saving.scan(folder)
    assert not data.photos[0].position
    assert snapshot(folder) == snapshot(saving.export(data, tmp_path / "Downloads").path)


def test_link_not_followed_and_no_export_inside_source(tmp_path):
    src = tmp_path / "Trip"
    demo.generate(src)
    with pytest.raises(ValueError):
        saving.export(saving.scan(src), src / "Downloads")
    assert not (src / "Downloads").exists()
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "private").write_bytes(b"private")
    try:
        (src / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        return  # Windows may disallow creating symlinks.
    result = saving.export(saving.scan(src), tmp_path / "Downloads")
    assert result.skipped == 1 and not (result.path / "link").exists()


def test_84_photo_batch_and_no_new_metadata(tmp_path):
    from datetime import datetime, timedelta
    src = tmp_path / "SF"
    src.mkdir()
    start = datetime(2026, 6, 18, 23, 59, 52)
    for i in range(84):
        gps = {0: (37, -122), 83: (37.83, -121.17)}.get(i)
        demo.shot(src / f"{i:02}.jpg", (start + timedelta(seconds=i)).strftime("%Y:%m:%d %H:%M:%S"),
                  gps, model="Apple" if i % 3 else "Sony")
    original = snapshot(src)
    data = saving.scan(src)
    assert sum(p.position is not None and not p.original for p in data.photos) == 82
    progress = []
    result = saving.export(data, tmp_path / "Downloads", progress.append)
    assert result.missing == result.skipped == 0
    assert len(progress) == 84 and sorted(progress) == progress and progress[-1] == 1
    assert original == snapshot(src)
    for i, path in enumerate(sorted(result.path.iterdir())):
        tags = metadata.python_tags(path)
        assert (tags["GPSLatitude"], tags["GPSLongitude"]) == pytest.approx(
            (37 + i * .01, -122 + i * .01), abs=1e-6
        )
        assert tags["DateTimeOriginal"] == (start + timedelta(seconds=i)).strftime("%Y:%m:%d %H:%M:%S")
    assert not any(k.startswith("XMP-") for k in writer.inspect(result.path / "32.jpg"))


def test_repeated_face_values_and_toolkit_label(tmp_path):
    path = tmp_path / "phone.HEIC"
    faces(path)
    before = writer.inspect(path)
    # Reading never merges multiple region values. Renumbering copies or
    # regenerating an encoder label has no effect on the equivalence check.
    other = dict(before)
    other["XMP-x:XMPToolkit"] = "Another encoder"
    region = "XMP-mwg-rs:Copy1:RegionExtensionsConfidenceLevel"
    value = other.pop(region)
    other[region.replace("Copy1", "Copy8")] = value
    assert writer._preserved(before) == writer._preserved(other)
    other[region.replace("Copy1", "Copy8")] = 0
    assert writer._preserved(before) != writer._preserved(other)
