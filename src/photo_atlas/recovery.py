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
MAX_SPEED = 50  # metres/second, a reliability check, not a cutoff in automatic trips
EDGE_SECONDS = 90 * 60
UNPLACED = "Couldn't place (no phone photo within 1.5 hours)"


class StaleReview(ValueError):
    """A second viewer or import changed the evidence after this page loaded."""


def seconds(item, field="taken"):
    # Compare displayed device wall times. Applying the host timezone here would
    # make the very same trip produce different answers on different machines.
    return int((datetime.fromisoformat(item[field]) - EPOCH).total_seconds())


# A two-minute pause can start a burst, but only a ten-minute break starts
# another independent vote. Work in recorded wall time, even across midnight.
STOP_GAP = 600
ZONE = 900
FINE = 90
WINDOW = 20
SEARCH = 180


class Session:
    def __init__(self, t):
        self.start = self.end = t
        self.photos = {}
        self.bursts = []

    def add(self, t, item):
        if not self.photos or t - self.end >= 120:
            self.bursts.append(t)
        self.photos[t] = item
        self.end = t

    @property
    def middle(self):
        return (self.start + self.end) / 2


def sessions(rows, *, reference=False):
    dated = [(seconds(item), item) for item in rows if item["taken"]]
    dated.sort(key=lambda p: p[0])
    stops = []
    for t, item in dated:
        if not stops or t - stops[-1].end >= STOP_GAP:
            # A phone often comes out only twice at a long stop. Count that
            # visit once when its original GPS shows no change of place.
            same_place = (reference and stops and t - stops[-1].end <= 2400
                          and item.get("lat") is not None)
            if same_place:
                first = stops[-1].photos[stops[-1].start]
                same_place = first.get("lat") is not None and distance(first, item) <= 100
            if not same_place:
                stops.append(Session(t))
        stops[-1].add(t, item)
    return stops


def _consensus(votes, minimum):
    """One representative per stop in a tight band of time differences.

    Within 20 s of a fixed shift, distinct intervals separated by 600 s
    cannot share a shot. Retain one vote per pair, even in a long burst.
    """
    ranked = []
    winner = {}
    for buckets in votes.values():
        deltas = sorted(buckets)
        for left, delta in enumerate(deltas):
            right = bisect_right(deltas, delta + WINDOW)
            # Only score maximal windows. A subset cannot have more support.
            if left and deltas[right - 1] - deltas[left - 1] <= WINDOW:
                continue
            center = (delta + deltas[right - 1]) / 2
            chosen = {}
            for d in sorted(deltas[left:right], key=lambda n: abs(n - center)):
                for key, pair in buckets[d].items():
                    chosen.setdefault(key, pair)
            if len(chosen) >= 2:
                ranked.append((len(chosen), median(p[0] for p in chosen.values())))
                if len(chosen) > len(winner):
                    winner = chosen
    count = len(winner)
    if count < minimum:
        return None
    best = median(p[0] for p in winner.values())
    # A busy trip can produce three loose coincidences. Unless those
    # agree to within a couple seconds, require a two-stop lead.
    spread = max(p[0] for p in winner.values()) - min(p[0] for p in winner.values())
    if any(abs(value - best) > WINDOW and
           (n >= .8 * count or (minimum == 3 and spread > 2 and n == count - 1))
           for n, value in ranked):
        return None
    return sorted(winner.values(), key=lambda p: p[1])


def _bursts(shots, anchors, hint, *, sparse=False):
    refs = [(t, stop) for stop in anchors for t in stop.bursts]
    times = [t for t, _ in refs]
    votes = defaultdict(lambda: defaultdict(dict))
    for stop in shots:
        for t in stop.bursts:
            lo = bisect_left(times, t - MAX_OFFSET)
            hi = bisect_right(times, t + MAX_OFFSET)
            for ref, anchor in refs[lo:hi]:
                delta = t - ref
                zone = round(delta / ZONE) * ZONE
                if abs(delta - zone) <= FINE and (hint is None or hint == zone):
                    votes[zone][delta].setdefault((stop, anchor),
                        (delta, t, stop.photos[t], anchor.photos[ref]))
    matches = _consensus(votes, 2 if sparse else 3)
    if not matches:
        return None
    count = len(matches)
    span = matches[-1][1] - matches[0][1]
    offset = round(median(p[0] for p in matches))
    if sparse:
        # Two entire stops can establish a clock on a short outing. Do not
        # cherry-pick two coincidences from a longer, conflicting schedule.
        if count != 2 or abs(matches[0][0] - matches[1][0]) > 5:
            return None
        # Two regularly spaced solo shots on a round quarter-hour can just
        # as easily be two midpoints. Require more support in that case.
        if (offset and offset % ZONE == 0 and span % ZONE == 0
                and all(len(s.photos) == 1 for s in shots + anchors)):
            return None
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
    precise = count >= 4 and all(abs(p[0] - offset - slope * (p[1] - origin)) <= 10 for p in matches)
    return {"proposal": offset, "origin": origin, "slope": slope, "matches": count, "clear": precise,
            "evidence": evidence[:5] + (evidence[-1:] if count > 5 else [])}


