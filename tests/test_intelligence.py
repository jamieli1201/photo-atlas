"""Synthetic V4 checks. No Torch, model download, hardware or personal photos."""
from contextlib import closing
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from photo_atlas import demo, intelligence as ai, library, model, publisher, recovery, server, visual

try:
    import numpy as np
    from photo_atlas import geometry
except ImportError:
    np = None


def quiet(*args):
    pass


class Stub:
    """A tiny shared text/image space. Real previews still pass through SIFT."""
    version = model.VERSION
    device = "cpu"
    batch_size = 3

    def __init__(self):
        self.seen = 0

    def images(self, photos):
        self.seen += len(photos)
        return np.array([[1, 0] if im.getpixel((0, 0))[0] > 100 else [0, 1] for im in photos])

    def texts(self, labels):
        return np.array([[1, 0] if ("sign" in label or "deer" in label) else [0, 1]
                         for label in labels])


def hit(**values):
    data = dict(inliers=79, pairs=84, ratio=.94, area=.35, cells=11, error=.002, marks=[[.25]*4])
    data.update(values)
    return data


class SetupTests(unittest.TestCase):
    def test_selection_and_doctor(self):
        torch = Mock()
        for cuda, mps, expected in [(True, True, "cuda"), (False, True, "mps"), (False, False, "cpu")]:
            torch.cuda.is_available.return_value = cuda
            torch.backends.mps.is_available.return_value = mps
            self.assertEqual(model.device_for(torch), expected)
        with tempfile.TemporaryDirectory() as tmp, patch.dict("sys.modules", torch=None), \
                patch.object(model, "find_spec", return_value=None):
            report = model.doctor(Path(tmp))
            for term in ("Python", "CUDA", "MPS", "ExifTool", ".[ai]", "photo-atlas index"):
                self.assertIn(term, report)
            self.assertFalse(model.available())
            self.assertFalse(json.loads(server.resource(Path(tmp), None, "catalog", False)[1])["ai"])

    def test_bad_model_never_installed(self):
        from io import BytesIO
        with tempfile.TemporaryDirectory() as tmp, patch.dict("sys.modules", certifi=Mock()), \
                patch.object(model.ssl, "create_default_context"), patch.object(model, "urlopen",
                    return_value=BytesIO(b"invalid checkpoint")):
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "checksum"):
                model.download(root, quiet)
            self.assertEqual(list((root / "models").iterdir()), [])

    def test_visual_clock_minutes_no_false_seconds(self):
        shots, phones = [], []
        for i, delay in enumerate((135, -110, 85, 180)):
            moment = demo.START + timedelta(minutes=13 * i)
            phones.append(dict(id=i, name=f"Phone{i}", taken=moment.isoformat()))
            shots.append(dict(id=i + 8, name=f"Camera{i}",
                              taken=(moment + demo.ERROR + timedelta(seconds=delay)).isoformat(),
                              visual=[dict(id=i, strong=True, dismissed=False, lat=1 + i/100, lon=2,
                                           inliers=88, ratio=.9, similarity=.92)]))
        pairs = visual.clock_pairs(shots, phones)
        self.assertEqual(visual.hint(pairs), 10800)
        self.assertIsNone(visual.hint(pairs[:2]))
        self.assertIsNone(visual.hint(pairs[:2] + [dict(pairs[2], delta=-10800)]))
        self.assertEqual(visual.clock_pairs(shots, []), [])
        for row in shots:
            row["visual"][0]["strong"] = False
        self.assertEqual(visual.clock_pairs(shots, phones), [])

    def test_conflict_agreement_and_protected_locations(self):
        evidence = dict(hit(), lat=41, lon=-80, scene="building", name="ref",
                        strong=True, dismissed=False, similarity=.92)
        point = dict(confidence="High", lat=42, lon=-80, radius=70, visual=[evidence])
        verified = dict(point, confidence="Verified")
        original = verified.copy()
        visual.locate(verified)
        self.assertEqual(verified, original)
        visual.locate(point)
        self.assertEqual((point["confidence"], point["lat"]), ("Low", 42))
        near = dict(confidence="Moderate", lat=41, lon=-80, radius=350, visual=[evidence])
        visual.locate(near)
        self.assertEqual(near["confidence"], "High")
        ambiguous = dict(confidence="Unknown", lat=None, visual=[evidence, dict(evidence, lon=-85)])
        visual.locate(ambiguous)
        self.assertIsNone(ambiguous["lat"])


