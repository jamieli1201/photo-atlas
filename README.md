# Photo Atlas · V4 Intelligence

I map photos from a trip, correct camera clocks against my phone and choose what goes public. Optional local AI lets me search by subject, find similar photos across trips and compare possible locations.

## SETUP

I start in the unzipped folder. The base app needs Python 3.11+. I use Python 3.12 for AI.

### Apple Silicon Mac

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
photo-atlas demo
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
photo-atlas demo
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

I stop each demo with Ctrl+C. In a new terminal I repeat the activation or Path line. The first AI run downloads a 1.71 GB OpenCLIP model. Doctor reports it missing until then. CPU works when GPU acceleration is unavailable.

## My four commands

```text
photo-atlas import "path/to/photos" --trip "Yosemite"
photo-atlas index
photo-atlas serve
photo-atlas export exports/photo-atlas
```

I give both devices the same trip name. I skip index without AI. I can also index, pause and resume inside the viewer. I update the index after imports or fixes. Search ranks my filtered photos. Similar photos excludes the starting shot.

I use `photo-atlas analyze` for a summary. I check the matching details and clock evidence before approving an offset. A shared view can span minutes or kilometers. I confirm or fix uncertain pins. Videos have metadata only. Sony ARW uses embedded previews. JPEG and HEIC work directly.

## Privacy and limits

I keep my database, previews and model in `~/.photo-atlas`. Originals stay untouched. Only `photo-atlas xmp` writes sidecars inside the library.

I copy `publish.example.toml` to `~/.photo-atlas/publish.toml` and set exclusion circles. With zones, unlocated photos stay out. I confirm visual-only pins before publishing. I review **Public photos** and replace the whole published folder. JPEGs omit GPS. The map uses a 1 km grid by default. Images and older commits can still reveal places.

MapLibre GL JS 6.17.0 (BSD-3-Clause) ships locally. OpenFreeMap receives map-area requests. The public gallery uses Google Fonts.
