# Photo Atlas · V2 Recovery

I use Photo Atlas to match camera photos to GPS photos from the same trip. I check the clock evidence before applying a correction. Photos without enough evidence stay Unknown.

## SETUP

I use Python 3.11+ from the unzipped repo. A new terminal needs the activation or Path line again.

### Mac, including Apple Silicon

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
photo-atlas demo
```

Optional ExifTool with Homebrew

```sh
brew install exiftool
```

### Windows PowerShell

```powershell
py -3 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e .
photo-atlas demo
```

Optional ExifTool with WinGet

```powershell
winget install --id OliverBetz.ExifTool -e
```

I restart my terminal after installing ExifTool. The viewer identifies the reader. V2 runs on CPU. GPU setup belongs to V4.

## Four commands

```text
photo-atlas demo
photo-atlas import "path/to/trip" --trip "Yosemite 2026"
photo-atlas analyze
photo-atlas serve
```

I try the separate demo first. Under **Camera clocks**, I compare the five pairs and approve +03:00:06. Ten more shots appear on the map. Three stay Unknown. Ctrl+C stops the viewer.

I use the same trip name when importing phone and camera folders separately. A single folder works without a name. My existing V1 items start in one group. I can reimport with `--trip` to separate them. Analyze reports clock suggestions. Serve opens the map. **Needs review** shows estimates and missing positions. I can confirm, edit or undo a location.

## Privacy and limits

I keep SQLite, previews and decisions in `~/.photo-atlas`. Originals stay untouched. Only the explicit `photo-atlas xmp` command writes sidecars, inside the library for manually confirmed photos.

MapLibre GL JS 6.17.0 (BSD-3-Clause) loads locally from `src/photo_atlas/static/vendor/`. If missing, installation fetches the pinned npm archive and license and checks SHA-512. OpenFreeMap receives visible-area requests. A coordinate grid works without the basemap.

I import JPEG, HEIC and Sony ARW with embedded previews. MOV and MP4 are metadata only. Photos are grouped by camera model. I separate identical bodies into different trips. Timing is approximate. Gaps over 20 minutes and implausible speeds block interpolation. I treat the radius as a guide.
