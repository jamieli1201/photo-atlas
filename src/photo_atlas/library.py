"""Local catalog. Media and its cached thumbnail change in one SQLite transaction."""
import os
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from . import metadata as meta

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
"""
PUBLIC_COLUMNS = """id, name, kind, taken, offset, lat, lon, camera, lens, focal,
                    aperture, shutter, iso, duration, reader, preview IS NOT NULL AS has_preview"""


def connect(root: Path) -> sqlite3.Connection:
    root.mkdir(parents=True, exist_ok=True)
    database = root / "atlas.sqlite3"
    if database.is_symlink():
        raise ValueError("Choose a library without a linked database.")
    db = sqlite3.connect(database, timeout=30)
    db.row_factory = sqlite3.Row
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


def import_files(root: Path, paths, force=False) -> Counter:
    counts = Counter()
    reader = meta.preferred_reader()
    with closing(connect(root)) as db:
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
                    counts["indexed"] += 1

        pending = []
        for path in paths:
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
    """V1 analyzes recorded metadata only, without estimating time or GPS."""
    with closing(connect(root)) as db:
        counts = db.execute("""SELECT COUNT(*), COUNT(lat), COUNT(taken),
                               COUNT(DISTINCT NULLIF(camera,'')),
                               COUNT(CASE WHEN kind='video' THEN 1 END)
                               FROM media""").fetchone()
    total, located, dated, cameras, videos = counts
    return (f"{total} items · {located} geotagged · {total-located} without GPS · "
            f"{dated} dated · {cameras} cameras · {videos} videos")


def catalog(root: Path) -> list[dict]:
    with closing(connect(root)) as db:
        rows = db.execute(f"""SELECT {PUBLIC_COLUMNS} FROM media
                            ORDER BY taken IS NULL, taken, name, id""")
        return [dict(row) for row in rows]


def preview(root: Path, media_id: int) -> bytes | None:
    with closing(sqlite3.connect(root / "atlas.sqlite3")) as db:
        row = db.execute("SELECT preview FROM media WHERE id=?", (media_id,)).fetchone()
        return row[0] if row else None