def _overlap(a, b, shift):
    """Fraction of the shorter session covered, or a single shot inside a stop."""
    overlap = min(a.end - shift, b.end) - max(a.start - shift, b.start)
    shorter = min(a.end - a.start, b.end - b.start)
    if overlap < 0 or overlap < shorter / 3:
        return None
    return overlap, overlap / shorter if shorter else 1.0


def _refine(pairs, shift):
    # Look inside the stops, including photos the burst pass never sees.
    # One coincidental close shot cannot supply seconds, nor can a busy stop.
    votes = defaultdict(lambda: defaultdict(dict))
    for a, b in pairs:
        times = list(b.photos)
        for t in a.photos:
            i = bisect_left(times, t - shift)
            for ref in times[max(i - 1, 0):i + 1]:
                delta = t - ref
                if abs(delta) <= MAX_OFFSET and abs(delta - shift) <= FINE:
                    votes[0][delta].setdefault((a, b), (delta, t, a.photos[t], b.photos[ref]))
    return _consensus(votes, 2)


def _session_match(shots, anchors, hint, *, sparse=False):
    # Only consider windows whose midpoints can agree within half a zone
    # step. Never treat several isolated, disjoint bursts as a long session.
    times = [s.middle for s in anchors]
    candidates = defaultdict(list)
    limit = MAX_OFFSET + ZONE // 2
    for a in shots:
        lo = bisect_left(times, a.middle - limit)
        hi = bisect_right(times, a.middle + limit)
        for b in anchors[lo:hi]:
            if max(a.end - a.start, b.end - b.start) < 120:
                continue
            diff = a.middle - b.middle
            nearest = round(diff / ZONE) * ZONE
            for zone in (nearest, nearest + (ZONE if diff > nearest else -ZONE)):
                if abs(zone) > MAX_OFFSET or (hint is not None and zone != hint):
                    continue
                # An isolated shot can support a zone if it is already
                # inside the other stop. Do not slide it into a match.
                if (a.start == a.end or b.start == b.end) and _overlap(a, b, zone) is None:
                    continue
                if abs(diff - zone) <= ZONE / 2 + SEARCH:
                    candidates[zone].append((a, b, diff))

    ranked = []
    winner = None
    for zone, options in candidates.items():
        if len(options) < 2:
            continue
        for residual in range(-SEARCH, SEARCH + 1, 30):
            shift = zone + residual
            if abs(shift) > MAX_OFFSET:
                continue
            edges = []
            for a, b, diff in options:
                error = abs(diff - shift)
                if error > ZONE / 2:
                    continue
                hit = _overlap(a, b, shift)
                if hit is not None:
                    _, coverage = hit
                    quality = .55 + .45 * coverage - .18 * error / (ZONE / 2)
                    edges.append((quality, a, b))
            # A long session must never stand in for multiple shorter ones.
            used, pairs, score = set(), [], 0
            for quality, a, b in sorted(edges, key=lambda e: -e[0]):
                if a in used or b in used:
                    continue
                used.update((a, b))
                pairs.append((a, b))
                score += quality
            if len(pairs) < 2:
                continue
            # Prefer the zone itself over shifting every stop to line up
            # first shots. Reward agreement at both ends of the trip.
            score -= len(pairs) * .18 * abs(residual) / SEARCH
            if shots[0] in used and anchors[0] in used and shots[-1] in used and anchors[-1] in used:
                score += .5
            # Edge contact alone is weak evidence. At least three matches
            # must put the midpoint of the shorter interval inside the longer.
            support = frozenset((a, b) for a, b in pairs
                                if abs(a.middle - b.middle - shift) <= max(a.end-a.start, b.end-b.start)/2)
            ranked.append((score, zone, shift, support))
            if winner is None or (score, -abs(residual)) > winner[:2]:
                winner = score, -abs(residual), zone, shift, pairs, support
    if winner is None:
        return None
    best, _, zone, shift, pairs, strong = winner
    if sparse:
        # With only two visits, require two sustained, closely centred
        # overlaps at the same zone, without sliding an isolated shot.
        if (len(strong) != 2 or best < 2.25 or
                any(min(a.end-a.start, b.end-b.start) < 120 or
                    abs(a.middle - b.middle - zone) > SEARCH or
                    not (hit := _overlap(a, b, zone)) or hit[1] < .75 for a, b in pairs)):
            return None
    elif len(strong) < 3 or best < 2.5:
        return None
    # A broad, well-centred consensus is stronger than a few overlaps
    # at the edges of otherwise unrelated shooting schedules.
    clear = (len(strong) >= 4 and best >= .82 * len(pairs)
             and 2 * len(strong) >= min(len(shots), len(anchors)))
    lead = 0 if clear or len(pairs) == len(shots) == len(anchors) else 1.75
    for score, other, value, keys in ranked:
        if score < .8 * best and best - score >= lead:
            continue
        if other == zone and (abs(value - shift) <= SEARCH or score < .8 * best):
            continue
        # Broad stops can support two neighbouring zone ticks. Only
        # independent pairings are rivals, including within the same zone.
        if abs(other - zone) <= ZONE and len(strong & keys) * 2 >= max(len(strong), len(keys)):
            continue
        return None
    pairs.sort(key=lambda p: p[0].start)
    close = _refine(pairs, shift)
    if close:
        refined = round(median(p[0] for p in close))
        # Refinement must still explain the stops that established the zone.
        if abs(refined - zone) <= SEARCH and all(_overlap(a, b, refined) for a, b in pairs):
            shift = refined
        else:
            close = None
    evidence = [{"camera_time": a.photos[a.start]["taken"], "camera_end": a.photos[a.end]["taken"],
                 "anchor_time": b.photos[b.start]["taken"], "anchor_end": b.photos[b.end]["taken"],
                 "overlap": _overlap(a, b, shift)[0]} for a, b in pairs]
    return {"proposal": shift, "origin": pairs[0][0].start, "slope": 0, "clear": clear,
            "method": "sessions", "matches": len(pairs), "refined": len(close or []),
            "evidence": evidence[:5] + (evidence[-1:] if len(evidence) > 5 else [])}


