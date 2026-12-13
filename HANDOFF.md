## 1. Release

Photo Atlas 8.3.0 completes the desktop flow, protects against an unknown camera clock and replaces the compass artwork. The version and release workflows stay unchanged.

## 2. File tree

- `src/photo_atlas/` contains the CLI, desktop host, recovery, saving and publishing. `static/` serves the local viewer. `public/` holds the website templates.
- `art/` contains the 1024-unit master and simplified SVG sources plus two PNG previews. `static/` holds the master PNG, Windows icon, favicon and single-color mark. The Mac icon is in `Photo Atlas.app/Contents/Resources/`.
- `tests/` includes the synthetic Yosemite generator, accuracy, file safety, UI and asset checks. `packaging/` and `.github/workflows/` build and test releases.

## 3. Test and demo

Use Python 3.12 in a fresh environment and ExifTool from README or `python packaging/exiftool.py`. Run from the repo root.

```sh
python -m pip install -e ".[test,desktop]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline --no-serve
python tests/fixtures/natural_trip.py OUT 2026
photo-atlas app
```

Expect 179 tests with prerequisites. Self-test should report 34 items, +03:00:06 and a website JPEG without GPS. Drop OUT. Expect 101 photos placed including 19 phone photos, a three-hour correction and four unplaced. Click **Export a copy with locations**. Only 82 Sony files in the sibling folder should change. Try Undo last save.

## 4. Dependencies

No new runtime dependencies. Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, ExifTool 13.65, pywebview 6.2.1, macOS osxphotos 0.78.3, certifi ≥2024.7 and bundled MapLibre 6.17.0. Optional AI and test ranges are in pyproject.toml.

## 5. Decisions

- A drop keeps all dates together. Use Choose folders for Apple Photos, splitting dates or copying from a card.
- If existing detectors fail, compare stop centers separately per phone in 30-minute steps from −12 h to +14 h. Weight overlap by timing agreement and count each stop once.
- Require three stops lasting at least two minutes each, centers within five minutes, median difference at most two minutes, an hour of coverage and score ≥2. Reject any rival scoring ≥80%. Keep the winning zone approximate.
- Until a clock is resolved, automatic trips withhold time, track and visual guesses. Skip and Undo survive reloads. Recorded GPS and hand-set pins stay. Confirming a correct clock saves zero.
- Quick export uses all estimates and corrected times by default. Save options can narrow this. Updating originals always requires a separate confirmation.
- Both installers reuse their existing asset paths. Through 40 px the compass uses a heavier needle and four ticks.

![Compass master at 1024 px](src/photo_atlas/static/atlas.png)

![Compass at 128 px](art/atlas-128.png) ![Compass at 32 px](art/atlas-32.png)

## 6. Limits and verification

On Apple Silicon, 164 tests passed. All 15 Playwright tests stopped at Chromium launch when macOS denied its Mach port registration. Run the full suite on GitHub before tagging. The self-test, offline demo, JavaScript checks and workflow lint passed. Native installers, Windows and Linux runners, real camera media, AI hardware and live imagery remain unverified.

In a live browser with a simulated native drop, seed 2026 needed one export click. ExifTool read back 82 corrected copies with 23.5 m median error and 235.3 m maximum. All 107 source files retained their hashes. A separate test forces detection to fail and checks the selected pair against the answer key. Real routes can differ substantially. Back up originals before editing in place. The earlier handoff noted an unreproduced Undo incident.

The attached ZIP could not be read directly. The local first-half ZIP matched its size and the SHA-256 recorded for the original release. Compare with main before merging.

## 7. Website

Before saving photos, choose **Add to my website map**, pick shots, set a home circle, preview and save the website folder. For existing CLI picks run `photo-atlas --library PATH export exports/photo-atlas`. Replace the entire gallery folder, including the mark and favicon.

Also, I built Photo Atlas to figure out where I took my camera shots using photos from my phone.

## 8. Suggested commit

`Guard uncertain camera clocks and add one-click trip export and compass artwork in 8.3.0`
