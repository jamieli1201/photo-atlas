"""Setuptools build hook for source snapshots missing the pinned MapLibre distribution."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
from urllib.error import URLError
from urllib.request import urlopen
import warnings

from setuptools import setup
from setuptools.command.build_py import build_py

VERSION = "6.17.0"
REGISTRY = "https://registry.npmjs.org/maplibre-gl"
DEST = Path(__file__).resolve().parent / "src" / "photo_atlas" / "static" / "vendor"
FILES = ("maplibre-gl.mjs", "maplibre-gl-worker.mjs", "maplibre-gl.css")
LICENSE = "LICENSE.txt"


def unpack(payload, integrity, dest):
    actual = "sha512-" + base64.b64encode(hashlib.sha512(payload).digest()).decode()
    if actual != integrity:
        raise ValueError("MapLibre package integrity mismatch")
    with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as tar:
        def read(name):
            entry = tar.getmember("package/" + name)
            if not entry.isfile() or entry.size > 20_000_000:
                raise ValueError("Unexpected MapLibre file")
            return tar.extractfile(entry).read()

        info = json.loads(read("package.json"))
        if info["name"] != "maplibre-gl" or info["version"] != VERSION or info["license"] != "BSD-3-Clause":
            raise ValueError("Unexpected MapLibre version or license")
        files = {name: read("dist/" + name) for name in FILES}
        license_name = next(name for name in ("LICENSE.txt", "LICENSE", "LICENSE.md")
                            if "package/" + name in tar.getnames())
        files[LICENSE] = read(license_name)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest) as stage:
        for name, content in files.items():
            (Path(stage) / name).write_bytes(content)
        for name in files:
            os.replace(Path(stage) / name, dest / name)


def vendor(dest=DEST):
    if all((dest / name).is_file() for name in (*FILES, LICENSE)):
        return
    with urlopen(f"{REGISTRY}/{VERSION}", timeout=30) as response:
        integrity = json.load(response)["dist"]["integrity"]
    with urlopen(f"{REGISTRY}/-/maplibre-gl-{VERSION}.tgz", timeout=90) as response:
        unpack(response.read(), integrity, dest)


class BuildWithMap(build_py):
    def run(self):
        try:
            vendor()
        except (URLError, TimeoutError) as exc:
            warnings.warn(f"MapLibre download unavailable, using the coordinate grid: {exc}")
        super().run()


if __name__ == "__main__":
    setup(cmdclass={"build_py": BuildWithMap})
