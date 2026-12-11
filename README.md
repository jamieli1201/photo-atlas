# Photo Atlas · V1

I use Photo Atlas to browse a trip by place and capture time. I point it at a folder of JPEG, HEIC, Sony ARW, MP4 or MOV files. It builds a local catalog and shows recorded locations on a map. I can pick a pin to filter the filmstrip or select a geotagged photo to center the map.

## SETUP

I use Python 3.11 or newer. From the unzipped repo folder, I run the block for my computer.

### Mac (including Apple Silicon)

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

In a new terminal I repeat the activation or Path line from this directory. ExifTool takes priority when visible on PATH. I can check the actual reader under each preview. V1 uses the CPU. GPU setup belongs to V4.

## Four commands

```text
photo-atlas demo
photo-atlas import "path/to/my/trip"
photo-atlas analyze
photo-atlas serve
```

The demo opens a separate library with 23 synthetic photos. I press Ctrl+C before running the next command. I replace the example path with my folder. Import scans subfolders and skips unchanged files. Analyze reports metadata coverage. Serve opens the browser and prints the local address. I reload after imports.

## Privacy and limits

My originals stay untouched. SQLite stores paths, metadata and thumbnail bytes under `~/.photo-atlas`. I can put `--library "path/to/catalog"` before a command to choose another folder. The viewer binds to loopback. OpenFreeMap receives requests for visible map areas. A coordinate grid works without tiles.

Video support covers metadata only. The Python video reader handles common timestamps, duration and some location tags. ARW previews require embedded JPEGs. Undated items sort last. I use recorded device time, so the demo camera appears 3 hours and 6 seconds late. Missing GPS stays empty. Reimporting updates changed paths but keeps old records if I move or delete originals.
