# Photo Atlas · V8

I map photos, recover missing locations and publish selected shots. Originals stay untouched.

## Install

I download one installer from [Releases](https://github.com/jamieli1201/photo-atlas/releases/latest). Python comes with it. I only open unsigned downloads I trust. I stop if a checksum differs or the system reports malware.

- **Mac · Apple Silicon** — I open the DMG. The window shows the green mountain icon and an Applications folder. I drag Photo Atlas into Applications, eject the disk, then right-click the installed app → **Open** → **Open**. If the warning only offers Cancel or Move to Trash, I cancel. In System Settings → Privacy & Security, I scroll to the blocked app’s name, choose **Open Anyway**, authenticate and confirm.
- **Windows · x64** — I open the EXE. If SmartScreen shows “Windows protected your PC,” I click **More info**. The expanded panel shows the filename, unknown publisher and **Run anyway**. I check the name, finish setup and open Photo Atlas from Start.

## SETUP

I choose a library outside the installation and add privacy circles. I can download maps and optional AI separately, including NVIDIA acceleration on Windows. Offline only blocks update checks and online maps. Online tiles reveal the area in view.

Under Settings → System check, I can allow manual update checks. **Check for updates** shows stable release notes. **Download and verify** checks SHA-256 and opens the folder. I quit before replacing the app or running setup. My library stays put.

## My workflow

1. **New trip** imports folders, mounted cards or Mac Photos. I keep referenced drives connected. iCloud originals need internet.
2. I attach GPX in **Manage**, choose **Analyze**, check camera clocks and review estimates. Enter confirms, M moves, S skips.
3. I **Mark public**, inspect **Publish**, then export and replace the entire gallery. Zones exclude unlocated shots too. Rounded pins, routes, dates and scenery can reveal places. Nothing uploads automatically.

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

I use `--library PATH` before commands to override `~/.photo-atlas`. MapLibre GL JS 6.17.0 ships locally under BSD-3-Clause.
