"""Read-only discovery, offline suggestions, private copies and trip edits."""

import gzip
import hashlib
import json
import math
import shutil
import string
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import library, metadata, recovery
from .jobs import progress


def cards():
    if sys.platform == "win32":
        import ctypes

        drives = ctypes.windll.kernel32.GetLogicalDrives()
        roots = [
            Path(f"{letter}:/")
            for i, letter in enumerate(string.ascii_uppercase)
            if drives & (1 << i) and ctypes.windll.kernel32.GetDriveTypeW(f"{letter}:/") in (2, 3)
        ]
    elif sys.platform == "darwin":
        roots = list(Path("/Volumes").glob("*"))
    else:
        roots = list(Path("/media").glob("*/*")) + list(Path("/run/media").glob("*/*"))
    result = []
    for folder in roots:
        try:
            path = folder / "DCIM"
            if path.is_dir() and not path.is_symlink():
                result.append(path.resolve())
        except OSError:
            pass
    return result


@lru_cache(maxsize=1)
def places():
    index = defaultdict(list)
    with gzip.open(Path(__file__).parent / "static" / "places.json.gz", "rt", encoding="utf8") as f:
        for name, lat, lon in json.load(f):
            index[math.floor(lat), math.floor(lon)].append(dict(name=name, lat=lat, lon=lon))
    return index


def nearby(point):
    for name, lat, lon, radius in (
        ("Yosemite", 37.745, -119.59, 28),
        ("Yellowstone", 44.6, -110.5, 55),
        ("Grand Canyon", 36.1, -112.1, 25),
        ("Zion", 37.3, -113, 17),
    ):
        if recovery.distance(point, dict(lat=lat, lon=lon)) < radius * 1000:
            return name
    y, x = math.floor(point["lat"]), math.floor(point["lon"])
    width = min(180, 1 + math.ceil(0.6 / max(0.001, math.cos(math.radians(point["lat"])))))
    candidates = (
        (recovery.distance(point, p), p["name"])
        for i in range(y - 1, y + 2)
        for j in range(x - width, x + width + 1)
        for p in places().get((i, (j + 180) % 360 - 180), ())
    )
    distance, name = min(candidates, default=(float("inf"), ""))
    return name if distance < 60000 else ""


