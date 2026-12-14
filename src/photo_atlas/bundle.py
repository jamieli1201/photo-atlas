"""Native installer entry point."""
import os
import sys
from importlib import import_module
from pathlib import Path


def main(args):
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf8"))
    root = Path(sys.prefix).resolve()
    if not sys.flags.isolated or not Path(__file__).resolve().is_relative_to(root):
        raise RuntimeError("Expected the private Photo Atlas runtime.")
    from . import desktop, metadata

    metadata.BUNDLED = True
    if args in (["--self-test"], ["--smoke-test"]):
        for name in ("webview", "PIL", "pillow_heif", "exifread"):
            if not Path(import_module(name).__file__).resolve().is_relative_to(root):
                raise RuntimeError("Missing bundled dependency " + name)
        if not metadata.exiftool():
            raise RuntimeError("Missing bundled ExifTool.")
        if args == ["--self-test"]:
            return desktop.self_test()
    return desktop.launch(smoke=args == ["--smoke-test"])


if __name__ == "__main__":
    main(sys.argv[1:])
