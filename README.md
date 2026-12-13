# Photo Atlas · 8.1.0

I map photos, recover missing locations and publish selected shots. Originals stay untouched.

## Install

I download the installer from [Releases](https://github.com/jamieli1201/photo-atlas/releases/latest). Python comes with it. I only open unsigned downloads I trust. I stop if a checksum differs or the system reports malware.

- **Mac · Apple Silicon** — I open the DMG. I drag the green mountain icon into Applications, eject the disk, then right-click the installed app → **Open** → **Open**. If the warning only offers Cancel or Move to Trash, I cancel. In System Settings → Privacy & Security, I scroll to the blocked app’s name, choose **Open Anyway**, authenticate and confirm.
- **Windows · x64** — I open the EXE. If SmartScreen shows “Windows protected your PC,” I click **More info**. The expanded panel shows the filename, unknown publisher and **Run anyway**. I finish setup and launch from Start.

## SETUP

I can start with **Try a sample trip** or **Add your first trip**. New desktop libraries use `~/Pictures/Photo Atlas`. Existing libraries stay put. AI, offline maps and update checks start off.

In Settings I can change libraries, download maps or install AI. Online maps reveal the area in view. **Offline only** disables online maps and updates. **System check** offers release notes and SHA-256 verification. I install updates myself.

## My workflow

1. **Add photos**. I pick camera and phone folders together, check dates and click Import. On Mac I can include Apple Photos. iCloud downloads need internet. I keep referenced drives connected.
2. **Check**. Clear clock matches apply automatically. I can use **See why** or **Undo**. If unsure, I match two shots from the same moment. I confirm pins with Enter, move with M or skip with S. **More options** holds tracks, ratings and manual corrections.
3. **Share**. I pick photos or favorites (four or five stars), set a home circle, preview and export. I replace the entire public folder. Zones exclude unlocated photos too. Rounded pins, dates and scenery can still reveal places. Nothing uploads automatically.

## Optional source setup

Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[desktop]"
# Optional
brew install exiftool
python -m pip install -e ".[ai]"
```

Windows PowerShell

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e ".[desktop]"
# Optional. Use cpu instead of cu126 without NVIDIA.
winget install --id OliverBetz.ExifTool -e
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

I use `--library PATH` before CLI commands to select my desktop library. Other commands default to `~/.photo-atlas`. MapLibre GL JS 6.17.0 ships locally under BSD-3-Clause.