def _zone_sweep(shots, references):
    """Last resort for automatic trips. Compare fixed local zones without
    fitting seconds, stretching stops or mixing evidence across phones."""
    candidates = {}
    for refs in references:
        centers = [s.middle for s in refs]
        for shift in range(-12 * 3600, 14 * 3600 + 1, 1800):
            edges = []
            for a in shots:
                mid = a.middle - shift
                left = bisect_left(centers, mid - 600)
                right = bisect_right(centers, mid + 600)
                for b in refs[left:right]:
                    if min(a.end-a.start, b.end-b.start) < 120:
                        continue
                    hit = _overlap(a, b, shift)
                    if hit:
                        error = abs(mid - b.middle)
                        edges.append((hit[1] * (1 - error / 600), error, a, b, hit[0]))
            pairs, used = [], set()
            for edge in sorted(edges, key=lambda e: -e[0]):
                _, _, a, b, _ = edge
                if a not in used and b not in used:
                    pairs.append(edge)
                    used.update((a, b))
            score = sum(e[0] for e in pairs)
            if pairs and score > candidates.get(shift, (0,))[0]:
                candidates[shift] = score, pairs
    if not candidates:
        return None
    winner = max(candidates, key=lambda z: candidates[z][0])
    best, pairs = candidates.pop(winner)
    strong = [e for e in pairs if e[1] <= 300]
    # Require several closely aligned stops, broad time coverage and a
    # clear lead over every competing zone, including a repeated itinerary.
    if (len(strong) < 3 or median(e[1] for e in strong) > 120 or best < 2
            or max(e[2].middle for e in strong) - min(e[2].middle for e in strong) < 3600
            or any(score >= .8 * best for score, _ in candidates.values())):
        return None
    strong.sort(key=lambda e: e[2].start)
    evidence = [dict(camera_time=a.photos[a.start]["taken"], camera_end=a.photos[a.end]["taken"],
                     anchor_time=b.photos[b.start]["taken"], anchor_end=b.photos[b.end]["taken"],
                     overlap=overlap) for _, _, a, b, overlap in strong[:6]]
    return dict(proposal=winner, origin=strong[0][2].start, slope=0, method="sessions",
                zone_sweep=True, refined=0, clear=False, matches=len(strong), evidence=evidence)


