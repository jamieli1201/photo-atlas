"""Desktop view and privacy tests. No contact with live imagery or map providers."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlparse, parse_qs

import pytest

from photo_atlas import demo, library, publisher, saving, server, studio, trips
from test_desktop import serve
from test_saving import desktop, add, hashes, needs_writer


def test_map_links_exact_and_gates_without_webgl():
    # Run the actual client functions with lightweight stand-ins for DOM and map
    # surfaces, including on CI workers without accelerated WebGL.
    import playwright
    node = shutil.which("node") or Path(playwright.__file__).parent / "driver" / (
        "node.exe" if sys.platform == "win32" else "node")
    js = (server.ASSETS / "satellite.js").read_text("utf8")
    script = r"""
const assert = require("node:assert/strict");
function make(name,text,fn) {
  return {name,text,fn,nodes:[],setAttribute(k,v){this[k]=v;},removeAttribute(k){delete this[k];},
    append(...nodes){this.nodes.push(...nodes);},addEventListener(){},removeEventListener(){},remove(){}};
}
const elements = {};
const el = id => elements[id] ||= make(id);
const located = p => p.lat!=null;
const window = {addEventListener(k,f){this[k]=f;},removeEventListener(){}};
const navigator = {onLine:true};
const desktop = {offline:false,hasKey:false};
let requests=0;
async function command(){return "test-key";}
async function fetch(url){
 requests++;
 assert.match(url,/^https:\/\/api\.maptiler\.com\/tiles\/satellite-v\d\/tiles\.json\?/);
 return {ok:true,json:async()=>({tiles:["https://api.maptiler.com/tiles/satellite-v4/{z}/{x}/{y}"]})};
}
const notify=msg=>{throw new Error(msg);};
const view={events:{},on(k,f){this.events[k]=f;},isStyleLoaded(){return true;},
  getStyle(){return {layers:[{id:"water"},{id:"zone",source:"atlas-zones"}]};},
  addSource(k,v){this.source=v;},addLayer(l,before){assert.equal(before,"zone");this.layer=l;},
  getSource(){return this.source;},getLayer(id){return id==="water" || this.layer;},
  removeSource(){delete this.source;},removeLayer(){delete this.layer;},
  setLayoutProperty(k,prop,v){assert.equal(k,"water");this.visibility=v;}};
