"""Manual, stable-channel updates. Nothing here starts an installer."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
import ssl
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, HTTPSHandler, Request
from urllib.error import HTTPError, URLError

from . import __version__
from .jobs import progress

PROJECT = "jamieli1201/photo-atlas"
LATEST = f"https://api.github.com/repos/{PROJECT}/releases/latest"
BASE = f"https://github.com/{PROJECT}/releases/download"
SUFFIX = {"darwin": "macOS-arm64.dmg", "win32": "Windows-x64.exe"}
MAX_SIZE = 2_000_000_000
HOSTS = {
    "api.github.com",
    "github.com",
    "release-assets.githubusercontent.com",
    "objects.githubusercontent.com",
    "github-releases.githubusercontent.com",
}


def trusted(url):
    parsed = urlsplit(url)
    return parsed.scheme == "https" and parsed.netloc in HOSTS


class Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted(newurl):
            raise ValueError("Unexpected update address.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url):
    if not trusted(url):
        raise ValueError("Unexpected update address.")
    context = ssl.create_default_context()
    try:
        import certifi

        context.load_verify_locations(cafile=certifi.where())
    except ImportError:
        pass
    opener = build_opener(Redirects(), HTTPSHandler(context=context))
    request = Request(
        url,
        headers={
            "User-Agent": "Photo-Atlas/" + __version__,
            "Accept": "application/vnd.github+json" if url == LATEST else "application/octet-stream",
        },
    )
    try:
        result = opener.open(request, timeout=30)
    except HTTPError as exc:
        if exc.code in (403, 429):
            raise ValueError("GitHub is limiting requests. Try again later.") from exc
        if exc.code == 404:
            raise ValueError("No published release or installer found.") from exc
        raise ValueError("GitHub could not provide the update. Try again later.") from exc
    except (URLError, TimeoutError) as exc:
        raise ValueError("Could not reach GitHub. Check your connection.") from exc
    if result.status != 200 or not trusted(result.geturl()):
        result.close()
        raise ValueError("Invalid update response.")
    return result


def small(url, limit):
    with fetch(url) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Unexpected update response size.")
    return data


def version(tag):
    if not isinstance(tag, str) or not re.fullmatch(
        r"v(?:0|[1-9][0-9]{0,7})(?:\.(?:0|[1-9][0-9]{0,7})){2}", tag
    ):
        raise ValueError("Expected a stable version number.")
    return tuple(map(int, tag[1:].split(".")))


def asset(assets, tag, name, limit):
    hits = [x for x in assets if isinstance(x, dict) and x.get("name") == name]
    url = f"{BASE}/{tag}/{name}"
    if len(hits) != 1 or hits[0].get("browser_download_url") != url:
        raise ValueError("Missing or unexpected release asset.")
    entry = hits[0]
    size = entry.get("size")
    if type(size) is not int or not 0 < size <= limit or entry.get("state") != "uploaded":
        raise ValueError("Incomplete release asset.")
    return entry


@dataclass(frozen=True)
class Release:
    tag: str
    notes: str
    name: str
    size: int
    digest: str

    def summary(self):
        return dict(tag=self.tag, notes=self.notes, name=self.name, size=self.size, sha256=self.digest)


def check():
    progress("Checking GitHub")
    data = json.loads(small(LATEST, 1_000_000))
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise ValueError("No stable release found.")
    tag = data.get("tag_name")
    if version(tag) <= version("v" + __version__):
        return None
    if sys.platform not in SUFFIX:
        raise ValueError("Installers are available on Apple Silicon and Windows x64.")
    name = f"Photo-Atlas-{tag}-{SUFFIX[sys.platform]}"
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise ValueError("No downloads in this release.")
    installer = asset(assets, tag, name, MAX_SIZE)
    manifest = asset(assets, tag, "SHA256SUMS", 16384)
    progress("Reading checksums")
    raw = small(manifest["browser_download_url"], 16384)
    if len(raw) != manifest["size"] or manifest.get("digest") not in (
        None,
        "sha256:" + sha256(raw).hexdigest(),
    ):
        raise ValueError("Invalid checksum list.")
    matches = []
    for line in raw.decode("ascii").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64}) [ *]([a-zA-Z0-9._-]+)", line)
        if not match:
            raise ValueError("Invalid checksum list.")
        if match[2] == name:
            matches.append(match[1].lower())
    if len(matches) != 1 or installer.get("digest") not in (None, "sha256:" + matches[0]):
        raise ValueError("Missing or conflicting installer checksum.")
    return Release(
        tag,
        str(data.get("body") or "No release notes provided.")[:50000],
        name,
        installer["size"],
        matches[0],
    )


def download(release, folder: Path):
    """Only a release resolved by this process can reach this function."""
    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("Choose a download location without symbolic links.")
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / release.name
    if target.is_symlink():
        raise ValueError("Unexpected installer path.")
    with TemporaryDirectory(dir=folder) as stage:
        temp = Path(stage) / "download.part"
        progress("Downloading installer", 0, release.size)
        with fetch(f"{BASE}/{release.tag}/{release.name}") as source, temp.open("xb") as out:
            while chunk := source.read(1024 * 1024):
                if out.tell() + len(chunk) > release.size:
                    raise ValueError("Unexpected installer size.")
                out.write(chunk)
                progress("Downloading installer", out.tell(), release.size)
        progress("Verifying SHA-256")
        digest = sha256()
        with temp.open("rb") as saved:
            while chunk := saved.read(1024 * 1024):
                digest.update(chunk)
                progress("Verifying SHA-256", saved.tell(), release.size)
        if temp.stat().st_size != release.size or digest.hexdigest() != release.digest:
            raise ValueError("Installer verification failed. The download was discarded.")
        progress()
        temp.replace(target)
    return target
