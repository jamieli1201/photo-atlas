"""Local catalog. Media and its cached thumbnail change in one SQLite transaction."""
import os
import sqlite3
import sys
import tempfile
from xml.etree import ElementTree
from collections import Counter
from contextlib import closing
from pathlib import Path

from .jobs import progress
from . import metadata as meta, recovery, gpx

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    size INTEGER NOT NULL,
    modified INTEGER NOT NULL,
    reader TEXT NOT NULL,
    kind TEXT NOT NULL,
    taken TEXT,
    offset TEXT,
    lat REAL, lon REAL,
    camera TEXT, lens TEXT,
    focal REAL, aperture REAL, shutter REAL, iso REAL, duration REAL,
    preview BLOB,
    CHECK((lat IS NULL) = (lon IS NULL))
);
CREATE INDEX IF NOT EXISTS by_time ON media(taken, name);
CREATE TABLE IF NOT EXISTS trips (
    id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, label TEXT NOT NULL
);
INSERT OR IGNORE INTO trips VALUES (1, 'legacy', 'Existing library');
CREATE TABLE IF NOT EXISTS membership (
    media_id INTEGER PRIMARY KEY REFERENCES media(id), trip INTEGER NOT NULL REFERENCES trips(id)
);
CREATE TABLE IF NOT EXISTS clocks (
    trip INTEGER NOT NULL REFERENCES trips(id), camera TEXT NOT NULL,
    seconds INTEGER NOT NULL, origin INTEGER NOT NULL, slope REAL NOT NULL,
    PRIMARY KEY (trip, camera)
);
CREATE TABLE IF NOT EXISTS approximate_clocks (
    trip INTEGER NOT NULL, camera TEXT NOT NULL,
    PRIMARY KEY (trip, camera),
    FOREIGN KEY(trip, camera) REFERENCES clocks(trip, camera) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS fixes (
    media_id INTEGER PRIMARY KEY REFERENCES media(id), lat REAL NOT NULL, lon REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS public_photos (
    media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
    digest TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS unmark_replaced_photo AFTER UPDATE OF size, modified ON media
WHEN old.size != new.size OR old.modified != new.modified
BEGIN DELETE FROM public_photos WHERE media_id = old.id; END;
CREATE TRIGGER IF NOT EXISTS clear_replaced_fix AFTER UPDATE OF size, modified ON media
WHEN old.size != new.size OR old.modified != new.modified
BEGIN DELETE FROM fixes WHERE media_id = old.id; END;
""" + gpx.SCHEMA
PUBLIC_COLUMNS = """id, name, kind, taken, offset, lat, lon, camera, lens, focal,
                    aperture, shutter, iso, duration, reader, preview IS NOT NULL AS has_preview"""


def connect(root: Path) -> sqlite3.Connection:
    root.mkdir(parents=True, exist_ok=True)
    database = root / "atlas.sqlite3"
    if database.is_symlink():
        raise ValueError("Choose a library without a linked database.")
    db = sqlite3.connect(database, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)
    return db


def scan(folder: Path, library: Path):
    folder = folder.resolve()
    if not folder.is_dir():
        raise ValueError(f"Folder does not exist: {folder}")
    if folder.is_relative_to(library.resolve()):
        raise ValueError("Choose a source outside the library folder.")
    library = library.resolve()

    def failed(exc):
        print(f"Skipped folder: {exc}", file=sys.stderr)

    for base, dirs, names in os.walk(folder, onerror=failed):
        base = Path(base)
        dirs[:] = sorted(d for d in dirs if not (base / d).is_symlink()
                         and (base / d).resolve() != library)
        for name in sorted(names):
            path = base / name
            if path.suffix.lower() in meta.SUPPORTED and not path.is_symlink() and path.is_file():
                yield path


def import_files(root: Path, paths, force=False, *, folder=None, trip=None, supplements=None, move=True) -> Counter:
    counts = Counter()
    reader = meta.preferred_reader()
    with closing(connect(root)) as db:
        trip_id = 1
        if trip or folder:
            label = trip or folder.name or "Imported folder"
            key = "name:" + trip if trip else "folder:" + str(folder)
            with db:
                db.execute("INSERT OR IGNORE INTO trips(key, label) VALUES (?,?)", (key, label))
                trip_id = db.execute("SELECT id FROM trips WHERE key=?", (key,)).fetchone()[0]

        def assign(path):
            # Only an explicit --trip may move a previously assigned item.
            db.execute("""INSERT INTO membership(media_id,trip) SELECT id,? FROM media WHERE path=?
                          ON CONFLICT(media_id) DO UPDATE SET trip=excluded.trip WHERE ?""",
                       (trip_id, str(path), bool(trip and move)))

        def flush(batch):
            tags_by_path = meta.external_tags([entry[0] for entry in batch]) if reader == "ExifTool" else {}
            with db:
                for path, stat in batch:
                    try:
                        tags = tags_by_path.get(path)
                        if tags is None:
                            tags = meta.python_tags(path)
                            used = "Python QuickTime" if path.suffix.lower() in meta.VIDEO else meta.python_reader()
                        else:
                            used = "ExifTool"
                        fields = meta.normalize(tags)
                        for key, value in (supplements or {}).get(path, {}).items():
                            if key in ("lat","lon","taken","offset") and fields[key] is None:
                                fields[key] = value
                        preview = meta.thumbnail(path, tags)
                        after = path.stat()
                        if (stat.st_size, stat.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                            raise ValueError("file changed during import")
                    except Exception as exc:
                        print(f"Skipped {path.name}: {exc}", file=sys.stderr)
                        counts["skipped"] += 1
                        continue
                    kind = "video" if path.suffix.lower() in meta.VIDEO else "photo"
                    if not preview and kind == "photo":
                        counts["no preview"] += 1
                    record = dict(path=str(path), name=path.name, size=stat.st_size,
                                  modified=stat.st_mtime_ns, reader=used, kind=kind,
                                  **fields, preview=preview)
                    columns = ", ".join(record)
                    placeholders = ", ".join(":" + k for k in record)
                    assignments = ", ".join(f"{k}=excluded.{k}" for k in record if k != "path")
                    db.execute(f"""INSERT INTO media ({columns}) VALUES ({placeholders})
                               ON CONFLICT(path) DO UPDATE SET {assignments}""", record)
                    assign(path)
                    stars = meta.number(tags.get("Rating"))
                    if kind == "photo" and stars in (1, 2, 3, 4, 5):
                        # A local zero is a deliberate override of an embedded rating.
                        db.execute("""INSERT OR IGNORE INTO ratings
                                   SELECT id,? FROM media WHERE path=?""", (int(stars), str(path)))
                    counts["indexed"] += 1

        pending = []
        for path in paths:
            progress()
            try:
                stat = path.stat()
            except OSError as exc:
                print(f"Unavailable: {exc}", file=sys.stderr)
                counts["skipped"] += 1
                continue
            previous = db.execute("SELECT size, modified, reader FROM media WHERE path=?",
                                  (str(path),)).fetchone()
            if previous and not force:
                expected = reader
                if reader != "ExifTool" and path.suffix.lower() in meta.VIDEO:
                    expected = "Python QuickTime"
                if tuple(previous) == (stat.st_size, stat.st_mtime_ns, expected):
                    if trip and move:
                        with db:
                            assign(path)
                    counts["unchanged"] += 1
                    continue
            pending.append((path, stat))
            if len(pending) == 16:
                flush(pending)
                pending.clear()
                if counts["indexed"] and counts["indexed"] % 128 == 0:
                    print(f'{counts["indexed"]} indexed…', flush=True)
        if pending:
            flush(pending)
    return counts


def analyze(root: Path) -> str:
    """Report original coverage and clock candidates without approving anything."""
    with closing(connect(root)) as db:
        counts = db.execute("""SELECT COUNT(*), COUNT(lat), COUNT(taken),
                               COUNT(DISTINCT NULLIF(camera,'')),
                               COUNT(CASE WHEN kind='video' THEN 1 END)
                               FROM media""").fetchone()
    total, located, dated, cameras, videos = counts
    lines = [f"{total} items · {located} geotagged · {total-located} without GPS · "
             f"{dated} dated · {cameras} cameras · {videos} videos"]
    progress("Comparing times and locations", 1, 3)
    report = review(root)
    progress("Summarizing trips", 2, 3)
    if report["tracks"]:
        lines.append(f'{len(report["tracks"])} GPX files · {sum(bool(i.get("gpx")) for i in report["items"])} track estimates')
    for group in report["groups"]:
        seconds = group["approved"] if group["approved"] is not None else group["proposal"]
        state = "approved" if group["approved"] is not None else "proposed"
        summary = "insufficient evidence" if seconds is None else f"{seconds:+d}s {state}"
        lines.append(f'{group["label"]} / {group["camera"]}: {summary}, {group["matches"]} matches')
    lines.append(f'{sum(i["confidence"] != "Verified" for i in report["items"])} need review')
    return "\n".join(lines)


def review(root: Path, action=None):
    with closing(connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE" if action is not None else "BEGIN")
        return recovery.report(db, PUBLIC_COLUMNS, action)


def catalog(root: Path) -> list[dict]:
    with closing(connect(root)) as db:
        rows = db.execute(f"""SELECT {PUBLIC_COLUMNS} FROM media
                            ORDER BY taken IS NULL, taken, name, id""")
        return [dict(row) for row in rows]


def preview(root: Path, media_id: int) -> bytes | None:
    with closing(sqlite3.connect(root / "atlas.sqlite3")) as db:
        row = db.execute("SELECT preview FROM media WHERE id=?", (media_id,)).fetchone()
        return row[0] if row else None


def write_sidecars(root: Path) -> str:
    """Explicit, separate output for manual and confirmed locations only."""
    rows = [item for item in review(root)["items"] if item["manual"] and item["kind"] == "photo"]
    if not rows:
        return "No confirmed photo locations to write."
    parent = root / "xmp"
    if parent.is_symlink():
        raise ValueError("Choose a library without a linked sidecar folder.")
    parent.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="confirmed-", dir=parent))

    def coordinate(value, directions):
        units = round(abs(value) * 60 * 10**7)
        degrees, minutes = divmod(units, 60 * 10**7)
        return f"{degrees},{minutes / 10**7:.7f}{directions[value < 0]}"

    for i, row in enumerate(rows):
        progress("Writing confirmed locations", i, len(rows))
        doc = ElementTree.Element("x:xmpmeta", {"xmlns:x": "adobe:ns:meta/"})
        rdf = ElementTree.SubElement(doc, "rdf:RDF", {
            "xmlns:rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#"})
        ElementTree.SubElement(rdf, "rdf:Description", {
            "rdf:about": "", "xmlns:exif": "http://ns.adobe.com/exif/1.0/",
            "exif:GPSLatitude": coordinate(row["lat"], "NS"),
            "exif:GPSLongitude": coordinate(row["lon"], "EW")})
        target = output / f'{row["id"]}-{Path(row["name"]).stem[:50]}.xmp'
        with target.open("xb") as stream:
            ElementTree.ElementTree(doc).write(stream, encoding="utf-8", xml_declaration=True)
    return f"Wrote {len(rows)} sidecars in {output}"


def large_preview(root, key):
    """Return a larger, metadata-free display copy. Never send the source file."""
    import io
    from PIL import Image, ImageOps
    with closing(sqlite3.connect(root / "atlas.sqlite3")) as db:
        row = db.execute("SELECT path,size,modified FROM media WHERE id=? AND kind='photo'", (key,)).fetchone()
    if not row:
        return None
    try:
        path = Path(row[0])
        stat = path.stat()
        if path.is_symlink() or (stat.st_size, stat.st_mtime_ns) != row[1:]:
            return preview(root, key)
        if path.suffix.lower() == ".arw":
            tags = meta.external_tags([path]).get(path) or meta.python_tags(path)
            image = meta.raw_preview(path, meta.number(tags.get("Orientation")))
            if image is None:
                return preview(root, key)
            image.thumbnail((4096,4096))
        else:
            with Image.open(path) as photo:
                photo.thumbnail((4096,4096))
                image = ImageOps.exif_transpose(photo)
        out = io.BytesIO()
        image = image.convert("RGB")
        image.info.clear()
        image.save(out, "JPEG", quality=93)
        return out.getvalue()
    except meta.IMAGE_ERRORS:
        return preview(root, key)
