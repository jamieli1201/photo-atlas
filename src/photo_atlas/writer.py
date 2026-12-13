"""Write only to disposable staging files. Reject media or unrelated tag changes."""

from datetime import datetime, timezone
import json
import math
import re
import subprocess

from PIL import Image

from . import metadata
from .video import read_video


def run(path, *args):
    exe = metadata.exiftool()
    if not exe:
        raise ValueError("Saving needs ExifTool. Use the desktop installer or install ExifTool.")
    if any(c in str(path) for c in "\n\r"):
        raise ValueError("A file name contains a line break.")
    result = subprocess.run(
        [exe, "-config", "", "-charset", "filename=UTF8", "-api", "LargeFileSupport=1",
         *args, "-@", "-"], input=(str(path.absolute()) + "\n").encode(), capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=1800,
    )
    if result.returncode or result.stderr.strip():
        detail = result.stderr.decode("utf8", "replace").split(" - ")[0]
        raise ValueError(f"Cannot safely edit {path.name}. {detail[:180]}")
    return result.stdout


def inspect(path):
    tags, = json.loads(run(path, "-j", "-G1:4", "-a", "-s", "-n", "-api", "ImageHashType=SHA256",
                           "-all", "-ImageDataHash"))
    # Multiple tracks may carry the same field. Copy numbers change when
    # QuickTime adds a metadata handler, so compare their values as a set.
    normalized = {}
    for key, value in tags.items():
        key = re.sub(r":Copy[0-9]+:", ":", key)
        if ":Handler" in key:
            key += "=" + str(value)
        if key in normalized and value != normalized[key]:
            raise ValueError(f"Conflicting copies of {key} in {path.name}.")
        normalized[key] = value
    tags = normalized
    if (not re.fullmatch(r"[a-f0-9]{64}", str(tags.get("File:ImageDataHash")), re.I)
            or not tags.get("Composite:ImageSize")
            or any(k.endswith((":Error", ":Warning")) for k in tags)):
        raise ValueError(f"Cannot verify the contents of {path.name}.")
    if path.suffix.lower() in metadata.VIDEO:
        if not read_video(path).get("Duration"):
            raise ValueError(f"Cannot open {path.name} as a movie.")
    elif path.suffix.lower() != ".arw":
        with Image.open(path) as image:
            image.load()
    elif tags.get("File:FileType") != "ARW":
        raise ValueError(f"Cannot identify {path.name} as a Sony RAW file.")
    return tags


def changes(tags, item, video):
    fields = {}
    if item["position"]:
        lat, lon = item["position"]
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("Check the pin on the map.")
        if video:
            coord = f"{lat:.9f} {lon:.9f}"
            for group in ("Keys", "UserData", "ItemList"):
                key = group + ":GPSCoordinates"
                if group == "Keys" or key in tags:
                    # Keep an existing altitude component.
                    tail = str(tags.get(key, "")).split()[2:3]
                    fields[key] = " ".join([coord, *tail])
            accuracy = "Keys:LocationAccuracyHorizontal"
        else:
            for name, value, refs in (("Latitude", lat, "NS"), ("Longitude", lon, "EW")):
                tag = "GPS:GPS" + name
                fields[tag] = f"{abs(value):.9f}"
                fields[tag + "Ref"] = refs[value < 0]
                if "XMP-exif:GPS" + name in tags:
                    fields["XMP-exif:GPS" + name] = f"{abs(value):.9f}" + refs[value < 0]
            accuracy = "GPS:GPSHPositioningError"
        if item["radius"] is not None:
            fields[accuracy] = max(1, math.ceil(item["radius"]))
    if item["time"]:
        dt = datetime.fromisoformat(item["time"])
        fmt = "%Y:%m:%d %H:%M:%S"
        wall = dt.strftime(fmt)
        if video:
            old = str(tags.get("Keys:CreationDate", ""))
            suffix = old[19:] or item.get("zone") or "+00:00"
            fields["Keys:CreationDate"] = wall + suffix
            utc = datetime.fromisoformat(item["time"] + suffix)
            if utc.tzinfo:
                utc = utc.astimezone(timezone.utc)
            fields["QuickTime:CreateDate"] = utc.strftime(fmt)
            for field in ("TrackCreateDate", "MediaCreateDate"):
                if any(k.endswith(":" + field) for k in tags):
                    fields["QuickTime:" + field] = utc.strftime(fmt)
        else:
            fields["ExifIFD:DateTimeOriginal"] = wall
            fields["ExifIFD:CreateDate"] = wall
        for key in ("XMP-exif:DateTimeOriginal", "XMP-xmp:CreateDate", "ExifIFD:DateTimeOriginal",
                    "UserData:DateTimeOriginal"):
            if key in tags:
                fields[key] = wall + str(tags[key])[19:]
    return fields


def write(path, item):
    before = inspect(path)
    video = path.suffix.lower() in metadata.VIDEO
    edits = changes(before, item, video)
    run(path, "-overwrite_original", "-P", *(f"-{k}={v}" for k, v in edits.items()))
    after = inspect(path)
    for k, v in before.items():
        # ExifTool recalculates derived values and physical offsets when adding tags.
        if (k == "SourceFile" or k.startswith(("System:", "Composite:")) or k in edits
                or k == "QuickTime:MediaDataSize" or re.search(
                    r":(StripOffsets|TileOffsets|PreviewImageStart|ThumbnailOffset|"
                    r"JpgFromRawStart|MediaDataOffset|OtherImageStart)$", k)
                or (item["time"] and video and k.endswith((":TrackCreateDate", ":MediaCreateDate")))):
            continue
        if after.get(k) != v:
            raise ValueError(f"{path.name} changed unexpectedly ({k}). Save stopped.")
    if item["position"]:
        for field, expected in zip(("GPSLatitude", "GPSLongitude"), item["position"]):
            actual = after.get("Composite:" + field)
            if actual is None or not math.isclose(float(actual), expected, abs_tol=1e-6):
                raise ValueError(f"Could not verify the location in {path.name}.")
        for key in ("GPS:GPSHPositioningError", "Keys:LocationAccuracyHorizontal"):
            if key in edits and float(after.get(key, -1)) != edits[key]:
                raise ValueError(f"Could not verify the location accuracy in {path.name}.")
    if item["time"]:
        for k, value in edits.items():
            if k.endswith(("Date", "DateTimeOriginal")):
                values = ([v for t, v in after.items() if t.endswith(":" + k.split(":")[1])]
                          if k in ("QuickTime:TrackCreateDate", "QuickTime:MediaCreateDate")
                          else [after.get(k)])
                if not values or any(str(v)[:19] != value[:19] for v in values):
                    raise ValueError(f"Could not verify the capture time in {path.name}.")
    return {k: [before.get(k), v] for k, v in edits.items()}
