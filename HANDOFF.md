## 1. Release

V8.0.0 extends reviewed V7. Native Apple Silicon DMG and Windows x64 installer builds, an opt-in update checker, a separate AI runtime and moss themes. The reviewed three-OS test workflow and every earlier test are unchanged.

## 2. File tree

- `.github/workflows/` contains test.yml and release.yml.
- `packaging/` contains build.py, launcher.c, mac.sh, entitlements.plist, windows.ps1 and windows.iss.
- `src/photo_atlas/` adds bundle.py, runtime.py and updates.py alongside the existing desktop, CLI, static and public code.
- `tests/test_release.py` adds 21 cases. Root files include the V7 source launchers, pyproject.toml, setup.py, publish.example.toml, README, HANDOFF, license and ignore rules.

## 3. Test, demo and release

In a fresh Python 3.12 environment, with Node and optionally ExifTool

```sh
python -m pip install -e ".[test]"
python -m pip install "numpy>=1.26,<3" "opencv-python-headless>=4.10,<5"
python -m playwright install chromium
python -m pytest -q -rfE
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline
```

Expect 112 tests with all prerequisites. Missing ExifTool or Node skips their integration checks. The self-test expects 34 items, +03:00:06 and one public JPEG without GPS or map packs. The browser demo starts with 21 mapped, then 31 after clock approval. Ctrl+C stops it.

To build locally on the target OS from a clean checkout

```sh
python -m pip install uv==0.13.15 ziglang==0.14.1
python packaging/build.py
```

The build runs its own self-test. On Mac run `"build/desktop/Photo Atlas.app/Contents/MacOS/PhotoAtlas" --smoke-test`. On Windows run `Start-Process 'build\desktop\Photo Atlas\Photo Atlas.exe' -ArgumentList '--smoke-test' -Wait -PassThru` and check ExitCode 0. Expect a temporary offline window that closes itself.

After review, merge the complete repo into `jamieli1201/photo-atlas` including both workflows. For this release push tag `v8.0.0` on that commit. Tags must match pyproject.toml and the package version. Release jobs build, transfer the installers to clean runners, exercise install, self-test, replacement, offline window and library preservation, then wait for Tests on the same commit. The Windows job also uninstalls. Release assets are `Photo-Atlas-v8.0.0-macOS-arm64.dmg`, `Photo-Atlas-v8.0.0-Windows-x64.exe` and `SHA256SUMS`.

## 4. Dependencies

Standalone CPython 3.12.16 from uv, Zig 0.14.1, Inno Setup 6, Microsoft’s x64 offline WebView2 installer and macOS WebKit. Desktop uses pywebview 6.2.1, osxphotos 0.78.3 on Mac, certifi, Pillow, pillow-heif and ExifRead. See pyproject.toml for ranges. Vendored MapLibre 6.17.0, PMTiles 4.5.0, fonts and GeoNames remain. Optional Torch 2.10.0, torchvision 0.25.0, OpenCLIP 3.3.0 and OpenCV install separately.

## 5. Decisions

- The ZIP contains source. The root launchers still need Python. Jamie should use a Release installer.
- Installer builds isolate Python and exclude Torch. AI wheels are import-tested before activation in the per-user Photo Atlas support folder. Weights remain in the library.
- The app refuses libraries inside its installation. Windows versions have separate program folders. Old versions can consume disk space until uninstall.
- Check for updates runs on request only. Release notes are plain text. The app verifies the saved file against SHA256SUMS before revealing its folder. It never runs the installer.
- Leave secrets unset. Apple Silicon gets the required local code seal without a Developer ID. Optional signing uses base64 MAC_CERTIFICATE, MAC_CERTIFICATE_PASSWORD, MAC_IDENTITY, APPLE_ID, APPLE_PASSWORD (app-specific) and APPLE_TEAM_ID together. Windows uses base64 WINDOWS_CERTIFICATE and WINDOWS_CERTIFICATE_PASSWORD. Keep secrets in GitHub.
- Light moss is #3D5A2A on #EEF2E8. Dark mode uses #BAD99C on #283924.

## 6. Limits and checks

104 tests passed here. macOS denied all eight Chromium launches before assertions. The available browser verified the simulated check, inert release notes, verified folder reveal, offline reload and opt-out. Workflow lint passed. The arm64 app passed its isolated self-test and ad hoc signature check. The separate AI runtime imported real Torch, OpenCLIP and OpenCV. The x64 GUI launcher cross-compiled and Windows dependencies resolved.

Local macOS blocked native application registration and disk-image creation. Actual DMG mounting, Windows setup, hosted CI, signing, live GitHub updates, iCloud and GPU need external verification. No tag or release was published. Checksums from the same GitHub release detect corruption but cannot authenticate a compromised publisher.

## 7. First trip and public export

Install from Releases, choose a private library outside the app and add home circles. Import one Sony folder with New trip. Review dates, optionally add Apple Photos and attach GPX. Analyze, confirm the camera clock, review guesses and mark safe shots public. Use Publish to review the rounded map and optional routes. Export to an empty parent outside the library. Replace the whole public gallery with only the generated folder. CLI equivalent is `photo-atlas --library PATH export exports/photo-atlas`.

If anything looks wrong, share OS, version, redacted System check, failing step, expected result and whether the sample reproduces it. Keep originals, paths, GPS, configuration and databases private.

Also: I built Photo Atlas to see where I took my photos and compare the same places across trips.

## 8. Suggested commit

`Build standalone Photo Atlas installers and add verified manual updates and moss themes`
