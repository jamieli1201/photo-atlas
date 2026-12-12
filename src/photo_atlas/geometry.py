"""Verify local features in both directions, independent of the semantic score."""
from functools import lru_cache

import cv2
import numpy as np


def features(jpeg):
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError("Unreadable preview. Reimport with --refresh.")
    points, descriptors = cv2.SIFT_create(nfeatures=900).detectAndCompute(image, None)
    if descriptors is None:
        return b""
    # One orientation per spatial point prevents a single corner voting repeatedly.
    indices = {}
    for i, point in enumerate(points):
        indices.setdefault(tuple(round(x) for x in point.pt), i)
    chosen = list(indices.values())
    xy = np.float32([points[i].pt for i in chosen])
    xy /= (image.shape[1], image.shape[0])
    # Compact cache: SIFT bins are integers in [0, 255]. Retain float32 positions.
    return xy.astype("<f4").tobytes() + descriptors[chosen].astype(np.uint8).tobytes()


def decode(blob):
    n = len(blob) // 136
    xy = np.frombuffer(blob, dtype="<f4", count=n * 2).reshape(n, 2)
    desc = np.frombuffer(blob, dtype=np.uint8, offset=n * 8).reshape(n, 128).astype(np.float32)
    # RootSIFT improves robustness to lighting changes.
    desc = np.sqrt(desc / np.maximum(desc.sum(axis=1, keepdims=True), 1))
    return xy, desc


def coverage(points):
    area = cv2.contourArea(cv2.convexHull(points))
    cells = len(set(map(tuple, (points * 4).astype(int))))
    return area, cells


def verify(first, second):
    a, x = first
    b, y = second
    if min(len(x), len(y)) < 12:
        return None
    matcher = cv2.BFMatcher(cv2.NORM_L2)

    def ratios(src, dst):
        return {m.queryIdx: m.trainIdx for m, n in matcher.knnMatch(src, dst, k=2)
                if m.distance < .76 * n.distance}

    reverse = ratios(y, x)
    pairs = [(i, j) for i, j in ratios(x, y).items() if reverse.get(j) == i]
    if len(pairs) < 12:
        return None
    ia, ib = zip(*pairs)
    src, dst = a[list(ia)], b[list(ib)]
    h, mask = cv2.findHomography(src, dst, cv2.RANSAC, .008, maxIters=3000, confidence=.997)
    if h is None or mask is None or not np.isfinite(h).all() or np.linalg.cond(h) > 100:
        return None
    # Reject flipped, collapsed and extreme projective fits.
    corners = np.float32([[[0, 0], [1, 0], [1, 1], [0, 1]]])
    quad = cv2.perspectiveTransform(corners, h)[0]
    if not cv2.isContourConvex(quad) or not .08 < cv2.contourArea(quad, oriented=True) < 12:
        return None
    good = mask.ravel().astype(bool)
    n = int(good.sum())
    ratio = n / len(pairs)
    if n < 12 or ratio < .45:
        return None
    src, dst = src[good], dst[good]
    area, cells = map(min, zip(coverage(src), coverage(dst)))
    if area < .045 or cells < 4:
        return None
    projected = cv2.perspectiveTransform(src[None], h)[0]
    error = float(np.median(np.linalg.norm(dst - projected, axis=1)))
    if not error <= .005:
        return None
    # Include a small, spatially distributed sample for the evidence viewer.
    marks = {}
    for u, v in zip(src, dst):
        marks.setdefault(tuple((u * 4).astype(int)), [round(float(x), 4) for x in (*u, *v)])
    return dict(inliers=n, pairs=len(pairs), ratio=round(ratio, 3), area=round(area, 3),
                cells=cells, error=round(error, 5), marks=list(marks.values()))


class Verifier:
    def __init__(self, db):
        self.db = db
        self.read = lru_cache(maxsize=128)(self._read)

    def _read(self, key):
        row = self.db.execute("SELECT features, fingerprint FROM ai_vectors WHERE media_id=?", (key,)).fetchone()
        if row is None:
            raise ValueError("Library changed. Resume indexing.")
        blob, fingerprint = row
        if blob is None:
            jpeg = self.db.execute("SELECT preview FROM media WHERE id=?", (key,)).fetchone()[0]
            blob = features(jpeg)
            with self.db:
                self.db.execute("UPDATE ai_vectors SET features=? WHERE media_id=? AND fingerprint=?",
                                (blob, key, fingerprint))
        return decode(blob)

    def __call__(self, a, b):
        return verify(self.read(a), self.read(b))
