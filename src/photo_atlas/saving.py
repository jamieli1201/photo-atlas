"""One transient folder inventory and one continuous timeline."""
from bisect import bisect_left
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import count
import os
from pathlib import Path
import shutil
import stat

from . import metadata, writer


@dataclass
class Photo:
    path: Path
    taken: datetime | None
    position: tuple[float, float] | None
    original: bool
    stamp: tuple | None = None
    orientation: float | None = None


@dataclass
class Folder:
    root: Path
    directories: list[Path]
    files: list[Path]
    photos: list[Photo]
    skipped: int = 0


def _nearest(times, t):
    i = bisect_left(times, t)
    if i == len(times) or (i and t - times[i - 1] <= times[i] - t):
        return i - 1
    return i


def place(photos):
    """Interpolate only between original GPS readings, regardless of device."""
    originals = [p for p in photos if p.original]
    if not originals:
        return
    dated = [p for p in photos if p.taken]
    # Times without an offset are local to the trip. Use the closest explicit
    # zone by wall time, so offset-less cameras can share a phone's timeline.
    zones = {p.taken.replace(tzinfo=None): p.taken.utcoffset() for p in dated if p.taken.tzinfo}
    local = sorted(zones)

    def instant(p):
        wall = p.taken.replace(tzinfo=None)
        zone = p.taken.utcoffset()
        if zone is None:
            zone = zones[local[_nearest(local, wall)]] if local else timedelta()
        return (wall - datetime(1970, 1, 1) - zone).total_seconds()

    known = {}
    for p in dated:
        if p.original:
            known.setdefault(instant(p), p.position)
    times = sorted(known)
    for p in dated:
        if p.original:
            continue
        if not times:
            p.position = originals[0].position
            continue
        t = instant(p)
        i = bisect_left(times, t)
        if i == 0 or i == len(times) or times[i] == t:
            p.position = known[times[min(i, len(times) - 1)]]
            continue
        start, end = times[i - 1], times[i]
        fraction = (t - start) / (end - start)
        lat, lon = known[start]
        lat2, lon2 = known[end]
        delta = (lon2 - lon + 180) % 360 - 180
        p.position = (lat + (lat2 - lat) * fraction, (lon + delta * fraction + 180) % 360 - 180)


def _stamp(path):
    info = path.stat(follow_symlinks=False)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _safe(path):
    info = path.stat(follow_symlinks=False)
    if stat.S_ISLNK(info.st_mode):
        return False
    # Windows junctions can point outside the selected folder.
    return os.name != "nt" or getattr(info, "st_reparse_tag", 0) != stat.IO_REPARSE_TAG_MOUNT_POINT


def _photo(path, row, stamp):
    try:
        tags = row if row else metadata.python_tags(path)
        fields = metadata.normalize(tags)
        time = None
        if fields["taken"]:
            time = datetime.fromisoformat(fields["taken"])
            offset = fields["offset"]
            if (path.suffix.lower() in metadata.VIDEO
                    and not tags.get("CreationDate") and not tags.get("DateTimeOriginal")):
                offset = offset or "+00:00"
            if offset:
                try:
                    time = datetime.fromisoformat(fields["taken"] + offset.strip())
                except ValueError:
                    pass
        pos = None if fields["lat"] is None else (fields["lat"], fields["lon"])
        return Photo(path, time, pos, pos is not None, stamp, fields["orientation"])
    except Exception:  # A single broken media header must not block the folder.
        return Photo(path, None, None, False)


def scan(root, progress=lambda n: None):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    folder = Folder(root, [], [], [])

    def skip(_):
        folder.skipped += 1

    for parent, dirs, names in os.walk(root, onerror=skip):
        base = Path(parent)
        folder.directories.append(base)
        for name in list(dirs):
            try:
                if _safe(base / name):
                    continue
            except OSError:
                pass
            dirs.remove(name)
            folder.skipped += 1
        dirs.sort()
        for name in sorted(names):
            path = base / name
            try:
                if _safe(path) and path.is_file():
                    folder.files.append(path)
                    continue
            except OSError:
                pass
            folder.skipped += 1
    paths = [p for p in folder.files if p.suffix.lower() in metadata.SUPPORTED]
    for i in range(0, len(paths), 100):
        batch = paths[i:i + 100]
        stamps = {}
        for p in batch:
            try:
                stamps[p] = _stamp(p)
            except OSError:
                pass
        rows = metadata.external_tags(list(stamps))
        folder.photos.extend(_photo(p, rows.get(p), stamps.get(p)) for p in batch)
        progress(len(folder.photos) / len(paths))
    place(folder.photos)
    return folder


def _destination(root, downloads):
    downloads = (downloads or Path.home() / "Downloads").resolve()
    if downloads.is_relative_to(root):
        raise ValueError("Choose a folder inside Downloads or another photo folder.")
    downloads.mkdir(parents=True, exist_ok=True)
    for n in count(1):
        name = root.name + " (with locations)" + (f" {n}" if n > 1 else "")
        path = downloads / name
        try:
            path.mkdir()
        except FileExistsError:
            continue
        return path


@dataclass
class Result:
    path: Path
    missing: int = 0
    skipped: int = 0


def export(folder, downloads=None, progress=lambda n: None):
    """Create a new tree. A failed GPS edit leaves its byte-for-byte copy."""
    out = _destination(folder.root, downloads)
    result = Result(out, skipped=folder.skipped)
    photos = {p.path: p for p in folder.photos}
    for source in folder.directories[1:]:
        try:
            (out / source.relative_to(folder.root)).mkdir()
        except OSError:
            result.skipped += 1
    edits = {}
    for i, source in enumerate(folder.files, 1):
        dest = out / source.relative_to(folder.root)
        photo = photos.get(source)
        try:
            if (not _safe(source) or not source.is_file() or source.resolve() != source
                    or dest.parent.resolve() != dest.parent):
                raise OSError
            # Reserve exclusively, including on case-insensitive target disks.
            with dest.open("xb"):
                pass
            try:
                shutil.copyfile(source, dest)
            except OSError:
                dest.unlink(missing_ok=True)
                raise
        except OSError:
            result.skipped += 1
        else:
            try:
                shutil.copystat(source, dest)
            except OSError:
                pass
            if photo and not photo.original:
                result.missing += 1
                try:
                    if (photo.position and photo.stamp == _stamp(source)
                            and not {"\n", "\r"}.intersection(str(dest))):
                        edits[dest] = photo.position
                except OSError:
                    pass
        if edits and (len(edits) >= 24 or i == len(folder.files) or source.suffix.lower() in metadata.VIDEO):
            try:
                result.missing -= len(writer.add_locations(out, edits))
            except Exception:
                # Unsupported or damaged files already have intact copies.
                pass
            edits.clear()
        progress(i / len(folder.files))
    return result
