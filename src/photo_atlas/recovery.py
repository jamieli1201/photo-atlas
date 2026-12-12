"""Time recovery with optional visual evidence. The raw media table is never updated by review operations."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from hashlib import file_digest, sha256
from pathlib import Path
import math
from statistics import median

from . import visual

EPOCH = datetime(1970, 1, 1)
MAX_OFFSET = 26 * 3600
MAX_GAP = 1200
MAX_SPEED = 50  # metres/second


class StaleReview(ValueError):
    """A second viewer or import changed the evidence after this page loaded."""


def seconds(item):
    # Compare displayed device wall times. Applying the host timezone here would
    # make the very same trip produce different answers on different machines.
    return int((datetime.fromisoformat(item["taken"]) - EPOCH).total_seconds())


def starts(rows):
    """Keep the first photo after a two-minute pause so bursts get one vote."""
    events = []
    previous = None
    for item in rows:
        if not item["taken"]:
            continue
        t = seconds(item)
        if previous is None or t - previous >= 120:
            events.append((t, item))
        previous = t
    return events


def detect(camera, phone, hint=None):
    """Find a distinct cluster of offsets across independent capture events."""
    shots, anchors = starts(camera), starts(phone)
    minimum = 2 if hint is not None else 3
    if min(len(shots), len(anchors)) < minimum:
        return None
    times = [t for t, _ in anchors]
    # Small clock errors occur around whole, half or quarter-hour zone jumps.
    votes = defaultdict(list)
    for t, item in shots:
        lo = bisect_left(times, t - MAX_OFFSET)
        hi = bisect_right(times, t + MAX_OFFSET)
        for ref, anchor in anchors[lo:hi]:
            delta = t - ref
            zone = round(delta / 900) * 900
            if abs(delta - zone) <= 90 and (hint is None or hint == zone):
                votes[zone].append((delta, t, item, anchor))

    ranked = []
    for candidates in votes.values():
        candidates.sort(key=lambda p: p[0])
        first = 0
        for last, pair in enumerate(candidates):
            while pair[0] - candidates[first][0] > 20:
                first += 1
            if last - first + 1 >= minimum:
                ranked.append((last - first + 1, candidates, first, last))
    if not ranked:
        return None
    ranked.sort(key=lambda entry: -entry[0])
    count, group, start, end = ranked[0]
    matches = sorted(group[start:end + 1], key=lambda pair: pair[1])
    span = matches[-1][1] - matches[0][1]
    offset = round(median(p[0] for p in matches))
    if span < 600 or count < .35 * min(len(shots), len(anchors)):
        return None
    for support, other, left, right in ranked[1:]:
        if support < .8 * count:
            break
        if other[right][0] < offset - 20 or other[left][0] > offset + 20:
            return None  # Repeated, equally plausible shooting patterns.

    origin = matches[0][1]
    slope = 0.0
    # Estimate gradual drift only with a long baseline and a consistent trend.
    if count >= 5 and span >= 7200:
        n = max(2, count // 3)
        early, late = matches[:n], matches[-n:]
        def middle(block, field):
            return median(pair[field] for pair in block)
        change = middle(late, 0) - middle(early, 0)
        rate = change / (middle(late, 1) - middle(early, 1))
        intercept = median(p[0] - rate * (p[1] - origin) for p in matches)
        errors = [abs(p[0] - intercept - rate * (p[1] - origin)) for p in matches]
        if abs(change) >= 3 and abs(rate) <= 10 / 3600 and max(errors) <= 3:
            slope = rate
            offset = round(intercept)
    evidence = [{"camera": p[2]["name"], "camera_time": p[2]["taken"],
                 "anchor": p[3]["name"], "anchor_time": p[3]["taken"], "delta": p[0]}
                for p in matches]
    return {"proposal": offset, "origin": origin, "slope": slope, "matches": count,
            "evidence": evidence[:5] + (evidence[-1:] if count > 5 else [])}


def distance(a, b):
    lat1, lat2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlon = math.radians(b["lon"] - a["lon"])
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(min(1, h)))


class Track:
    """Time-indexed, original GPS anchors for just one trip."""

    def __init__(self, rows):
        self.times = []
        self.points = []
        for row in rows:
            t = seconds(row)
            if self.times and self.times[-1] == t:
                if self.points[-1] and distance(row, self.points[-1]) > 50:
                    self.points[-1] = None  # conflicting records block both adjacent segments
            else:
                self.times.append(t)
                self.points.append(row)

    def estimate(self, item, t):
        pos = bisect_left(self.times, t)
        if len(self.times) < 2 or t < self.times[0] or t > self.times[-1]:
            item["reason"] = "No bracketing GPS photos"
            return
        if self.times[pos] == t:
            anchor = self.points[pos]
            if anchor is None:
                item["reason"] = "Conflicting GPS at this time"
                return
            item.update(lat=anchor["lat"], lon=anchor["lon"], radius=30,
                        confidence="High", reason="Same second as " + anchor["name"])
            return
        a, b = self.points[pos - 1], self.points[pos]
        if not a or not b:
            item["reason"] = "Conflicting GPS anchors"
            return
        gap = self.times[pos] - self.times[pos - 1]
        speed = distance(a, b) / gap
        if gap > MAX_GAP or speed > MAX_SPEED:
            item["reason"] = "GPS gap over 20 min" if gap > MAX_GAP else "Implausible travel speed"
            return
        ratio = (t - self.times[pos - 1]) / gap
        lon_delta = (b["lon"] - a["lon"] + 180) % 360 - 180
        lat = a["lat"] + (b["lat"] - a["lat"]) * ratio
        lon = (a["lon"] + lon_delta * ratio + 180) % 360 - 180
        # A heuristic allowance for anchor noise, timing error and unobserved motion.
        near = gap * min(ratio, 1 - ratio)
        radius = math.ceil(20 + 5 * speed + near * max(1.5, .5 * speed))
        if gap <= 120 and radius <= 125:
            confidence = "High"
        elif gap <= 600 and radius <= 600:
            confidence = "Moderate"
        else:
            confidence = "Low"
        item.update(lat=lat, lon=lon, radius=radius, confidence=confidence,
                    reason=f'{a["name"]} → {b["name"]} · {gap}s · {speed:.1f} m/s')


def recover_trip(rows, approvals, fixes, approximate=()):
    groups = []
    cameras = defaultdict(list)
    tagged = []
    for item in rows:
        item.update(recorded=item["taken"], manual=item["id"] in fixes, radius=None,
                    confidence="Unknown", reason="No capture time" if not item["taken"] else "No clock approval")
        if item["lat"] is not None:
            item.update(confidence="Verified", reason="Recorded GPS")
            if item["taken"] and item["kind"] == "photo":
                tagged.append(item)
        elif item["camera"] and item["kind"] == "photo":
            cameras[item["camera"]].append(item)
        elif item["taken"]:
            item["reason"] = "No camera model" if item["kind"] == "photo" else "Video metadata only"
        if item["manual"]:
            lat, lon = fixes[item["id"]]
            item.update(lat=lat, lon=lon, confidence="Verified", reason="Confirmed manually")

    # Prefer identifiable phones. Other tagged cameras can act as references
    # when the catalog has no phone model, but never vote for their own clock.
    phones = [p for p in tagged if any(word in p["camera"].lower()
              for word in ("iphone", "phone", "pixel", "galaxy", "sm-"))]
    for camera, shots in sorted(cameras.items()):
        trip = shots[0]["trip"]
        anchors = [p for p in (phones or tagged) if p["camera"] != camera]
        track = Track(anchors)
        pairs = visual.clock_pairs(shots, phones) if phones and any("visual" in s for s in shots) else []
        zone = visual.hint(pairs)
        burst = detect(shots, anchors)
        conflict = burst and zone is not None and abs(zone - burst["proposal"]) > 300
        clock = burst or (detect(shots, anchors, zone) if zone is not None else None) or {
            "proposal": None, "origin": 0, "slope": 0, "matches": 0, "evidence": []
        }
        if pairs:
            if conflict:
                clock.update(proposal=None, slope=0, visual_warning="Clock signals disagree. Check the pairs.")
            elif clock["proposal"] is None and zone is not None:
                clock.update(proposal=zone, coarse=True)
            clock.update(visual_pairs=pairs[:6], visual_count=len(pairs), visual_zone=zone)
        approved = approvals.get((trip, camera))
        clock.update(camera=camera, trip=trip, label=shots[0]["trip_label"], photos=len(shots),
                     anchors=len(anchors), approved=approved[0] if approved else None,
                     active_slope=approved[2] if approved else 0)
        if (trip, camera) in approximate:
            clock["approximate"] = True
        groups.append(clock)
        if not approved:
            continue
        offset, origin, slope = approved
        for item in shots:
            if not item["taken"]:
                continue
            t = seconds(item)
            corrected = t - round(offset + (t - origin) * slope)
            try:
                item["taken"] = (EPOCH + timedelta(seconds=corrected)).isoformat()
            except OverflowError:
                item["reason"] = "Clock correction outside date range"
                continue
            if not item["manual"]:
                track.estimate(item, corrected)
                if clock.get("approximate") and item["lat"] is not None:
                    # Visual-only offsets carry minutes of uncertainty. Do not
                    # turn a coincidental same-second anchor into a precise pin.
                    item.update(confidence="Low", radius=max(item["radius"], 300 * MAX_SPEED),
                                reason="Approximate clock · confirm the location")
    return groups


def snapshot(db, columns, *, use_visual=True):
    rows = db.execute(f"""SELECT {columns}, COALESCE(trip,1) AS trip, size, modified
                          FROM media LEFT JOIN membership ON media.id=membership.media_id
                          ORDER BY taken IS NULL, taken, name, id""")
    trips = dict(db.execute("SELECT id,label FROM trips"))
    approvals = {(trip, cam): (sec, origin, slope) for trip, cam, sec, origin, slope in
                 db.execute("SELECT * FROM clocks ORDER BY trip,camera")}
    approximate = {tuple(r) for r in db.execute("SELECT trip,camera FROM approximate_clocks")}
    fixes = {key: (lat, lon) for key, lat, lon in db.execute("SELECT * FROM fixes ORDER BY media_id")}
    marked = dict(db.execute("SELECT media_id,digest FROM public_photos ORDER BY media_id"))
    revision = sha256(repr((approvals, sorted(approximate), fixes, marked)).encode())
    from . import gpx, explorer
    tracks = gpx.load(db, revision)
    ratings = dict(db.execute("SELECT * FROM ratings ORDER BY media_id"))
    revision.update(repr(ratings).encode())
    by_trip = defaultdict(list)
    for row in rows:
        revision.update(repr(tuple(row)).encode())
        item = dict(row)
        item["rating"] = ratings.get(item["id"], 0)
        item["public"] = item["id"] in marked
        del item["size"], item["modified"]
        item["trip_label"] = trips[item["trip"]]
        by_trip[item["trip"]].append(item)
    groups = []
    items = []
    if use_visual:
        visual.attach(db, by_trip, fixes, revision)
    from .jobs import progress
    for trip, trip_rows in by_trip.items():
        progress()
        trip_groups = recover_trip(trip_rows, approvals, fixes, approximate)
        groups.extend(trip_groups)
        gpx.locate(trip_rows, tracks.get(trip), approvals, approximate, trip_groups)
        for item in trip_rows:
            if not item.get("gpx"):
                visual.locate(item)
            if item.get("track_warning"):
                item["reason"] += " · " + item["track_warning"]
        items.extend(trip_rows)
    items.sort(key=lambda x: (x["taken"] is None, x["taken"], x["name"], x["id"]))
    state = {"items": items, "groups": groups, "revision": revision.hexdigest()}
    if use_visual:
        state.update(explorer.journeys(items, tracks))
    else:
        state["tracks"] = tracks
    return state


def report(db, columns, action=None):
    state = snapshot(db, columns)
    if action is None:
        return state
    if not isinstance(action, dict) or action.get("revision") != state["revision"]:
        raise StaleReview("Library changed. Reload before saving.")
    verb = action.get("action")
    if verb in ("approve", "revoke"):
        key = (action.get("trip"), action.get("camera"))
        group = next((g for g in state["groups"] if (g["trip"], g["camera"]) == key), None)
        if not group or type(key[0]) is not int:
            raise ValueError("Choose a valid trip and camera.")
        if verb == "revoke":
            db.execute("DELETE FROM clocks WHERE trip=? AND camera=?", key)
        else:
            value = action.get("seconds")
            if type(value) is not int or abs(value) > MAX_OFFSET:
                raise ValueError("Clock error must be within 26 hours.")
            slope = group["slope"] if value == group["proposal"] else 0
            db.execute("INSERT OR REPLACE INTO clocks VALUES (?,?,?,?,?)",
                       (*key, value, group["origin"], slope))
            if ((group.get("coarse") and value == group["proposal"]) or
                    (group.get("approximate") and value == group["approved"])):
                db.execute("INSERT INTO approximate_clocks VALUES (?,?)", key)
    elif verb in ("dismiss", "restore"):
        key, anchor = action.get("id"), action.get("anchor")
        item = next((x for x in state["items"] if x["id"] == key), None)
        if (type(key) is not int or type(anchor) is not int or not item or
                not any(h["id"] == anchor for h in item.get("visual", []))):
            raise ValueError("Choose a valid visual match.")
        db.execute("UPDATE ai_checks SET dismissed=? WHERE photo=? AND anchor=?",
                   (verb == "dismiss", key, anchor))
    elif verb in ("confirm", "locate", "reset", "publish", "unpublish", "rate"):
        key = action.get("id")
        item = next((x for x in state["items"] if x["id"] == key), None)
        if not item or type(key) is not int:
            raise ValueError("Select an item first.")
        if verb == "rate":
            stars = action.get("stars")
            if item["kind"] != "photo" or type(stars) is not int or not 0 <= stars <= 5:
                raise ValueError("Choose a photo and a rating from 0 to 5.")
            db.execute("INSERT OR REPLACE INTO ratings VALUES (?,?)", (key, stars))
        elif verb == "publish":
            if item["kind"] != "photo" or not item["has_preview"]:
                raise ValueError("Choose a photo with a preview.")
            path, size, modified = db.execute(
                "SELECT path,size,modified FROM media WHERE id=?", (key,)).fetchone()
            path = Path(path)
            try:
                stat = path.stat()
                if path.is_symlink() or (stat.st_size, stat.st_mtime_ns) != (size, modified):
                    raise ValueError("Photo changed. Import it again before marking it public.")
                with path.open("rb") as stream:
                    digest = file_digest(stream, "sha256").hexdigest()
            except OSError as exc:
                raise ValueError("Original unavailable. Reconnect the drive or reimport.") from exc
            db.execute("INSERT OR REPLACE INTO public_photos VALUES (?,?)", (key, digest))
        elif verb == "unpublish":
            db.execute("DELETE FROM public_photos WHERE media_id=?", (key,))
        elif verb == "reset":
            db.execute("DELETE FROM fixes WHERE media_id=?", (key,))
        else:
            coords = item if verb == "confirm" else action
            lat, lon = coords.get("lat"), coords.get("lon")
            if (type(lat) not in (float, int) or type(lon) not in (float, int)
                    or not (-90 <= lat <= 90 and -180 <= lon <= 180)):
                raise ValueError("Use valid latitude and longitude.")
            db.execute("INSERT OR REPLACE INTO fixes VALUES (?,?,?)", (key, lat, lon))
    else:
        raise ValueError("Unsupported review action.")
    return snapshot(db, columns)
