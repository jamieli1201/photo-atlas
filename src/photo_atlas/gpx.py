"""Time-aware, trip-scoped GPS tracks. Never interpret local dates in the host zone."""
import json
import math
import re
from bisect import bisect_left, bisect_right
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
from xml.etree import ElementTree as ET

from .recovery import MAX_SPEED, allow_for_timing, distance, seconds

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    trip INTEGER NOT NULL REFERENCES trips(id), digest TEXT NOT NULL, name TEXT NOT NULL,
    zone INTEGER NOT NULL, segments TEXT NOT NULL, PRIMARY KEY (trip, digest)
);
CREATE TABLE IF NOT EXISTS ratings (
    media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
    stars INTEGER NOT NULL CHECK(stars BETWEEN 0 AND 5)
);
CREATE TRIGGER IF NOT EXISTS clear_replaced_rating AFTER UPDATE OF size, modified ON media
WHEN old.size != new.size OR old.modified != new.modified
BEGIN DELETE FROM ratings WHERE media_id = old.id; END;
"""
MAX_GAP = 300


def zone_seconds(text):
    if text in ("Z", "UTC"):
        return 0
    if not re.fullmatch(r"[+-]\d\d:?[0-5]\d", text or ""):
        raise ValueError("Use a UTC offset such as --offset=-07:00 or --offset=Z.")
    value = int(text[1:3]) * 3600 + int(text[-2:]) * 60
    if value > 14 * 3600:
        raise ValueError("UTC offset exceeds 14 hours.")
    return value if text[0] == "+" else -value


def zone_text(zone):
    return f"UTC{'+' if zone >= 0 else '-'}{abs(zone)//3600:02}:{abs(zone)//60%60:02}"


def parse(data, *, sparse=False):
    if len(data) > 64_000_000:
        raise ValueError("Split GPX files over 64 MB by day.")
    try:
        text = data.decode("utf-8-sig")
        if "<!DOCTYPE" in text or "<!ENTITY" in text or "\0" in text:
            raise ValueError("Use plain GPX without DTDs or entities.")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise ValueError("Expected UTF-8 GPX XML.") from exc

    def tag(node):
        return node.tag.rsplit("}", 1)[-1]

    if tag(root) != "gpx":
        raise ValueError("Expected a GPX document.")
    parts = []
    for segment in root.iter():
        if tag(segment) not in ("trkseg", "rte"):
            continue
        run = []
        for pt in segment:
            if tag(pt) not in ("trkpt", "rtept"):
                continue
            try:
                lat, lon = float(pt.attrib["lat"]), float(pt.attrib["lon"])
                raw = next((child.text for child in pt if tag(child) == "time"), None)
                stamp = datetime.fromisoformat((raw or "").strip())
                if (not (-90 <= lat <= 90 and -180 <= lon <= 180)
                        or stamp.tzinfo is None or "T" not in raw):
                    raise ValueError
                when = (stamp - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds()
            except (KeyError, OverflowError, ValueError):
                # Missing samples and invalid fixes break continuity.
                run = []
                continue
            point = dict(t=when, lat=lat, lon=lon)
            if run:
                dt = when - run[-1]["t"]
                length = distance(point, run[-1])
                if dt == 0 and length < 1:
                    continue
                if dt <= 0 or dt > MAX_GAP or length > MAX_SPEED * dt:
                    run = []
            if not run:
                parts.append(run)
            run.append(point)
    # Preserve isolated observations for interpolation, but never join a
    # recording gap into a solid route or call a lone fix a recorded track.
    if sparse and parts:
        return parts
    segments = [p for p in parts if len(p) >= 2]
    if not segments:
        raise ValueError("No continuous timed GPX track. Use points with UTC offsets, at most 5 minutes apart.")
    return segments


def ingest(root, paths, trip=None, offset=None, *, clear=False):
    from .library import connect
    with closing(connect(root)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        choices = list(db.execute("""SELECT id,label FROM trips WHERE
            id IN (SELECT trip FROM membership UNION SELECT trip FROM tracks)
            OR (id=1 AND EXISTS(SELECT 1 FROM media LEFT JOIN membership ON id=media_id WHERE trip IS NULL))"""))
        selected = [i for i, name in choices if trip is None or name == trip]
        if len(selected) != 1:
            raise ValueError("Import photos first and select one unique --trip. Available trips: " +
                             ", ".join(name for _, name in choices))
        key = selected[0]
        if clear:
            if paths or offset is not None:
                raise ValueError("Use --clear separately from importing tracks.")
            count = db.execute("DELETE FROM tracks WHERE trip=?", (key,)).rowcount
            return f"Removed {count} tracks from this trip."
        if not paths:
            raise ValueError("Choose one or more GPX files.")
        if offset is None:
            offsets = {v for v, in db.execute("""SELECT DISTINCT offset FROM media
                LEFT JOIN membership ON id=media_id WHERE COALESCE(trip,1)=? AND offset IS NOT NULL
                AND lat IS NOT NULL""", (key,))}
            if len(offsets) != 1:
                raise ValueError("Specify the trip's local time, e.g. --offset=-07:00 or --offset=Z.")
            offset = offsets.pop()
        zone = zone_seconds(offset)
        sparse = bool(db.execute("SELECT 1 FROM automatic_trips WHERE trip=?", (key,)).fetchone())
        points = 0
        for path in paths:
            path = path.expanduser()
            with path.open("rb") as stream:
                parts = parse(stream.read(64_000_001), sparse=sparse)
            record = json.dumps(parts, separators=(",", ":"))
            digest = sha256(record.encode()).hexdigest()
            db.execute("INSERT OR REPLACE INTO tracks VALUES (?,?,?,?,?)",
                       (key, digest, path.name, zone, record))
            points += sum(map(len, parts))
        return f"{points} timed GPX points · {zone_text(zone)} · Check camera clocks in the viewer."


def load(db, revision):
    by_trip = {}
    for trip, digest, name, zone, data in db.execute("SELECT * FROM tracks ORDER BY trip,digest"):
        revision.update(repr((trip, digest, name, zone)).encode())
        for points in json.loads(data):
            for p in points:
                p["t"] += zone
            by_trip.setdefault(trip, []).append((points, name, zone))
    return by_trip


def locate(rows, tracks, approvals, approximate, groups, *, automatic=False):
    """Apply a unique track fix after V2 correction but before visual scoring."""
    if not tracks:
        return
    proposed = {g["camera"] for g in groups if g["proposal"] not in (None, 0)}
    candidates = []
    for item in rows:
        if item["confidence"] == "Verified" or not item["taken"] or item.get("clock_pending"):
            continue
        key = item["trip"], item["camera"]
        if key in approximate and not automatic:
            continue
        zone = None
        if key not in approvals and not automatic:
            if item["camera"] in proposed or not item["offset"]:
                continue
            try:
                zone = zone_seconds(item["offset"])
            except ValueError:
                continue
        candidates.append((seconds(item), item, zone))
    candidates.sort(key=lambda c: c[0])
    times = [c[0] for c in candidates]
    hits = {}
    for run, name, zone in tracks:
        if len(run) < 2:
            continue
        start = bisect_left(times, run[0]["t"])
        end = bisect_right(times, run[-1]["t"])
        if start == end:
            continue
        stamps = [p["t"] for p in run]
        for t, item, required in candidates[start:end]:
            if required is not None and zone != required:
                continue
            pos = max(1, bisect_left(stamps, t))
            a, b = run[pos-1], run[pos]
            span = b["t"] - a["t"]
            f = (t - a["t"]) / span
            speed = distance(a, b) / span
            near = span * min(f, 1-f)
            radius = math.ceil(12 + 2 * speed + near * max(1.5, speed * .5))
            fix = dict(lat=a["lat"] + f * (b["lat"] - a["lat"]),
                       lon=(a["lon"] + f * ((b["lon"]-a["lon"]+180) % 360-180) + 180) % 360-180,
                       gpx=True, confidence="High" if radius <= 150 else "Moderate" if radius <= 600 else "Low",
                       radius=radius, reason=f"GPX · {name} · {zone_text(zone)} · {span:g} s interval")
            hits.setdefault(item["id"], []).append((fix, speed))
    for _, item, _ in candidates:
        matches = hits.get(item["id"])
        if matches:
            best, best_speed = min(matches, key=lambda m: m[0]["radius"])
            if any(distance(best, m) > 50 for m, _ in matches):
                item["track_warning"] = "GPX tracks disagree"
            else:
                item.update(best)
                allow_for_timing(item, best_speed)
