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


def fit(first, second):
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
    return h, mask.ravel().astype(bool), src, dst, quad


def verify(first, second):
    result = fit(first, second)
    if result is None:
        return None
    h, good, src, dst, _ = result
    n = int(good.sum())
    ratio = n / len(src)
    if n < 12 or ratio < .45:
        return None
    pairs = len(src)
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
    return dict(inliers=n, pairs=pairs, ratio=round(ratio, 3), area=round(area, 3),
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


def align(first, second):
    """Map the second preview onto the first. Do not persist image data or fits."""
    import base64

    def fail(reason):
        return {"aligned": False, "reason": reason}

    result = fit(decode(features(second)), decode(features(first)))
    if result is None:
        return fail("No reliable shared details.")
    matrix, good, src, dst, quad = result
    count = int(good.sum())
    if count < 22 or min(coverage(src[good])[0], coverage(dst[good])[0]) < .14:
        return fail("Matches cover too little of the scene.")
    if min(coverage(src[good])[1], coverage(dst[good])[1]) < 6 or good.mean() < .72:
        return fail("Details disagree across the frame.")
    # RANSAC can find a convincing wall despite a nearer, displaced foreground.
    # Reject a second coherent displacement even if the background wins most votes.
    residual = dst - cv2.perspectiveTransform(src[None], matrix)[0]
    errors = np.linalg.norm(residual, axis=1)
    if np.percentile(errors[good], 90) > .0045:
        return fail("Too much local movement.")
    outliers = residual[errors > .009]
    if len(outliers) >= 5:
        votes = np.linalg.norm(outliers[:,None]-outliers[None,:], axis=2) < .009
        if votes.sum(axis=1).max() >= max(5, .045*len(src)):
            return fail("Different parts of the scene moved separately.")
    unit = np.float32([[0,0],[1,0],[1,1],[0,1]])
    area, _ = cv2.intersectConvexConvex(unit, quad)
    if min(area, area / cv2.contourArea(quad)) < .53:
        return fail("Less than 53% overlap.")
    a, b = [cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            for data in (first, second)]
    ah, aw = a.shape[:2]
    bh, bw = b.shape[:2]
    transform = np.diag([aw,ah,1.]) @ matrix @ np.diag([1/bw,1/bh,1.])
    # Test the local Jacobian in pixel units, including all corners. Reject
    # excessive shear, perspective, scale change and horizon crossings.
    scales = []
    for x, y in ((0,0),(bw,0),(bw,bh),(0,bh),(bw/2,bh/2)):
        u, v, w = transform @ [x,y,1.]
        if w < .3:
            return fail("Perspective is too steep.")
        jac = (transform[:2,:2] - np.outer([u/w,v/w], transform[2,:2]))/w
        large, small = np.linalg.svd(jac, compute_uv=False)
        if small < .4 or large > 2.5 or large > small*1.29:
            return fail("The view would be stretched.")
        scales.append(large*small)
    if max(scales) > min(scales)*1.8:
        return fail("Perspective changes too much.")
    warped = cv2.warpPerspective(b, transform, (aw,ah))
    mask = cv2.warpPerspective(np.full((bh,bw),255,np.uint8), transform, (aw,ah))
    valid = mask == 255
    if valid.mean() < .52:
        return fail("Too little overlap.")
    # The alpha mask identifies actual shared pixels, including sloping edges.
    def png(array):
        ok, data = cv2.imencode(".png", array)
        if not ok:
            raise ValueError("Could not prepare comparison.")
        return "data:image/png;base64," + base64.b64encode(data).decode("ascii")

    visible = cv2.cvtColor(warped, cv2.COLOR_BGR2BGRA)
    visible[:,:,3] = valid.astype(np.uint8)*255
    return dict(aligned=True, image=png(visible), overlap=round(100*float(valid.mean()),1),
                inliers=count, width=aw, height=ah)


def compare(root, action):
    from contextlib import closing
    from . import library
    keys = [action.get(k) for k in ("first", "second")]
    if not all(type(k) is int and 0 < k < 2**63 for k in keys) or keys[0] == keys[1]:
        raise ValueError("Select two different photos.")
    with closing(library.connect(root)) as db:
        previews = dict(db.execute("""SELECT id,preview FROM media
            WHERE kind='photo' AND preview IS NOT NULL AND id IN (?,?)""", keys))
    if len(previews) != 2:
        raise ValueError("Missing preview. Reload the library.")
    try:
        return align(*(previews[k] for k in keys))
    except (cv2.error, np.linalg.LinAlgError, ValueError):
        return {"aligned": False, "reason": "Could not align these previews."}
