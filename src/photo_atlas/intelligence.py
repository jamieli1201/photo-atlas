"""Local indexing and retrieval. Heavy imports stay behind explicit AI operations."""
from contextlib import closing
import hashlib
import io
import json
import threading

from PIL import Image

from . import library, model

ALGORITHM = "sift-1"
SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_vectors(
    media_id INTEGER PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE,
    version TEXT NOT NULL, fingerprint TEXT NOT NULL, vector BLOB NOT NULL,
    label TEXT NOT NULL, margin REAL NOT NULL, features BLOB
);
CREATE TABLE IF NOT EXISTS ai_checks(
    photo INTEGER REFERENCES ai_vectors(media_id) ON DELETE CASCADE,
    anchor INTEGER REFERENCES ai_vectors(media_id) ON DELETE CASCADE,
    algorithm TEXT NOT NULL, evidence TEXT, dismissed INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(photo,anchor)
);
CREATE INDEX IF NOT EXISTS ai_by_anchor ON ai_checks(anchor);
CREATE TRIGGER IF NOT EXISTS ai_refresh AFTER UPDATE OF size,modified,preview ON media
WHEN old.size != new.size OR old.modified != new.modified OR old.preview IS NOT new.preview
BEGIN DELETE FROM ai_vectors WHERE media_id=old.id; END;
"""
ELIGIBLE = "kind='photo' AND preview IS NOT NULL"


class Paused(Exception):
    pass


def initialized(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='ai_checks'").fetchone())


def counts(root, version=model.VERSION):
    with closing(library.connect(root)) as db:
        total = db.execute("SELECT COUNT(*) FROM media WHERE " + ELIGIBLE).fetchone()[0]
        done = db.execute("SELECT COUNT(*) FROM ai_vectors WHERE version=?", (version,)).fetchone()[0] \
            if initialized(db) else 0
    return done, total


def unit(data):
    import numpy as np
    x = np.asarray(data, dtype=np.float32)
    lengths = np.linalg.norm(x, axis=-1, keepdims=True)
    if not np.isfinite(lengths).all() or (lengths < 1e-8).any():
        raise ValueError("Model returned invalid embeddings. Check the model with photo-atlas doctor.")
    return x / lengths


def prompts(net, labels):
    import numpy as np
    patterns = ("a photo of {}", "a travel photograph of {}")
    return unit(np.mean([unit(net.texts([p.format(label) for label in labels])) for p in patterns], axis=0))


def embed(db, net, progress):
    import numpy as np
    ids = list(db.execute(f"""SELECT id,size,modified FROM media WHERE {ELIGIBLE}
        AND NOT EXISTS (SELECT 1 FROM ai_vectors WHERE media_id=id AND version=?) ORDER BY id""",
                          (net.version,)))
    total = db.execute("SELECT COUNT(*) FROM media WHERE " + ELIGIBLE).fetchone()[0]
    done = total - len(ids)
    progress("Embedding photos", done, total)
    if not ids:
        return
    labels = model.LANDMARKS + model.GENERIC
    classes = prompts(net, labels)
    size = net.batch_size
    for start in range(0, len(ids), size):
        batch = ids[start:start + size]
        images, keys = [], []
        for key, length, modified in batch:
            row = db.execute("SELECT preview FROM media WHERE id=? AND size=? AND modified=?",
                             (key, length, modified)).fetchone()
            if not row or not row[0]:
                raise ValueError("Library changed. Resume indexing.")
            keys.append(hashlib.sha256(row[0]).hexdigest())
            with Image.open(io.BytesIO(row[0])) as image:
                images.append(image.convert("RGB"))
        vectors = unit(net.images(images))
        scores = vectors @ classes.T
        with db:
            db.execute("BEGIN IMMEDIATE")
            for (key, length, modified), digest, vector, score in zip(batch, keys, vectors, scores, strict=True):
                margin = float(max(score[:len(model.LANDMARKS)]) - max(score[len(model.LANDMARKS):]))
                cursor = db.execute("""INSERT OR REPLACE INTO ai_vectors
                    (media_id,version,fingerprint,vector,label,margin)
                    SELECT id,?,?,?,?,? FROM media WHERE id=? AND size=? AND modified=?""",
                    (net.version, digest, vector.astype("<f4").tobytes(), labels[int(np.argmax(score))],
                     margin, key, length, modified))
                if cursor.rowcount != 1:
                    raise ValueError("Library changed. Resume indexing.")
        done += len(batch)
        progress("Embedding photos", done, total)


def matrix(db, version):
    import numpy as np
    if not initialized(db):
        raise ValueError("Index photos first.")
    rows = list(db.execute("""SELECT id, COALESCE(trip,1) AS trip, fingerprint, vector, label, margin,
        (media.lat IS NOT NULL OR fixes.media_id IS NOT NULL) AS anchor
        FROM media JOIN ai_vectors v ON v.media_id=media.id
        LEFT JOIN fixes ON fixes.media_id=media.id LEFT JOIN membership m ON m.media_id=media.id
        WHERE version=? ORDER BY id""", (version,)))
    if not rows:
        raise ValueError("No indexed photos with previews.")
    return rows, np.stack([np.frombuffer(r["vector"], dtype="<f4") for r in rows])


def rank(db, version, *, text=None, like=None, net=None):
    import numpy as np
    rows, vectors = matrix(db, version)
    if text is not None and like is None and isinstance(text, str) and 0 < len(text.strip()) <= 180:
        query = prompts(net, [text.strip()])[0]
    elif type(like) is int and text is None:
        index = next((i for i, r in enumerate(rows) if r["id"] == like), None)
        if index is None:
            raise ValueError("Index this photo before finding similar photos.")
        query = vectors[index]
    else:
        raise ValueError("Choose a photo or enter a search of 1–180 characters.")
    scores = vectors @ query
    return [[rows[i]["id"], round(float(scores[i]), 5)]
            for i in np.argsort(-scores, kind="stable") if rows[i]["id"] != like]


def candidates(rows, vectors):
    """Bound matrix memory. Preserve both same-trip and return-visit candidates."""
    import numpy as np
    anchors = np.array([i for i, row in enumerate(rows) if row["anchor"]], dtype=int)
    queries = [i for i, row in enumerate(rows) if not row["anchor"]]
    gallery = vectors[anchors].T
    trips = np.array([rows[i]["trip"] for i in anchors])
    for start in range(0, len(queries), 64):
        block = queries[start:start + 64]
        for i, scores in zip(block, vectors[block] @ gallery):
            def best(values, n):
                if len(values) <= n:
                    return range(len(values))
                return np.argpartition(-values, n - 1)[:n]
            local = np.flatnonzero(trips == rows[i]["trip"])
            picked = set(best(scores, 8))
            picked.update(local[k] for k in best(scores[local], 5))
            yield rows[i], [(rows[anchors[k]], min(1., float(scores[k])))
                            for k in sorted(picked, key=lambda k: (-scores[k], k)) if scores[k] >= .52]


def match(db, version, progress, verify):
    rows, vectors = matrix(db, version)
    total = sum(not row["anchor"] for row in rows)
    progress("Verifying locations", 0, total)
    for done, (query, choices) in enumerate(candidates(rows, vectors), 1):
        key = query["id"]
        checked = {r[0] for r in db.execute("SELECT anchor FROM ai_checks WHERE photo=? AND algorithm=?",
                                             (key, ALGORITHM))}
        pending = []
        for ref, similarity in choices:
            if ref["id"] in checked:
                continue
            result = verify(key, ref["id"])
            if result:
                distinctive = min(query["margin"], ref["margin"]) >= .012
                result.update(similarity=round(similarity, 4), distinctive=distinctive,
                              scene=query["label"], reference=ref["label"])
            pending.append((ref, json.dumps(result) if result else None))
        if pending:
            with db:
                for ref, evidence in pending:
                    saved = db.execute("""INSERT OR REPLACE INTO ai_checks(photo,anchor,algorithm,evidence)
                        SELECT q.media_id,a.media_id,?,? FROM ai_vectors q,ai_vectors a
                        WHERE q.media_id=? AND q.fingerprint=? AND q.version=?
                        AND a.media_id=? AND a.fingerprint=? AND a.version=?""",
                        (ALGORITHM, evidence, key, query["fingerprint"], version,
                         ref["id"], ref["fingerprint"], version))
                    if not saved.rowcount:
                        raise ValueError("Library changed. Resume indexing.")
        progress("Verifying locations", done, total)


def index(root, net, progress, verify=None):
    with closing(library.connect(root)) as db:
        db.executescript(SCHEMA)
        embed(db, net, progress)
        if verify is None:
            from .geometry import Verifier
            verify = Verifier(db)
        match(db, net.version, progress, verify)


class Service:
    """A single inference session and resumable background job per viewer."""
    def __init__(self, root, cache=None, net=None, *, offline=False):
        self.offline = offline
        self.root = root
        self.cache = cache or root
        self.net = net
        self.version = net.version if net else model.VERSION
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.state = dict(running=False, phase="Ready", done=0, total=0)

    def status(self):
        state = self.state.copy()
        if not state["running"]:
            state["indexed"], state["eligible"] = counts(self.root, self.version)
        return state

    def progress(self, phase, done, total):
        self.state = dict(running=True, phase=phase, done=done, total=total,
                          device=getattr(self.net, "device", ""))
        if self.stop.is_set():
            raise Paused

    def load(self, indexing=True):
        if self.net is None:
            report = self.progress if indexing else lambda *args: None
            self.net = model.OpenCLIP(self.cache, report, offline=self.offline)
        return self.net

    def run(self):
        phase = "Index complete"
        try:
            index(self.root, self.load(), self.progress)
        except Paused:
            phase = "Paused"
        except Exception as exc:
            phase = "Index failed. " + str(exc)[:240] + " Run photo-atlas doctor."
        finally:
            self.state = dict(running=False, phase=phase, done=0, total=0)
            self.lock.release()

    def request(self, body):
        action = body.get("action")
        if action == "pause":
            if self.state["running"]:
                self.stop.set()
            return self.status()
        if action not in ("index", "search"):
            raise ValueError("Unknown AI action.")
        if not self.lock.acquire(blocking=False):
            raise ValueError("Local AI is busy. Pause indexing or wait for it to finish.")
        if action == "index":
            self.stop.clear()
            self.state = dict(running=True, phase="Starting index", done=0, total=1)
            threading.Thread(target=self.run, daemon=True).start()
            return self.status()
        try:
            self.stop.clear()
            with closing(library.connect(self.root)) as db:
                text = body.get("text")
                if text is not None and (not isinstance(text, str) or not 0 < len(text.strip()) <= 180):
                    raise ValueError("Enter 1–180 characters.")
                if text is not None and self.net is None and not model.weights(self.cache).is_file():
                    raise ValueError("Run Index photos to download the model.")
                return {"results": rank(db, self.version, text=text, like=body.get("like"),
                                        net=self.load(indexing=False) if text is not None else None)}
        except (OSError, RuntimeError, ImportError) as exc:
            raise ValueError("Search failed. Run photo-atlas doctor. " + str(exc)[:160]) from exc
        finally:
            self.state = dict(running=False, phase="Ready", done=0, total=0)
            self.lock.release()
