## 1. Release

V3 Publisher extends reviewed V2 with opt-in photo selection, privacy checks, static export and automatic map fitting on load, resize and filter changes. The vendored MapLibre files are unchanged.

## 2. File tree

- Root includes `pyproject.toml`, `setup.py`, `publish.example.toml`, `README.md`, `HANDOFF.md`, `.gitignore`, `LICENSE` and `.github/workflows/test.yml`.
- `src/photo_atlas/` contains `__init__.py`, `__main__.py`, `demo.py`, `library.py`, `metadata.py`, `publisher.py`, `recovery.py`, `server.py` and `video.py`.
- `static/` holds the local viewer, shared `map.js` and `vendor/`. Its sibling `public/` holds `index.html`, `style.css` and `gallery.js`.
- `tests/` contains `test_atlas.py`, `test_recovery.py`, `test_publisher.py` and `test_viewer.py`.

## 3. Install, test and demo

From the repo with the README environment active

```sh
python -m pip install -e ".[test]"
python -m playwright install chromium
python -m pytest -q
photo-atlas --library demo demo
```

Expect 31 passes with ExifTool or 30 plus one skip without. A fresh demo shows 23 items, 10 mapped and zero public. Approve +03:00:06 to reach 20 mapped and three Unknown. Choose With GPS, mark two photos public, reload and verify Public photos shows two. Stop with Ctrl+C.

## 4. Dependencies

Python 3.11+, setuptools 77+, Pillow 12.2–13.x, pillow-heif 1.3–1.x, ExifRead 3.5–3.x, optional ExifTool CLI. MapLibre GL JS 6.17.0 (BSD-3-Clause), OpenFreeMap Liberty, Public Sans 400/500/600 from Google Fonts on public pages. Tests use pytest 8.4–9.x and Playwright 1.52–1.x.

## 5. Decisions

- A new SQLite table stores explicit consent and source hashes so replaced files cannot silently inherit approval.
- Both viewers share the V2 map code. Refit after style and layout changes and allow global views on narrow screens.
- Rebuild JPEGs at quality 85, up to 2000 px, with fresh EXIF and the time set to midnight for date privacy.
- Check zones before and after rounding. Skip unlocated photos when zones exist.
- Stage each export and replace only empty or unchanged outputs to clear revoked photos safely.
- Warn and abort at 300 MB total or above 50 MB per file, preserving the previous folder.

## 6. Limits and checks

Local unittest run passed 28 tests. HEIC, real ExifTool and Playwright skipped. Package downloads, loopback serving and Chromium launch were blocked. Exercised both interfaces in Node with simulated controls, SQLite and the vendored camera projection. Verify real rendering, live tiles, ExifRead and all three CI jobs. ARW uses its embedded JPEG. Review the actual images and location estimates before release.

## 7. Regenerate the public site

```sh
photo-atlas --library demo/demo/library export exports/photo-atlas
python -m http.server 8000 --directory exports --bind 127.0.0.1
```

Expect two photos and a no-zones warning. Open http://127.0.0.1:8000/photo-atlas/ and check both photos. For Jamie’s library, configure `~/.photo-atlas/publish.toml`, run `photo-atlas export exports/photo-atlas`, then replace the site repo’s entire `photo-atlas/` directory with that output. Check the counts and any skipped files first. Keep the private config and database out of Git.

Also: I put some of my travel photos on a map so I can go back through a trip by place.

## 8. Suggested commit

`Add opt-in static photo publishing and fit all visible pins after load and filter changes`