def detect(camera, phone, hint=None, *, automatic=False):
    """Try precise bursts first, then compare the time spent at each stop."""
    shots = sessions(camera)
    if len(shots) < 2 or (len(shots) == 2 and not automatic):
        return None
    # Never manufacture a long phone session from shots on different devices.
    devices = defaultdict(list)
    for item in phone:
        devices[item.get("camera")].append(item)
    if len(shots) == 2:
        if len(devices) != 1:
            return None
        refs = sessions(phone, reference=True)
        if len(refs) != 2:
            return None
        result = _bursts(shots, refs, hint, sparse=True)
        if result:
            result["method"] = "two_stops"
            return result
        return _session_match(shots, refs, hint, sparse=True)
    references = [stops for rows in devices.values() if len(stops := sessions(rows, reference=True)) >= 3]
    for detector in (_bursts, _session_match):
        results = [r for refs in references if (r := detector(shots, refs, hint))]
        if results:
            best = max(results, key=lambda r: r["matches"])
            for other in results:
                if (other["matches"] >= .8 * best["matches"]
                        and abs(other["proposal"] - best["proposal"]) > WINDOW):
                    return None
            return best
    return _zone_sweep(shots, references) if automatic and hint is None else None


def distance(a, b):
    lat1, lat2 = math.radians(a["lat"]), math.radians(b["lat"])
    dlon = math.radians(b["lon"] - a["lon"])
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(min(1, h)))


def allow_for_timing(item, speed):
    """A time inferred from stops must not produce a same-second precision claim."""
    margin = item.get("timing_margin")
    if margin:
        item["radius"] += math.ceil(margin * max(1.5, speed))
        if item["confidence"] != "Low":
            item["confidence"] = "Low" if item["radius"] > 600 else "Moderate"
        item["reason"] += " · Approximate camera time"


