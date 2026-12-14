from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from photo_atlas import demo, desktop, server, studio


class Host:
    def __init__(self, source):
        self.source = source
        self.opened = []

    def reveal(self, path):
        self.opened.append(path)

    def dropped(self):
        return [self.source]

    def pick(self):
        return [self.source]


@pytest.fixture
def app(tmp_path):
    source = tmp_path / "Trip"
    demo.generate(source)
    host = Host(source)
    app = studio.Studio(host, tmp_path / "Downloads", online=False)
    httpd, url = server.make_server(app)
    worker = Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield app, url
    finally:
        httpd.shutdown()
        worker.join()
        httpd.server_close()
        if app.worker:
            app.worker.join()


def test_requests_restricted_to_native_folder(app):
    state, url = app
    origin = "/".join(url.split("/", 3)[:3])
    for path in ("../pyproject.toml", "photo/0", "vendor/LICENSE.txt", "/status"):
        with pytest.raises(HTTPError):
            urlopen(url + path)
    for headers, body in (({}, b""), ({"Origin": origin}, b"/tmp"),
                          ({"Origin": origin, "Host": "wrong.invalid"}, b"")):
        with pytest.raises(HTTPError) as error:
            urlopen(Request(url + "drop", body, headers))
        assert error.value.code == 403
    assert state.folder is None
    for asset in server.TYPES:
        with urlopen(url + asset) as response:
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.read()


def test_state_is_ephemeral(app):
    state, _ = app
    assert not state.start("export")
    state.native.pick = lambda: ()
    assert state.start("pick")
    state.worker.join()
    assert state.status()["screen"] == "home"
    assert state.start("drop")
    state.worker.join()
    assert state.preview(0)
    assert not state.preview(-1)
    assert state.start("export")
    assert not state.start("export")
    assert not state.start("reset")
    state.worker.join()
    assert state.status()["screen"] == "done"
    assert state.folder is None and state.preview(0) is None
    assert state.native.opened == [state.downloads / "Trip (with locations)"]
    assert state.start("reset")
    assert state.status() == {"screen": "home"}
    assert studio.Studio(state.native, state.downloads).status() == {"screen": "home"}


def test_native_drop_only_accepts_host_folders(tmp_path):
    native = desktop.Native()
    file = tmp_path / "unrelated.txt"
    file.touch()
    native.drops = {"paths": [("test", str(tmp_path)), ("other", "relative"), ("file", str(file))]}
    assert native.dropped() == [tmp_path]
    assert native.drops["paths"] == []


def test_window_size_and_shutdown(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import sys
    native = desktop.Native
    monkeypatch.setattr(native, "enable_drop", lambda self: setattr(self, "drops", {"paths": [], "num_listeners": 1}))
    captured = {}

    def create(title, url, **kwargs):
        captured.update(kwargs)
        assert title == "Photo Atlas"
        with urlopen(url) as view:
            assert b"Choose folder" in view.read()
        return SimpleNamespace(run_js=lambda script: "atlas-ready", destroy=lambda: None)

    def start(**kwargs):
        captured.update(kwargs)
        kwargs["func"]()

    monkeypatch.setitem(sys.modules, "webview", SimpleNamespace(create_window=create, start=start))
    desktop.launch(smoke=True)
    assert (captured["width"], captured["height"]) == (720, 520)
    assert captured["resizable"] and captured["private_mode"]
    assert not Path(captured["storage_path"]).exists()


def test_drop_to_downloads_one_click(app):
    from playwright.sync_api import sync_playwright, expect
    state, url = app
    before = {p.name: p.read_bytes() for p in state.native.source.iterdir()}
    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 720, "height": 520})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: (errors.append(d.message), d.dismiss()))
        page.goto(url)
        page.wait_for_selector('body[data-ready="atlas-ready"]')
        page.evaluate("window.clicks = 0; document.addEventListener('click', () => window.clicks++)")
        page.dispatch_event("body", "drop", {"bubbles": True})
        expect(page.locator("#summary")).to_have_text("Added locations to 1 of 3 photos", timeout=30000)
        expect(page.locator("#pins button")).to_have_count(3)
        page.get_by_role("button", name="Export to Downloads").click()
        expect(page.locator("#done")).to_be_visible(timeout=30000)
        assert page.evaluate("window.clicks") == 1
        assert state.native.opened == [state.downloads / "Trip (with locations)"]
        assert {p.name: p.read_bytes() for p in state.native.source.iterdir()} == before
        page.get_by_role("button", name="Drop another folder").click()
        expect(page.locator("#home")).to_be_visible()
        page.set_viewport_size({"width": 360, "height": 380})
        page.emulate_media(color_scheme="dark")
        page.get_by_role("button", name="Choose folder").click()
        expect(page.locator("#ready")).to_be_visible(timeout=30000)
        page.reload()
        expect(page.locator("#pins button")).to_have_count(3)
        page.locator("#pins button").first.click()
        expect(page.locator("#image")).to_be_visible()
        page.keyboard.press("Escape")
        expect(page.locator("#preview")).to_be_hidden()
        assert page.evaluate("document.body.scrollWidth <= innerWidth && document.body.scrollHeight <= innerHeight")
        page.locator("#export").click()
        expect(page.locator("#details")).to_have_text("Trip (with locations) 2", timeout=30000)
        assert not errors
        browser.close()