@unittest.skipUnless(np is not None, "install numpy and opencv-python-headless for CPU fixtures")
class IntelligenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "photos"
        self.root = self.folder.parent / "db"
        self.folder.mkdir()
        for patcher in (patch.object(model, "available", return_value=True),
                        patch("photo_atlas.metadata.shutil.which", return_value=None)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.net = Stub()

    def setup_trip(self):
        demo.generate(self.folder, ai=True)
        library.import_files(self.root, library.scan(self.folder, self.root))

    def action(self, name, **kwargs):
        return library.review(self.root, dict(action=name, revision=library.review(self.root)["revision"], **kwargs))

    def test_cache_interrupt_resume_no_reembedding_and_reimport(self):
        self.setup_trip()
        def stop(phase, count, total):
            if phase.startswith("Embedding") and count == 6:
                raise ai.Paused
        with self.assertRaises(ai.Paused):
            ai.index(self.root, self.net, stop)
        self.assertEqual(ai.counts(self.root), (6, 23))
        checks = Mock(return_value=None)
        ai.index(self.root, self.net, quiet, checks)
        self.assertEqual(self.net.seen, 23)
        self.assertTrue(checks.called)
        checks.reset_mock()
        ai.index(self.root, self.net, quiet, checks)
        checks.assert_not_called()
        self.assertEqual(self.net.seen, 23)
        file = self.folder / "Phone-1a.jpg"
        demo.scene(17).save(file)
        library.import_files(self.root, [file])
        self.assertEqual(ai.counts(self.root), (22, 23))
        ai.index(self.root, self.net, quiet, checks)
        self.assertEqual(self.net.seen, 24)
        self.net.version = "replacement"
        ai.index(self.root, self.net, quiet, checks)
        self.assertEqual(self.net.seen, 47)

    def test_real_geometry_and_nonmatching_rejection(self):
        a = self.folder / "landmark.jpg"
        b = self.folder / "angle.jpg"
        c = self.folder / "sky.jpg"
        demo.landmark(1).save(a)
        demo.landmark(1).rotate(2).crop((28, 18, 700, 460)).save(b)
        Image.new("RGB", (500, 300), "#87ceeb").save(c)
        def extract(path):
            return geometry.decode(geometry.features(path.read_bytes()))
        match = geometry.verify(extract(a), extract(b))
        self.assertGreater(match["inliers"], 35)
        self.assertGreater(match["area"], .15)
        self.assertGreater(len(match["marks"]), 3)
        self.assertIsNone(geometry.verify(extract(a), extract(c)))
        rng = np.random.default_rng(4)
        descriptors = rng.random((50, 128), dtype=np.float32)
        self.assertIsNone(geometry.verify((rng.random((50, 2), dtype=np.float32), descriptors),
                                          (rng.random((50, 2), dtype=np.float32), descriptors)))

    def test_verified_matches_clock_dismiss_confirm_and_privacy(self):
        self.setup_trip()
        before = {p: hashlib.sha256(p.read_bytes()).digest() for p in self.folder.iterdir()}
        # Encode all as one landmark. Only explicitly paired geometry passes.
        self.net.images = lambda images: np.tile([1., 0.], (len(images), 1))
        rows = {r["name"]: r["id"] for r in library.catalog(self.root)}
        refs = {rows[f"Camera-{i}a.jpg"]: rows[f"Phone-{i}a.jpg"] for i in range(1, 6)}
        # Exercise fusion with controlled pairs, independent of top-k ties.
        def keep_all(rows, matrix):
            anchors = [r for r in rows if r["anchor"]]
            for query in rows:
                if not query["anchor"]:
                    yield query, [(a, .96) for a in anchors]
        with patch.object(ai, "candidates", keep_all):
            ai.index(self.root, self.net, quiet, lambda q, a: hit() if refs.get(q) == a else None)
        def first(state):
            return next(i for i in state["items"] if i["name"] == "Camera-1a.jpg")
        state = library.review(self.root)
        self.assertEqual(first(state)["confidence"], "High")
        self.assertEqual(first(state)["visual"][0]["inliers"], 79)
        self.assertEqual(state["groups"][0]["visual_count"], 5)
        self.assertEqual(state["groups"][0]["proposal"], 10806)
        self.assertIsNone(state["groups"][0]["approved"])
        key = first(state)["id"]
        self.assertEqual(first(self.action("dismiss", id=key, anchor=refs[key]))["confidence"], "Unknown")
        with self.assertRaises(recovery.StaleReview):
            library.review(self.root, dict(action="confirm", id=key, revision=state["revision"]))
        self.action("restore", id=key, anchor=refs[key])
        self.action("publish", id=key)
        site = self.folder.parent / "out"
        publisher.export(self.root, site)
        public = json.loads((site / "photos.json").read_bytes())["photos"][0]
        self.assertIsNone(public["lat"])
        self.assertNotIn("visual", public)
        self.assertFalse((site / "ai.js").exists())
        with patch.object(model, "available", return_value=False):
            self.assertEqual(first(library.review(self.root))["confidence"], "Unknown")
        self.action("locate", id=key, lat=-2, lon=14)
        ai.index(self.root, self.net, quiet, lambda *_: None)
        protected = first(library.review(self.root))
        self.assertEqual((protected["confidence"], protected["lat"]), ("Verified", -2))
        for path, digest in before.items():
            self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), digest)

    def test_coarse_clock_approval_and_revoke(self):
        self.setup_trip()
        # Stagger all camera bursts by minutes. The photos still share landmarks.
        with closing(library.connect(self.root)) as db, db:
            for index, delay in enumerate([120, 150, 180, 210, -130], 1):
                db.execute("""UPDATE media SET taken=strftime('%Y-%m-%dT%H:%M:%S',taken,?)
                              WHERE name LIKE ?""", (f"{delay} seconds", f"Camera-{index}%.jpg"))
        args = dict(trip=1, camera="Demo Camera")
        self.assertIsNone(library.review(self.root)["groups"][0]["proposal"])
        self.net.images = lambda images: np.tile([1., 0.], (len(images), 1))
        rows = {r["name"]: r["id"] for r in library.catalog(self.root)}
        refs = {rows[f"Camera-{i}a.jpg"]: rows[f"Phone-{i}a.jpg"] for i in range(1, 6)}
        ai.index(self.root, self.net, quiet, lambda *_: None)
        with closing(library.connect(self.root)) as db, db:
            db.executemany("INSERT OR REPLACE INTO ai_checks(photo,anchor,algorithm,evidence) VALUES(?,?,?,?)",
                           [(k, v, ai.ALGORITHM, json.dumps(hit(distinctive=True, similarity=.95,
                                                               scene="sign", reference="sign")))
                            for k, v in refs.items()])
        group = library.review(self.root)["groups"][0]
        self.assertTrue(group["coarse"])
        self.assertEqual(group["proposal"], 10800)
        self.assertEqual(group["visual_count"], 5)
        state = self.action("approve", seconds=10800, **args)
        self.assertTrue(state["groups"][0]["approximate"])
        state = library.review(self.root)
        estimated = [item for item in state["items"] if item["confidence"] == "Low"]
        self.assertGreaterEqual(len(estimated), 1)
        self.assertTrue(all(item["radius"] >= 15000 for item in estimated))
        self.action("revoke", **args)
        self.assertNotIn("approximate", library.review(self.root)["groups"][0])

    def test_generic_geometry_and_embedding_only_stay_unknown(self):
        self.setup_trip()
        self.net.images = lambda images: np.tile([0., 1.], (len(images), 1))
        ai.index(self.root, self.net, quiet, lambda *_: hit())
        state = library.review(self.root)
        matches = [p for p in state["items"] if p.get("visual")]
        self.assertTrue(matches)
        self.assertTrue(all(p["confidence"] == "Unknown" and not p["visual"][0]["distinctive"]
                            for p in matches))
        self.assertNotIn("visual_count", state["groups"][0])
        self.net.version = "other"
        ai.index(self.root, self.net, quiet, lambda *_: None)
        self.assertFalse(any(p.get("visual") for p in library.review(self.root)["items"]))

    def test_text_and_similar_rank_across_trips(self):
        for i, color in enumerate(("red", "blue", "red")):
            file = self.folder / f"test{i}.jpg"
            Image.new("RGB", (50, 50), color).save(file)
            library.import_files(self.root, [file], trip=f"visit{i}")
        ai.index(self.root, self.net, quiet)
        service = ai.Service(self.root, net=self.net)
        self.assertEqual(service.status()["indexed"], 3)
        results = service.request(dict(action="search", text="deer"))["results"]
        self.assertEqual([x[0] for x in results], [1, 3, 2])
        results = service.request(dict(action="search", like=1))["results"]
        self.assertEqual([x[0] for x in results], [3, 2])
        for body in [dict(text=""), dict(like=True), dict(like=0), dict(text="a"*181), dict(text="a", like=1)]:
            with self.assertRaises(ValueError):
                service.request(dict(action="search", **body))

    def test_pause_and_resume_service(self):
        self.setup_trip()
        started = threading.Event()
        release = threading.Event()
        original = self.net.images
        def waiting(images):
            started.set()
            release.wait(5)
            return original(images)
        self.net.images = waiting
        service = ai.Service(self.root, net=self.net)
        service.request(dict(action="index"))
        self.assertTrue(started.wait(5))
        with self.assertRaises(ValueError):
            service.request(dict(action="index"))
        service.request(dict(action="pause"))
        release.set()
        self.assertTrue(service.lock.acquire(timeout=10))
        service.lock.release()
        self.assertEqual(service.status()["phase"], "Paused")
        self.assertEqual(service.status()["indexed"], 3)
        service.request(dict(action="index"))
        self.assertTrue(service.lock.acquire(timeout=30))
        service.lock.release()
        self.assertEqual(service.status()["phase"], "Index complete")
        self.assertEqual(self.net.seen, 23)

    def test_ten_thousand_cached_images(self):
        with closing(library.connect(self.root)) as db, db:
            db.executescript(ai.SCHEMA)
            blob = np.array([1., 0.], dtype="<f4").tobytes()
            db.executemany("""INSERT INTO media(id,path,name,size,modified,reader,kind,preview)
                           VALUES(?,?,?,1,1,'test','photo',X'01')""",
                           ((i, str(i), str(i)) for i in range(1, 10002)))
            db.executemany("""INSERT INTO ai_vectors(media_id,version,fingerprint,vector,label,margin)
                           VALUES(?,?,?,?,?,?)""", ((i, model.VERSION, str(i), blob, 'sign', .1)
                                                  for i in range(1, 10002)))
            db.execute("UPDATE media SET lat=42,lon=-83 WHERE id % 10=0")
            ai.embed(db, self.net, quiet)
            self.assertEqual(self.net.seen, 0)
            self.assertEqual(len(ai.rank(db, model.VERSION, like=1)), 10000)
            rows, vectors = ai.matrix(db, model.VERSION)
            self.assertEqual(sum(1 for _, options in ai.candidates(rows, vectors) if len(options) <= 13), 9001)
