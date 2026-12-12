"""Fuse geometric evidence with time estimates without changing source locations."""
from collections import Counter
import json

from . import model


def attach(db, by_trip, fixes, revision):
    if not model.available():
        return
    from .intelligence import initialized, ALGORITHM
    if not initialized(db):
        return
    items = {item["id"]: item for rows in by_trip.values() for item in rows}
    for key, target, raw, dismissed in db.execute("""
        SELECT photo,anchor,evidence,dismissed FROM ai_checks
        JOIN ai_vectors a ON anchor=a.media_id JOIN ai_vectors b ON photo=b.media_id
        WHERE evidence IS NOT NULL AND algorithm=? AND a.version=? AND b.version=?
        ORDER BY photo,anchor""", (ALGORITHM, model.VERSION, model.VERSION)):
        ref = items[target]
        lat, lon = fixes.get(target, (ref["lat"], ref["lon"]))
        if lat is None or ref.get("confidence", "Verified") != "Verified":
            continue
        revision.update(repr((key, target, raw, dismissed)).encode())
        hit = json.loads(raw)
        strong = (hit["distinctive"] and hit["similarity"] >= .68 and hit["inliers"] >= 24
                  and hit["ratio"] >= .60 and hit["area"] >= .12 and hit["cells"] >= 6)
        hit.update(id=target, name=ref["name"], lat=lat, lon=lon, strong=strong, dismissed=bool(dismissed))
        items[key].setdefault("visual", []).append(hit)


def usable(item):
    return sorted((h for h in item.get("visual", []) if not h["dismissed"] and h["strong"]),
                  key=lambda h: (h["inliers"] * h["ratio"], h["similarity"]), reverse=True)


def locate(item):
    from .recovery import distance
    if item["confidence"] == "Verified" or not item.get("visual"):
        return
    hits = usable(item)
    if not hits:
        return
    best = hits[0]
    spread = max(distance(best, h) for h in hits)
    if spread > 350:
        item["visual_note"] = "Matches point to different places. Check the photos."
        item["conflict"] = True
        if item["lat"] is not None:
            item.update(confidence="Low", radius=max(item["radius"], round(spread)))
        return
    distant_view = "mountain" in best["scene"] or "skyline" in best["scene"]
    # A camera can see the same peak or skyline from far away.
    radius = max(600 if distant_view else 100, round(spread) + 60)
    if item["lat"] is None:
        high = (best["inliers"] >= 45 and best["ratio"] >= .7 and best["area"] >= .20
                and best["similarity"] >= .78 and (not distant_view or len(hits) >= 2))
        item.update(lat=best["lat"], lon=best["lon"], radius=radius, visual_only=True,
                    confidence="High" if high else "Moderate", reason="Visual estimate · " + best["name"])
        item["visual_note"] = "Confirm this pin before publishing its location."
        return
    gap = distance(item, best)
    if gap > max(radius, item["radius"]) + 100:
        item.update(confidence="Low", radius=max(item["radius"], round(gap) + radius))
        item["visual_note"] = "Time and image disagree. Check the pin before confirming."
        item["conflict"] = True
    elif gap <= max(75, min(200, item["radius"])):
        item.update(confidence="High" if item["confidence"] != "Low" else "Moderate",
                    radius=min(item["radius"], round(gap) + radius))
        item["visual_note"] = "Time and image agree."


def clock_pairs(shots, phones):
    """One vote per independent stop. Don't choose between repeated visits by time."""
    from .recovery import seconds, distance, MAX_OFFSET
    phone_ids = {p["id"]: p for p in phones}
    pairs = []
    used = set()
    last = None
    for shot in shots:
        if not shot["taken"] or shot.get("manual"):
            continue
        all_hits = usable(shot)
        hits = [h for h in all_hits if h["id"] in phone_ids]
        if not hits or any(distance(h, hits[0]) > 350 for h in all_hits):
            continue
        ref = phone_ids[hits[0]["id"]]
        if any(abs(seconds(phone_ids[h["id"]]) - seconds(ref)) > 300 for h in hits):
            continue
        t, anchor_time = seconds(shot), seconds(ref)
        delta = t - anchor_time
        if (abs(delta) > MAX_OFFSET + 300 or ref["id"] in used or
                (pairs and (t - pairs[-1]["t"] < 120 or anchor_time - pairs[-1]["at"] < 120))):
            continue
        if last and distance(last, hits[0]) < 50:
            continue
        last = hits[0]
        used.add(ref["id"])
        pairs.append(dict(camera=shot["name"], anchor=ref["name"], camera_time=shot["taken"],
                          anchor_time=ref["taken"], delta=delta, t=t, at=anchor_time,
                          inliers=hits[0]["inliers"], photo_id=shot["id"], anchor_id=ref["id"]))
    return pairs


def hint(pairs):
    # A shared view may be minutes apart. Vote for a zone, never seconds or drift.
    votes = Counter(round(p["delta"] / 900) * 900 for p in pairs)
    if not votes:
        return None
    zone = votes.most_common(1)[0][0]
    supporters = [p for p in pairs if abs(p["delta"] - zone) <= 300]
    if (len(supporters) < max(3, .7 * len(pairs)) or abs(zone) > 26 * 3600
            or supporters[-1]["t"] - supporters[0]["t"] < 600):
        return None
    return zone
