"""Temporary CI diagnostic: surface the catalog error on Windows as an annotation."""
import tempfile, traceback
from pathlib import Path
from photo_atlas import demo, library, server
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    demo.generate(root / "source")
    library.import_files(root / "db", library.scan(root / "source", root / "db"))
    try:
        mime, data = server.resource(root / "db", server.map_assets(), "catalog", True)
        print(f"::warning title=catalog ok::{len(data)} bytes, starts {data[:200]!r}")
    except Exception:
        tb = traceback.format_exc().replace("\n", "%0A")
        print(f"::error title=catalog failed::{tb}")
