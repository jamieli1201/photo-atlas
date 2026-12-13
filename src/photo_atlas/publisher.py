"""Build a standalone gallery from a single, private library snapshot."""
import hashlib
import io
import json
import math
import re
import shutil
import sys
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageOps
from PIL.TiffImagePlugin import IFDRational

from .jobs import progress
from . import library, metadata, recovery, server

MAX_FILE = 50_000_000
MAX_TOTAL = 300_000_000
PUBLIC = Path(__file__).parent / "public"
STAMP = "atlas-files.json"


def settings(path):
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    if config.keys() - {"grid_km", "zones"}:
        raise ValueError("Only grid_km and [[zones]] are supported in publish.toml.")

    def valid(n, low, high):
        return type(n) in (int, float) and low <= n <= high

    step = config.get("grid_km", 1)
    if not valid(step, 0.1, 100):
        raise ValueError("grid_km must be between 0.1 and 100.")
    zones = config.get("zones", [])
    if not isinstance(zones, list):
        raise ValueError("Use [[zones]] for each exclusion circle.")
    for zone in zones:
        if (not isinstance(zone, dict) or set(zone) != {"lat", "lon", "radius_m"}
                or not valid(zone["lat"], -90, 90) or not valid(zone["lon"], -180, 180)
                or not valid(zone["radius_m"], 0.01, 21_000_000)):
            raise ValueError("Each zone needs valid lat, lon and positive radius_m.")
    return step, zones


def rounded(point, step):
    if point["lat"] is None:
        return {"lat": None, "lon": None}
    # Use the rounded latitude for band width. Otherwise longitude spacing
    # itself would disclose the exact latitude.
    delta = step / 111.195
    lat = max(-90, min(90, round(point["lat"] / delta) * delta))
    columns = max(1, round(360 * math.cos(math.radians(lat)) / delta))
    lon = 360 * round(point["lon"] * columns / 360) / columns
    return {"lat": round(lat, 5), "lon": round((lon + 180) % 360 - 180, 5)}


def excluded(item, original, pin, zones):
    if item["lat"] is None:
        return bool(zones)
    for zone in zones:
        radius = zone["radius_m"]
        if (recovery.distance(item, zone) <= radius + (item["radius"] or 0)
                or recovery.distance(pin, zone) <= radius
                or original["lat"] is not None and recovery.distance(original, zone) <= radius):
            return True
    return False


def details(item):
    # Rebuild EXIF from normalized fields only. Never reuse source IFDs,
    # thumbnails, comments, maker notes, ICC, IPTC or XMP blocks.
    fields = {k: item[k] for k in ("camera", "lens", "focal", "aperture", "shutter", "iso")
              if item[k]}
    # Free-text EXIF fields must not smuggle library paths or local map URLs.
    for key in ("camera", "lens"):
        if re.search(r"(?i)(?:[a-z]+://|localhost|127\.0\.0\.1|\.pmtiles|\[::1\])", fields.get(key, "")):
            del fields[key]
    exif = Image.Exif()
    sub = {}
    if fields.get("camera"):
        exif[272] = fields["camera"]
    if fields.get("lens"):
        sub[42036] = fields["lens"]
    if item["taken"]:
        fields["date"] = item["taken"][:10]
        sub[36867] = fields["date"].replace("-", ":") + " 00:00:00"
    for key, tag in (("focal", 37386), ("aperture", 33437), ("shutter", 33434)):
        if item[key] and 0 < item[key] < 1e7:
            sub[tag] = IFDRational(item[key])
    if item["iso"] and 0 < item["iso"] <= 65535:
        sub[34855] = int(item["iso"])
    if sub:
        exif[34665] = sub
    return fields, exif


