"""Build the native application, without reading the developer's Python packages or library."""

import os
from pathlib import Path
import platform
import plistlib
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"]["version"]
MAC = sys.platform == "darwin"
PYTHON = "3.12.16"
OUT = ROOT / "build" / "desktop"
APP = OUT / ("Photo Atlas.app" if MAC else "Photo Atlas")
EXE = APP / ("Contents/MacOS/PhotoAtlas" if MAC else "Photo Atlas.exe")


def run(*cmd):
    subprocess.run(list(map(str, cmd)), cwd=ROOT, check=True)


def launcher():
    cmd = [sys.executable, "-m", "ziglang", "cc", "-Os", "-s", "packaging/launcher.c", "-o", EXE]
    if MAC:
        run(*cmd, "-target", "aarch64-macos.12.0")
    else:
        # Compile the same multi-size ICO into the taskbar executable and installer.
        icon = Path("src/photo_atlas/static/atlas.ico")
        rc = OUT / "photo.rc"
        rc.write_text(f'1 ICON "{icon.as_posix()}"\n', encoding="utf8")
        run(
            *cmd,
            "-target",
            "x86_64-windows-gnu",
            "-municode",
            "-Wl,--subsystem,windows",
            rc,
            "-lshell32",
            "-luser32",
        )
        verify_pe(EXE)


def verify_pe(exe):
    data = exe.read_bytes()
    pe = struct.unpack_from("<I", data, 60)[0]
    if data[pe : pe + 6] != b"PE\0\0\x64\x86" or struct.unpack_from("<H", data, pe + 24 + 68)[0] != 2:
        raise ValueError("Expected a Windows x64 GUI executable.")


def build():
    if (sys.platform, platform.machine().lower()) not in {("darwin", "arm64"), ("win32", "amd64")}:
        raise SystemExit("Build on Apple Silicon or Windows x64.")
    if os.getenv("GITHUB_REF_TYPE") == "tag" and os.environ["GITHUB_REF_NAME"] != "v" + VERSION:
        raise SystemExit("The release tag must match pyproject.toml.")
    if OUT.exists() or OUT.is_symlink():
        raise SystemExit("Use a clean build/desktop directory.")
    OUT.mkdir(parents=True)
    runtime = APP
    if MAC:
        runtime = APP / "Contents/Resources/python"
        template = ROOT / "Photo Atlas.app/Contents"
        EXE.parent.mkdir(parents=True)
        (APP / "Contents/Resources").mkdir()
        shutil.copy2(template / "Resources/Atlas.icns", APP / "Contents/Resources")
        info = plistlib.loads((template / "Info.plist").read_bytes())
        info.update(CFBundleVersion=VERSION, CFBundleShortVersionString=VERSION)
        (APP / "Contents/Info.plist").write_bytes(plistlib.dumps(info))
    with tempfile.TemporaryDirectory() as temp:
        run("uv", "python", "install", PYTHON, "--no-bin", "--no-registry", "--install-dir", temp)
        (source,) = [
            p for p in Path(temp).glob("cpython-" + PYTHON + "-*") if p.is_dir() and not p.is_symlink()
        ]
        shutil.copytree(
            source,
            runtime,
            symlinks=True,
            ignore=shutil.ignore_patterns(
                "__pycache__", "*.pyc", "Scripts", "include", "libs", "pkgconfig", "share", "python"
            ),
        )
    interpreter = runtime / ("bin/python3.12" if MAC else "python.exe")
    site = runtime / ("lib/python3.12" if MAC else "Lib") / "site-packages"
    with tempfile.TemporaryDirectory() as deps:
        run(
            interpreter,
            "-I",
            "-B",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-compile",
            "--target",
            deps,
            ".[desktop]",
        )
        for child in Path(deps).iterdir():
            if child.name not in ("Scripts", "bin", "pip") and not child.name.startswith("pip-"):
                shutil.move(child, site / child.name)
    run(interpreter, "-I", "-B", "-m", "pip", "check")
    for p in site.glob("*.dist-info/direct_url.json"):
        p.unlink()
    # pip entry scripts contain build-machine paths. We always call python -m pip.
    if MAC:
        for p in interpreter.parent.iterdir():
            if p != interpreter:
                p.unlink()
    elif (runtime / "Scripts").exists():
        shutil.rmtree(runtime / "Scripts")
    for p in list(runtime.rglob("__pycache__")):
        shutil.rmtree(p)
    for p in runtime.rglob("*"):
        if p.is_symlink() and (not p.exists() or not p.resolve().is_relative_to(runtime)):
            raise ValueError(f"Non-portable link: {p.name}")
        if p.name.lower() in {"torch", "open_clip", "torchvision", "atlas.sqlite3"} or p.suffix in {
            ".safetensors",
            ".pmtiles",
        }:
            raise ValueError(f"Unexpected package content: {p.name}")
    from exiftool import install
    install(runtime / "exiftool")
    shutil.copy2(ROOT / "LICENSE", runtime / "Photo-Atlas-LICENSE.txt")
    launcher()
    run(interpreter, "-I", "-B", "-c", f"import photo_atlas; assert photo_atlas.__version__ == '{VERSION}'")
    run(EXE, "--self-test")
    print(f"Built {APP}")


if __name__ == "__main__":
    build()
