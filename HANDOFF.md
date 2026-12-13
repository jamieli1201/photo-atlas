## 1. Release

Photo Atlas 8.2.0 extends the supplied 8.1.0 code. Desktop now works on one trip by default, with explicit file saves, one Undo, optional trip memory, exact map links and opt-in satellite imagery.

## 2. File tree

- `src/photo_atlas/` retains the CLI, recovery, AI, maps, desktop host, server and publisher. New `sessions.py`, `saving.py` and `writer.py` manage lifetime, file transactions and ExifTool.
- `static/` adds `save.js` and `satellite.js`. The gallery under `public/` and vendored maps are unchanged.
- `packaging/exiftool.py` supplies both installer builds and CI. Tests add `test_saving.py` and `test_save_ui.py`. Root launchers, workflows, project metadata, privacy example and MIT license remain.

## 3. Test and demo

Use Python 3.12 in a fresh environment. Install ExifTool as in README, then run at the repository root.

```sh
python -m pip install -e ".[test,desktop]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline --no-serve
photo-atlas app
```

Expect 152 tests with prerequisites. Self-test checks 34 items, +03:00:06, one GPS-free website JPEG and a staged JPEG write. Try the sample for the website flow. For disk saves, generate a disposable trip with `python tests/fixtures/natural_trip.py OUT 7`. Choose OUT, import, check pins and save a copy. Compare contents, then undo. Test in-place only on disposable duplicates. Verify a real Sony pair, HEIC and MOV on both platforms before release.

## 4. Dependencies

Pillow 12.2–13, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, pywebview 6.2.1, macOS osxphotos 0.78.3, certifi ≥2024.7, vendored MapLibre 6.17.0. ExifTool 13.65 distributions use pinned SHA-512, system Perl on Mac and bundled Perl on Windows. Test-only imageio-ffmpeg 0.6.0 makes movies. Other test and optional AI ranges remain in pyproject.toml.

## 5. Decisions

- Temporary work lives under application support in `.trip-cache`. Launch removes expired work after 30 idle days. Saving files clears the trip. Website output is independent, so make it first.
- Switching memory keeps the two modes separate. Earlier collections reopen only after opt-in or explicit CLI selection. Only the last selected folders are write targets. Apple Photos supplies references.
- Each distinct source root gets a sibling copy. Existing destinations and linked items are refused. Only located files qualify. Estimates carry horizontal accuracy.
- A one-use plan binds the count, choices and review. Originals need confirmation. Staging checks tags, payload hashes and unchanged fields. Every destination is rechecked after atomic replacement.
- `.last-save` holds a local change log and one in-place backup until Undo or another changing save. Copy Undo relies on unchanged originals and retains the copied folder. Later edits stop restoration.
- [Google search URLs](https://developers.google.com/maps/documentation/urls/get-started) prioritize the pin. Apple uses ll, q and t=k. MapTiler requires a user key, linked credit and a logo. Direct online requests only. See [terms](https://www.maptiler.com/terms/cloud/) and [attribution](https://docs.maptiler.com/guides/map-design/attribution/add-attribution/). The optional key is a local settings file outside the trip cache, cleared in Settings.

## 6. Limitations and outstanding checks

141 passed on Mac. Chromium failed at launch in 11 Playwright tests with a macOS bootstrap permission error. Self-test, JavaScript checks, workflow lint, mocked imagery and in-app browser flows passed. GitHub runners, installers, real native drops, camera-native RAW files and live keyed imagery remain unverified. ARW fixtures use a synthetic Sony TIFF layout. Container sizes can change when tags are added. ExifTool warnings stop a save.

In one early browser run three synthetic targets were missing at Undo. All backups were intact and restored byte-for-byte. Cause unresolved. Five repeat runs did not reproduce it. Final code adds destination verification, rollback and missing-original recovery tests. The repeated browser run restored all 23 files exactly. Treat in-place editing as pending real-device validation. Keep independent backups.

## 7. Website

In Save choose Add photos to my website map, pick favorites, set the home circle, check rounded pins and save the website folder. Replace the whole site subfolder. CLI equivalent after marking photos is `photo-atlas --library PATH export exports/photo-atlas`. Check photos.json and JPEG metadata. Never publish working data, the key or the recovery folder.

Also, I built Photo Atlas to figure out where I took my camera shots using the photos on my phone.

## 8. Suggested commit

`Add single-trip review, verified metadata saves with Undo and optional satellite checks in 8.2.0`