async function test(){
  mapLinks({lat:-1.23456789,lon:2});
  assert.ok(el("apple-map").hidden);
  appleMapsAvailable=true;
  mapLinks({lat:-1.23456789,lon:2});
  let a=new URL(el("apple-map").href),g=new URL(el("google-map").href);
  assert.equal(a.searchParams.get("ll"),"-1.234568,2.000000");
  assert.equal(a.searchParams.get("t"),"k");
  assert.ok(a.searchParams.get("q"));
  assert.equal(g.pathname,"/maps/search/");
  assert.equal(g.searchParams.get("api"),"1");
  assert.equal(g.searchParams.get("query"),a.searchParams.get("ll"));
  mapLinks({lat:null,lon:null});
  assert.ok(el("map-links").hidden && !el("apple-map").href && !el("google-map").href);
  const host=make("map");
  satelliteControl(view,host);
  desktop.hasKey=true;desktop.offline=true;
  satelliteControl(view,host);
  assert.equal(host.nodes.length,0);
  desktop.offline=false; navigator.onLine=false;
  satelliteControl(view,host);
  const [bar,credit]=host.nodes;
  assert.ok(bar.hidden && !requests);
  navigator.onLine=true;
  await window.online();
  assert.equal(bar.hidden,false);
  bar.nodes[1].fn();
  assert.ok(view.source && !credit.hidden && view.visibility==="none");
  bar.nodes[0].fn();
  assert.ok(!view.source && credit.hidden && view.visibility==="visible");
  bar.nodes[1].fn();
  navigator.onLine=false;
  await window.offline();
  assert.ok(bar.hidden && !view.source && credit.hidden);
}
test().catch(e=>{console.error(e);process.exitCode=1;});
"""
    subprocess.run([str(node), "-"], input=js + "\n" + script, text=True, check=True)


def test_credentials_and_imagery_never_in_website(tmp_path, monkeypatch):
    monkeypatch.setattr(studio, "photos_access", lambda: False)
    src = tmp_path / "trip"
    demo.generate(src)
    with closing(desktop(tmp_path, offline=False)) as app:
        assert not app.info()["hasKey"]
        app.call(dict(action="set-key", key="synthetic-test-credential"))
        assert app.info()["hasKey"] and "synthetic-test-credential" not in json.dumps(app.info())
        assert app.call(dict(action="satellite-key")) == "synthetic-test-credential"
        app.offline = True
        with pytest.raises(ValueError):
            app.call(dict(action="satellite-key"))
        state = add(app, src)
        p = next(p for p in state["items"] if p["confidence"] == "Verified")
        library.review(app.root, dict(action="publish", id=p["id"], revision=state["revision"]))
        out = tmp_path / "site"
        publisher.export(app.root, out, routes=True)
        assert len(json.loads((out / "photos.json").read_text("utf8"))["photos"]) == 1
        for asset in ("mark.svg", "favicon.ico"):
            assert (out / asset).read_bytes() == (server.ASSETS / asset).read_bytes()
        assert "./favicon.ico" in (out / "index.html").read_text("utf8")
        assert "./mark.svg" in (out / "style.css").read_text("utf8")
        for path in out.rglob("*"):
            if not path.is_file():
                continue
            assert path.suffix not in (".pmtiles", ".mbtiles")
            assert "satellite" not in path.name.lower()
            data = path.read_bytes()
            for marker in (b"synthetic-test-credential", b"api.maptiler.com/tiles/", b"satellite-v4",
                           b"satellite-v2", b"atlas-air", b"maps.apple.com", b"127.0.0.1"):
                assert marker not in data
        app.call(dict(action="set-key", key=""))
        assert not app.session.keyfile.exists()


@needs_writer
def test_first_trip_drop_check_three_save_copy(tmp_path, monkeypatch):
    from playwright.sync_api import expect, sync_playwright

    monkeypatch.setattr(studio, "photos_access", lambda: False)
    monkeypatch.setattr(trips, "cards", lambda: [])
    src = tmp_path / "photos"
    demo.generate(src)
    initial = hashes(src)
    with closing(desktop(tmp_path)) as app, serve(app) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 850})
            page.set_default_timeout(45000)
            errors, clicks = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            q = page.locator

            def click(selector):
                clicks.append(selector)
                q(selector).click()

            page.goto(url)
            expect(q("#first-trip")).to_be_visible()
            app.native.dropped = lambda: [src]  # The host supplies paths, the page gets opaque handles.
            page.dispatch_event("body", "drop", {"bubbles": True})
            clicks.append("drop")
            expect(q("#trip-summary")).to_contain_text("3 h ahead, fixed", timeout=45000)
            expect(q("#trip-summary")).to_contain_text("3 couldn't be placed")
            expect(q("#update-folder")).to_be_visible()
            click("#check-spots")
            for _ in range(3):
                expect(q("#right-pin")).to_be_disabled()
                expect(q("#map-links")).to_be_hidden()
                click("#skip")
            expect(q("#checked")).to_have_text("0 of 13 checked")
            expect(q("#map-links")).to_be_visible()
            expect(q("#estimate-ring")).to_be_visible()
            expect(q(".basemap-switch")).to_have_count(0)
            p = next(p for p in library.review(app.root)["items"] if p["name"] == q("#filename").inner_text())
            pair = f'{p["lat"]:.6f},{p["lon"]:.6f}'
            google = parse_qs(urlparse(q("#google-map").get_attribute("href")).query)
            assert google == dict(api=["1"], query=[pair])
            assert "switch to Satellite in Google Maps" in q("#google-map").get_attribute("title")
            if sys.platform == "darwin":
                apple = parse_qs(urlparse(q("#apple-map").get_attribute("href")).query)
                assert apple["ll"] == [pair] and apple["q"] and apple["t"] == ["k"]
            else:
                expect(q("#apple-map")).to_be_hidden()
            for i in range(1, 4):
                click("#right-pin")
                expect(q("#checked")).to_have_text(f"{i} of 13 checked")
            click("#save-open")
            expect(q("#save-summary")).to_contain_text("10 files")
            expect(q("#fix-times")).to_be_checked()
            expect(q("#save-scope")).to_have_value("likely")
            click("#save-copy")
            expect(q("#last-undo")).to_be_visible(timeout=120000)
            expect(q("#notice")).to_contain_text("10 files updated in the copy")
            assert len(clicks) <= 10 and not app.root.exists()
            assert hashes(src) == initial and len(hashes(saving.sibling(src))) == 23
            click("#last-undo")
            click("#confirm-files-button")
            expect(q("#notice")).to_contain_text("Restored previous tags in 10 files")
            assert hashes(saving.sibling(src)) == initial
            assert not errors
        finally:
            browser.close()