class Track:
    """Time-indexed, original GPS anchors for just one trip."""

    @classmethod
    def for_trip(cls, rows, parts):
        """One continuous time axis. Never propagate a guess into the next guess."""
        # Only recorded GPS can extend the time window. Confirming a camera
        # guess near an edge must not enable another 90 minutes of guesses.
        refs = [p for p in rows if p["confidence"] == "Verified" and p.get("clock_reference")
                and p["taken"] and p["kind"] == "photo"]
        phones = [p for p in refs if is_phone(p)]
        # Track samples are already in local wall time. Keep their timestamps
        # even in recording gaps, without fabricating a recorded route.
        for run, name, _ in parts:
            refs.extend(dict(p, name=name) for p in run)
        track = cls(refs, automatic=True)
        track._find_stays(rows, phones)
        return track

    def _find_stays(self, rows, phones):
        # A stationary phone and a continuing camera sequence are independent
        # evidence for a stop. Never infer an extended stop from two endpoints.
        from .explorer import MIN_STOP, STOP_RADIUS
        devices = defaultdict(list)
        for p in phones:
            devices[p["camera"]].append(p)
        for group in devices.values():
            for stop in sessions(group, reference=True):
                if len(stop.photos) < 3 or stop.end - stop.start < MIN_STOP:
                    continue
                if all(distance(stop.photos[stop.start], p) <= STOP_RADIUS for p in stop.photos.values()):
                    self.stops.update((stop.start, stop.end))
        if not self.stops:
            return
        cameras = defaultdict(list)
        for p in rows:
            if p["kind"] == "photo" and p["camera"] and p["confidence"] != "Verified":
                cameras[p["camera"]].append(p)
        for camera, shots in cameras.items():
            for stop in sessions(shots):
                if len(stop.photos) >= 3:
                    for t in stop.photos:
                        self.shooting[camera, t] = (stop.start, stop.end)

    def __init__(self, rows, *, automatic=False):
        self.automatic = automatic
        self.times = []
        self.points = []
        self.conflicts = {}
        self.stops = set()
        self.shooting = {}

        def stamp(row):
            return row["t"] if "t" in row else seconds(row)
        # Place a recorded track first on ties. Keep input order for phone ties.
        if automatic:
            rows = sorted(rows, key=lambda r: (stamp(r), "t" not in r))
        for row in rows:
            t = stamp(row)
            if self.times and self.times[-1] == t:
                if self.points[-1] and distance(row, self.points[-1]) > 50:
                    if automatic:
                        self.conflicts[t] = max(self.conflicts.get(t, 0), math.ceil(distance(row, self.points[-1])))
                    else:
                        self.points[-1] = None  # strict mode blocks both adjacent segments
            else:
                self.times.append(t)
                self.points.append(row)

        if automatic:
            self._skip_spikes()

    def _skip_spikes(self):
        # A short, implausible out-and-back is probably a bad GPS fix. Require
        # two fast legs, a credible shortcut and a large detour. A single fast
        # leg or sustained high speed (e.g. a train) never removes a sample.
        skip = set()
        for i in range(1, len(self.times)-1):
            t = self.times[i]
            left, right = t-self.times[i-1], self.times[i+1]-t
            if max(left, right) > 300 or i-1 in skip:
                continue
            a, b, c = self.points[i-1:i+2]
            out = distance(a, b)
            if out <= MAX_SPEED * left + 50:
                continue
            back = distance(b, c)
            if back <= MAX_SPEED * right + 50:
                continue
            direct = distance(a, c)
            if direct <= MAX_SPEED * (left+right) + 50 and out+back > max(500, 4 * direct):
                skip.add(i)
        if skip:
            self.times = [t for i, t in enumerate(self.times) if i not in skip]
            self.points = [p for i, p in enumerate(self.points) if i not in skip]

    def _edge(self, item, t):
        i = 0 if self.times and t < self.times[0] else -1
        if not self.times or abs(t - self.times[i]) > EDGE_SECONDS:
            item.update(lat=None, lon=None, confidence="Unknown", radius=None, reason=UNPLACED)
            return
        point = self.points[i]
        elapsed = abs(t - self.times[i])
        speed = 1.5
        if len(self.times) > 1:
            j = 1 if i == 0 else -2
            speed = max(speed, distance(point, self.points[j]) / abs(self.times[i]-self.times[j]))
        item.update(lat=point["lat"], lon=point["lon"], confidence="Low",
                    radius=math.ceil(30 + elapsed * min(speed, MAX_SPEED)),
                    reason=f'Nearest location · {point["name"]} · {elapsed:g}s away')
        allow_for_timing(item, min(speed, MAX_SPEED))

    def estimate(self, item, t):
        pos = bisect_left(self.times, t)
        if self.automatic and (not self.times or t < self.times[0] or t > self.times[-1]):
            self._edge(item, t)
            if item.get("lat") is not None:
                self._uncertainty(item, self.times[0 if pos == 0 else -1])
            return
        if not self.automatic and (len(self.times) < 2 or t < self.times[0] or t > self.times[-1]):
            item["reason"] = "No bracketing GPS photos"
            return
        if self.times[pos] == t:
            anchor = self.points[pos]
            if anchor is None:
                item["reason"] = "Conflicting GPS at this time"
                return
            item.update(lat=anchor["lat"], lon=anchor["lon"], radius=30,
                        confidence="High", reason="Same second as " + anchor["name"])
            if self.automatic:
                self._uncertainty(item, t)
            if item.get("timing_margin"):
                speeds = [distance(anchor, self.points[i]) / abs(self.times[i] - t)
                          for i in (pos - 1, pos + 1) if 0 <= i < len(self.points) and self.points[i]]
                allow_for_timing(item, min(MAX_SPEED, max(speeds, default=0)))
            return
        a, b = self.points[pos - 1], self.points[pos]
        if not a or not b:
            item["reason"] = "Conflicting GPS anchors"
            return
        gap = self.times[pos] - self.times[pos - 1]
        speed = distance(a, b) / gap
        if not self.automatic and (gap > MAX_GAP or speed > MAX_SPEED):
            item["reason"] = "GPS gap over 20 min" if gap > MAX_GAP else "Implausible travel speed"
            return
        ratio = (t - self.times[pos - 1]) / gap
        lon_delta = (b["lon"] - a["lon"] + 180) % 360 - 180
        lat = a["lat"] + (b["lat"] - a["lat"]) * ratio
        lon = (a["lon"] + lon_delta * ratio + 180) % 360 - 180
        # A heuristic allowance for anchor noise, timing error and unobserved motion.
        near = gap * min(ratio, 1 - ratio)
        radius = math.ceil(20 + 5 * speed + near * max(1.5, .5 * speed))
        if speed > MAX_SPEED:
            confidence = "Low"
            radius = max(radius, math.ceil(distance(a, b)))
        elif gap <= 120 and radius <= 125:
            confidence = "High"
        elif gap <= 600 and radius <= 600:
            confidence = "Moderate"
        else:
            confidence = "Low"
        item.update(lat=lat, lon=lon, radius=radius, confidence=confidence,
                    reason=f'{a["name"]} → {b["name"]} · {gap}s · {speed:.1f} m/s')
        if self.automatic:
            # Extend the observed stay only near its boundary and when the
            # remaining journey is reachable. Keep the full motion allowance.
            span = self.shooting.get((item.get("camera"), t))
            if span and gap > MAX_GAP and near <= min(gap / 4, MAX_GAP):
                k = pos - 1 if ratio < .5 else pos
                boundary = self.times[k]
                if (boundary in self.stops and span[0] <= boundary <= span[1]
                        and (span[1] - boundary if ratio < .5 else boundary - span[0]) <= min(gap / 4, MAX_GAP)
                        and distance(a, b) <= (gap - near) * MAX_SPEED):
                    stay = self.points[k]
                    item.update(lat=stay["lat"], lon=stay["lon"], reason="Still shooting at the same stop",
                                radius=max(radius, math.ceil(speed * near) + 30))
            self._uncertainty(item, self.times[pos-1], self.times[pos])
        allow_for_timing(item, speed)

    def _uncertainty(self, item, *times):
        spread = max(self.conflicts.get(t, 0) for t in times)
        if spread:
            item.update(confidence="Low", radius=max(spread, item["radius"]),
                        reason="Recorded locations disagree · " + item["reason"])

    def refine(self, item):
        """Prefer a distinctive, reachable visual match over a loose time fix."""
        if item["confidence"] == "Verified":
            return
        if item["confidence"] == "Low":
            candidate = dict(item, lat=None, lon=None)
            visual.locate(candidate)
            if candidate.get("visual_only") and candidate["radius"] < item["radius"]:
                t = seconds(item)
                pos = bisect_left(self.times, t)
                # Allow time uncertainty and the size of the visual match,
                # but do not teleport to an unrelated visit or a distant peak.
                if all(distance(candidate, self.points[i]) <= candidate["radius"] + 50 +
                       MAX_SPEED * (abs(t-self.times[i]) + item.get("timing_margin", 0))
                       for i in (pos-1, pos) if 0 <= i < len(self.times)):
                    item.update(candidate)
                    item["visual_note"] = "Matched a photo near the route."
                    return
        visual.locate(item)
        if item.get("visual_only"):
            item["visual_note"] = "Location from a matching photo."


