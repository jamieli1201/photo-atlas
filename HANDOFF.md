## 1. Release

V5 Explorer extends reviewed V4 with GPX recovery, stop and activity detection, playback, location profiles, ratings, visit comparisons and optional public routes. The V4 vendor files are unchanged.

## 2. File tree

- Root includes `pyproject.toml`, `setup.py`, `publish.example.toml`, README, HANDOFF, LICENSE, .gitignore and `.github/workflows/test.yml`.
- `src/photo_atlas/` keeps the V4 modules and adds `gpx.py` and `explorer.py`.
- `static/` adds `explorer.js`. Both viewers use `map.js` and `vendor/`. Public templates live in `public/`.
- `tests/` adds `test_explorer.py` and expands `test_viewer.py`.

## 3. Install, test and demo

From the repo in an activated Python 3.12 environment

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q
photo-atlas doctor
photo-atlas demo --explorer
```

Expect 60 passes with ExifTool or 59 and one skip without. Tests need no model. A fresh demo starts with 21 of 34 mapped and two tracks. Approve +03:00:06 for 31 mapped, ten GPX estimates and three Unknown. Try 70 mm and Repeat visits for eight shots. Scrub to Return-11, compare visits and check the overnight gap. Ctrl+C stops the viewer. Standard demo retains 23 items. For AI follow README and run `photo-atlas demo --explorer --ai` separately.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, optional ExifTool (tested 13.68). MapLibre GL JS 6.17.0, OpenFreeMap, Public Sans. AI uses Torch 2.10 and torchvision 0.25 in SETUP, open-clip-torch 3.3.0, NumPy 1.26–2.x, OpenCV headless 4.10–4.x, safetensors 0.5–0.x and certifi 2024.7+. Tests use pytest 8.4–9.x and Playwright 1.52–1.x.

## 5. Decisions

- New SQLite tables preserve old catalogs and keep ratings and tracks private.
- GPX uses explicit local offsets or one consistent GPS-photo offset to avoid host-zone errors.
- Timed GPX outranks visual and time estimates. Verified pins win. Conflicting tracks abstain.
- Five-minute sampling gaps, segment boundaries and speeds above 50 m/s break track continuity.
- A five-minute stay within 75 m counts as a stop. Overnight gaps suggest stays without adding missing hours.
- Places use a 100 m reference radius to avoid merging trails. Filters rank matching shots.
- Public routes require two exported locations in one trip. Keep only matching GPX runs in that time window, or estimate between public shots for trips without tracks.
- Reject unsafe edges before and after snapping. Check simplification shortcuts too. No raw times, names, ratings or tracks ship.

## 6. Limits and checks

57 non-browser tests passed. macOS blocked three standalone Chromium launches. Tested desktop and phone layouts, filters, playback, both comparisons, reload, public routes and real CPU search in the in-app browser. Windows, GPU and CI remain unverified. Speed cannot distinguish every activity. Clusters and dwell times are estimates. GPX needs timed UTF-8 tracks under 64 MB per file. Split recordings at offset changes. Conservative clipping may leave breaks.

## 7. Regenerate the public site

Set zones in `~/.photo-atlas/publish.toml` and mark photos public. Add `--routes` only after reviewing the trip.

```sh
photo-atlas export exports/photo-atlas
python -m http.server 8000 --directory exports --bind 127.0.0.1
```

Check http://127.0.0.1:8000/photo-atlas/ and replace the entire published folder. Keep the library private.

Also: I built Photo Atlas to see where I took my photos and how I shot the same place on different trips.

## 8. Suggested commit

`Add GPX recovery, journey playback, place profiles and opt-in rounded routes`

## V6 plan

1. Serve user-selected PMTiles through local byte-range requests with bundled styles, fonts and sprites. Test disconnected startup and assert exports never contain map packs or local URLs.
2. Reuse optional SIFT and RANSAC to align preview copies. Reject low coverage or large distortion, show overlap and offer the original slider. Test known transforms, parallax and unrelated frames.
