"""Journey segments and stable, non-chaining place groups for the private viewer."""
from bisect import bisect_left, bisect_right
from collections import defaultdict
from itertools import product
from math import cos, floor, radians, sin

from .gpx import zone_text
from .recovery import distance, seconds, MAX_SPEED

PLACE = 100
STOP_RADIUS = 75
MIN_STOP = 300
MAX_LINK = 7200


def place_cell(point):
    lat, lon = radians(point["lat"]), radians(point["lon"])
    return tuple(floor(v * 6371000 / PLACE) for v in
                 (cos(lat)*cos(lon), cos(lat)*sin(lon), sin(lat)))


def assign_places(items):
    # A fixed representative prevents a chain of nearby photos merging a whole trail.
    grid = defaultdict(list)
    for p in sorted(items, key=lambda p: (p["confidence"] != "Verified", p["id"])):
        if p["lat"] is None or p["kind"] != "photo":
            continue
        cell = place_cell(p)
        candidates = (ref for neighbor in product(*(range(v-1, v+2) for v in cell))
                      for ref in grid.get(neighbor, ()))
        nearest = min(candidates, key=lambda ref: distance(ref, p), default=None)
        if nearest and distance(nearest, p) <= PLACE:
            p["place"] = nearest["id"]
        else:
            p["place"] = p["id"]
            grid[cell].append(p)


def stop_windows(points):
    """Find sustained proximity to an arrival point, without summing GPS jitter."""
    stamps = [p["t"] for p in points]
    start = 0
    while start < len(points) - 1:
        end = start + 1
        if points[-1]["t"] - points[start]["t"] < MIN_STOP:
            break
        # Cheap rejection on dense moving tracks. Any qualifying window must
        # include this point, even with irregular recording intervals.
        threshold = bisect_left(stamps, stamps[start]+MIN_STOP, end)
        if distance(points[start], points[threshold]) > STOP_RADIUS:
            start += 1
            continue
        while end < len(points) and distance(points[start], points[end]) <= STOP_RADIUS:
            end += 1
        if points[end-1]["t"] - points[start]["t"] >= MIN_STOP:
            yield start, end-1
            start = end
        else:
            start += 1


def movement(points, source, trip):
    """Pool noisy instantaneous speeds over short windows before assigning a mode."""
    blocks = []
    i = 0
    while i < len(points)-1:
        j = i+1
        while j < len(points)-1 and points[j]["t"] - points[i]["t"] < 35:
            j += 1
        dt = points[j]["t"] - points[i]["t"]
        meters = sum(distance(points[k], points[k+1]) for k in range(i, j))
        speed = meters / dt
        mode = "Drive" if speed >= 5 else "Walk / hike" if .3 <= speed <= 2.8 else "Uncertain"
        if blocks and blocks[-1]["mode"] == mode:
            blocks[-1]["points"].extend(points[i+1:j+1])
            blocks[-1]["meters"] += meters
        else:
            blocks.append(dict(trip=trip, mode=mode, source=source, points=points[i:j+1], meters=meters))
        i = j
    for block in blocks:
        pts = block["points"]
        block["meters"] = round(block["meters"])
        gap = max(b["t"] - a["t"] for a, b in zip(pts, pts[1:]))
        noise = max(p.get("radius", 0) for p in pts)
        block["radius"] = max(noise, round(12 + gap * .8) if source == "GPX" else round(30 + gap * 1.5))
    return blocks


def overnight(a, b):
    return (a["t"] // 86400 != b["t"] // 86400 and
            4*3600 <= b["t"]-a["t"] <= 16*3600 and
            a["t"] % 86400 >= 16*3600 and b["t"] % 86400 <= 12*3600)