def is_phone(p):
    model = (p["camera"] or "").lower()
    return any(word in model for word in ("iphone", "phone", "pixel", "galaxy", "sm-"))


def recover_trip(rows, approvals, fixes, approximate=(), details=None, *, automatic=False):
    groups = []
    cameras = defaultdict(list)
    videos = defaultdict(list)
    tagged = []
    for item in rows:
        item.update(recorded=item["taken"], manual=item["id"] in fixes, radius=None,
                    confidence="Unknown", reason="No capture time" if not item["taken"] else "No clock approval")
        if item["lat"] is not None:
            item.update(confidence="Verified", reason="Recorded GPS")
            if item["taken"] and item["kind"] == "photo":
                tagged.append(item)
        elif (item["camera"] or (automatic and item["taken"])) and item["kind"] == "photo":
            cameras[item["camera"]].append(item)
        elif (item["camera"] or automatic) and item["kind"] == "video" and item["taken"]:
            videos[item["camera"]].append(item)
            item["reason"] = "Video metadata only"
        elif item["taken"]:
            item["reason"] = "No camera model" if item["kind"] == "photo" else "Video metadata only"
        if item["manual"]:
            lat, lon = fixes[item["id"]]
            item.update(lat=lat, lon=lon, confidence="Verified", reason="Confirmed manually")

    # Prefer identifiable phones. Other tagged cameras can act as references
    # when the catalog has no phone model, but never vote for their own clock.
    phones = [p for p in tagged if is_phone(p)]
    for p in phones or tagged:
        p["clock_reference"] = "phone" if phones else "gps"
    # A phone without GPS can still provide the time for an explicit pair.
    # Only original GPS photos vote in detection or supply locations.
    for shots in cameras.values():
        for p in shots:
            if p["taken"]:
                p["clock_target"] = True
                if is_phone(p):
                    p["clock_reference"] = "phone"
    for camera in sorted(cameras.keys() | videos.keys()):
        shots = cameras[camera]
        members = shots + videos[camera]
        trip = members[0]["trip"]
        anchors = [p for p in (phones or tagged) if p["camera"] != camera]
        track = None if automatic else Track(anchors)
        pairs = visual.clock_pairs(shots, phones) if phones and any("visual" in s for s in shots) else []
        zone = visual.hint(pairs)
        timing = detect(shots, anchors, automatic=automatic)
        conflict = timing and zone is not None and abs(zone - timing["proposal"]) > 300
        clock = timing or (detect(shots, anchors, zone) if zone is not None else None) or {
            "proposal": None, "origin": 0, "slope": 0, "matches": 0, "evidence": []
        }
        if pairs:
            if conflict:
                clock.update(proposal=None, slope=0, visual_warning="Clock signals disagree. Check the pairs.")
            elif clock["proposal"] is None and zone is not None:
                clock.update(proposal=zone, coarse=True)
            clock.update(visual_pairs=pairs[:6], visual_count=len(pairs), visual_zone=zone)
        approved = approvals.get((trip, camera))
        clock.update(camera=camera, trip=trip, label=members[0]["trip_label"], photos=len(members),
                     anchors=len(anchors), approved=approved[0] if approved else None,
                     active_slope=approved[2] if approved else 0)
        if (trip, camera) in approximate:
            clock["approximate"] = True
        pending = [p for p in members if p["taken"] and not p["manual"]]
        clock["needs_clock"] = bool(automatic and pending and not approved)
        groups.append(clock)
        if not approved:
            if automatic:
                for p in pending:
                    p.update(clock_pending=True, reason="Camera clock not confirmed")
            continue
        offset, origin, slope = approved
        margin, phone, shot = (details or {}).get((trip, camera), (0, None, None))
        if phone is not None:
            clock["selected_pair"] = {"phone": phone, "shot": shot}
        if margin:
            clock["timing_margin"] = margin
        # Videos can use the approved camera clock, but never vote for it.
        for item in members:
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
                if margin:
                    item["timing_margin"] = margin
                if automatic:
                    if clock.get("approximate"):
                        item["timing_margin"] = 300
                    continue  # The unified timeline uses these corrected times below.
                track.estimate(item, corrected)
                if clock.get("approximate") and item["lat"] is not None:
                    # Visual-only offsets carry minutes of uncertainty. Do not
                    # turn a coincidental same-second anchor into a precise pin.
                    item.update(confidence="Low", radius=max(item["radius"], 300 * MAX_SPEED),
                                reason="Approximate clock · confirm the location")
    return groups


