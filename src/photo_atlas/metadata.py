"""Only read source media. All decoded previews are returned in memory."""
import io
import json
import math
import mmap
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from PIL import ExifTags, Image, ImageOps

from .video import read_video

try:
    import exifread
except ImportError:
    exifread = None

try:
    from pillow_heif import register_heif_opener
except ImportError:
    register_heif_opener = None
else:
    register_heif_opener()

VIDEO = {".mp4", ".mov"}
SUPPORTED = VIDEO | {".jpg", ".jpeg", ".arw", ".heic", ".heif"}
TAGS = ("Make", "Model", "LensModel", "FocalLength", "ExposureTime", "FNumber",
        "ISO", "DateTimeOriginal", "OffsetTimeOriginal", "CreateDate", "GPSLatitude",
        "GPSLongitude", "GPSLatitudeRef", "GPSLongitudeRef", "Duration",
        "Orientation", "CreationDate", "Rating")
NAMES = {"ISOSpeedRatings": "ISO", "PhotographicSensitivity": "ISO",
         "DateTimeDigitized": "CreateDate"}
IMAGE_ERRORS = (OSError, ValueError, TypeError, SyntaxError, KeyError, Image.DecompressionBombError)


def python_reader() -> str:
    parts = ["Pillow"]
    if exifread:
        parts.insert(0, "ExifRead")
    if register_heif_opener:
        parts.append("pillow-heif")
    return " + ".join(parts)


def exiftool():
    from . import runtime
    import sys
    if runtime.app_dir:
        path = Path(sys.prefix) / "exiftool" / ("exiftool.exe" if sys.platform == "win32" else "exiftool")
        return str(path) if path.is_file() else None
    return shutil.which("exiftool")


def preferred_reader() -> str:
    return "ExifTool" if exiftool() else python_reader()


