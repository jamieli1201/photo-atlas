# Photo Atlas · V7

I map photos, recover locations, compare visits and publish selected shots. Originals stay untouched.

## SETUP

I install [Python 3.12](https://www.python.org/downloads/) with Tk and extract everything together. The unsigned launchers install dependencies privately on first launch. Setup needs internet. No terminal required.

- **Apple Silicon** — I double-click **Photo Atlas.app**.
- **Windows** — I double-click **Photo Atlas.pyw** with 64-bit Python and Edge WebView2 installed.

I choose my library, click private places, set radii and select **Add circle**. I import PMTiles or download regional maps. Offline only blocks downloads and online maps. Online maps send visible areas to OpenFreeMap.

In **AI & maps** I can skip search or download its runtime and 1.71 GB model. Windows offers NVIDIA or CPU. Macs prefer MPS. I save settings and index after imports.

### Optional manual install

From the extracted folder with Python 3.11+, CLI-only installation takes `pip install -e .`.

Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[desktop]"
# Optional reader
brew install exiftool
# Optional AI
python -m pip install torch==2.10.0 torchvision==0.25.0
python -m pip install -e ".[ai]"
photo-atlas app
```

Windows PowerShell

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e ".[desktop]"
# Optional reader
winget install --id OliverBetz.ExifTool -e
# Optional AI. Replace cu126 with cpu for CPU only.
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -e ".[ai]"
photo-atlas app
```

## My workflow

1. **New trip** combines folders, mounted DCIM cards and Mac Photos by album or date. I allow Photos access when prompted. iCloud originals need internet. I review suggested dates and names. I keep card and Photos copies private and referenced folders connected. I re-import to catch changes.
2. **Manage** edits trips and attaches timed GPX files. I choose **Analyze**, check **Camera clocks** and approve only convincing matches. GPS and confirmed positions take priority.
3. **Needs review** uses Enter to confirm, M to move, S to skip and arrows to browse. Estimates can be wrong. JPEG, HEIC and ARW depend on available previews. Videos provide metadata only.
4. I **Mark public** individually, inspect **Publish**, then export. Zones also exclude unlocated photos. Pins use a 1 km grid by default. Dates, scenery and optional routes can reveal locations. I replace the whole published folder. Nothing uploads automatically.

## CLI

```sh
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

I use `--library PATH` before commands to override `~/.photo-atlas`, including confirmed XMP sidecars and `publish.toml`. See `--help` for `--routes`, `--refresh`, `--clear` and `demo --ai`. MapLibre GL JS 6.17.0 ships locally under BSD-3-Clause.
