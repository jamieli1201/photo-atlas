"""Relocatable app paths and the optional, separately installed AI runtime."""

import importlib
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

from .jobs import progress

# Set only by the native launcher. Source installations keep using their venv.
app_dir = None


def support():
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path.home() / ".local" / "share"
    return base / "Photo Atlas"


def check_library(path):
    path = path.resolve()
    if app_dir and (path.is_relative_to(app_dir) or app_dir.is_relative_to(path)):
        raise ValueError("Choose a private library outside the Photo Atlas installation.")
    return path


def ai_folder():
    key = f"{sys.implementation.cache_tag}-{platform.machine().lower()}-clip-3.3.0-torch-2.10"
    return support() / "AI" / key


def enable_ai():
    folder = ai_folder()
    if not folder.is_symlink() and (folder / ".ready").is_file() and str(folder) not in sys.path:
        # Keep the bundled desktop packages ahead of optional dependencies.
        sys.path.append(str(folder))
        importlib.invalidate_caches()


def python():
    if not app_dir:
        return Path(sys.executable)
    return Path(sys.prefix) / ("python.exe" if sys.platform == "win32" else "bin/python3.12")


def execute(args, message):
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(
            [str(python()), "-I", "-B", *args],
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            while process.poll() is None:
                progress()
                try:
                    process.wait(0.3)
                except subprocess.TimeoutExpired:
                    pass
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
        if process.returncode:
            raise ValueError(message)


def install(commands):
    """Install wheels to a private staging folder. Activate only after a real import."""
    dest = ai_folder()
    if dest.is_symlink() or dest.parent.is_symlink():
        raise ValueError("Choose an AI folder without symbolic links.")
    if (dest / ".ready").is_file():
        enable_ai()
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        stage = Path(work) / "packages"
        # Pass both wheels directly to the resolver to preserve the selected CUDA build.
        torch, packages = commands
        wheels = Path(work) / "wheels"
        failure = "Could not install AI. Check disk space and internet, then retry."
        pip = ["-m", "pip", "--isolated", "--disable-pip-version-check"]
        progress("Downloading the AI runtime", 0, 3)
        execute([*pip, "download", "--no-deps", "--only-binary=:all:", "-d", str(wheels), *torch], failure)
        torch_files = [str(p) for p in wheels.glob("*.whl")]
        if len(torch_files) != 2:
            raise ValueError(failure)
        progress("Installing photo search", 1, 3)
        execute(
            [
                *pip,
                "install",
                "--target",
                str(stage),
                "--no-compile",
                "--only-binary=:all:",
                *torch_files,
                *packages,
            ],
            failure,
        )
        progress("Checking the new runtime", 2, 3)
        execute(
            [
                "-c",
                "import sys;sys.path.append(sys.argv[1]);import torch,torchvision,open_clip,"
                "cv2,safetensors;cv2.SIFT_create()",
                str(stage),
            ],
            "The downloaded AI runtime could not start. Check your graphics drivers and retry.",
        )
        progress()
        (stage / ".ready").write_text("1", encoding="ascii")
        stage.rename(dest)
    enable_ai()
