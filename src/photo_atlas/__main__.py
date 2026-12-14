import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from . import demo, desktop, saving, __version__


def main():
    parser = argparse.ArgumentParser(description="Save a GPS-tagged copy in Downloads.")
    parser.add_argument("command", choices=("app", "demo", "export"), nargs="?", default="app")
    parser.add_argument("folder", nargs="?", type=Path)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    if args.self_test:
        desktop.self_test()
    elif args.command == "demo":
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Sample trip"
            demo.generate(folder)
            desktop.launch(sample=folder)
    elif args.command == "export":
        if not args.folder:
            parser.error("Choose a photo folder.")
        result = saving.export(saving.scan(args.folder))
        print(result.path)
        if result.missing:
            print(result.missing, "copied without locations")
        if result.skipped:
            print(result.skipped, "items could not be copied")
    else:
        desktop.launch()


if __name__ == "__main__":
    main()
