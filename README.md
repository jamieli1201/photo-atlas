# Photo Atlas · 8.3.0

I use phone photos and GPS tracks to put my camera shots on a map.

## Install

I get the installer from [Releases](https://github.com/jamieli1201/photo-atlas/releases/latest). It includes Python and ExifTool. I check the SHA-256 and only open trusted downloads.

- **Apple Silicon** — I open the DMG, drag Photo Atlas into Applications and right-click → Open. If blocked, I look for Photo Atlas under System Settings → Privacy & Security → Open Anyway.
- **Windows x64** — I open the installer. If SmartScreen says “Windows protected your PC,” More info reveals the filename and Run anyway. I stop if Windows reports malware.

## My workflow

I drop a trip folder, then click **Import → Save → Save a copy with locations**. On Mac I can include Apple Photos. I keep the dates together unless these are separate trips.

Atlas fixes my camera clock when it finds a match. I can undo that or match two photos myself. Otherwise it uses recorded times. I can skip checking pins, or press Enter to confirm, M to move and S to skip.

Between recorded locations Atlas follows elapsed time, even across midnight. Long gaps and detours can put estimates far off course. Beyond either end it uses the nearest point for up to 90 minutes. **Show unplaced photos** finds the rest.

I keep the sibling “(with locations)” folder. Estimates include accuracy tags. Files without pins stay unchanged. Editing originals needs confirmation. I keep backups and free space for staging. Undo needs unchanged originals for copies. Atlas keeps one backup for edits in place.

After saving or 30 idle days my temporary review clears. I enable **Remember my trips across sessions** for search, AI and history.

I make my website folder first, check my home circle and preview rounded pins. Scenery can reveal places. Nothing uploads automatically.

Online maps receive viewed areas. Map links send exact pins. I manage my satellite key under Settings → Maps.

## SETUP from source

Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[desktop]"
brew install exiftool
# Optional AI
python -m pip install -e ".[ai]"
```

Windows PowerShell

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e ".[desktop]"
winget install --id OliverBetz.ExifTool -e
# Optional NVIDIA AI. Use cpu instead of cu126 without CUDA.
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -e ".[ai]"
```

## CLI

```sh
photo-atlas app
photo-atlas app --self-test
photo-atlas doctor
photo-atlas demo --explorer --offline
photo-atlas import "trip" --trip Valley --auto
photo-atlas gpx hike.gpx --trip Valley --offset=-07:00
photo-atlas analyze
photo-atlas index
photo-atlas serve --offline
photo-atlas maps regions
photo-atlas maps download michigan --check
photo-atlas maps download michigan
photo-atlas maps import park.pmtiles
photo-atlas maps list
photo-atlas xmp
photo-atlas export exports/photo-atlas
```

CLI data defaults to `~/.photo-atlas`. I use `--library PATH` to change it. I omit `--auto` for manual clock approval on new CLI trips. MapLibre GL JS 6.17.0 ships under BSD-3-Clause.