def snapshot(db, columns, *, use_visual=True, zone_checks=False):
    rows = db.execute(f"""SELECT {columns}, COALESCE(trip,1) AS trip, size, modified
                          FROM media LEFT JOIN membership ON media.id=membership.media_id
                          ORDER BY taken IS NULL, taken, name, id""")
    trips = dict(db.execute("SELECT id,label FROM trips"))
    approvals = {(trip, cam): (sec, origin, slope) for trip, cam, sec, origin, slope in
                 db.execute("SELECT * FROM clocks ORDER BY trip,camera")}
    approximate = {tuple(r) for r in db.execute("SELECT trip,camera FROM approximate_clocks")}
    fixes = {key: (lat, lon) for key, lat, lon in db.execute("SELECT * FROM fixes ORDER BY media_id")}
    marked = dict(db.execute("SELECT media_id,digest FROM public_photos ORDER BY media_id"))
    details = {(trip, cam): (margin, phone, shot) for trip, cam, margin, phone, shot in
               db.execute("SELECT * FROM clock_details ORDER BY trip,camera")}
    decisions = {(trip, cam): auto for trip, cam, auto in
                 db.execute("SELECT * FROM clock_decisions ORDER BY trip,camera")}
    automatic = {r[0] for r in db.execute("SELECT trip FROM automatic_trips")}
    revision = sha256(repr((approvals, sorted(approximate), details, decisions, fixes, marked,
                            sorted(automatic))).encode())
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
    if use_visual or automatic or zone_checks:
        visual.attach(db, by_trip, fixes, revision)
    from .jobs import progress
    for trip, trip_rows in by_trip.items():
        progress()
        auto = trip in automatic
        trip_groups = recover_trip(trip_rows, approvals, fixes, approximate, details, automatic=auto)
        for group in trip_groups:
            decision = decisions.get((trip, group["camera"]))
            if decision is not None:
                group["automatic"] = bool(decision) and group["approved"] is not None
                group["declined"] = not decision and group["approved"] is None
        groups.extend(trip_groups)
        parts = tracks.get(trip, [])
        gpx.locate(trip_rows, parts, approvals, approximate, trip_groups, automatic=auto)
        timeline = Track.for_trip(trip_rows, parts) if auto else None
        for item in trip_rows:
            if auto:
                item["automatic_locations"] = True
                if item.get("clock_pending"):
                    if (trip, item["camera"]) in decisions:
                        item["reason"] = "Left unplaced · camera clock not confirmed"
                    continue
                if not item["taken"] and item["lat"] is None and (trip, item["camera"]) not in approvals:
                    continue  # No timestamp or approved camera to support a visual guess.
                if item["lat"] is None and item["taken"]:
                    timeline.estimate(item, seconds(item))
            if not item.get("gpx") and (use_visual or auto):
                if auto and item.get("visual"):
                    if zone_checks and item["lat"] is not None and item["confidence"] != "Verified":
                        item["time_estimate"] = {k: item[k] for k in ("lat", "lon", "radius")}
                    timeline.refine(item)
                else:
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


