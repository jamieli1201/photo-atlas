"""Exercise actual controls with a local style so the suite never requests live tiles."""
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from photo_atlas import demo, library, publisher, server

try:
    from playwright.sync_api import expect, sync_playwright
    # CI runners without a GPU (notably Windows) render WebGL in software and need longer.
    expect.set_options(timeout=20_000)
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "install the test extra and Playwright Chromium")
class ViewerTests(unittest.TestCase):
    def test_all_controls_and_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            demo.generate(root / "source")
            library.import_files(root / "db", library.scan(root / "source", root / "db"))
            self.assertTrue(server.map_assets(), "Missing MapLibre assets. Check the installation.")
            httpd, url = server.make_server(root / "db", demo=True)
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                with self.assertRaises(HTTPError) as denied:
                    urlopen(f"http://127.0.0.1:{httpd.server_port}/catalog", timeout=3)
                self.assertEqual(denied.exception.code, 404)
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        page = browser.new_page(viewport={"width": 1280, "height": 850})
                        errors = []
                        page.on("pageerror", lambda exc: errors.append(str(exc)))
                        page.route("https://tiles.openfreemap.org/**", lambda route: route.fulfill(
                            json={"version": 8, "sources": {}, "layers": []}))
                        page.goto(url)
                        expect(page.locator(".maplibregl-canvas")).to_have_count(1)
                        self.controls(page)
                        self.recovery(page)
                        page.set_viewport_size({"width": 390, "height": 844})
                        page.reload()
                        try:
                            self.controls(page)
                        except AssertionError as exc:
                            catalog = page.evaluate(
                                "fetch('catalog').then(async r => r.status + ' ' + (await r.text()).slice(0, 1500))")
                            raise AssertionError(f"{exc}\ncatalog after reload: {catalog}\npage errors: {errors}") from None
                        self.recovery(page)
                        self.gallery(page, root)
                        self.assertEqual(errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown()
                worker.join()
                httpd.server_close()

    def test_intelligence_controls(self):
        from unittest.mock import patch
        from test_intelligence import Stub, np
        from photo_atlas import intelligence, model
        if np is None:
            self.skipTest("V4 fixtures need NumPy and OpenCV")
        with tempfile.TemporaryDirectory() as tmp, patch.object(model, "available", return_value=True):
            root = Path(tmp)
            demo.generate(root / "photos", ai=True)
            db = root / "db"
            library.import_files(db, library.scan(root / "photos", db))
            net = Stub()
            net.images = lambda images: np.tile([1., 0.], (len(images), 1))
            service = intelligence.Service(db, net=net)
            with patch.object(intelligence, "Service", return_value=service):
                httpd, url = server.make_server(db)
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        page = browser.new_page()
                        errors = []
                        page.on("pageerror", lambda exc: errors.append(str(exc)))
                        page.route("https://tiles.openfreemap.org/**", lambda route: route.fulfill(
                            json={"version": 8, "sources": {}, "layers": []}))
                        page.goto(url)
                        expect(page.locator("#search")).to_be_disabled()
                        page.locator("#index").click()
                        expect(page.locator("#ai-state")).to_have_text("23 / 23 indexed", timeout=45000)
                        for width in [1280, 390]:
                            page.set_viewport_size(dict(width=width, height=840))
                            page.locator("#query").fill("deer")
                            page.locator("#search").click()
                            expect(page.locator("#result-label")).to_contain_text("23 of 23")
                            scope = page.locator("#scope")
                            page.locator("#camera").select_option("Demo Camera")
                            expect(page.locator("#strip button")).to_have_count(13)
                            scope.select_option("conflict")
                            expect(page.locator("#strip button")).to_have_count(0)
                            scope.select_option("visual")
                            expect(page.locator("#match")).to_be_visible()
                            page.locator("#compare").click()
                            expect(page.locator("#pair img")).to_have_count(2)
                            page.locator("#points").click()
                            expect(page.locator("#points")).to_have_attribute("aria-pressed", "false")
                            page.locator("#points").click()
                            page.locator("#comparison form button:last-child").click()
                            page.locator("#dismiss").click()
                            expect(page.locator("#dismiss")).to_have_text("Restore match")
                            page.locator("#dismiss").click()
                            expect(page.locator("#dismiss")).to_have_text("Ignore match")
                            page.locator("#similar").click()
                            expect(page.locator("#result-label")).to_contain_text("Similar to")
                            scope.select_option("all")
                            expect(page.locator("#strip button")).to_have_count(12)
                            page.locator("#clear-search").click()
                            expect(page.locator("#strip button")).to_have_count(13)
                            page.locator("#reset").click()
                            page.reload()
                            expect(page.locator("#strip button")).to_have_count(23)
                            expect(page.locator("#query")).to_have_value("")
                            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        self.assertEqual(errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown()
                worker.join()
                httpd.server_close()

    def pins(self, page, count):
        page.wait_for_function("""n => {
          const box = document.getElementById("pins").getBoundingClientRect();
          const buttons = Array.from(document.querySelectorAll("#pins button"));
          return buttons.reduce((sum, b) => sum + Number(b.textContent), 0) === n &&
            buttons.every(b => {
              const r = b.getBoundingClientRect();
              return r.left >= box.left && r.top >= box.top &&
                     r.right <= box.right && r.bottom <= box.bottom;
            });
        }""", arg=count, timeout=5000)

    def gallery(self, page, root):
        # Exercise the exact output at a nested URL without another HTTP listener.
        db = root / "db"
        state = library.review(db)
        # Spread pins over multiple continents to reproduce tall-screen clipping.
        locations = [(37.75, -122.5), (-33, 151), (63, -21), (20, 70)]
        for index, item in enumerate(state["items"][:10]):
            lat, lon = locations[index % len(locations)]
            state = library.review(db, dict(action="locate", id=item["id"], lat=lat, lon=lon,
                                            revision=state["revision"]))
            state = library.review(db, dict(action="publish", id=item["id"], revision=state["revision"]))
        folder = root / "public"
        publisher.export(db, folder)
        url = "https://example.test/photo-atlas/"

        def asset(route):
            name = route.request.url[len(url):] or "index.html"
            mime = {".mjs": "text/javascript", ".js": "text/javascript",
                    ".html": "text/html", ".json": "application/json",
                    ".jpg": "image/jpeg", ".css": "text/css", ".svg": "image/svg+xml",
                    ".ico": "image/x-icon", ".png": "image/png"}
            path = folder / name
            route.fulfill(body=path.read_bytes(), content_type=mime[path.suffix])

        page.route(url + "**", asset)
        page.route("https://fonts.googleapis.com/**", lambda r: r.fulfill(body="", content_type="text/css"))
        for width in [1280, 390]:
            page.set_viewport_size(dict(width=width, height=850))
            page.goto(url)
            film = page.locator("#strip button")
            expect(film).to_have_count(10)
            expect(page.locator(".maplibregl-canvas")).to_have_count(1)
            expect(page.locator("#map-note")).to_be_hidden()
            self.pins(page, 10)
            page.locator("#help").click()
            page.locator("#guide button").click()
            page.locator("#open").click()
            expect(page.locator("#lightbox")).to_be_visible()
            page.locator("#lightbox button").click()
            page.locator("#next").click()
            expect(page.locator("#count")).to_have_text("2 / 10")
            page.locator("#prev").click()
            film.nth(5).click()
            film.nth(5).press("ArrowLeft")
            expect(page.locator("#count")).to_have_text("5 / 10")
            page.locator("#fit").click()
            self.pins(page, 10)
            page.locator("#pins button").first.click()
            expect(page.locator("#clear")).to_be_visible()
            page.locator("#clear").click()
            expect(film).to_have_count(10)
            page.reload()
            expect(page.locator("#count")).to_have_text("1 / 10")
            self.pins(page, 10)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def controls(self, page):
        film = page.locator("#strip button")
        scope = page.locator("#scope")
        camera = page.locator("#camera")
        expect(film).to_have_count(23)
        expect(page.locator("#map-note")).to_be_hidden()
        self.pins(page, 10)
        film.first.click()
        scope.select_option("gps")
        self.pins(page, 10)
        page.locator("#public").click()
        expect(page.locator("#public")).to_have_attribute("aria-pressed", "true")
        scope.select_option("public")
        expect(film).to_have_count(1)
        self.pins(page, 1)
        page.reload()
        expect(scope).to_have_value("all")
        self.pins(page, 10)
        scope.select_option("public")
        page.locator("#public").click()
        expect(film).to_have_count(0)
        self.pins(page, 0)
        scope.select_option("all")
        page.locator("#help").click()
        expect(page.locator("dialog[aria-labelledby=guide]")).to_be_visible()
        page.get_by_role("button", name="Close", exact=True).click()
        expect(page.locator("dialog[aria-labelledby=guide]")).to_be_hidden()
        for mode, count in [("gps", 10), ("missing", 13), ("all", 23)]:
            scope.select_option(mode)
            expect(film).to_have_count(count)
            self.pins(page, 0 if mode == "missing" else 10)
        for name, count in [("Demo Phone", 10), ("Demo Camera", 13), ("", 23)]:
            camera.select_option(name)
            expect(film).to_have_count(count)
            self.pins(page, 0 if name == "Demo Camera" else 10)
        scope.select_option("gps")
        camera.select_option("Demo Camera")
        expect(film).to_have_count(0)
        expect(page.locator("#fit")).to_be_disabled()
        page.locator("#reset").click()
        expect(film).to_have_count(23)
        pins = page.locator("#pins button")
        expect(pins.first).to_be_visible()
        group_size = int(pins.first.inner_text())
        self.assertGreaterEqual(group_size, 2)
        pins.first.click()
        expect(film).to_have_count(group_size)
        page.locator("#clear").click()
        expect(film).to_have_count(23)
        film.nth(6).click()
        expect(page.locator("#filename")).to_have_text("Phone-4a.jpg")
        expect(page.locator("#pins .active")).to_have_count(1)
        film.nth(6).press("ArrowRight")
        expect(page.locator("#filename")).to_have_text("Phone-4b.jpg")
        page.locator("#prev").click()
        expect(page.locator("#filename")).to_have_text("Phone-4a.jpg")
        page.locator("#next").click()
        expect(page.locator("#filename")).to_have_text("Phone-4b.jpg")
        page.locator("#fit").click()
        film.last.click()
        expect(page.locator("#facts")).to_contain_text("No GPS")
        scope.select_option("missing")
        page.reload()
        expect(film).to_have_count(23)
        expect(scope).to_have_value("all")
        expect(camera).to_have_value("")
        expect(page.locator("#clear")).to_be_hidden()
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def recovery(self, page):
        film = page.locator("#strip button")
        scope = page.locator("#scope")
        page.locator("#trip").select_option("1")
        expect(film).to_have_count(23)
        page.locator("#trip").select_option("")
        page.locator("#clocks summary").click()
        expect(page.locator("#delta")).to_have_value("+03:00:06")
        expect(page.locator("#evidence > div")).to_have_count(5)
        page.locator("#delta").fill("invalid")
        page.locator("#approve").click()
        expect(page.locator("#message")).to_contain_text("Enter a clock error")
        page.locator("#delta").fill("+03:00:06")
        page.locator("#approve").click()
        expect(page.locator("#revoke")).to_be_visible()
        for mode, count in [("review", 13), ("Verified", 10), ("High", 10), ("Moderate", 0),
                            ("Low", 0), ("Unknown", 3), ("gps", 20), ("missing", 3), ("all", 23)]:
            scope.select_option(mode)
            expect(film).to_have_count(count)
            self.pins(page, {"review": 10, "Verified": 10, "High": 10,
                             "gps": 20, "all": 20}.get(mode, 0))
        scope.select_option("High")
        page.locator("#confirm").click()
        expect(film).to_have_count(9)
        scope.select_option("Verified")
        expect(film).to_have_count(11)
        page.reload()
        expect(scope).to_have_value("all")
        page.locator("#strip button[title^='Camera-1a.jpg']").click()
        expect(page.locator("#undo")).to_be_visible()
        page.locator("#undo").click()
        expect(page.locator("#confirm")).to_be_visible()
        scope.select_option("Unknown")
        page.locator("#edit").click()
        page.locator("#cancel").click()
        expect(page.locator("#position")).to_be_hidden()
        page.locator("#edit").click()
        page.locator("#latitude").fill("37.71")
        page.locator("#longitude").fill("-119.69")
        page.locator("#save").click()
        expect(film).to_have_count(2)
        page.locator("#reset").click()
        page.locator("#strip button[title^='Unknown-1.jpg']").click()
        expect(page.locator("#facts")).to_contain_text("37.71000")
        page.locator("#undo").click()
        expect(page.locator("#undo")).to_be_hidden()
        if not page.locator("#revoke").is_visible():
            page.locator("#clocks summary").click()
        page.locator("#revoke").click()
        expect(page.locator("#revoke")).to_be_hidden()
        page.locator("#clocks summary").click()
        page.reload()
        expect(page.locator("#status")).to_contain_text("10 mapped")

    def test_explorer(self):
        from photo_atlas.__main__ import main
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main(["--library", tmp, "demo", "--explorer", "--no-serve"])
            db = root / "demo-explorer" / "library"
            httpd, url = server.make_server(db, demo=True)
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        page = browser.new_page()
                        errors = []
                        page.on("pageerror", lambda exc: errors.append(str(exc)))
                        page.route("https://tiles.openfreemap.org/**", lambda route: route.fulfill(
                            json={"version": 8, "sources": {}, "layers": []}))
                        page.goto(url)
                        q = page.locator
                        expect(q("#status")).to_contain_text("21 mapped")
                        q("#clocks summary").click()
                        q("#approve").click()
                        expect(q("#status")).to_contain_text("31 mapped")
                        for width in [1280, 390]:
                            page.set_viewport_size(dict(width=width, height=850))
                            page.reload()
                            expect(q("#strip button")).to_have_count(34)
                            self.pins(page, 31)
                            q("#scope").select_option("gpx")
                            expect(q("#strip button")).to_have_count(10)
                            expect(q("#reason")).to_contain_text("GPX")
                            q("#scope").select_option("all")
                            if not q("#place").is_visible():
                                q("#profiles summary").click()
                            q("#focal").select_option("70")
                            expect(q("#strip button")).to_have_count(17)
                            expect(q("#stats")).to_contain_text("70 mm")
                            q("#returns").check()
                            expect(q("#strip button")).to_have_count(8)
                            q("#returns").uncheck()
                            q("#focal").select_option("")
                            q("#visit").select_option(index=1)
                            expect(q("#stats")).to_contain_text("Median ISO")
                            q("#visit").select_option("")
                            q("#seasons").click()
                            expect(q("#frames img")).to_have_count(2)
                            q("#layout").select_option("slider")
                            q("#wipe").press("End")
                            expect(q("#wipe")).to_have_value("100")
                            q("#wipe").press("Home")
                            q("#layout").select_option("pair")
                            expect(q("#wipe")).to_be_hidden()
                            q("#revisit button").click()
                            for name in ("recorded", "estimated", "stops", "uncertainty"):
                                q("#"+name).uncheck()
                                q("#"+name).check()
                            q("#segment").select_option(index=1)
                            expect(q("#traveler")).to_be_visible()
                            q("#segment").select_option("")
                            q("#speed").select_option("5")
                            q("#play").click()
                            expect(q("#play")).to_have_text("Pause")
                            q("#play").click()
                            q("#seek").press("End")
                            expect(q("#filename")).to_have_text("Return-11.jpg")
                            q("#rating").select_option("4")
                            expect(q("#message")).to_have_text("Saved in this review.")
                            q("#minimum").select_option("4")
                            expect(q("#strip button")).to_have_count(4)
                            q("#reset").click()
                            q("#seek").press("End")
                            q("#rating").select_option("0")
                            expect(q("#message")).to_have_text("Saved in this review.")
                            q("#reset").click()
                            expect(q("#speed")).to_have_value("1")
                            expect(q("#seek")).to_have_value("0")
                            self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        self.assertEqual(errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown()
                worker.join()
                httpd.server_close()

    def test_disconnected_maps_and_alignment(self):
        """Only the secret loopback URL is reachable, including fonts and sprites."""
        from unittest.mock import patch
        from photo_atlas import model
        from photo_atlas.__main__ import main
        from test_intelligence import np
        if np is None:
            self.skipTest("Alignment tests need OpenCV and NumPy")
        with tempfile.TemporaryDirectory() as tmp, patch.object(model, "available", return_value=True):
            main(["--library",tmp,"demo","--explorer","--offline","--no-serve"])
            db = Path(tmp)/"demo-explorer-offline-v6"/"library"
            httpd, url = server.make_server(db, demo=True, offline=True)
            worker = threading.Thread(target=httpd.serve_forever, daemon=True)
            worker.start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        page = browser.new_page(viewport=dict(width=1100,height=830))
                        errors, external, local = [], [], []
                        page.on("pageerror",lambda e: errors.append(str(e)))
                        def disconnect(route):
                            if route.request.url.startswith(url):
                                route.continue_()
                            else:
                                external.append(route.request.url)
                                route.abort()
                        page.route("**/*", disconnect)
                        page.on("response", lambda r: local.append((r.url, r.status)))
                        q = page.locator
                        with page.expect_response(lambda r: "offline/fonts/" in r.url and r.status == 200):
                            page.goto(url)
                        expect(q("#map-status")).to_contain_text("Offline · vector")
                        self.assertTrue(any("/packs/" in u and status == 206 for u,status in local))
                        self.assertTrue(any("/marker" in u and status == 200 for u,status in local))
                        self.assertEqual(q("#basemap option").count(),2)
                        q("#coverage").click()
                        q("#basemap").select_option("grid")
                        expect(q("#coverage")).to_be_hidden()
                        q("#basemap").select_option(index=0)
                        expect(q("#coverage")).to_be_visible()
                        q("#fit").click()
                        self.pins(page,21)
                        q("#profiles summary").click()
                        q("#seasons").click()
                        q("#layout").select_option("aligned")
                        expect(q("#alignment")).to_contain_text("matches")
                        expect(q("#overlap-mask")).to_be_visible()
                        q("#overlap").uncheck()
                        expect(q("#overlap-mask")).to_be_hidden()
                        q("#overlap").check()
                        q("#after").select_option(index=1)
                        expect(q("#layout")).to_have_value("slider")
                        expect(q("#alignment")).to_contain_text("original slider")
                        expect(q("#overlap-mask")).to_be_hidden()
                        q("#revisit button").click()
                        page.set_viewport_size(dict(width=390,height=844))
                        page.reload()
                        expect(q("#map-status")).to_contain_text("Offline")
                        self.pins(page,21)
                        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                        self.assertEqual(errors,[])
                        self.assertEqual(external,[])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown()
                worker.join()
                httpd.server_close()