def external_tags(paths: list[Path]) -> dict:
    """Batch read only the fields we need. Missing entries use the Python reader."""
    exe = exiftool()
    if not exe or not paths:
        return {}
    args = [exe, "-config", "", "-j", "-n", "-charset", "filename=UTF8", "-api", "LargeFileSupport=1"]
    args.extend("-" + tag for tag in TAGS)
    # UTF-8 argument files work with non-ASCII filenames on Windows. A name
    # containing a line break must use the Python fallback, never a second arg.
    names = [str(path.resolve()) for path in paths if not {"\n", "\r"}.intersection(str(path))]
    if not names:
        return {}
    try:
        proc = subprocess.run(args + ["-@", "-"], input=("\n".join(names) + "\n").encode(),
                              capture_output=True, timeout=120,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        rows = json.loads(proc.stdout)
        return {Path(row["SourceFile"]).resolve(): row for row in rows
                if "SourceFile" in row and not row.get("Error")}
    except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
        return {}


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None


def gps_degrees(values, ref):
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", "ignore")
    ref = str(ref).strip("\x00 ").upper()
    if ref not in ("N", "S", "E", "W") or not isinstance(values, (tuple, list)) or len(values) != 3:
        return None
    parts = [number(x) for x in values]
    if None in parts or not (0 <= parts[1] < 60 and 0 <= parts[2] < 60):
        return None
    degrees = parts[0] + parts[1] / 60 + parts[2] / 3600
    return -degrees if ref in ("S", "W") else degrees


def python_tags(path: Path) -> dict:
    if path.suffix.lower() in VIDEO:
        return read_video(path)
    result = {}
    if exifread:
        try:
            with path.open("rb") as stream:
                raw = exifread.process_file(stream, details=False)
            for key, item in raw.items():
                name = key.rsplit(" ", 1)[-1]
                name = NAMES.get(name, name)
                if name in TAGS and not name.startswith("GPS"):
                    value = item.values
                    if isinstance(value, list):
                        value = value[0] if value else None
                    result[name] = value
            for name in ("GPSLatitude", "GPSLongitude"):
                value = raw.get("GPS " + name)
                ref = raw.get("GPS " + name + "Ref")
                if value and ref:
                    result[name] = gps_degrees(value.values, ref.values)
        except Exception:
            # ExifRead can raise format-specific exceptions for malformed maker notes.
            pass
    try:
        with Image.open(path) as image:
            exif = image.getexif()
            fields = {**exif, **exif.get_ifd(ExifTags.IFD.Exif)}
            for key, value in fields.items():
                tag = "Rating" if key == 18246 else ExifTags.TAGS.get(key)
                name = NAMES.get(tag, tag)
                if name in TAGS and not name.startswith("GPS"):
                    result[name] = value
            gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
            if gps:
                result["GPSLatitude"] = gps_degrees(gps.get(2), gps.get(1))
                result["GPSLongitude"] = gps_degrees(gps.get(4), gps.get(3))
    except IMAGE_ERRORS:
        pass
    return result


def capture(tags: dict) -> tuple[str | None, str | None]:
    for field in ("DateTimeOriginal", "CreationDate", "CreateDate"):
        raw = str(tags.get(field, "")).strip()
        match = re.match(r"^(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d:\d\d:\d\d)", raw)
        if not match:
            continue
        year, month, day, clock = match.groups()
        try:
            stamp = datetime.fromisoformat(f"{year}-{month}-{day}T{clock}")
        except ValueError:
            continue
        zone = re.search(r"(Z|[+-]\d\d:?\d\d)$", raw)
        offset = zone.group() if zone else tags.get("OffsetTimeOriginal")
        return stamp.isoformat(), str(offset) if offset else None
    return None, None


def normalize(tags: dict) -> dict:
    lat, lon = (number(tags.get(k)) for k in ("GPSLatitude", "GPSLongitude"))
    if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
        lat = lon = None
    else:
        if tags.get("GPSLatitudeRef") == "S":
            lat = -abs(lat)
        if tags.get("GPSLongitudeRef") == "W":
            lon = -abs(lon)
    taken, offset = capture(tags)
    return {
        "taken": taken, "offset": offset, "lat": lat, "lon": lon,
        "camera": str(tags.get("Model") or tags.get("Make") or "").strip("\x00 "),
        "lens": str(tags.get("LensModel") or "").strip("\x00 "),
        "focal": number(tags.get("FocalLength")), "aperture": number(tags.get("FNumber")),
        "shutter": number(tags.get("ExposureTime")), "iso": number(tags.get("ISO")),
        "duration": number(tags.get("Duration")),
    }


def raw_preview(path: Path, orientation) -> Image.Image | None:
    """Pick the largest decodable embedded JPEG, without demosaicing the ARW."""
    best = None
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        pos = 0
        for _ in range(32):
            pos = data.find(b"\xff\xd8\xff", pos)
            if pos < 0:
                break
            start = pos
            pos += 3
            # Pillow stops at the end of the JPEG, even if other TIFF data follows.
            try:
                with Image.open(io.BytesIO(data[start:start + 24_000_000])) as source:
                    if best is None or source.width * source.height > best.width * best.height:
                        source.load()
                        if orientation and 274 not in source.getexif():
                            source.getexif()[274] = int(orientation)
                        best = ImageOps.exif_transpose(source)
            except IMAGE_ERRORS:
                continue
    return best


def thumbnail(path: Path, tags: dict) -> bytes | None:
    if path.suffix.lower() in VIDEO:
        return None
    try:
        if path.suffix.lower() == ".arw":
            image = raw_preview(path, number(tags.get("Orientation")))
            if image is None:
                return None
        else:
            with Image.open(path) as source:
                source.draft("RGB", (880, 880))
                source.thumbnail((880, 880))
                image = ImageOps.exif_transpose(source)
        image.thumbnail((880, 880))
        image = image.convert("RGB")
        image.info.clear()
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=84)
        return buffer.getvalue()
    except IMAGE_ERRORS:
        return None
