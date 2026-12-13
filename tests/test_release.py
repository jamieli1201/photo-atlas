"""Release tests use in-memory responses, generated media and private temp folders."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import plistlib
import re
import sys
import tomllib
from unittest.mock import Mock
import pytest
from PIL import Image

from photo_atlas import __version__, desktop, jobs, runtime, studio, updates

ROOT = Path(__file__).resolve().parents[1]
TAG = "v9.10.0"
BODY = b"synthetic installer"
NOTES = "Street maps\n<img src=x onerror=alert(1)>"


def catalog(suffix):
    name = f"Photo-Atlas-{TAG}-{suffix}"
    digest = sha256(BODY).hexdigest()
    sums = f"{digest}  {name}\n".encode("ascii")

    def asset(filename, content):
        return dict(
            name=filename,
            size=len(content),
            state="uploaded",
            digest="sha256:" + sha256(content).hexdigest(),
            browser_download_url=f"{updates.BASE}/{TAG}/{filename}",
        )

    data = dict(
        tag_name=TAG,
        draft=False,
        prerelease=False,
        body=NOTES,
        assets=[asset(name, BODY), asset("SHA256SUMS", sums)],
    )
    return data, sums


def mock_release(monkeypatch, suffix="macOS-arm64.dmg"):
    monkeypatch.setitem(updates.SUFFIX, sys.platform, suffix)
    data, sums = catalog(suffix)
    files = {
        updates.LATEST: json.dumps(data).encode(),
        data["assets"][1]["browser_download_url"]: sums,
        data["assets"][0]["browser_download_url"]: BODY,
    }
    requests = []

    def fetch(url):
        requests.append(url)
        return BytesIO(files[url])

    monkeypatch.setattr(updates, "fetch", fetch)
    return files, requests


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "support", lambda: tmp_path / "support")
    state = studio.Studio(tmp_path / "photos", Mock(), tmp_path / "settings.json")
    state.call(dict(action="settings", grid=1, zones=[], offline=False, enabled=False))
    yield state
    state.close()


def run(state, action, **payload):
    state.call(dict(action=action, **payload))
    state.job.worker.join(5)
    result = state.call({"action": "status"})
    assert result["status"] == "finished", result
    return result["result"]


@pytest.mark.parametrize("suffix", ["macOS-arm64.dmg", "Windows-x64.exe"])
def test_release_selection_and_verified_folder(session, monkeypatch, suffix):
    files, requests = mock_release(monkeypatch, suffix)
    assert not session.info()["updates"] and not requests
    with pytest.raises(ValueError, match="Allow"):
        session.call(dict(action="check-update"))
    session.call(dict(action="update-consent", allow=True))
    assert not requests
    assert json.loads(session.preferences.read_text("utf8"))["updates"]
    draft = run(session, "check-update")
    assert draft["notes"] == NOTES and draft["tag"] == TAG and draft["name"].endswith(suffix)
    assert len(requests) == 2 and requests[-1].endswith("/SHA256SUMS")
    with pytest.raises(ValueError, match="again"):
        session.call(dict(action="download-update", tag="v8.1.1"))
    report = run(session, "download-update", tag=TAG, url="https://example.invalid", name="../bad")
    folder = runtime.support() / "Updates"
    assert "verified" in report and (folder / draft["name"]).read_bytes() == BODY
    session.native.reveal.assert_called_once_with(folder)
    assert not list(session.root.rglob("*." + suffix.split(".")[-1]))
    session.call(dict(action="update-consent", allow=False))
    assert not session.release and len(requests) == 3


def test_offline_enforced_after_opt_in(session, monkeypatch, tmp_path):
    _, requests = mock_release(monkeypatch)
    session.call(dict(action="update-consent", allow=True))
    run(session, "check-update")
    session.call(dict(action="settings", grid=1, zones=[], offline=True, enabled=False))
    for state in [session, studio.Studio(tmp_path / "unused", Mock(), session.preferences)]:
        assert state.offline and state.allow_updates and state.release is None
        for action in ["check-update", "download-update", "update-consent"]:
            with pytest.raises(ValueError, match="Offline"):
                state.call(dict(action=action, allow=True, tag=TAG))
        state.close()
    assert len(requests) == 2


@pytest.mark.parametrize("bad", [b"truncated", b"!" * len(BODY), BODY + b"garbage"])
def test_mismatch_never_revealed_or_replaced(session, monkeypatch, bad):
    files, _ = mock_release(monkeypatch)
    session.call(dict(action="update-consent", allow=True))
    draft = run(session, "check-update")
    folder = runtime.support() / "Updates"
    folder.mkdir(parents=True)
    target = folder / draft["name"]
    target.write_bytes(BODY)
    files[f"{updates.BASE}/{TAG}/{target.name}"] = bad
    session.call(dict(action="download-update", tag=TAG))
    session.job.worker.join(5)
    assert session.job.snapshot()["status"] == "failed"
    assert list(folder.iterdir()) == [target] and target.read_bytes() == BODY
    session.native.reveal.assert_not_called()


def test_cancel_mid_download(tmp_path, monkeypatch):
    mock_release(monkeypatch)
    release = updates.check()

    def interrupt(phase, *values):
        if values and values[0]:
            raise jobs.Cancelled

    monkeypatch.setattr(updates, "progress", interrupt)
    with pytest.raises(jobs.Cancelled):
        updates.download(release, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_version_and_channel(monkeypatch):
    files, requests = mock_release(monkeypatch)
    data = json.loads(files[updates.LATEST])
    for tag in ["v1.0.0", "v" + __version__]:
        files[updates.LATEST] = json.dumps(dict(data, tag_name=tag)).encode()
        assert updates.check() is None
    for field in (
        dict(prerelease=True),
        dict(draft=True),
        dict(tag_name="v9.1.0-beta"),
        dict(tag_name="v9.0/../../x"),
    ):
        files[updates.LATEST] = json.dumps(dict(data, **field)).encode()
        with pytest.raises(ValueError):
            updates.check()
    assert set(requests) == {updates.LATEST}
    assert updates.version("v10.0.1") > updates.version("v9.99.2")
    for u in (
        "http://github.com",
        "https://github.com.bad.test",
        "https://github.com@bad.test",
        "file:///tmp",
    ):
        with pytest.raises(ValueError):
            updates.Redirects().redirect_request(None, None, 302, "", {}, u)


@pytest.mark.parametrize(
    "case",
    [
        "duplicate",
        "wrong-address",
        "wrong-os",
        "digest",
        "malformed",
        "missing",
        "oversize",
        "repeated-hash",
    ],
)
def test_reject_untrusted_manifest(monkeypatch, case):
    files, _ = mock_release(monkeypatch)
    data = json.loads(files[updates.LATEST])
    exe, manifest = data["assets"]
    if case == "duplicate":
        data["assets"].append(exe)
    elif case == "wrong-address":
        exe["browser_download_url"] = "https://github.com/other/repo"
    elif case == "wrong-os":
        exe["name"] = "Other.exe"
    elif case == "digest":
        exe["digest"] = "sha256:" + "0" * 64
    elif case == "oversize":
        exe["size"] = updates.MAX_SIZE + 1
    else:
        key = manifest["browser_download_url"]
        raw = {
            "malformed": b"bad checksum",
            "missing": files[key].replace(b".dmg", b".zip"),
            "repeated-hash": files[key] * 2,
        }[case]
        files[key] = raw
        manifest.update(size=len(raw), digest=None)
    files[updates.LATEST] = json.dumps(data).encode()
    with pytest.raises(ValueError):
        updates.check()


def test_install_upgrade_never_opens_existing_library(tmp_path, monkeypatch):
    # Put a real catalogue and sensitive companion files outside the simulated installation.
    from photo_atlas import demo, library

    app = tmp_path / "Applications" / "Photo Atlas.app"
    app.mkdir(parents=True)
    monkeypatch.setattr(runtime, "app_dir", app)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    config = tmp_path / ".photo-atlas" / "desktop.json"
    root = tmp_path / "Pictures" / "Trip"
    host = studio.Studio(root, Mock(), config)
    host.call(
        dict(
            action="settings",
            grid=1,
            zones=[dict(lat=42, lon=-83, radius_m=200)],
            offline=True,
            enabled=False,
        )
    )
    demo.generate(tmp_path / "shots")
    library.import_files(root, library.scan(tmp_path / "shots", root))
    for key in (app, app / "library", app.parent):
        (handle,) = host.handles("library", [key])
        with pytest.raises(ValueError, match="outside"):
            host.call(dict(action="library", **handle))
    host.close()

    def snapshot():
        return {
            p: (sha256(p.read_bytes()).digest(), p.stat().st_mtime_ns)
            for p in [config, *root.rglob("*"), *(tmp_path / "shots").rglob("*")]
            if p.is_file()
        }

    before = snapshot()
    assert root / "atlas.sqlite3" in before
    app.rename(tmp_path / "previous.app")
    app.mkdir()
    desktop.self_test()
    assert snapshot() == before


def test_external_ai_install_is_atomic(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "support", lambda: tmp_path / "state")
    monkeypatch.setattr(runtime, "app_dir", tmp_path / "app")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    calls = []

    def fake(args, message):
        calls.append(args)
        if "download" in args:
            dest = Path(args[args.index("-d") + 1])
            dest.mkdir()
            for lib in ("torch", "torchvision"):
                (dest / (lib + ".whl")).touch()
        elif "install" in args:
            folder = Path(args[args.index("--target") + 1])
            assert not folder.is_relative_to(runtime.app_dir)
            folder.mkdir()
        elif len(calls) == 3:
            raise ValueError("interrupted")

    monkeypatch.setattr(runtime, "execute", fake)
    commands = [["torch", "torchvision"], ["open-clip-torch"]]
    with pytest.raises(ValueError, match="interrupted"):
        runtime.install(commands)
    assert not runtime.ai_folder().exists()
    runtime.install(commands)
    runtime.install(commands)
    assert (runtime.ai_folder() / ".ready").exists()
    assert str(runtime.ai_folder()) in sys.path and len(calls) == 6


def test_artifact_names_versions_and_release_gates():
    assert __version__ == tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
    assert (
        plistlib.loads((ROOT / "Photo Atlas.app/Contents/Info.plist").read_bytes())[
            "CFBundleShortVersionString"
        ]
        == __version__
    )
    workflow = (ROOT / ".github/workflows/release.yml").read_text("utf8")
    assert "needs: [verify-mac, verify-windows]" in workflow
    assert workflow.count("--self-test") >= 2 and "SHA256SUMS" in workflow
    iss = (ROOT / "packaging/windows.iss").read_text("utf8")
    assert "[InstallDelete]" not in iss and "[UninstallDelete]" not in iss
    assert "Photo-Atlas-v{#Version}-Windows-x64" in iss
    assert "Photo-Atlas-$GITHUB_REF_NAME-macOS-arm64.dmg" in (ROOT / "packaging/mac.sh").read_text("utf8")


def test_moss_themes_contrast_and_icons():
    def light(color):
        channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        return 0.05 + sum(
            (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) * v
            for c, v in zip(channels, (0.2126, 0.7152, 0.0722))
        )

    for site in ("static", "public"):
        css = (ROOT / "src/photo_atlas" / site / "style.css").read_text("utf8")
        themes = re.findall(r":root\s*\{([^}]+)\}", css)
        assert len(themes) == 2
        for i, theme in enumerate(themes):
            palette = dict(re.findall(r"--([a-z-]+):\s*(#[a-fA-F0-9]+);", theme))
            if i == 0:
                assert [palette[k] for k in ("accent", "soft", "pressed")] == [
                    "#3D5A2A",
                    "#EEF2E8",
                    "#2E4520",
                ]
            for fg in ("accent", "pressed", "secondary", "error"):
                for bg in ("bg", "wash", "soft"):
                    if fg == "error" and bg == "soft":
                        continue  # Error messages have their own plain surface.
                    a, b = sorted(
                        light((c if len(c) > 4 else "#" + "".join(2 * i for i in c[1:])))
                        for c in (palette[fg], palette[bg])
                    )
                    assert b / a >= 4.5, (site, fg, bg)
    src = ROOT / "src/photo_atlas/static"
    seen = []
    for file in [
        src / "atlas.ico",
        src / "atlas.png",
        ROOT / "Photo Atlas.app/Contents/Resources/Atlas.icns",
    ]:
        with Image.open(file) as im:
            # All three carry the same artwork: warm sunrise sky at the top, dark ridge at the bottom.
            rgb = im.convert("RGB")
            sky = rgb.getpixel((im.width // 2, im.height * 3 // 20))
            ridge = rgb.getpixel((im.width // 2, im.height * 17 // 20))
            assert sky[0] > sky[1] > sky[2] and sum(sky) > 550, (file, sky)
            assert sum(ridge) < 200, (file, ridge)
            seen.append(sky)
    assert max(abs(a - b) for x in seen for y in seen for a, b in zip(x, y)) < 24


def test_update_controls(session, monkeypatch):
    from playwright.sync_api import sync_playwright, expect
    from test_desktop import serve

    _, requests = mock_release(monkeypatch)
    with serve(session) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page()
            q = page.locator
            page.goto(url)
            q("#settings-open").click()
            q('[data-tab="health"]').click()
            expect(q("#check-update")).to_be_disabled()
            q("#allow-updates").check()
            expect(q("#check-update")).to_be_enabled()
            assert not requests
            q("#check-update").click()
            expect(q("#release-notes")).to_have_text(NOTES)
            expect(q("#release-notes img")).to_have_count(0)
            q("#download-update").click()
            expect(q("#update-result")).to_contain_text("SHA-256 verified")
            session.native.reveal.assert_called_once()
            q('[data-tab="storage"]').click()
            q("#local-only").check()
            q("#save-settings").click()
            expect(q("#notice")).to_contain_text("Settings saved")
            q("#settings-open").click()
            q('[data-tab="health"]').click()
            expect(q("#allow-updates")).to_be_disabled()
            expect(q("#check-update")).to_be_disabled()
            assert len(requests) == 3
        finally:
            browser.close()


def test_compass_art_and_native_sizes():
    import struct
    from photo_atlas import server

    assets = ROOT / "src/photo_atlas/static"
    for n in (32, 128, 1024):
        png = ROOT / f"art/atlas-{n}.png" if n < 1024 else assets / "atlas.png"
        with Image.open(png) as im:
            assert im.size == (n, n)
            assert im.convert("RGBA").getpixel((0, 0))[3] == 0
    for file, sizes in (("atlas.ico", {16, 20, 24, 32, 40, 48, 64, 128, 256}),
                        ("favicon.ico", {16, 32, 48})):
        with Image.open(assets / file) as im:
            assert im.ico.sizes() == {(n, n) for n in sizes}
            for n in sizes:
                im.ico.getimage((n, n)).load()
    data = (ROOT / "Photo Atlas.app/Contents/Resources/Atlas.icns").read_bytes()
    assert data[:4] == b"icns" and struct.unpack_from(">I", data, 4)[0] == len(data)
    frames, pos = {}, 8
    while pos < len(data):
        tag, size = struct.unpack_from(">4sI", data, pos)
        assert size > 8 and pos + size <= len(data)
        with Image.open(BytesIO(data[pos+8:pos+size])) as im:
            im.load()
            assert im.width == im.height
            frames[tag.decode()] = im.width
        pos += size
    assert frames == dict(icp4=16, icp5=32, icp6=64, ic07=128, ic08=256, ic09=512,
                          ic10=1024, ic11=32, ic12=64, ic13=256, ic14=512)
    for name in ("favicon.ico", "mark.svg"):
        mime, body = server.resource(None, None, name, False)
        assert mime.startswith("image/") and body == (assets / name).read_bytes()
