## 1. Release

V6 final extends reviewed V5 with regional PMTiles, offline viewing, optional aligned comparisons and content-based public deduplication.

## 2. File tree

- Root includes pyproject.toml, setup.py, publish.example.toml, README, HANDOFF, LICENSE, .gitignore and .github/workflows/test.yml.
- `src/photo_atlas/` keeps V5 modules and adds `packs.py`. Alignment lives in `geometry.py`.
- `static/` adds `offline.js` and private `offline/` assets. MapLibre stays in `vendor/`. Public templates stay in `public/`.
- `tests/` adds offline and alignment fixtures and expands viewer coverage.

## 3. Install, test and demo

In a fresh Python 3.12 environment at the repo root

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q
photo-atlas doctor
photo-atlas demo --explorer --offline
```

Expect 74 passes with ExifTool, Node 18+ and Chromium. Missing ExifTool or Node skips one each. No model required. The offline demo uses a separate V6 folder. Fresh demo starts with 21 of 34 mapped. Check local labels, switch maps and approve +03:00:06 for 31 mapped. Ctrl+C stops it.

Install the optional AI block in README for alignment. Compare Phone-5a with Return-11 using Aligned slider for roughly 82% overlap. Return-10 should fall back. For semantic search, run `photo-atlas demo --ai` online once.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, optional ExifTool (tested 13.68). MapLibre GL JS 6.17.0, OpenFreeMap, Public Sans. AI uses Torch 2.10 and torchvision 0.25 in SETUP, open-clip-torch 3.3.0, NumPy 1.26–2.x, OpenCV headless 4.10–4.x, safetensors 0.5–0.x and certifi 2024.7+. Tests use pytest 8.4–9.x and Playwright 1.52–1.x. PMTiles JS 4.5.0 includes fflate. Bundled Noto Sans glyphs, sprites and styles need no CDN. See `static/offline/README.md`.

## 5. Decisions

- Copy validated packs into the library by SHA-256 and serve single byte ranges through the private viewer.
- Start with the pack covering most pins. Offline mode also blocks model downloads.
- Reuse mutual RootSIFT and RANSAC on preview copies. Reject inconsistent motion, excessive stretch and under 53% common area.
- Hash oriented export pixels without EXIF. Keep earliest settings and date, prefer Verified coordinates, and omit mixed-copy route anchors.
- Withhold marked duplicates of known zone hits. Public assets use an explicit allowlist.

## 6. Limits and checks

70 tests passed locally. macOS blocked four Chromium launches. Checked desktop and mobile layouts, comparison fallback, cached CPU search, real Hawaii raster tiles, synthetic vectors and nested gallery in the in-app browser. Windows, GPU and CI remain unverified. Vector styling is generic. Some scripts and layer schemas lack labels. Only gzip or uncompressed MVT, PNG, JPEG, WebP and browser-supported AVIF packs work. Alignment assumes a mostly planar scene. Recompressed copies can differ.

## 7. First real trip and public gallery

1. Activate the README environment. Replace `$HOME/Pictures/Yosemite` with the actual folder. These commands work in PowerShell and macOS shells.

```sh
photo-atlas doctor
photo-atlas import "$HOME/Pictures/Yosemite" --trip Yosemite
photo-atlas analyze
photo-atlas serve
```

2. In Camera clocks, inspect pairs before approving. Check Needs review. Confirm or move questionable pins, then mark individual photos public. Ctrl+C stops the viewer. For GPX, offline packs or search, run the optional README commands before reopening.
3. Copy `publish.example.toml` to `~/.photo-atlas/publish.toml` if absent. Uncomment each zone and replace all placeholders privately.

```sh
photo-atlas export exports/photo-atlas
python -m http.server 8000 --directory exports --bind 127.0.0.1
```

4. Inspect http://127.0.0.1:8000/photo-atlas/ and replace only the site’s `photo-atlas/` folder. Add `--routes` to export only after reviewing the trip.

If something looks wrong, send Claude OS, redacted command and error, doctor and analyze summaries, expected versus actual behavior and whether the synthetic demo reproduces it. Remove paths, coordinates, private thumbnails and viewer URLs. Keep originals, GPX, database, maps and zone config private.

Also: I built Photo Atlas to see where I took my photos and how the same places looked when I went back.

## 8. Suggested commit

`Finish Photo Atlas with local PMTiles, preview alignment and deduplicated public galleries`
