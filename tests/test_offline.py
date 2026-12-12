"""Offline viewer and public boundary tests. Network traffic stays on loopback."""
from contextlib import closing, contextmanager
from io import BytesIO
import json
import shutil
import subprocess
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from PIL import Image

from photo_atlas import demo, library, model, packs, publisher, server
from photo_atlas.__main__ import main


@contextmanager
def viewer(db):
    httpd, url = server.make_server(db, offline=True)
    worker = threading.Thread(target=httpd.serve_forever, daemon=True)
    worker.start()
    try:
        yield url
    finally:
        httpd.shutdown()
        worker.join()
        httpd.server_close()


def test_import_and_range_server(tmp_path):
    source = tmp_path / "Valley test.pmtiles"
    original = demo.map_bytes()
    source.write_bytes(original)
    root = tmp_path / "db"
    main(["--library", str(root), "maps", "import", str(source)])
    packs.import_pack(root,source)
    pack, = packs.installed(root)
    assert pack["kind"] == "vector" and pack["name"] == "valley-test"
    assert source.read_bytes() == original
    size = len(original)
    with viewer(root) as url:
        with urlopen(url+"catalog",timeout=4) as r:
            assert "https://" not in r.headers["Content-Security-Policy"]
            state = json.load(r)
        assert state["offline"] and state["packs"] == [pack]
        endpoint = url+"packs/"+pack["id"]
        with urlopen(Request(endpoint,method="HEAD"),timeout=3) as r:
            assert r.status == 200 and r.headers["Accept-Ranges"] == "bytes"
            assert int(r.headers["Content-Length"]) == size and not r.read()
        for header, a, b in [("0-126",0,126),("20-",20,size-1),("-12",size-12,size-1),
                             ("0-16383",0,size-1),("30-30",30,30)]:
            with urlopen(Request(endpoint,headers={"Range":"bytes="+header}),timeout=4) as r:
                assert r.status == 206
                assert r.headers["Content-Range"] == f"bytes {a}-{b}/{size}"
                assert r.read() == original[a:b+1]
        for value in ("-0","99-1","0-8,10-20",f"{size}-","a-b","-"):
            with pytest.raises(HTTPError) as exc:
                urlopen(Request(endpoint,headers={"Range":"bytes="+value}),timeout=3)
            assert exc.value.code == 416
            assert exc.value.headers["Content-Range"] == f"bytes */{size}"
        for path in ("packs/unknown", "packs/../atlas.sqlite3", "offline/../atlas.sqlite3", "maps/"):
            with pytest.raises(HTTPError) as exc:
                urlopen(url+path,timeout=3)
            assert exc.value.code == 404
        for path in ("offline.js","offline/pmtiles.mjs","offline/fonts/Noto%20Sans%20Regular/0-255.pbf",
                     "offline/marker.png","offline/marker@2x.json"):
            with urlopen(url+path,timeout=3) as r:
                assert r.read()


