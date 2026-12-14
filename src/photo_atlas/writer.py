"""GPS-only edits. ExifTool reads copies and writes to disposable paths."""
from collections import Counter
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from . import metadata

# Physical pointers move as ExifTool inserts a GPS directory.
POINTER = re.compile(r":(StripOffsets|TileOffsets|PreviewImageStart|ThumbnailOffset|"
                     r"JpgFromRawStart|MediaDataOffset|OtherImageStart|MPImageStart)$")


def _run(arguments):
    exe = metadata.exiftool()
    if not exe or any("\n" in arg or "\r" in arg for arg in arguments):
        raise ValueError("Cannot run ExifTool")
    # UTF-8 argument files also support Unicode Windows paths. Each -execute
    # starts a fresh command, without paying for another Perl startup.
    return subprocess.run(
        [exe, "-config", "", "-charset", "filename=UTF8", "-@", "-"],
        input=("\n".join(arguments) + "\n").encode(), capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=600,
    ).stdout


def inspect_many(paths):
    data = _run(["-j", "-G1:4", "-a", "-s", "-n", "-api", "ImageHashType=SHA256",
                 "-api", "LargeFileSupport=1", "-all", "-ImageDataHash", *map(str, paths)])
    return {Path(row["SourceFile"]): row for row in json.loads(data) if "SourceFile" in row}


def inspect(path):
    return inspect_many([path])[path]


def _preserved(tags):
    # Keep all instances, including different confidence values for each face.
    # Copy numbers can change when a QuickTime handler is added.
    return Counter(
        (re.sub(r":Copy\d+:", ":", key), json.dumps(value, sort_keys=True))
        for key, value in tags.items()
        if key not in ("SourceFile", "XMP-x:XMPToolkit", "QuickTime:MediaDataSize")
        and not key.startswith(("System:", "Composite:")) and not POINTER.search(key)
        and not re.fullmatch(r"GPS:(?:Copy\d+:)?GPS(?:Latitude|Longitude)(?:Ref)?", key)
        and key != "Keys:GPSCoordinates"
    )


def checked(before, after, position):
    if not re.fullmatch(r"[a-fA-F0-9]{64}", str(before.get("File:ImageDataHash"))):
        return False
    if (not after.get("Composite:ImageSize") or any(k.endswith(":Error") for k in after)
            or _preserved(before) - _preserved(after)):
        return False
    return all(math.isclose(float(after["Composite:GPS" + name]), expected, abs_tol=1e-6)
               for name, expected in zip(("Latitude", "Longitude"), position))


def _gps(path, position):
    lat, lon = position
    if path.suffix.lower() in metadata.VIDEO:
        return [f"-Keys:GPSCoordinates={lat:.9f} {lon:.9f}"]
    return [f"-GPS:GPSLatitude={abs(lat):.9f}", "-GPS:GPSLatitudeRef=" + ("S" if lat < 0 else "N"),
            f"-GPS:GPSLongitude={abs(lon):.9f}", "-GPS:GPSLongitudeRef=" + ("W" if lon < 0 else "E")]


def add_locations(folder, edits):
    """Return paths actually updated. On any failure the untouched copy stays."""
    if not edits or not metadata.exiftool():
        return set()
    success = set()
    try:
        with TemporaryDirectory(dir=folder, prefix=".gps-", ignore_cleanup_errors=True) as tmp:
            before = inspect_many(list(edits))
            args, staged = [], {}
            for i, (path, position) in enumerate(edits.items()):
                if path not in before or any(k.endswith(":Error") for k in before[path]):
                    continue
                target = Path(tmp) / (str(i) + path.suffix)
                staged[target] = path
                if args:
                    args.append("-execute")
                args.extend(["-charset", "filename=UTF8", "-api", "LargeFileSupport=1",
                             "-P", *_gps(path, position), "-o", str(target), str(path)])
            if not args:
                return success
            _run(args)
            available = [p for p in staged if p.is_file()]
            after = inspect_many(available) if available else {}
            for target, path in staged.items():
                try:
                    if checked(before[path], after[target], edits[path]):
                        shutil.copystat(path, target)
                        target.replace(path)
                        success.add(path)
                except (OSError, ValueError, KeyError, TypeError, OverflowError):
                    continue
    except (OSError, subprocess.SubprocessError):
        return success
    except (ValueError, TypeError, KeyError):
        # Isolate an unreadable argument or malformed batch result.
        if len(edits) > 1:
            for path, pos in edits.items():
                if path not in success:
                    success.update(add_locations(folder, {path: pos}))
    return success
