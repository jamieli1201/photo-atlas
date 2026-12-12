## 1. Release

V2 Recovery extends V1 with trip-scoped clock proposals and approvals, timestamp evidence, GPS interpolation, confidence and radius, manual review, undo and explicit XMP output. Datasette was removed.

## 2. Tree

- `pyproject.toml`, `setup.py`, `README.md`, `HANDOFF.md`, `.gitignore`, `LICENSE`
- `src/photo_atlas/` — `__init__.py`, `__main__.py`, `demo.py`, `metadata.py`, `video.py`, `library.py`, `recovery.py`, `server.py`
- `src/photo_atlas/static/` — `index.html`, `app.js`, `style.css`, `vendor/`
- `tests/` — `test_atlas.py`, `test_recovery.py`, `test_viewer.py`
- `.github/workflows/test.yml`

## 3. Install, test, demo

From the repo with the README virtual environment active

```sh
python -m pip install -e ".[test]"
python -c "import setup; setup.vendor()"
python -m playwright install chromium
python -m pytest -q
photo-atlas demo
```

The build environment blocked the npm archive. This ZIP contains the vendoring code and directory. The install step populates it, and the second command verifies presence or retries. Before publishing, commit both .mjs files, the CSS and LICENSE.txt in `src/photo_atlas/static/vendor/`.

Expect 23 passes with ExifTool or 22 and one skip without it. On a fresh demo, check 23 items, 10 mapped. Approve +03:00:06 from five matches. Expect 20 mapped, 10 High, 3 Unknown and 13 needing review. Confirm one and reload. Remove approval to check that the confirmation persists.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x. MapLibre GL JS 6.17.0 (BSD-3-Clause), optional ExifTool CLI, pytest 8.4–9.x and Playwright 1.52–1.x.

## 5. Decisions

- Add tables to existing SQLite libraries so original metadata stays intact.
- Use named imports to join devices or split pre-V2 catalogs.
- Compare burst starts across at least ten minutes. Reject competing offsets.
- Search ±90 seconds around quarter-hour changes. Fit gradual drift only on long, consistent sequences.
- Calculate estimates on read so clock removal immediately takes effect. Manual fixes have priority.
- Match by model because V1 omitted serials. Reject stale writes using catalog revisions.

## 6. Limits and checks

Heuristic radii, no extrapolation, no visual matching. Tested the synthetic trip within 2 m, original hashes, migration, HTTP in memory, mock UI controls against SQLite and vendoring with a synthetic archive. 20 unittest cases passed. Package fetching and local sockets were blocked. Live npm assets, ExifRead, HEIC, real ExifTool, pytest, real-browser rendering and three-platform CI remain unverified.

## 7. Suggested commit

`Add trip-level clock review and GPS recovery, replace Datasette with local MapLibre assets`
