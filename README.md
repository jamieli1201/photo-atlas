# Photo Atlas · 8.2.0

I use phone photos and GPS tracks to locate camera shots, check uncertain pins and save the results.

## Install

I get the installer from [Releases](https://github.com/jamieli1201/photo-atlas/releases/latest). It includes Python and ExifTool. I check the SHA-256 and only open trusted downloads.

- **Apple Silicon** — I open the DMG, drag Photo Atlas into Applications and right-click → Open. If blocked, I look for Photo Atlas under System Settings → Privacy & Security → Open Anyway.
- **Windows x64** — I open the installer. If SmartScreen says “Windows protected your PC,” More info reveals the filename and Run anyway. I stop if Windows reports malware.

## My workflow

1. **Add photos** — I drop one trip folder or choose several together. I check the dates and click Import. Apple Photos can supply reference shots on Mac.
2. **Check** — I verify the clock correction and pins. Enter confirms, M moves, S skips. The circle shows estimated uncertainty. A detour can exceed it.
3. **Save** — I start with a copy. Each selected folder gets a sibling ending in “(with locations)”. Editing originals needs confirmation. I keep backups and enough free space for staging. Metadata can change file size. Files without pins stay unchanged.

I use Settings → Undo last save before saving another batch. It needs unchanged originals for copies. For in-place edits, Atlas retains one local backup and a change log. Later edits block Undo.

The temporary review clears after file saving or on launch after 30 inactive days. I enable **Remember my trips across sessions** for history, AI and search. I can reopen previous trips there.

I create my website folder first if I want both outputs. I check my home circle and rounded pins. Scenery can reveal places. Nothing uploads automatically.

Online maps share viewed areas. External map links share exact pins. I can save or clear my MapTiler key under Settings → Maps. Satellite needs internet. Offline only disables online maps and updates.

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
photo-atlas import "trip" --trip Valley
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

CLI data defaults to `~/.photo-atlas`. I use `--library PATH` for remembered trips. MapLibre GL JS 6.17.0 ships under BSD-3-Clause.
