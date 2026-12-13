"""Fetch the pinned upstream distributions at build time. No npm at build or runtime."""
import base64
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
from urllib.request import urlopen

VERSION = "13.65"
SHA512 = {
    "pl": "EtW2o8ZoysjzHdk/Ag9d1zmuUuHD7YOjB+s30VUpq8PXdCuMZ7iKUJN5eqhOETfUhu3naIhbsvdeT58CTz0LdQ==",
    "exe": "IrqZg5Du0v+VO/1UIfHp0FEBfM6KsPrkPdnjL0+pTEsBUXXI8ahKDkUtfFCQev91b5et/syeKSpqL8O0mfa9rA==",
}


def install(dest):
    kind = "exe" if sys.platform == "win32" else "pl"
    name = "exiftool-vendored." + kind
    with urlopen(f"https://registry.npmjs.org/{name}/-/{name}-{VERSION}.0.tgz", timeout=90) as response:
        data = response.read()
    if hashlib.sha512(data).digest() != base64.b64decode(SHA512[kind]):
        raise ValueError("ExifTool distribution checksum mismatch")
    dest.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            if not member.isfile():
                continue
            p = PurePosixPath(member.name)
            if p.parts[:2] == ("package", "bin"):
                target = dest.joinpath(*p.parts[2:])
            elif member.name == "package/LICENSE":
                target = dest / "Distribution-LICENSE"
            else:
                continue
            if not target.resolve().is_relative_to(dest.resolve()):
                raise ValueError("Unsafe distribution path")
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
    exe = dest / ("exiftool.exe" if kind == "exe" else "exiftool")
    if kind == "pl":
        exe.write_bytes(b"#!/usr/bin/perl\n" + exe.read_bytes().split(b"\n", 1)[1])
        exe.chmod(0o755)
    if subprocess.check_output([str(exe), "-config", "", "-ver"], text=True).strip() != VERSION:
        raise ValueError("Unexpected ExifTool version")


if __name__ == "__main__":
    path = Path(os.environ["RUNNER_TEMP"]) / "atlas-exiftool"
    install(path)
    with open(os.environ["GITHUB_PATH"], "a", encoding="utf8") as output:
        print(path, file=output)
