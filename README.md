# Photo Atlas 9.0.0

My camera photos have no location, but the phone photos from the same trip do. I use Photo Atlas to fill in approximate locations on copies of my camera photos before I share them.

## Install

I download the installer for my computer from [Releases](https://github.com/jamieli1201/photo-atlas/releases). Both installers include Python and ExifTool. The source ZIP is for development.

- **Apple Silicon Mac** — I open the DMG and drag Photo Atlas to Applications. For an unsigned build I trust, I right-click the app and choose **Open**. If macOS blocks it, I look under **System Settings → Privacy & Security → Open Anyway**.
- **Windows x64** — I run the installer. If SmartScreen shows “Windows protected your PC” for an unsigned build I trust, **More info** shows the filename and **Run anyway**.

## How I use it

1. I put camera and phone photos in one folder. Subfolders are fine. At least one photo needs GPS.
2. I drop the folder into Photo Atlas or click **Choose folder**. I can click a pin to see photos.
3. I click **Export to Downloads**. Finder or Explorer opens the new folder, for example `Yosemite (with locations)`. Repeat exports get ` 2`, ` 3` and so on.
4. I click **Drop another folder** or quit.

## What gets copied

My originals stay untouched. Photo Atlas handles JPEG, HEIC, HEIF, HIF, Sony ARW, MOV and MP4. It copies other files and empty folders too. It skips links and reports unreadable items.

Existing GPS stays as recorded. The app uses capture times and recorded time zones across all days. It estimates a straight line between known positions and uses the nearest endpoint outside that range. A wrong camera time or long gap can put a photo miles away.

Photos without a usable time or a safe GPS write keep their original bytes. If nothing has GPS, I still get a copy. I need enough free space for the folder and temporary edits.

## Privacy

The app keeps no trip history. Photos stay local. OpenFreeMap receives requests for the area shown. Offline, pins appear on a grid. Copies contain exact GPS tags and retain personal metadata.

## SETUP from source

I use Python 3.11 or newer. For source installs I install ExifTool separately. Without it, I can preview locations and copy unchanged files.

Mac

```sh
brew install exiftool
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[desktop]"
photo-atlas app
```

Windows PowerShell

```powershell
winget install --id OliverBetz.ExifTool -e
# Reopen PowerShell in this folder.
py -3.12 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;" + $env:Path
python -m pip install -e ".[desktop]"
photo-atlas app
```

I can also run `photo-atlas demo`, `photo-atlas app --self-test`, `photo-atlas export "path/to/folder"` or `photo-atlas --version`.

Bundled assets include MapLibre GL JS 6.17.0 (BSD-3-Clause) and Public Sans (SIL OFL 1.1). License files sit beside them.
