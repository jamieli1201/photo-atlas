"""Exercise actual controls with a local style so the suite never requests live tiles."""
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

from photo_atlas import demo, library, server

try:
    from playwright.sync_api import expect, sync_playwright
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
                        page.set_viewport_size({"width": 390, "height": 844})
                        page.reload()
                        self.controls(page)
                        self.assertEqual(errors, [])
                    finally:
                        browser.close()
            finally:
                httpd.shutdown()
                worker.join()
                httpd.server_close()

    def controls(self, page):
        film = page.locator("#strip button")
        scope = page.locator("#scope")
        camera = page.locator("#camera")
        expect(film).to_have_count(23)
        expect(page.locator("#map-note")).to_be_hidden()
        page.locator("#help").click()
        expect(page.locator("dialog")).to_be_visible()
        page.get_by_role("button", name="Close", exact=True).click()
        expect(page.locator("dialog")).to_be_hidden()
        for mode, count in [("gps", 10), ("missing", 13), ("all", 23)]:
            scope.select_option(mode)
            expect(film).to_have_count(count)
        for name, count in [("Demo Phone", 10), ("Demo Camera", 13), ("", 23)]:
            camera.select_option(name)
            expect(film).to_have_count(count)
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
