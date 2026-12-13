## 1. Release

Photo Atlas 8.3.0, first round. Desktop imports now estimate locations across one trip and fix supported camera clocks automatically. This covers sections 1, 2 and 5. The one-screen flow, visual redesign and compass icon stay for the next round.

## 2. File tree

- `src/photo_atlas/` contains recovery, GPX, storage, desktop, CLI and website generation. `static/` contains the existing viewer and Save controls.
- `tests/test_best_guesses.py` covers automatic trips, desktop clicks and actual tag reads. `tests/test_guide.py` also scores the three Yosemite days against generated answers.
- `packaging/`, launchers, `.github/workflows/`, vendored maps, gallery assets and license remain in place.

## 3. Test and demo

Use Python 3.12 and ExifTool as in README. From the repository root run these commands in a fresh environment.

```sh
python -m pip install -e ".[test,desktop]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline --no-serve
python tests/fixtures/natural_trip.py OUT 7
photo-atlas app
```

Expect 169 tests with prerequisites. Self-test checks 34 sample items, +03:00:06, a website JPEG without GPS and a staged write. Drop OUT, click Import → Save → Save a copy with locations. Expect 76 Sony shots placed, four sunrise shots unchanged. Try Undo last save. For the same behavior from the CLI, use `photo-atlas import OUT --trip Yosemite --auto`.

## 4. Dependencies

No additions. Pillow 12.2–13, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, ExifTool 13.65, pywebview 6.2.1, macOS osxphotos 0.78.3, certifi ≥2024.7 and vendored MapLibre 6.17.0. Test-only imageio-ffmpeg 0.6.0. Other ranges are in pyproject.toml.

## 5. Decisions

- Desktop marks trips for automatic placement in SQLite. Older trips and manual CLI imports keep their previous behavior. Explicit splits isolate unrelated journeys.
- Recorded GPS and hand-set pins win. Continuous GPX takes priority, with scattered samples retained as observations. A reachable distinctive match can refine a weak guess.
- [ExifTool’s time interpolation](https://github.com/exiftool/exiftool/blob/master/html/geotag.html) informed the straight-line fallback. Use the short longitude arc with no gap limit. Hold endpoints for 5,400 seconds inclusive. Never chain guesses.
- The existing 50 m/s speed check leaves room above [ordinary road speeds](https://www.txdot.gov/safety/driving-laws/speed-limits/limits.html). A fast leg increases uncertainty. Skip an isolated GPS excursion only with two implausibly fast legs within five minutes each, a credible shortcut and a detour over 500 m and four times the direct distance. Allow 50 m for [GPS noise](https://www.gps.gov/gps-accuracy).
- Three phone times within 75 m across at least five minutes plus continued shooting can extend a stop into the nearest quarter of a gap, up to 20 minutes, if the remaining distance is feasible. These are heuristics.
- Apply uncontested burst, session and corroborated visual fixes. On two-stop outings require both stops, closely agreeing burst differences within five seconds or sustained overlaps of at least 75% near the same zone. Reject competing schedules. Manual corrections and Undo survive reimport. A lone pair never forces a shift.
- Include all guesses by default. The narrower Save option remains. Website pins require explicit picks. Both the time estimate and any visual refinement are checked against home circles.

## 6. Limits and verification

All 169 tests and the desktop self-test passed on Linux with Python 3.12, ExifTool 13.65 and headless Chromium 143. Native UI and AI were simulated. A separate full copy changed only the 76 expected files. GPS accuracy and time tags read back correctly. Undo restored all 108 files byte-for-byte. The Yosemite seeds 7, 11 and 23 placed 229 daytime shots and left 12 next-day shots unplaced. Median errors were 18, 24 and 29 m. The worst was 211 m. These synthetic results do not predict real accuracy. Wall times without a reliable correction can be wrong, especially through time-zone changes. Missing dates need manual placement unless a photo matches.

GitHub-hosted runners, native macOS and Windows installers, real camera files and live satellite imagery remain unverified. The prior handoff reported an unreproduced in-place Undo incident with synthetic files. Keep independent backups and validate on disposable copies before editing originals.

## 7. Website

Before saving files, choose Add photos to my website map, pick photos, set the home circle, check the preview, then save the website folder. For marked CLI photos run `photo-atlas --library PATH export exports/photo-atlas`. Replace the whole gallery folder. Keep working data, keys and backups off the site.

Also, I built Photo Atlas to figure out where I took my camera shots using the photos on my phone.

## 8. Suggested commit

`Estimate locations across continuous trips and apply supported camera clock fixes in 8.3.0`