def test_vendored_reader_decodes_a_real_local_tile(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Optional Node 18+ smoke test")
    version = subprocess.check_output([node,"--version"],text=True)
    if int(version.lstrip("v").split(".")[0]) < 18:
        pytest.skip("Optional Node 18+ smoke test")
    demo.offline(tmp_path)
    reader = (server.ASSETS / "offline/pmtiles.mjs").as_uri()
    with viewer(tmp_path) as url:
        script = """
        const {PMTiles} = await import(process.argv[1]);
        const state = await (await fetch(process.argv[2]+'catalog')).json();
        const db = new PMTiles(process.argv[2]+'packs/'+state.packs[0].id);
        const tile = await db.getZxy(11,343,791);
        if (!new TextDecoder().decode(tile.data).includes("North Ridge")) process.exit(1);
        """
        subprocess.run([node,"--input-type=module","-e",script,reader,url],check=True,timeout=20)


def test_corrupt_packs_rejected_before_install(tmp_path):
    data = demo.map_bytes()
    bad = []
    for offset, value in [(7,2),(97,3),(99,0),(100,20),(127,0)]:
        modified = bytearray(data)
        modified[offset] = value
        bad.append(modified)
    for payload in [b"not a map", data[:-1], *bad]:
        path = tmp_path / "invalid.pmtiles"
        path.write_bytes(payload)
        with pytest.raises(ValueError):
            packs.import_pack(tmp_path / "db",path)
    assert not packs.installed(tmp_path / "db")


def test_download_confirmation_size_and_failure(tmp_path, monkeypatch, capsys):
    data = demo.map_bytes()
    entry = dict(slug="michigan",format="pmtiles",fileSizeBytes=len(data),
                 url=packs.SOURCE+"/bundles/michigan/map.pmtiles")
    requests = []
    class Response(BytesIO):
        status = 200
        headers = {"Content-Length":str(len(data))}
    def fetch(url):
        requests.append(url)
        return Response(json.dumps([entry]).encode() if url.endswith("json") else data)
    monkeypatch.setattr(packs, "fetch", fetch)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert packs.download(tmp_path,"Michigan") == "Cancelled."
    assert f"{len(data):,} bytes" in capsys.readouterr().out
    packs.download(tmp_path, "michigan", check=True)
    assert all(url.endswith("metadata.json") for url in requests)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    packs.download(tmp_path, "Michigan")
    assert len(packs.installed(tmp_path)) == 1
    entry["fileSizeBytes"] += 1
    with pytest.raises(ValueError, match="size"):
        packs.download(tmp_path,"michigan",yes=True)
    with pytest.raises(ValueError,match="Incomplete"):
        packs.transfer(tmp_path, "partial", BytesIO(data[:127]), len(data))
    assert len(packs.installed(tmp_path)) == 1 and not list(tmp_path.rglob("*.part"))
    entry["url"] = "http://127.0.0.1/test.pmtiles"
    with pytest.raises(ValueError):
        packs.download(tmp_path, "michigan", yes=True)


def test_offline_never_fetches_model(tmp_path, monkeypatch):
    monkeypatch.setattr(model,"available",lambda: True)
    monkeypatch.setattr(model,"download",lambda *args: pytest.fail("unexpected network"))
    with pytest.raises(ValueError,match="Offline mode"):
        model.OpenCLIP(tmp_path,lambda *args: None,offline=True)


def mark(db, key):
    return library.review(db, dict(action="publish", id=key, revision=library.review(db)["revision"]))


def test_public_copy_has_no_pack_or_local_urls(tmp_path):
    root = tmp_path / "db"
    demo.offline(root)
    demo.generate(tmp_path / "source")
    library.import_files(root,[tmp_path / "source" / name for name in ("Phone-1a.jpg","Phone-4a.jpg")])
    with closing(library.connect(root)) as conn, conn:
        conn.execute("UPDATE media SET lens='http://localhost:8080/test.pmtiles', camera='file:///Users/me'")
    for item in library.review(root)["items"]:
        mark(root,item["id"])
    site = tmp_path / "site"
    for routes in (True, False):
        publisher.export(root, site, routes=routes)
        assert len(json.loads((site/"photos.json").read_text("utf-8"))["photos"]) == 2
        files = [p for p in site.rglob("*") if p.is_file()]
        assert not any(p.suffix in (".pmtiles",".pbf") or "offline" in p.name for p in files)
        # Both pinned MapLibre modules contain a literal bare file scheme in
        # their origin comparisons. Do not exempt any actual path or URL.
        data = b"".join(p.read_bytes().replace(b"`file://`", b"") if p.suffix == ".mjs"
                        else p.read_bytes() for p in files)
        for fragment in [b"pmtiles://", b".pmtiles", b"127.0.0.1", b"localhost", b"file://",
                         b"http://[::1]", b"./packs/", b"synthetic-valley", demo.map_bytes(),
                         packs.installed(root)[0]["id"].encode(), str(root).encode()]:
            assert fragment not in data


def test_public_pixel_dedup_preserves_earliest_and_wins_verified(tmp_path):
    root, site = tmp_path / "db", tmp_path / "site"
    paths = []
    for i in range(3):
        exif = Image.Exif()
        exif[272] = f"Camera {i}"
        exif[34665] = {36867:f"2026:02:0{i+1} 08:30:00"}
        if i:
            exif[34853] = {1:"N",2:demo.degrees(40+i),3:"W",4:demo.degrees(78)}
        path = tmp_path / f"{i}.jpg"
        demo.scene(2).save(path,exif=exif)
        paths.append(path)
    clone = tmp_path / "exact.jpg"
    clone.write_bytes(paths[0].read_bytes())
    library.import_files(root,[clone,*reversed(paths)])
    for p in library.review(root)["items"]:
        mark(root,p["id"])
    publisher.export(root,site,routes=True)
    gallery = json.loads((site/"photos.json").read_text("utf-8"))
    item, = gallery["photos"]
    assert item["date"] == "2026-02-01" and item["camera"] == "Camera 0"
    assert item["lat"] == pytest.approx(41,abs=.006)
    assert gallery["routes"] == [] and len(list(site.rglob("*.jpg"))) == 1
    # An excluded marked copy must not resurface via a different GPS tag.
    (root / "publish.toml").write_text("[[zones]]\nlat=42\nlon=-78\nradius_m=50\n")
    publisher.export(root,site)
    assert not list(site.rglob("*.jpg"))
    assert not json.loads((site/"photos.json").read_text("utf-8"))["photos"]