def segment(points, source, trip, lines, stops):
    left = 0
    for i, j in stop_windows(points):
        a, b = points[i], points[j]
        lines.extend(movement(points[left:i+1], source, trip))
        stops.append(dict(trip=trip, start=a["t"], end=b["t"], lat=a["lat"], lon=a["lon"],
                          source=source, overnight=overnight(a, b), inferred=False))
        # Retain the real recording during a stop, even on a tight switchback.
        if source == "GPX":
            lines.append(dict(trip=trip, mode="Stop", source=source, points=points[i:j+1],
                              meters=0, radius=STOP_RADIUS))
        left = j
    lines.extend(movement(points[left:], source, trip))


def trip_segments(trip, shots, tracks, lines, stops):
    # Start a new estimated run at each GPX boundary. Photos within a track
    # cannot add a straight shortcut across its bends.
    runs = []
    for pts, _, _ in tracks:
        segment(pts, "GPX", trip, lines, stops)
        runs.append((pts[0]["t"], pts[-1]["t"], pts[0], pts[-1]))
    runs.extend((p["t"], p["t"], p, p) for p in shots)
    runs.sort(key=lambda r: (r[0], -r[1]))
    chain = []
    for start, end, first, last in runs:
        if chain:
            prev = chain[-1]
            dt = start-prev["t"]
            if dt <= 0:
                if end > prev["t"]:
                    segment(chain, "Estimated", trip, lines, stops)
                    chain = [last]
                continue
            dist = distance(first, prev)
            if dt > MAX_LINK or dist / dt > MAX_SPEED:
                segment(chain, "Estimated", trip, lines, stops)
                chain = []
                if dist <= PLACE and overnight(prev, first):
                    stops.append(dict(trip=trip, start=prev["t"], end=start, lat=prev["lat"],
                                      lon=prev["lon"], source="Estimated", overnight=True, inferred=True))
        chain.append(first)
        if end > start:
            segment(chain, "Estimated", trip, lines, stops)
            chain = [last]
    segment(chain, "Estimated", trip, lines, stops)


def visits(rows, tracks, stops):
    # A GPX excursion counts as a departure even when no photos were taken on it.
    samples = sorted((p for pts, _, _ in tracks for p in pts), key=lambda p: p["t"])
    times = [p["t"] for p in samples]
    previous = None
    for item in rows:
        if "place" not in item or "t" not in item:
            continue
        t = item["t"]
        new = (previous is None or item["place"] != previous["place"]
               or t-previous["t"] > MAX_LINK)
        if not new:
            lo, hi = bisect_right(times, previous["t"]), bisect_left(times, t)
            new = any(distance(item, p) > 2*PLACE for p in samples[lo:hi])
        item["visit"] = item["id"] if new else previous["visit"]
        previous = item
    dated = [p for p in rows if "visit" in p]
    times = [p["t"] for p in dated]
    for stop in stops:
        lo, hi = bisect_left(times, stop["start"]), bisect_right(times, stop["end"])
        for p in dated[lo:hi]:
            if distance(stop, p) <= PLACE:
                stop["visit"] = p["visit"]
                break


def journeys(items, tracks):
    assign_places(items)
    by_trip = defaultdict(list)
    for item in items:
        if item["taken"]:
            item["t"] = seconds(item)
        by_trip[item["trip"]].append(item)
    lines, stops, info = [], [], []
    for trip, rows in by_trip.items():
        parts = tracks.get(trip, [])
        for name, zone in sorted({(name, zone) for _, name, zone in parts}):
            info.append(dict(trip=trip, name=name, zone=zone_text(zone)))
        shots = [dict(t=p["t"], lat=p["lat"], lon=p["lon"], radius=p["radius"] or 0)
                 for p in rows if "place" in p and "t" in p]
        trip_stops = []
        trip_segments(trip, shots, parts, lines, trip_stops)
        visits(rows, parts, trip_stops)
        stops.extend(trip_stops)
    lines.sort(key=lambda r: r["points"][0]["t"])
    stops.sort(key=lambda s: s["start"])
    return dict(lines=lines, stops=stops, tracks=info)
