# Photo Atlas · V6

I map my photos, recover missing locations and compare visits. I publish a separate gallery of my picks.

## SETUP

I run these commands in the unzipped folder. I can skip ExifTool and AI. Python 3.11+ works. I use 3.12.

### Apple Silicon Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
```

Optional ExifTool

```sh
brew install exiftool
```

Optional AI with MPS or CPU fallback

```sh
python -m pip install torch==2.10.0 torchvision==0.25.0
python -m pip install -e ".[ai]"
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e .
```

Optional ExifTool

```powershell
winget install --id OliverBetz.ExifTool -e
```

Optional AI with my NVIDIA GPU and current driver

```powershell
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -e ".[ai]"
```

Optional Windows CPU alternative

```powershell
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e ".[ai]"
```

I repeat the activation or Path line in new terminals.

## Try it

```sh
photo-atlas doctor
photo-atlas demo --explorer --offline
```

I approve +03:00:06 for 31 mapped photos and three Unknown. I try Places & settings → Compare visits. Aligned slider needs the AI extra but no weights. Plain `demo` tests clock recovery. `demo --ai` downloads OpenCLIP once (1.71 GB). Ctrl+C stops the viewer.

## My workflow

```sh
photo-atlas import "path/to/photos" --trip Yosemite
photo-atlas analyze
photo-atlas serve
```

I reuse one trip name across devices. `--refresh` rereads metadata. JPEG, HEIC and ARW previews work when available. Videos provide metadata only.

Optional before serving

```sh
photo-atlas gpx "hike.gpx" --trip Yosemite --offset=-07:00
photo-atlas index
```

I use the trip’s UTC offset, splitting at offset changes. `gpx --trip Yosemite --clear` forgets tracks. I repeat `index` to resume local AI search and matching.

I check camera clocks and approve corrections, including zero when accurate. GPX beats estimates. Verified pins stay fixed. I confirm visual-only pins before export. Playback and profiles estimate travel modes and time spent. I choose **Mark public** individually. `photo-atlas xmp` optionally writes confirmed sidecars inside my library. Originals stay untouched.

## Offline maps

```sh
photo-atlas maps regions
photo-atlas maps download michigan --check
photo-atlas maps download michigan
photo-atlas maps import "park.pmtiles"
photo-atlas maps list
photo-atlas serve --offline
```

I download or import PMTiles v3 and restart the viewer. [Regional downloads](https://download.tiles.coalition.space/bundles/) show size before confirmation. Offline mode blocks online maps and model downloads. Otherwise OpenFreeMap receives visible areas when online. MapLibre 6.17.0 ships locally (BSD-3-Clause).

## Publish

I configure circles using `publish.example.toml` at `~/.photo-atlas/publish.toml`, then review Public photos.

```sh
photo-atlas export exports/photo-atlas
```

I preview the gallery and replace the whole published folder. Duplicates merge. JPEGs omit GPS. Zones exclude unmapped photos too. Pins use a 1 km grid. Optional `--routes`, photos and dates can reveal places. I keep `~/.photo-atlas` private. `photo-atlas --library PATH` before any command changes its location.
