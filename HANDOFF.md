# Photo Atlas 9.0.0

## 1. Release

One 720 × 520 window. Drop a folder, see the map, export a copy to Downloads. The old library, review, clock, AI, publishing, settings and update flows are gone. No migration runs.

## 2. Files

- `src/photo_atlas/` contains the native window, loopback server, in-memory job, metadata readers, placement, writer, CLI, sample and bundle entry point.
- `src/photo_atlas/static/` holds the UI, icons, font and MapLibre files.
- `Photo Atlas.app/`, `Photo Atlas.pyw`, `art/` and `packaging/` contain source launchers, artwork and installer inputs.
- `tests/`, `.github/workflows/`, `pyproject.toml`, `README.md`, `LICENSE` and `.gitignore` complete the repo.

## 3. Verify

Use README SETUP through environment activation. In that environment run

```sh
exiftool -ver
python -m pip install -e ".[desktop,test]"
python -m playwright install chromium
python -m pytest -q
photo-atlas app --self-test
photo-atlas demo
```

Expect 21 passing tests and “Photo Atlas self-test passed.” The sample shows three pins and one new position at 37.74, −119.63. Click Export once. Check the three JPEGs and notes in Downloads. Repeat for a numbered folder.

For a real trip, drop the parent folder containing both devices. Compare GPS on a couple of copies with the preview. If something fails, report the OS, formats, counts and exact screen message. Keep personal photos and coordinates out of bug reports.

## 4. Dependencies

Python 3.11+, Pillow 12.2–<14, pillow-heif 1.3–<2, ExifRead 3.5–<4, pywebview 6.2.1, bundled MapLibre GL JS 6.17.0. Installers pin Python 3.12.16 and ExifTool 13.65. Tests use pytest 8.4–<10, Playwright 1.52–<2 and imageio-ffmpeg 0.6.0.

## 5. Decisions

- Preserve existing GPS. Only original readings guide placement, including readings from the same device.
- A missing time zone uses the nearest explicit zone by local time. No time is rewritten.
- Ties use the first reading in sorted traversal. If only undated GPS exists, reuse its first position. With no GPS, just copy.
- Stage GPS-only writes from the copies. Check media hashes, GPS readback and unrelated metadata before replacement. Preserve repeated tag values and ignore the XMP encoder label.
- Keep pin previews. Omit pin editing to keep export immediate.

## 6. Limits and local checks

Based on the local 8.3.1 Git archive at `9e1d821`, matching the attachment size. The attachment reader failed, so an independent byte comparison was unavailable.

20 tests passed locally. macOS denied standalone Chromium startup for the remaining Playwright test. The same flow passed in the available browser at both window sizes with a simulated native host. Online tiles, offline pins, grouped previews, reload and numbered exports worked. The source and isolated Apple Silicon runtime passed the headless self-test. No native display was available. Real iPhone/Sony files, OS drag delivery, finished installers, Windows and hosted CI remain unverified.

Links, junctions and unreadable items are skipped. The source cannot contain Downloads. Disk exhaustion or denied access can prevent copying.

## 7. Release

Replace the old checkout contents with this tree, preserving Git history. Review deletions. Tag `v9.0.0` after tests. The release workflow builds both installers, checks upgrades and publishes checksums. There is no website gallery to regenerate.

Also: I made a small tool that uses my phone photos to put approximate locations on copies of my Sony shots.

## 8. Suggested commit

`Release Photo Atlas 9.0.0 with one-click GPS copies to Downloads`