def title(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 100:
        raise ValueError("Enter a trip name of 1–100 characters.")
    return value.strip()


def suggest(rows):
    rows.sort(key=lambda r: (not r["taken"], r["taken"], str(r.get("path", ""))))
    sections, last, zone = [], None, None
    for i, row in enumerate(rows):
        stamp = datetime.fromisoformat(row["taken"]) if row["taken"] else None
        offset = row.get("offset")
        if offset:
            offset = offset.replace(":", "").replace("Z", "+0000")
        if not i or (
            stamp
            and last
            and (stamp - last > timedelta(hours=36) or (offset and zone and offset != zone))
        ):
            sections.append(i)
            zone = None
        last, zone = stamp, offset or zone
    groups = []
    used = Counter()
    for i, start in enumerate(sections):
        progress()
        end = sections[i + 1] if i + 1 < len(sections) else len(rows)
        group = rows[start:end]
        gps = [p for p in group if p.get("lat") is not None]
        names = Counter(filter(None, (nearby(p) for p in gps[:: max(1, math.ceil(len(gps) / 20))])))
        name = names.most_common(1)[0][0] if names else "Trip"
        if group[0]["taken"]:
            name += " · " + group[0]["taken"][:10]
        used[name] += 1
        groups.append(dict(start=start, name=name if used[name] == 1 else f"{name} ({used[name]})"))
    return dict(groups=groups, dates=[r["taken"] or "" for r in rows])


def discover(root, folders):
    found = {}
    for folder in folders:
        for path in library.scan(folder, root):
            if any(p.suffix.lower() == ".photoslibrary" for p in path.parents):
                raise ValueError("Use Apple Photos instead of scanning its internal folders.")
            found[path] = None
            if len(found) % 100 == 0:
                progress("Finding files", len(found))
    if not found:
        raise ValueError("No supported photos or videos found. Choose a camera folder or DCIM.")
    with closing(library.connect(root)) as db:
        known = {
            row["path"]: dict(row)
            for row in db.execute("SELECT path, size, modified, taken, offset, lat, lon FROM media")
        }
    paths = list(found)
    rows = []
    for i in range(0, len(paths), 32):
        progress("Reading capture dates", i, len(paths))
        batch = paths[i : i + 32]
        pending = []
        for path in batch:
            stat = path.stat()
            old = known.get(str(path))
            if old and (old["size"], old["modified"]) == (stat.st_size, stat.st_mtime_ns):
                rows.append(dict(old, path=path, unchanged=True))
            else:
                pending.append(path)
        tags = metadata.external_tags(pending)
        for path in pending:
            try:
                fields = metadata.normalize(tags.get(path) or metadata.python_tags(path))
            except Exception:
                fields = dict(taken=None, lat=None, lon=None, offset=None)
            rows.append(dict(path=path, **fields))
    result = suggest(rows)
    result["unchanged"] = sum(bool(r.get("unchanged")) for r in rows)
    return rows, result


def photos_db():
    try:
        try:
            import osxphotos

            return osxphotos.PhotosDB()
        except Exception:
            # Some macOS versions block Photos database access or cannot
            # compile the optional AppleScript bridge. Use authorized assets.
            from .apple import PhotoKitDB

            return PhotoKitDB()
    except Exception as exc:
        raise ValueError(
            "Open Photos once, then grant Photos access in System Settings → Privacy & Security. "
            "If its database is blocked, allow Full Disk Access for the app and reopen it."
        ) from exc


def apple_selection(db, album="", start="", end=""):
    if album:
        if album not in db.albums:
            raise ValueError("Choose a current Photos album.")
        return list(db.photos(albums=[album], movies=False))
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as exc:
        raise ValueError("Select an album or both trip dates.") from exc
    if first > last:
        raise ValueError("Start date must be on or before the end date.")
    # Match the camera's local calendar day, regardless of the Mac's current zone.
    return [p for p in db.photos(movies=False) if first <= p.date.date() <= last]


def originals(root, kind):
    folder = root / (kind + "-originals")
    if folder.is_symlink() or folder.resolve().parent != root.resolve():
        raise ValueError("Use a library without linked original folders.")
    folder.mkdir(exist_ok=True)
    return folder


def copy_card(root, path):
    folder = originals(root, "card")
    # Card names repeat. Preserve each distinct file, even after card reuse.
    h = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        target = Path(tmp) / path.name
        with path.open("rb") as src, target.open("xb") as dst:
            while block := src.read(2**20):
                progress()
                dst.write(block)
                h.update(block)
        storage = folder / h.hexdigest()
        if storage.is_symlink() or storage.resolve().parent != folder:
            raise ValueError("Invalid card cache.")
        storage.mkdir(exist_ok=True)
        dest = storage / path.name
        if dest.is_symlink():
            raise ValueError("Invalid original copy.")
        if not dest.exists():
            target.rename(dest)
        return dest


def apple_copy(root, photo, offline):
    name = Path(photo.original_filename).name
    if (
        name != photo.original_filename
        or Path(name).suffix.lower() not in metadata.SUPPORTED - metadata.VIDEO
    ):
        raise ValueError("Unsupported original format.")
    folder = originals(root, "apple")
    dest = folder / hashlib.sha256(photo.uuid.encode()).hexdigest()
    if dest.is_symlink() or dest.resolve().parent != folder:
        raise ValueError("Invalid Photos cache.")
    dest.mkdir(exist_ok=True)
    target = dest / name
    if target.is_symlink():
        raise ValueError("Invalid original copy.")
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            tmp = Path(tmp)
            if photo.path and Path(photo.path).is_file():
                source = tmp / name
                shutil.copyfile(photo.path, source)
            elif hasattr(photo, "retrieve"):
                source = tmp / name
                photo.retrieve(source, offline)
            else:
                if offline:
                    raise ValueError("iCloud original unavailable offline.")
                from osxphotos.exportoptions import ExportOptions
                from osxphotos.photoexporter import PhotoExporter

                opts = ExportOptions(
                    edited=False,
                    download_missing=True,
                    use_photokit=True,
                    live_photo=False,
                    exiftool=False,
                    timeout=300,
                )
                result = PhotoExporter(photo).export(str(tmp), filename=name, options=opts)
                if not result.exported:
                    raise ValueError("iCloud export failed. Check Photos permission and connection.")
                source = Path(result.exported[0])
            if (
                source.is_symlink()
                or source.resolve().parent != tmp.resolve()
                or source.suffix.lower() != target.suffix.lower()
                or not source.stat().st_size
            ):
                raise ValueError("Photos did not return the requested original.")
            source.rename(target)
    lat, lon = photo.location or (None, None)
    fields = dict(taken=photo.date.replace(tzinfo=None, microsecond=0).isoformat())
    if offset := photo.date.strftime("%z"):
        fields["offset"] = offset[:3] + ":" + offset[3:]
    if lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180:
        fields.update(lat=lat, lon=lon)
    return target, fields


def ingest(root, rows, groups, *, apple=None, offline=False, refresh=False, copy=False):
    if not groups:
        raise ValueError("Provide a trip name.")
    starts = [g["start"] for g in groups]
    if (
        any(type(i) is not int for i in starts)
        or starts[0] != 0
        or sorted(set(starts)) != starts
        or starts[-1] >= max(1, len(rows))
    ):
        raise ValueError("Check the trip boundaries.")
    names = [title(g["name"]) for g in groups]
    if apple and len(groups) > 1:
        raise ValueError("Use one trip for the phone and camera, or import Photos separately.")
    counts = Counter()
    for group, name in enumerate(names):
        start = starts[group]
        end = starts[group + 1] if group + 1 < len(starts) else len(rows)
        for i in range(start, end, 16):
            progress("Importing photos", i, len(rows))
            paths = [row["path"] for row in rows[i : min(i + 16, end)]]
            if copy:
                paths = [copy_card(root, p) for p in paths]
            counts.update(library.import_files(root, paths, refresh, trip=name, move=False))
    if apple:
        progress("Reading Apple Photos")
        selected = apple_selection(photos_db(), **apple)
        if not selected:
            if not rows:
                raise ValueError("No matching photos. Check the album or dates.")
            counts["matching iPhone photos"] = 0
        for i, photo in enumerate(selected):
            progress(
                "Downloading iCloud originals" if not photo.path else "Copying Photos originals",
                i,
                len(selected),
            )
            try:
                path, fields = apple_copy(root, photo, offline)
            except (ValueError, OSError, RuntimeError):
                counts["Photos unavailable"] += 1
                continue
            counts.update(
                library.import_files(
                    root, [path], refresh, trip=names[0], move=False, supplements={path: fields}
                )
            )
    summary = ", ".join(f"{n} {label}" for label, n in counts.items())
    if counts["Photos unavailable"]:
        summary += ". Check Photos access, file formats and iCloud. Re-import to retry."
    return summary


def edit(root, operation, source, *, name="", target=None, at=None):
    """Never carry an approval across differently calibrated groups."""
    with closing(library.connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        trips = dict(db.execute("SELECT id,label FROM trips"))
        if source not in trips:
            raise ValueError("Select a trip.")
        db.execute("INSERT OR IGNORE INTO membership SELECT id,1 FROM media")
        if operation in ("rename", "split"):
            name = title(name)
            if name in trips.values() and (operation != "rename" or trips[source] != name):
                raise ValueError("That trip exists. Choose another name or merge the trips.")
        if operation == "rename":
            db.execute("UPDATE trips SET key=?, label=? WHERE id=?", ("name:" + name, name, source))
        elif operation == "split":
            ids = [
                r[0]
                for r in db.execute(
                    """SELECT id FROM media JOIN membership ON media_id=id
                WHERE trip=? ORDER BY taken IS NULL,taken,name,id""",
                    (source,),
                )
            ]
            if at not in ids[1:]:
                raise ValueError("Choose the first photo of the second trip.")
            key = db.execute("INSERT INTO trips(key,label) VALUES(?,?)", ("name:" + name, name)).lastrowid
            db.execute("INSERT OR IGNORE INTO automatic_trips SELECT ? FROM automatic_trips WHERE trip=?",
                       (key, source))
            db.executemany(
                "UPDATE membership SET trip=? WHERE media_id=?", ((key, i) for i in ids[ids.index(at) :])
            )
        elif operation == "merge" and target in trips and target != source:
            db.execute("INSERT OR IGNORE INTO automatic_trips SELECT ? FROM automatic_trips WHERE trip=?",
                       (target, source))
            db.execute("DELETE FROM automatic_trips WHERE trip=?", (source,))
            db.execute("UPDATE membership SET trip=? WHERE trip=?", (target, source))
            db.execute(
                """INSERT OR IGNORE INTO tracks SELECT ?,digest,name,zone,segments FROM tracks
                          WHERE trip=?""",
                (target, source),
            )
            db.execute("DELETE FROM tracks WHERE trip=?", (source,))
            db.execute("DELETE FROM clocks WHERE trip IN (?,?)", (target, source))
            db.execute("DELETE FROM clock_decisions WHERE trip IN (?,?)", (target, source))
            if source != 1:
                db.execute("DELETE FROM trips WHERE id=?", (source,))
            else:
                db.execute("UPDATE trips SET key='legacy',label='Existing library' WHERE id=1")
        else:
            raise ValueError("Select two different trips.")
    return "Trips updated."