def render(original, exif):
    path = Path(original["path"])
    if path.is_symlink():
        raise ValueError("Source became a link")
    if path.suffix.lower() == ".arw":
        tags = metadata.external_tags([path]).get(path) or metadata.python_tags(path)
        image = metadata.raw_preview(path, metadata.number(tags.get("Orientation")))
        if image is None:
            raise ValueError("No embedded preview")
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    else:
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as source:
            source.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
            image = ImageOps.exif_transpose(source)
    if digest != original["digest"]:
        raise ValueError("Original changed")
    image.thumbnail((2000, 2000), Image.Resampling.LANCZOS)
    clean = image.convert("RGB")
    clean.info.clear()
    output = io.BytesIO()
    clean.save(output, "JPEG", quality=85, optimize=True, exif=exif)
    # Identify displayed content independently of timestamps, tags and filenames.
    pixel_hash = hashlib.sha256(str(clean.size).encode("ascii"))
    pixel_hash.update(clean.tobytes())
    return output.getvalue(), pixel_hash.digest()


def inventory(folder):
    folder = folder.resolve()
    files = {}
    for path in folder.rglob("*"):
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("Choose an export folder without links.")
        if path.is_dir():
            if path.relative_to(folder).as_posix() not in ("photos", "vendor"):
                raise ValueError("Unexpected folder in export. Choose a new destination.")
        elif path.name != STAMP or path.parent != folder:
            with path.open("rb") as stream:
                files[path.relative_to(folder).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def check_destination(folder):
    if not folder.exists() or (folder.is_dir() and not any(folder.iterdir())):
        return
    marker = folder / STAMP
    if (not marker.is_symlink() and marker.is_file()
            and json.loads(marker.read_text("utf-8")) == inventory(folder)):
        return
    raise ValueError("Choose an empty folder or an unchanged Photo Atlas export.")


def safe_edge(a, b, zones):
    """Conservatively reject intersecting bounding boxes, even between fixes.

    The shorter longitude arc and endpoint latitudes bound both screen-linear
    and Mercator lines. A spherical cap touching a pole spans all longitudes.
    Skip antimeridian and polar edges in public views to avoid projection seams.
    """
    if abs(a["lon"] - b["lon"]) >= 180 or max(abs(a["lat"]), abs(b["lat"])) > 85:
        return False
    for z in zones:
        angle = (z["radius_m"] + 2) / 6371000
        extent = math.degrees(angle)
        if (min(a["lat"], b["lat"]) > z["lat"]+extent
                or max(a["lat"], b["lat"]) < z["lat"]-extent):
            continue
        if abs(z["lat"]) + extent >= 90:
            return False
        span = math.degrees(math.asin(min(1, math.sin(angle)/math.cos(math.radians(z["lat"])))))
        left, right = sorted([a["lon"], b["lon"]])
        if any(left-span <= z["lon"]+k <= right+span for k in (-360, 0, 360)):
            return False
    return True


def simplify(points, step, zones):
    """Iterative Douglas–Peucker on grid coordinates. Recheck every shortcut."""
    keep = {0, len(points)-1}
    stack = [(0, len(points)-1)]
    while stack:
        i, j = stack.pop()
        if j-i <= 1:
            continue
        a, b = points[i], points[j]
        scale = math.cos(math.radians(a["lat"]))
        x, y = (b["lon"]-a["lon"])*scale, b["lat"]-a["lat"]
        norm = x*x + y*y

        def deviation(k):
            u, v = (points[k]["lon"]-a["lon"])*scale, points[k]["lat"]-a["lat"]
            f = max(0, min(1, (x*u+y*v)/norm)) if norm else 0
            return math.hypot(u-f*x, v-f*y) * 111.195

        k = max(range(i+1, j), key=deviation)
        if deviation(k) > step*.75 or not safe_edge(a, b, zones):
            keep.add(k)
            stack.extend([(i, k), (k, j)])
    return [points[k] for k in sorted(keep)]


def public_routes(rows, tracks, step, zones):
    from .explorer import MAX_LINK
    from collections import defaultdict
    trips = defaultdict(list)
    for row in rows:
        if row["taken"] and row["lat"] is not None:
            trips[row["trip"]].append(row)
    result = []

    def emit(points, source):
        # Never join the two sides of a rejected edge. Round before simplifying
        # so the number and density of the original samples stay private.
        path = []
        for a, b in zip(points, points[1:]):
            p, q = rounded(a, step), rounded(b, step)
            if not (safe_edge(a, b, zones) and safe_edge(p, q, zones)):
                if len(path) > 1:
                    result.append(dict(source=source, points=simplify(path, step, zones)))
                path = []
                continue
            if not path:
                path.append(p)
            if q != p:
                path.append(q)
        if len(path) > 1:
            result.append(dict(source=source, points=simplify(path, step, zones)))

    for key, photos in trips.items():
        if len(photos) < 2:
            continue
        start, end = recovery.seconds(photos[0]), recovery.seconds(photos[-1])
        if start >= end:
            continue
        if tracks.get(key):
            # Keep a recording only if it passes a published shot at the
            # corresponding time. Don't disclose unrelated files between trips.
            from bisect import bisect_left
            times = [recovery.seconds(p) for p in photos]
            for pts, _, _ in tracks[key]:
                window = [p for p in pts if start <= p["t"] <= end]
                if len(window) < 2:
                    continue
                stamps = [p["t"] for p in pts]
                for i in range(bisect_left(times, stamps[0]), len(times)):
                    if times[i] > stamps[-1]:
                        break
                    pos = max(1, bisect_left(stamps, times[i]))
                    a, b = pts[pos-1], pts[pos]
                    f = (times[i]-a["t"])/(b["t"]-a["t"])
                    near = dict(lat=a["lat"]+f*(b["lat"]-a["lat"]),
                                lon=a["lon"]+f*((b["lon"]-a["lon"]+180)%360-180))
                    if recovery.distance(near, photos[i]) <= 200:
                        emit(window, "GPX")
                        break
        else:
            # Estimated lines can use only photos actually written to this export.
            for a, b in zip(photos, photos[1:]):
                dt = recovery.seconds(b)-recovery.seconds(a)
                if 0 < dt <= MAX_LINK and recovery.distance(a, b) <= recovery.MAX_SPEED * dt:
                    emit([a, b], "Estimated")
    return result


def build(db, stage, step, zones, routes=False):
    static = server.ASSETS
    (stage / "vendor").mkdir()
    (stage / "photos").mkdir()
    for name in (*server.MAP_FILES, "LICENSE.txt"):
        shutil.copyfile(static / "vendor" / name, stage / "vendor" / name)
    for name in ("index.html", "gallery.js", "style.css"):
        shutil.copyfile(PUBLIC / name, stage / name)
    for name in ("map.js", "mark.svg", "favicon.ico"):
        shutil.copyfile(static / name, stage / name)
    originals = {row["id"]: row for row in db.execute(
        "SELECT id,path,lat,lon,digest FROM media JOIN public_photos ON media_id=id WHERE kind='photo'")}
    photos = []
    skipped = blocked = total = 0
    # Automatic trips use the same pins as the viewer. Even in manual
    # trips, check strong visual evidence for possible zone conflicts.
    from . import visual
    snapshot = recovery.snapshot(db, library.PUBLIC_COLUMNS, use_visual=False, zone_checks=bool(zones))
    timeline = snapshot["items"]
    written = []
    seen = {}
    withheld = set()
    duplicates = 0
    for item in timeline:
        original = originals.get(item["id"])
        if original is None:
            continue
        progress("Preparing public photos", len(photos)+duplicates+blocked+skipped, len(originals))
        pin = rounded(item, step)
        risky = (item["confidence"] != "Verified" and
                 any(recovery.distance(h, z) <= z["radius_m"] + 600
                     for h in visual.usable(item) for z in zones))
        # A visual refinement must not move a time-based estimate out of a
        # protected area and make a previously hidden photo publishable.
        prior = item.get("time_estimate")
        restricted = (risky or excluded(item, original, pin, zones)
                      or (prior is not None and excluded(prior, original, rounded(prior, step), zones)))
        try:
            fields, exif = details(item)
            jpg, content = render(original, exif)
        except metadata.IMAGE_ERRORS as exc:
            print(f"Warning: skipped {item['name']} ({exc}). Check the original and reimport.",
                  file=sys.stderr)
            skipped += 1
            continue
        if restricted:
            blocked += 1
            # A second marked copy cannot bypass a known exclusion by losing its GPS.
            if risky or item["lat"] is not None:
                withheld.add(content)
            continue
        if content in seen:
            duplicates += 1
            i = seen[content]
            # Input is chronological. Preserve the first image, date and settings.
            # Only copy a later location if it is more reliable.
            old = written[i]
            if ((item["confidence"] == "Verified" and old["confidence"] != "Verified")
                    or (old["lat"] is None and item["lat"] is not None)):
                photos[i].update(pin)
                # Never combine the time of one copy and the position of another
                # into a fictional public track anchor.
                written[i] = {**old, "confidence": item["confidence"], **pin, "mixed": True}
            continue
        seen[content] = len(photos)
        name = hashlib.sha256(jpg).hexdigest()[:24] + ".jpg"
        target = stage / "photos" / name
        if not target.exists():
            total += len(jpg)
            check_size(len(jpg), total)
            target.write_bytes(jpg)
        photos.append(dict(src="./photos/" + name, **pin, **fields))
        written.append(item)
    if withheld:
        omit = {seen[h] for h in withheld if h in seen}
        blocked += len(omit)
        written = [row for i,row in enumerate(written) if i not in omit]
        photos = [row for i,row in enumerate(photos) if i not in omit]
        keep = {p["src"] for p in photos}
        for image in (stage / "photos").glob("*.jpg"):
            if "./photos/" + image.name not in keep:
                image.unlink()
    data = {"grid_km": step, "photos": photos}
    if routes:
        data["routes"] = public_routes([p for p in written if not p.get("mixed")], snapshot["tracks"], step, zones)
    (stage / "photos.json").write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
    (stage / STAMP).write_text(json.dumps(inventory(stage), sort_keys=True), encoding="utf-8")
    sizes = [p.stat().st_size for p in stage.rglob("*") if p.is_file()]
    check_size(max(sizes), sum(sizes))
    return (f"{len(photos)} exported · {duplicates} merged · {blocked} excluded · "
            f"{skipped} skipped · {sum(sizes)/1e6:.2f} MB")


def check_size(largest, total):
    if largest > MAX_FILE or total >= MAX_TOTAL:
        raise ValueError("Warning: export exceeds the 50 MB file or 300 MB site limit. "
                         "Select fewer photos. Previous output unchanged.")


def export(root: Path, output: Path, config=None, *, routes=False, expected=None):
    root = root.expanduser().resolve()
    output = output.expanduser()
    if output.is_symlink() or getattr(output, "is_junction", lambda: False)():
        raise ValueError("Choose an export destination without links.")
    output = output.resolve()
    if root.is_relative_to(output) or output.is_relative_to(root):
        raise ValueError("Keep the export separate from the private library.")
    if not (root / "atlas.sqlite3").is_file():
        raise ValueError("No library found. Import photos first.")
    path = config.expanduser() if config else root / "publish.toml"
    try:
        step, zones = settings(path)
    except FileNotFoundError:
        if config or path.is_symlink():
            raise
        step, zones = 1, []
    if not zones:
        print("Warning: no exclusion zones set. Review public photos before publishing.", file=sys.stderr)

    with closing(library.connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if any(Path(row[0]).resolve().is_relative_to(output) for row in db.execute("SELECT path FROM media")):
            raise ValueError("Export folder contains originals. Choose another folder.")
        check_destination(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".atlas-stage-") as tmp:
            stage = Path(tmp) / "site"
            stage.mkdir()
            result = build(db, stage, step, zones, routes)
            if expected is not None and (stage / STAMP).read_bytes() != expected:
                raise ValueError("The selection or originals changed. Refresh the preview before export.")
            progress("Checking public files", 1, 1)
            check_destination(output)
            backup = Path(tmp) / "old"
            if output.exists():
                output.rename(backup)
            try:
                stage.rename(output)
            except OSError:
                if backup.exists():
                    backup.rename(output)
                raise
    return f"{result} → {output}"
