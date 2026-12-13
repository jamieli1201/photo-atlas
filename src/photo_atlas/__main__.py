"""Command line entry points for Photo Atlas."""
import argparse
import sqlite3
import sys
from pathlib import Path

from . import demo, library, metadata, publisher, server, model, gpx, packs


def run_index(root, cache, *, offline=False):
    from . import intelligence
    if not model.available():
        raise ValueError("Install local AI with " + model.INSTALL)
    done, total = intelligence.counts(root)
    if not total:
        raise ValueError("Import photos with previews first.")
    last = None

    def progress(phase, completed, count):
        nonlocal last
        percent = int(100 * completed / max(count, 1))
        if (phase, percent) == last:
            return
        if last and last[0] != phase:
            print(file=sys.stderr)
        last = (phase, percent)
        bar = "#" * (percent // 5)
        print(f"\r{phase} [{bar:<20}] {completed}/{count}  ", end="", file=sys.stderr, flush=True)

    try:
        print(f"{done} of {total} photos already embedded.")
        net = model.OpenCLIP(cache, progress, offline=offline)
        intelligence.index(root, net, progress)
        print(f"\nIndex complete on {net.device.upper()}.")
    except KeyboardInterrupt:
        print("\nPaused. Repeat this command to resume.", file=sys.stderr)
        raise SystemExit(130)
    except (ImportError, RuntimeError, OSError) as exc:
        raise ValueError(f"Indexing failed: {exc}. Run photo-atlas doctor.") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(prog="photo-atlas")
    parser.add_argument("--library", type=Path, default=Path.home() / ".photo-atlas",
                        help="location of the private library (default: ~/.photo-atlas)")
    commands = parser.add_subparsers(dest="command", required=True)
    packs.commands(commands)
    desktop = commands.add_parser("app", help="open Photo Atlas in a native window")
    desktop.add_argument("--self-test", action="store_true", help="test a temporary offline desktop library")
    desktop.add_argument("--offline", action="store_true", help="disable online maps and downloads")
    ingest = commands.add_parser("import", help="scan a folder recursively")
    ingest.add_argument("folder", type=Path)
    ingest.add_argument("--trip", help="group phone and camera folders under one trip name")
    ingest.add_argument("--auto", action="store_true", help="use desktop clock fixes and best-guess locations")
    ingest.add_argument("--gpx", nargs="+", type=Path, help="attach timed tracks after importing")
    ingest.add_argument("--offset", help="local UTC offset for GPX, e.g. --offset=-07:00")
    ingest.add_argument("--refresh", action="store_true", help="also re-read unchanged files")
    tracks = commands.add_parser("gpx", help="attach timed GPX tracks to an imported trip")
    tracks.add_argument("files", nargs="*", type=Path)
    tracks.add_argument("--trip", help="trip label (optional for a single trip)")
    tracks.add_argument("--offset", help="local UTC offset, e.g. --offset=-07:00")
    tracks.add_argument("--clear", action="store_true", help="forget all GPX data for this trip")
    commands.add_parser("doctor", help="check local readers, acceleration and model cache")
    commands.add_parser("index", help="download OpenCLIP once and build or resume the local index")
    commands.add_parser("analyze", help="summarize recorded location and time coverage")
    export = commands.add_parser("export", help="build a static gallery of marked photos")
    export.add_argument("--routes", action="store_true", help="include approximate paths between public photos")
    export.add_argument("out_folder", type=Path)
    export.add_argument("--config", type=Path, help="privacy TOML (default: library/publish.toml)")
    commands.add_parser("xmp", help="write confirmed photo locations to sidecars inside the library")
    for command, help_text in (("serve", "open your catalog"), ("demo", "create and open a separate demo")):
        viewer = commands.add_parser(command, help=help_text)
        viewer.add_argument("--offline", action="store_true", help="disable online basemaps")
        viewer.add_argument("--no-browser", action="store_true")
        viewer.add_argument("--port", type=int, default=0, help="default: choose an available port")
        if command == "demo":
            viewer.add_argument("--explorer", action="store_true", help="two seasons, tracks and photo ratings")
            viewer.add_argument("--ai", action="store_true", help="index an additional demo with matching signs")
            viewer.add_argument("--no-serve", action="store_true", help="generate and analyze only")

    args = parser.parse_args(argv)
    root = args.library.expanduser().resolve()
    sample = args.command == "demo"
    try:
        if args.command == "app":
            from .desktop import launch, self_test
            if args.self_test:
                return self_test()
            return launch(root, offline=args.offline, explicit=any(
                a == "--library" or a.startswith("--library=") for a in (sys.argv[1:] if argv is None else argv)))
        if args.command == "maps":
            return packs.run(root, args)
        if args.command == "doctor":
            print(model.doctor(root))
            print(f"Offline maps · {len(packs.installed(root))} installed")
            return
        if args.command == "index":
            run_index(root, root)
            library.check_import(root, None)
            return
        if sample:
            cache = root
            # Keep V5 sample files and decisions intact. They predate the aligned pair.
            name = "demo" + ("-explorer" if args.explorer else "") + ("-ai" if args.ai else "")
            root = root / (name + ("-offline-v6" if args.offline else ""))
            source = root / "sources"
            demo.generate(source, ai=args.ai, explorer=args.explorer)
            library.import_files(root / "library", library.scan(source, root / "library"),
                                 trip="Demo trip")
            if args.explorer:
                demo.explorer(root)
            root = root / "library"
            if args.offline:
                demo.offline(root)
            if args.ai:
                run_index(root, cache, offline=args.offline)
        elif args.command == "import":
            if args.offset and not args.gpx:
                parser.error("--offset requires --gpx.")
            folder = args.folder.expanduser().resolve()
            if not folder.is_dir() or folder.is_relative_to(root):
                parser.error("Choose an existing media folder outside the library.")
            print("Reader:", metadata.preferred_reader(), flush=True)
            trip = args.trip.strip() if args.trip is not None else None
            if trip is not None and not 1 <= len(trip) <= 100:
                parser.error("Use a trip name of 1–100 characters.")
            counts = library.import_files(root, library.scan(folder, root), args.refresh,
                                          folder=folder, trip=trip)
            print(", ".join(f"{count} {label}" for label, count in counts.items()) or "No supported media.")
            if args.auto:
                library.check_import(root, [trip] if trip else [], folder=None if trip else folder)
            if args.gpx:
                print(gpx.ingest(root, args.gpx, trip or folder.name, args.offset))
        elif args.command == "gpx":
            print(gpx.ingest(root, args.files, args.trip, args.offset, clear=args.clear))
        elif args.command == "export":
            print(publisher.export(root, args.out_folder, args.config, routes=args.routes))
            return
        elif args.command == "xmp":
            print(library.write_sidecars(root))
            return
        print(library.analyze(root))
        if args.command == "serve" or (sample and not args.no_serve):
            if not 0 <= args.port <= 65535:
                parser.error("Port must be between 0 and 65535.")
            server.serve(root, sample, args.port, not args.no_browser, offline=args.offline)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
