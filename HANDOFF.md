## 1. Release

Photo Atlas 8.1.0, Parts 1B and 2. Extends the reviewed Part 1 ZIP with more reliable clock matching and the desktop Add photos → Check → Share workflow.

## 2. File tree

- `src/photo_atlas/` contains recovery, database, imports, desktop host and server. `static/guide.js` connects the new screens to the existing viewer. `public/` holds the gallery.
- `tests/` includes `test_guide.py`, updated desktop and pairing tests, and `fixtures/natural_trip.py` with an optional seed.
- Root includes launchers, project metadata, privacy example, README and MIT license. Packaging, vendored maps and both GitHub workflows are unchanged.

## 3. Test and demo

In a Python 3.12 environment at the repo root, with Node available

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline --no-serve
```

Expect 139 cases with prerequisites. Self-test checks 34 items, +03:00:06 and one public JPEG without GPS. The CLI demo proposes the correction. Desktop applies it. On Mac or Windows use an empty test folder for the desktop demo.

```sh
python -m pip install -e ".[desktop]"
photo-atlas --library sample-check app --offline
```

Try a sample trip → Looks right three times → Share → Use my favorites → Continue to privacy → Continue without a circle **for this synthetic sample** → Export for my website. Nine app clicks plus choosing a destination. Expect three photos.

To reproduce Yosemite, use new paths per seed. Replace 7 with 11 or 23 throughout.

```sh
python tests/fixtures/natural_trip.py day7 7
photo-atlas --library check7 import day7/iPhone --trip Yosemite
photo-atlas --library check7 import "day7/Sony a7R VI" --trip Yosemite
photo-atlas --library check7 analyze
```

## 4. Dependencies

No new dependencies. Python 3.11+, Pillow ≥12.2,<14, pillow-heif ≥1.3,<2 and ExifRead ≥3.5,<4. Desktop uses pywebview 6.2.1, certifi ≥2024.7 and osxphotos 0.78.3 on Mac. Local MapLibre 6.17.0 and PMTiles 4.5.0. AI stays optional. Full ranges in pyproject.toml.

## 5. Decisions

- Count each device separately. Ten-minute gaps start new stops. A GPS reference within 100 m of the stop’s first position can bridge gaps up to 40 minutes.
- Try precise bursts first. Otherwise test each quarter hour within ±180 seconds. Pair stops one-to-one. Reward coverage and midpoint agreement, penalize shifts away from the zone, and reward matches at both trip ends.
- Require score ≥2.5 and three pairs where the shorter stop’s midpoint lands inside the longer one. Close shots at two stops can refine seconds.
- Ignore nearby shifts within the same zone. Adjacent zones describe the same peak if at least half the larger set of centered pairs is shared. A distinct rival scoring ≥80% vetoes the proposal.
- Weaker partial matches also need a 1.75-point lead. Waive that margin for complete pairings or clear matches. Clear means ≥4 centered pairs covering at least half the smaller schedule and score ≥0.82 per pair.
- Auto-apply only clear session matches or ≥4 burst matches with fitted errors ≤10 seconds. Skip conflicts, visual-only guesses, prior decisions and unrelated trips. Undo survives reimport. Session estimates retain 180 seconds of timing uncertainty, 90 after refinement.
- Existing libraries take precedence over the new Pictures default. Mac Photos defaults on for one dated trip with an existing permission grant. AI and offline mode start off.
- Favorites add four- and five-star shots. Preview saves explicit picks atomically. Export rechecks the preview. Routes start off.

## 6. Limits and checks

Seeds 7, 11 and 23 yielded +10807, +10762 and +10800 seconds across 4, 5 and 5 stops. Errors were 35, 80 and 42 seconds. All four next-day photos stayed Unknown in each run. Independent and competing schedules stayed unresolved. Unrelated schedules can still coincide, and identical camera models share a clock within a trip.

129 tests passed on macOS. All ten Playwright tests failed at Chromium launch before assertions because macOS denied Mach port registration. In the available browser I verified the sample export, Yosemite import, pairing, Undo, pin editing, keyboard review, privacy, filters, comparisons and 390 px reload using synthetic data and mock dialogs. Hosted CI, installers, real Photos access and GPU hardware remain unverified. Run the full three-OS matrix before tagging `v8.1.0`.

## 7. First trip and public export

Pick the Sony and phone folders together. Check the suggested dates, merge suggestions if necessary and import. Check the clock evidence or match two photos. Confirm or move pins. In Share, select photos, protect home, inspect the rounded preview and export outside the library. Replace the whole website gallery with the generated `photo-atlas/` folder. To rebuild saved picks use `photo-atlas --library PATH export exports/photo-atlas`.

For trouble, send Claude the version, OS, redacted System check, camera models, stop count, expected and suggested times, and whether the sample reproduces it. Omit paths, coordinates, databases and originals.

Also: I built Photo Atlas to see where I took my photos and compare the same places across trips.

## 8. Suggested commit

`Recover camera clocks across long stops and guide desktop import, review and sharing in 8.1.0`
