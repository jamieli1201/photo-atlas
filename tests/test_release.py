import plistlib
import tomllib
from io import BytesIO
from pathlib import Path

from PIL import Image

from photo_atlas import __version__

ROOT = Path(__file__).resolve().parents[1]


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
        mime, body = server.resource(name)
        assert mime.startswith("image/") and body == (assets / name).read_bytes()
