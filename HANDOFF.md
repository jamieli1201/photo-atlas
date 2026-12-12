## 1. Release

V7 Desktop extends reviewed V6. Double-click launchers, native menus and pickers, first-run setup, folder/card/Apple Photos import, editable trips, background tasks, map/grid review, full-photo zoom and a checked public preview. The CLI remains available.

## 2. File tree

- Root contains the Mac launcher in `Photo Atlas.app/`, `Photo Atlas.pyw` for Windows and shared setup, pyproject.toml, setup.py, publish.example.toml, README, HANDOFF, MIT license and ignore rules.
- `src/photo_atlas/` retains the pipeline and adds desktop.py (host), studio.py (session), jobs.py, trips.py and apple.py. Private UI and licensed assets are in static/, with offline/ and vendor/. Public templates remain separate in public/.
- `tests/test_desktop.py` adds 17 tests. Reviewed tests remain unchanged. The original three-OS workflow adds the self-test.

## 3. Install, test and demo

In a fresh Python 3.12 environment at the repo root, with Node 18+ and optionally ExifTool available

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline
```

Target 91 passes with Chromium, Node and ExifTool. Missing Node or ExifTool skips one each. Self-test uses a temporary library, the real desktop HTTP handlers and a simulated window. Expect exit 0, 34 items, +03:00:06 and one public JPEG without GPS. The browser demo starts at 21 mapped. Approve the offset for 31 mapped and three Unknown. Stop with Ctrl+C.

On Mac or Windows, test the double-click path or run

```sh
python -m pip install -e ".[desktop]"
photo-atlas app --offline
```

Use Settings → Explore a sample. Check Map/Grid, clocks, keyboard review, zoom, comparison, a privacy circle and export. Reopen and confirm setup persists. In CI rerun the unchanged Windows viewer test, including the second mobile pass.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, optional ExifTool 13.68 tested. Desktop uses pywebview 6.2.1, WebKit or WebView2, osxphotos 0.78.3 on Mac and its PyObjC dependencies. Launchers use Tk and pip. Test extra uses pytest 8.4–9.x and Playwright 1.52–1.x.

Optional AI uses Torch 2.10.0, torchvision 0.25.0, open-clip-torch 3.3.0, OpenCV headless 4.10–4.x, NumPy 1.26–2.x, safetensors 0.5–0.x and certifi 2024.7+. Local assets include MapLibre 6.17.0, PMTiles 4.5.0, Public Sans, Noto Sans and a reduced GeoNames cities5000 dataset from geonamescache 3.0.2. License files accompany the assets.

## 5. Decisions

- V6 rendered the strip only after several independent scripts and a single catalog read. Its catch hid startup failures. V7 serves ordered scripts together, retries interrupted reads, resets controls and renders the complete catalog before map work. A larger connection queue accommodates overlapping thumbnail requests. No review writes are retried.
- Only the native session accepts desktop actions. Loopback host, origin and random path checks stay in place. Native choices return scoped handles.
- One background writer protects SQLite and export state. Pause and cancel apply at checkpoints. Completed batches survive. The app shows progress and completion notices.
- Group at gaps over 36 hours or known offset changes. Place names are suggestions. Unchanged imports preserve manual organization. Merging resets clock approvals. Splitting leaves tracks and approvals with the first trip.
- Folder imports reference originals by default. Mounted DCIM imports default to private copies. Photos originals are copied by asset ID. Database GPS fills missing EXIF without rewriting files.
- The preview runs the real publisher in private staging. Export rebuilds and compares the entire file manifest before replacement. Routes begin off.

## 6. Limits and checks

84 tests passed locally, including ExifTool, Node, mocked Photos/iCloud, job controls and privacy. macOS denied seven standalone Chromium launches at process startup. In the in-app browser I tested the interrupted response, clock approval, confirm/edit/undo, removal and 390×844 reload (23 items, 10 mapped), desktop import, filters, grid, zoom, zones and export. The exact Windows trigger remains unconfirmed. The cached real CPU model indexed and searched 34 demo images.

Native windows, live Apple Photos/iCloud, removable hardware, GPU, Windows, Linux and hosted CI need independent verification. The local osxphotos AppleScript bridge failed to initialize here. Read-only PhotoKit is the fallback. Its date filter uses the Mac calendar. Matching album names can combine. Only mounted cameras work. A single external call, inference batch or installer step may delay pausing. Vector shading needs suitable source layers. No signed installer ships in V7.

## 7. Jamie’s first real trip and regeneration

1. Install Python 3.12 with Tk, extract the project and keep it together. Open **Photo Atlas.app** on Mac or **Photo Atlas.pyw** on Windows. Choose an empty private library on a drive with enough space.
2. Click home in Privacy, set a radius, click Add circle and verify it. Download a map if wanted. Skip AI initially. Run System check and open the library.
3. Click New trip → Add camera folders. Choose one Sony trip folder. Review dates and merge extra suggestions if they describe one trip. Name it. On Mac add Apple Photos, check both dates or choose an album, allow access and wait for iCloud. Click Import trip.
4. Use Manage to attach GPX if available. Analyze, check the clock pairs, then approve only a plausible correction. In Needs review use Enter to confirm, M to move, S to skip. Mark a few safe photos public.
5. Publish, review the numbered photos, pins, warnings and optional routes. Export public folder to an empty parent outside the library. Check the opened folder. Give Claude only that generated folder for the site. Repeat Publish after any change. Replace the entire old gallery to remove stale photos.
6. If something looks wrong, send Claude OS, app version, redacted System check, import totals, the exact action, expected and actual results, and whether the sample reproduces it. Hide filenames, paths, coordinates, images and private zones. Keep the database, originals, maps, GPX and config private.

Also: I built Photo Atlas to see where I took my photos and compare the same places across trips.

## 8. Suggested commit

`Add Photo Atlas desktop workflows and harden viewer reloads while preserving the CLI`

## V8 plan

Build an arm64 macOS app and Windows x64 installer from version tags in GitHub Actions. Bundle Python, native dependencies, icons, licensed assets and Photos permission descriptions. Keep AI downloadable in a separate verified runtime. Run self-test and an offline launch on clean machines without Python. Use Developer ID signing, notarization and stapling on Mac and Authenticode on Windows when credentials are available. Clearly label unsigned builds. Attach DMG, Windows installer and SHA-256 checksums to GitHub Releases. Add an opt-in update check for stable releases, disabled offline, with release notes and verified downloads. Keep libraries outside the installation and test upgrade and rollback.
