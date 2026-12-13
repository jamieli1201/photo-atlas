"""Entry point for the signed or unsigned desktop bundle only."""

import os
import sys
import tempfile
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from . import runtime


def main(args):
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf8"))
    root = Path(sys.prefix).resolve()
    runtime.app_dir = root.parents[2] if sys.platform == "darwin" else root.parent
    if not sys.flags.isolated or not Path(__file__).resolve().is_relative_to(root):
        raise RuntimeError("Expected the private Photo Atlas runtime.")
    from . import desktop

    if args in (["--self-test"], ["--smoke-test"]):
        for name in ("webview", "PIL", "pillow_heif", "exifread", "certifi", "pip"):
            if not Path(import_module(name).__file__).resolve().is_relative_to(root):
                raise RuntimeError("Missing bundled dependency " + name)
        if sys.platform == "darwin" and not find_spec("osxphotos"):
            raise RuntimeError("Missing Apple Photos reader.")
        if any(find_spec(name) for name in ("torch", "torchvision", "open_clip")):
            raise RuntimeError("The installer must not contain AI packages.")
        from .metadata import exiftool
        if not exiftool():
            raise RuntimeError("Missing bundled ExifTool.")
        if args == ["--self-test"]:
            return desktop.self_test()
        with tempfile.TemporaryDirectory() as folder:
            return desktop.launch(Path(folder), offline=True, explicit=True, smoke=True)
    runtime.enable_ai()
    return desktop.launch(offline="--offline" in args)


if __name__ == "__main__":
    main(sys.argv[1:])
