"""Build a standalone gallery from a single, private library snapshot."""
import hashlib
import io
import json
import math
import shutil
import sys
import tempfile
import tomllib
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageOps
from PIL.TiffImagePlugin import IFDRational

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
    exif = Image.Exif()
    sub = {}
    if item["camera"]:
        exif[272] = item["camera"]
    if item["lens"]:
        sub[42036] = item["lens"]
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
    return output.getvalue()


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


def build(db, stage, step, zones):
    static = server.ASSETS
    (stage / "vendor").mkdir()
    (stage / "photos").mkdir()
    for name in (*server.MAP_FILES, "LICENSE.txt"):
        shutil.copyfile(static / "vendor" / name, stage / "vendor" / name)
    for name in ("index.html", "gallery.js", "style.css"):
        shutil.copyfile(PUBLIC / name, stage / name)
    shutil.copyfile(static / "map.js", stage / "map.js")
    originals = {row["id"]: row for row in db.execute(
        "SELECT id,path,lat,lon,digest FROM media JOIN public_photos ON media_id=id WHERE kind='photo'")}
    photos = []
    skipped = blocked = total = 0
    # Keep the public map independent of AI-only pins. In an indexed library,
    # also use strong visual evidence to withhold potential zone conflicts.
    from . import visual
    timeline = recovery.snapshot(db, library.PUBLIC_COLUMNS, use_visual=False)["items"]
    if zones:
        fixes = {i["id"]: (i["lat"], i["lon"]) for i in timeline if i["manual"]}
        visual.attach(db, {0: timeline}, fixes, hashlib.sha256())
    for item in timeline:
        original = originals.get(item["id"])
        if original is None:
            continue
        pin = rounded(item, step)
        risky = (item["confidence"] != "Verified" and
                 any(recovery.distance(h, z) <= z["radius_m"] + 600
                     for h in visual.usable(item) for z in zones))
        if risky or excluded(item, original, pin, zones):
            blocked += 1
            continue
        try:
            fields, exif = details(item)
            jpg = render(original, exif)
        except metadata.IMAGE_ERRORS as exc:
            print(f"Warning: skipped {item['name']} ({exc}). Check the original and reimport.",
                  file=sys.stderr)
            skipped += 1
            continue
        name = hashlib.sha256(jpg).hexdigest()[:24] + ".jpg"
        target = stage / "photos" / name
        if not target.exists():
            total += len(jpg)
            check_size(len(jpg), total)
            target.write_bytes(jpg)
        photos.append(dict(src="./photos/" + name, **pin, **fields))
    (stage / "photos.json").write_text(json.dumps({"grid_km": step, "photos": photos},
                                                 allow_nan=False), encoding="utf-8")
    (stage / STAMP).write_text(json.dumps(inventory(stage), sort_keys=True), encoding="utf-8")
    sizes = [p.stat().st_size for p in stage.rglob("*") if p.is_file()]
    check_size(max(sizes), sum(sizes))
    return f"{len(photos)} exported · {blocked} excluded · {skipped} skipped · {sum(sizes)/1e6:.2f} MB"


def check_size(largest, total):
    if largest > MAX_FILE or total >= MAX_TOTAL:
        raise ValueError("Warning: export exceeds the 50 MB file or 300 MB site limit. "
                         "Select fewer photos. Previous output unchanged.")


def export(root: Path, output: Path, config=None):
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
            result = build(db, stage, step, zones)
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
