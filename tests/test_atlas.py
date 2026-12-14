from datetime import datetime
import io
import json

from PIL import Image
import pytest

from photo_atlas import demo, metadata, saving
from photo_atlas.video import read_video


def test_phone_and_sony_across_days_at_any_distance(tmp_path):
    demo.shot(tmp_path / "a.jpg", "2026:06:18 23:45:00", (35, -118), "-07:00")
    demo.shot(tmp_path / "b.jpg", "2026:06:19 02:45:00", (38, -115), "-07:00")
    demo.shot(tmp_path / "same-phone.jpg", "2026:06:19 00:45:00", offset="-07:00")
    demo.shot(tmp_path / "camera.jpg", "2026:06:19 01:15:00", model="ILCE-7RM6")
    demo.shot(tmp_path / "UTC.jpg", "2026:06:19 08:45:00", offset="+00:00")
    demo.shot(tmp_path / "before.jpg", "2026:01:01 15:00:00")
    demo.shot(tmp_path / "after.jpg", "2027:01:01 00:00:00")
    demo.shot(tmp_path / "undated.jpg", None)
    demo.shot(tmp_path / "keep.jpg", None, (61, 12))
    data = saving.scan(tmp_path)
    pins = {p.path.stem: p.position for p in data.photos}
    assert pins == {"a": (35, -118), "b": (38, -115), "same-phone": (36, -117),
                    "camera": (36.5, -116.5), "UTC": (37, -116), "before": (35, -118),
                    "after": (38, -115), "undated": None, "keep": (61, 12)}
    assert sum(p.original for p in data.photos) == 3


def test_dateline_duplicate_times_and_undated_source(tmp_path):
    demo.shot(tmp_path / "a.jpg", "2026:01:01 00:00:00", (0, 179))
    demo.shot(tmp_path / "b.jpg", "2026:01:01 00:00:00", (5, 20))
    demo.shot(tmp_path / "c.jpg", "2026:01:01 00:00:00")
    demo.shot(tmp_path / "d.jpg", "2026:01:01 01:00:00")
    demo.shot(tmp_path / "e.jpg", "2026:01:01 02:00:00", (0, -179))
    data = saving.scan(tmp_path)
    assert data.photos[2].position == (0, 179)
    assert data.photos[3].position == (0, -180)
    for photo in data.photos:
        if photo.original:
            photo.taken = None
    saving.place(data.photos)
    assert data.photos[3].position == (0, 179)


def test_metadata_errors():
    for lat, lon in [(None, 1), (94, 90), (44, -181), (float("nan"), 1)]:
        data = metadata.normalize(dict(GPSLatitude=lat, GPSLongitude=lon))
        assert data["lat"] is data["lon"] is None
    assert metadata.normalize(dict(GPSLatitude=0, GPSLongitude=0))["lat"] == 0
    assert metadata.gps_degrees([20, 30, 0], "S") == -20.5
    assert metadata.gps_degrees([37, 2, 60], "N") == pytest.approx(37.05)
    assert metadata.gps_degrees([37, 2, 61], "N") is None
    assert metadata.capture({"DateTimeOriginal": "2026:06:10 18:30:10-04:00"}) == (
        "2026-06-10T18:30:10", "-04:00")
    assert metadata.capture({"DateTimeOriginal": "bad", "CreateDate": "2026:04:01 03:20:01",
                             "OffsetTime": "+08:00"}) == ("2026-04-01T03:20:01", "+08:00")


def test_exiftool_batch_and_partial_fallback(tmp_path, monkeypatch):
    for name in ("a", "b"):
        demo.shot(tmp_path / (name + ".jpg"), "2026:06:18 03:00:00")
    result = json.dumps([{"SourceFile": str(tmp_path / "a.jpg"), "GPSLatitude": 38, "GPSLongitude": -120},
                         {"SourceFile": str(tmp_path / "b.jpg"), "Error": "Unreadable"}])
    monkeypatch.setattr(metadata, "exiftool", lambda: "exiftool")
    from unittest.mock import Mock
    run = Mock()
    run.return_value.stdout = result.encode()
    monkeypatch.setattr(metadata.subprocess, "run", run)
    a, b = saving.scan(tmp_path).photos
    run.assert_called_once()
    assert "-n" in run.call_args.args[0]
    assert a.position == b.position == (38, -120) and b.taken


def test_python_heic_and_embedded_arw(tmp_path, monkeypatch):
    monkeypatch.setattr(metadata, "exiftool", lambda: None)
    exif = Image.Exif()
    exif[34853] = {1: "N", 2: demo.degrees(51.2), 3: "E", 4: demo.degrees(12.1)}
    phone = tmp_path / "phone.HEIC"
    Image.new("RGB", (80, 50)).save(phone, format="HEIF", exif=exif.tobytes())
    assert saving.scan(tmp_path).photos[0].position == pytest.approx((51.2, 12.1))
    assert metadata.thumbnail(phone)
    path = tmp_path / "sony.ARW"
    Image.new("RGB", (12, 10)).save(path, format="TIFF")
    with path.open("ab") as stream:
        Image.new("RGB", (720, 480)).save(stream, format="JPEG")
    with Image.open(io.BytesIO(metadata.thumbnail(path))) as image:
        assert image.size == (720, 480)


def test_video_atoms_skip_payload(tmp_path):
    def block(key, data):
        return (8 + len(data)).to_bytes(4, "big") + key + data
    seconds = int((datetime(2026, 1, 1) - datetime(1904, 1, 1)).total_seconds())
    for ext, width in (("mp4", 4), ("MOV", 8)):
        header = bytes([int(width == 8), 0, 0, 0]) + seconds.to_bytes(width, "big") * 2
        header += (1000).to_bytes(4, "big") + (1500).to_bytes(width, "big")
        user = block(b"udta", block(b"\xa9xyz", b"+37.7156-119.6772/"))
        video = block(b"mdat", b"synthetic") + block(b"moov", block(b"mvhd", header) + user)
        path = tmp_path / ("film." + ext)
        path.write_bytes(video)
        info = read_video(path)
        assert info["CreateDate"] == "2026:01:01 00:00:00"
        assert info["Duration"] == 1.5
        assert info["GPSLongitude"] == pytest.approx(-119.6772)