def _chosen_pair(items, key, action):
    trip, camera = key
    by_id = {item["id"]: item for item in items if item["trip"] == trip
             and item["kind"] == "photo" and item["recorded"] and item["has_preview"]}
    ids = action.get("phone"), action.get("shot")
    if any(type(i) is not int or i not in by_id for i in ids):
        raise ValueError("Choose two dated photos from this trip.")
    phone, shot = (by_id[i] for i in ids)
    if (not phone.get("clock_reference") or phone["camera"] == camera
            or not shot.get("clock_target") or shot["camera"] != camera):
        raise ValueError("Choose a phone photo and one from the selected camera.")
    value = seconds(shot, "recorded") - seconds(phone, "recorded")
    if abs(value) > MAX_OFFSET:
        raise ValueError("These photos are over 26 hours apart. Choose the same moment.")
    return value, ids


def mark_public(db, key):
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


def approve_clock(db, key, group, value):
    slope = group["slope"] if value == group["proposal"] else 0
    db.execute("INSERT OR REPLACE INTO clocks VALUES (?,?,?,?,?)",
               (*key, value, group["origin"], slope))
    if ((group.get("coarse") and value == group["proposal"]) or
            (group.get("approximate") and value == group["approved"])):
        db.execute("INSERT INTO approximate_clocks VALUES (?,?)", key)
    elif group.get("method") == "two_stops" and value == group["proposal"]:
        db.execute("INSERT INTO clock_details VALUES (?,?,?,NULL,NULL)", (*key, WINDOW))
    elif group.get("method") == "sessions" and value == group["proposal"]:
        margin = FINE if group["refined"] else SEARCH
        db.execute("INSERT INTO clock_details VALUES (?,?,?,NULL,NULL)", (*key, margin))


def report(db, columns, action=None):
    state = snapshot(db, columns)
    if action is None:
        return state
    if not isinstance(action, dict) or action.get("revision") != state["revision"]:
        raise StaleReview("Library changed. Reload before saving.")
    verb = action.get("action")
    if verb in ("approve", "revoke", "pair"):
        key = (action.get("trip"), action.get("camera"))
        group = next((g for g in state["groups"] if (g["trip"], g["camera"]) == key), None)
        if not group or type(key[0]) is not int:
            raise ValueError("Choose a valid trip and camera.")
        if verb == "revoke":
            db.execute("DELETE FROM clocks WHERE trip=? AND camera=?", key)
        elif verb == "pair":
            value, ids = _chosen_pair(state["items"], key, action)
            db.execute("INSERT OR REPLACE INTO clocks VALUES (?,?,?,0,0)", (*key, value))
            db.execute("INSERT INTO clock_details VALUES (?,?,0,?,?)", (*key, *ids))
        else:
            value = action.get("seconds")
            if type(value) is not int or abs(value) > MAX_OFFSET:
                raise ValueError("Clock error must be within 26 hours.")
            if value == group["approved"] and (group.get("selected_pair") or group.get("timing_margin")):
                return state  # Re-saving the same value must preserve its evidence.
            approve_clock(db, key, group, value)
        # Undo is durable. A later import cannot silently redo this decision.
        db.execute("INSERT OR REPLACE INTO clock_decisions VALUES (?,?,0)", key)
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
            mark_public(db, key)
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
