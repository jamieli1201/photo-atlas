"""Temporary CI diagnostic: report what the viewer page does on Windows."""
import tempfile, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
from photo_atlas import demo, library, server
def note(title, msg): print(f"::warning title={title}::" + str(msg).replace("\n", "%0A")[:3000])
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    demo.generate(root / "source")
    library.import_files(root / "db", library.scan(root / "source", root / "db"))
    httpd, url = server.make_server(root / "db", demo=True)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page()
        errs, cons, bad = [], [], []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: cons.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
        pg.on("response", lambda r: bad.append(f"{r.status} {r.url[-60:]}") if r.status >= 400 else None)
        pg.on("requestfailed", lambda r: bad.append(f"FAILED {r.url[-60:]} {r.failure}"))
        pg.route("https://tiles.openfreemap.org/**", lambda route: route.fulfill(json={"version": 8, "sources": {}, "layers": []}))
        pg.goto(url); pg.wait_for_timeout(10000)
        note("strip", pg.locator("#strip button").count())
        note("pageerrors", errs or "none"); note("console", cons or "none"); note("bad requests", bad or "none")
        note("body", pg.locator("body").inner_text()[:600])
        b.close()
