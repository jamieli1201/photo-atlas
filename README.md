# Photo Atlas · V3 Publisher

I use Photo Atlas to put my phone and camera photos on the same map. I can check a camera’s clock, fix missing locations and build a separate gallery from the photos I pick.

## SETUP

I start in the unzipped repo with Python 3.11 or newer. In a new terminal I repeat the activation or Path line.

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

I reopen the terminal after installing ExifTool. The viewer shows the active reader. V3 runs on CPU. Optional GPU support starts in V4.

The demo uses a separate library. Under **Camera clocks**, I check five matches and approve +03:00:06. Ten more photos appear on the map and three stay Unknown. Ctrl+C stops the viewer.

## My four commands

```text
photo-atlas import "path/to/trip" --trip "Yosemite 2026"
photo-atlas analyze
photo-atlas serve
photo-atlas export exports/photo-atlas
```

I give separate phone and camera folders the same trip name. Analyze summarizes the clock evidence. I review estimates under **Needs review**, confirm or edit pins, then choose **Mark public** on each photo I want. I check **Public photos** before exporting.

## Privacy and limits

My originals stay untouched. SQLite, previews and decisions live in `~/.photo-atlas`. Only `photo-atlas xmp` writes sidecars, inside the library.

I copy `publish.example.toml` to `~/.photo-atlas/publish.toml` and set my private circles there. Without zones I get a warning. With zones, Atlas skips unlocated photos and checks original, current and rounded positions plus estimated uncertainty. The default grid is about 1 km. Estimates can be wrong. Landmarks, dates and camera details can still identify a place.

I publish only the export folder. It contains resized JPEGs without GPS tags, a map with rounded pins and gallery files. I replace the entire published folder after changes. Old commits or caches may retain earlier photos.

MapLibre GL JS 6.17.0 (BSD-3-Clause) ships in `src/photo_atlas/static/vendor/`. OpenFreeMap receives visible-area requests. The public gallery also uses Google Fonts. The local viewer has a coordinate grid fallback.

I import JPEG, HEIC and Sony ARW with embedded previews. MOV and MP4 are metadata only. I separate identical camera models into different trips. Gaps over 20 minutes block interpolation.
