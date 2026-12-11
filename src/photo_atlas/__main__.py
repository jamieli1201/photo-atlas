"""Command line entry points for Photo Atlas."""
import argparse
import sqlite3
from pathlib import Path

from . import demo, library, metadata, server


def main(argv=None):
    parser = argparse.ArgumentParser(prog="photo-atlas")
    parser.add_argument("--library", type=Path, default=Path.home() / ".photo-atlas",
                        help="location of the private library (default: ~/.photo-atlas)")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("import", help="scan a folder recursively")
    ingest.add_argument("folder", type=Path)
    ingest.add_argument("--refresh", action="store_true", help="also re-read unchanged files")
    commands.add_parser("analyze", help="summarize recorded location and time coverage")
    for command, help_text in (("serve", "open your catalog"), ("demo", "create and open a separate demo")):
        viewer = commands.add_parser(command, help=help_text)
        viewer.add_argument("--no-browser", action="store_true")
        viewer.add_argument("--port", type=int, default=0, help="default: choose an available port")
        if command == "demo":
            viewer.add_argument("--no-serve", action="store_true", help="generate and analyze only")

    args = parser.parse_args(argv)
    root = args.library.expanduser().resolve()
    sample = args.command == "demo"
    try:
        if sample:
            root = root / "demo"
            source = root / "sources"
            demo.generate(source)
            library.import_files(root / "library", library.scan(source, root / "library"))
            root = root / "library"
        elif args.command == "import":
            folder = args.folder.expanduser().resolve()
            if not folder.is_dir() or folder.is_relative_to(root):
                parser.error("Choose an existing media folder outside the library.")
            print("Reader:", metadata.preferred_reader(), flush=True)
            counts = library.import_files(root, library.scan(folder, root), args.refresh)
            print(", ".join(f"{count} {label}" for label, count in counts.items()) or "No supported media.")
        print(library.analyze(root))
        if args.command == "serve" or (sample and not args.no_serve):
            if not 0 <= args.port <= 65535:
                parser.error("Port must be between 0 and 65535.")
            server.serve(root, sample, args.port, not args.no_browser)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
