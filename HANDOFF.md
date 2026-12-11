## 1. V1 Atlas

Read-only folder import, SQLite metadata and previews, a local map linked to a chronological filmstrip, and an isolated synthetic demo.

## 2. File tree

- `pyproject.toml`, `README.md`, `HANDOFF.md`, `LICENSE`, `.gitignore`
- `src/photo_atlas/` — `__init__.py`, `__main__.py`, `library.py`, `metadata.py`, `video.py`, `demo.py`, `server.py`
- `src/photo_atlas/static/` — `index.html`, `style.css`, `app.js`
- `tests/` — `test_atlas.py`, `test_viewer.py`
- `.github/workflows/test.yml`

## 3. Install, test and demo

In the repo with the README virtual environment active, run

```sh
python -m pip install -e ".[test]"
python -m playwright install chromium
python -m pytest -q
photo-atlas demo
```

Expect 12 passes with ExifTool or 11 passes and one skip without it. The demo opens 23 dated shots from two cameras, 10 with GPS and 13 without. Check a cluster, clear location, select a different phone shot, then filter to Demo Camera. The map should have zero pins. Reset and reload. Stop with Ctrl+C.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x. The datasette-maplibre 0.1a0 wheel supplies local MapLibre GL JS 6.17.0 assets. Optional ExifTool CLI on PATH. Tests use pytest 8.4–9.x and Playwright 1.52–1.x with Chromium.

## 5. Decisions

- Store preview bytes with each SQLite row for atomic updates.
- Key by resolved path and skip unchanged size, mtime and reader. Use `import --refresh` to rebuild.
- Serve only the viewer, catalog and previews on a random loopback URL to keep originals private.
- Fetch OpenFreeMap Liberty for map context. Use a coordinate plot when unavailable.
- Analyze reports coverage. Recovery, sidecar writing and public export are outside V1.

## 6. Limits and verification

The camera’s +03:00:06 error is intentional. Python video parsing covers common atoms only. Sony support uses EXIF and embedded JPEGs. The ARW test uses a TIFF fixture with an embedded JPEG.

Local checks passed for editable packaging, demo, nine unittest cases and simulated control changes at two widths. Package downloads and socket binding were blocked. Pytest, ExifRead, HEIC, real ExifTool, live browser rendering, map tiles, physical Sony files and cross-platform CI remain unverified. The workflow installs dependencies and runs live Chromium with a stubbed map style on all three OSes.

## 7. Suggested commit

`Build Photo Atlas V1 with a read-only catalog, local map and synthetic demo`
