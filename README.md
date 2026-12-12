# Photo Atlas · V5 Explorer

I map my photos, recover missing locations and compare what I shot on different visits. A local viewer keeps my full trips separate from the gallery I publish.

## SETUP

I start in the unzipped folder. The base app needs Python 3.11+. I use Python 3.12 for AI.

### Apple Silicon Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
photo-atlas demo --explorer
```

Optional ExifTool

```sh
brew install exiftool
```

Optional AI with Apple MPS

```sh
python -m pip install torch==2.10.0 torchvision==0.25.0
python -m pip install -e ".[ai]"
photo-atlas doctor
photo-atlas demo --ai
```

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e .
photo-atlas demo --explorer
```

Optional ExifTool

```powershell
winget install --id OliverBetz.ExifTool -e
```

Optional AI with NVIDIA CUDA and a current driver

```powershell
python -m pip install torch==2.10.0 torchvision==0.25.0 --index-url https://download.pytorch.org/whl/cu126
python -m pip install -e ".[ai]"
photo-atlas doctor
photo-atlas demo --ai
```

I stop the demo with Ctrl+C. In another terminal I repeat the activation or Path line. The first AI run downloads OpenCLIP (1.71 GB). CPU works without GPU acceleration.

## My four commands

```sh
photo-atlas import "path/to/photos" --trip Yosemite
photo-atlas gpx "path/to/hike.gpx" --trip Yosemite --offset=-07:00
photo-atlas serve
photo-atlas export exports/photo-atlas
```

I use the same trip name for both devices. GPX is optional. I enter the local UTC offset on the trip date. Atlas can infer one consistent offset from geotagged photos. For separate time zones or daylight-saving changes I split my trips. I can attach several files together or use `photo-atlas gpx --trip Yosemite --clear` to forget them.

In Camera clocks I check the evidence and approve the correction, including zero for an accurate clock. A timed track beats an estimate from photos. Verified pins stay fixed. I check uncertain pins before publishing. I can search or index with optional AI. I use `photo-atlas analyze` for a summary.

In Places & settings I select 70 mm, pick a place and check Latest. Repeat visits lets me compare frames. Time spent and travel modes are estimates. I rate shots privately. JPEG and HEIC work directly, ARW uses embedded previews and videos have metadata only.

## Privacy and limits

My database, tracks, previews and model stay in `~/.photo-atlas`. Originals stay untouched. Only `photo-atlas xmp` writes sidecars there.

I copy `publish.example.toml` to `~/.photo-atlas/publish.toml`, set exclusion circles and review Public photos. With zones, unmapped shots stay out. I confirm visual-only pins before export. JPEGs omit GPS. Public routes are off unless I add `--routes`. Even rounded paths can reveal where I went. I check the 1 km grid and replace the entire published folder. Images and older commits can reveal locations.

MapLibre GL JS 6.17.0 (BSD-3-Clause) ships locally. OpenFreeMap receives map-area requests. The public gallery uses Google Fonts.
