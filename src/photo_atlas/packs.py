"""Private PMTiles v3 pack management. The viewer never downloads a pack."""
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import struct
import sys
import tempfile
from urllib.request import Request, urlopen
import zlib

from . import __version__

SOURCE = "https://bundle.tiles.coalition.space"
KINDS = {1: "vector", 2: "PNG", 3: "JPEG", 4: "WebP", 5: "AVIF"}
LIMIT = 4 * 1024**2
BLOCK = 1024**2
ID = re.compile(r"([a-z0-9-]{1,64})-([0-9a-f]{64})\.pmtiles")


def linked(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def folder(root):
    base = root / "maps"
    if linked(base) or base.resolve().parent != root.resolve():
        raise ValueError("Use an unlinked library maps folder.")
    return base


def unpack(data, method):
    if method == 2:
        gz = zlib.decompressobj(31)
        data = gz.decompress(data, LIMIT + 1)
        if not gz.eof:
            raise ValueError("Incomplete or oversized map directory.")
    if len(data) > LIMIT:
        raise ValueError("Oversized map metadata.")
    return data


def validate_root(buf, leaves, tiles):
    """Validate the column-encoded index without reading the tile body."""
    stream = iter(buf)
    def number():
        value = 0
        for shift in range(0, 56, 7):
            b = next(stream)
            value |= (b & 127) << shift
            if b < 128:
                return value
        raise ValueError("Map directory integer too large.")

    count = number()
    if not 0 < count <= len(buf)//4:
        raise ValueError("Invalid root directory length.")
    for i in range(count):
        if number() == 0 and i:
            raise ValueError("Duplicate map tile ID.")
    runs = [number() for _ in range(count)]
    lengths = [number() for _ in range(count)]
    end = 0
    for i, (run, size) in enumerate(zip(runs, lengths)):
        offset = number()
        if not size or (not offset and not i):
            raise ValueError("Invalid map directory.")
        end = (offset-1 if offset else end) + size
        if end > (tiles if run else leaves):
            raise ValueError("Map tile outside archive.")


def inspect(path):
    if linked(path) or not path.is_file():
        raise ValueError("Choose a regular PMTiles file.")
    with path.open("rb") as stream:
        length = os.fstat(stream.fileno()).st_size
        h = stream.read(127)
        if len(h) != 127 or h[:8] != b"PMTiles\x03":
            raise ValueError("Choose a PMTiles v3 archive.")
        sections = [struct.unpack_from("<QQ", h, i) for i in (8, 24, 40, 56)]
        (r, rl), (m, ml), (_, ll), (_, tl) = sections
        ranges = sorted((start, start+n) for start, n in sections if n)
        if (not rl or not tl or r+rl > 16384 or ml > LIMIT or ranges[0][0] < 127
                or ranges[-1][1] > length or any(a[1] > b[0] for a,b in zip(ranges,ranges[1:]))):
            raise ValueError("Invalid or truncated PMTiles sections.")
        internal, compression, kind, low, high = h[97:102]
        if internal not in (1, 2) or compression not in (0, 1, 2) or kind not in KINDS:
            raise ValueError("Use MVT, PNG, JPEG, WebP or AVIF with gzip or no compression.")
        bounds = [x/1e7 for x in struct.unpack_from("<4i", h, 102)]
        w, s, e, n = bounds
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90 and low <= high <= 26):
            raise ValueError("Invalid map bounds or zoom levels.")
        try:
            stream.seek(r)
            validate_root(unpack(stream.read(rl), internal), ll, tl)
            meta = {}
            if ml:
                stream.seek(m)
                meta = json.loads(unpack(stream.read(ml), internal))
            layers = meta.get("vector_layers", [])
            if not isinstance(layers, list):
                raise ValueError
            ids = [p["id"] for p in layers if isinstance(p, dict) and isinstance(p.get("id"), str)
                   and re.fullmatch(r"[\w .:-]{1,96}", p["id"])][:128]
        except (StopIteration, zlib.error, TypeError, AttributeError, ValueError, RecursionError) as exc:
            raise ValueError("Invalid PMTiles root directory or metadata.") from exc
        return dict(size=length, bounds=bounds, kind=KINDS[kind], layers=ids, low=low, high=high)


def installed(root):
    result = []
    for path in sorted(folder(root).glob("*.pmtiles")):
        match = ID.fullmatch(path.name)
        if not match:
            continue
        try:
            info = inspect(path)
        except (OSError, ValueError) as exc:
            print(f"Skipped {path.name}: {exc}", file=sys.stderr)
            continue
        result.append(dict(info, name=match[1], id=match[2]))
    return result


def slug(value):
    return re.sub("[^a-z0-9]+", "-", value.lower()).strip("-")[:64] or "region"


def size_text(n):
    return f"{n/1e6:,.2f} MB ({n:,} bytes)"


def transfer(root, name, stream, size, progress=False):
    from .jobs import progress as report
    base = folder(root)
    base.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(base).free < size:
        raise ValueError("Not enough space in the library.")
    digest = sha256()
    received = 0
    last = -1
    with tempfile.TemporaryDirectory(dir=base) as temp:
        staging = Path(temp) / "map.part"
        with staging.open("xb") as out:
            while chunk := stream.read(BLOCK):
                received += len(chunk)
                report("Saving offline map",received,size)
                if received > size:
                    raise ValueError("Pack exceeds advertised size. Try again.")
                out.write(chunk)
                digest.update(chunk)
                pct = received*100//size
                if progress and last != pct:
                    last = pct
                    print(f"\rDownloading {pct}%  ", end="", file=sys.stderr, flush=True)
        if progress:
            print(file=sys.stderr)
        if received != size:
            raise ValueError("Incomplete map. Retry the download.")
        inspect(staging)
        key = digest.hexdigest()
        prior = next(base.glob(f"*-{key}.pmtiles"), None)
        if prior and ID.fullmatch(prior.name) and not linked(prior):
            name = ID.fullmatch(prior.name)[1]
        target = base / f"{slug(name)}-{key}.pmtiles"
        if linked(target):
            raise ValueError("Cannot replace a linked map.")
        os.replace(staging, target)
    return f"Installed {slug(name)} · {size_text(size)} · {key[:12]}"


def import_pack(root, path):
    path = path.expanduser()
    inspect(path)
    with path.open("rb") as src:
        return transfer(root, path.stem, src, os.fstat(src.fileno()).st_size)


def fetch(url):
    return urlopen(Request(url, headers={"User-Agent": f"Photo-Atlas/{__version__} (offline map downloader)",
                                        "Accept-Encoding": "identity"}), timeout=60)


def regions():
    with fetch(SOURCE + "/metadata.json") as response:
        payload = response.read(LIMIT+1)
    if len(payload) > LIMIT:
        raise ValueError("Unexpected map catalog size.")
    result = {}
    data = json.loads(payload)
    if isinstance(data, list):
        for region in data:
            if not isinstance(region, dict):
                continue
            name = region.get("slug")
            size, url = region.get("fileSizeBytes"), region.get("url")
            if (isinstance(name, str) and slug(name) == name and type(size) is int and size > 127
                    and isinstance(url, str) and region.get("format") == "pmtiles"
                    and re.fullmatch(re.escape(SOURCE) + r"/bundles/[\w./-]+\.pmtiles", url)):
                result[name] = size, url
    if not result:
        raise ValueError("No usable regional maps found. Import a local .pmtiles file instead.")
    return result


def download(root, region, *, check=False, yes=False):
    name = slug(region)
    entry = regions().get(name)
    if not entry:
        raise ValueError("Unknown region. Run photo-atlas maps regions for available names.")
    size, url = entry
    print(f"{name} · {size_text(size)}\n{url}", flush=True)
    if check:
        return "Size check only."
    if not yes:
        try:
            if input("Download to the private library? [y/N] ").strip().lower() not in ("y","yes"):
                return "Cancelled."
        except EOFError:
            return "Cancelled."
    with fetch(url) as response:
        expected = response.headers.get("Content-Length")
        if response.status != 200 or (expected and int(expected) != size):
            raise ValueError("Map size changed or server sent a partial response. Try again later.")
        return transfer(root, name, response, size, True)


def commands(parser):
    group = parser.add_parser("maps", help="manage private offline maps").add_subparsers(
        dest="operation", required=True)
    group.add_parser("list", help="show installed packs")
    group.add_parser("regions", help="check the free catalog online")
    group.add_parser("import", help="copy PMTiles v3 files into the library").add_argument(
        "files", nargs="+", type=Path)
    get = group.add_parser("download", help="check size and download one catalog region")
    get.add_argument("region")
    flags = get.add_mutually_exclusive_group()
    flags.add_argument("--check", action="store_true", help="only show size")
    flags.add_argument("--yes", action="store_true", help="skip the confirmation prompt")


def run(root, args):
    try:
        if args.operation == "list":
            packs = installed(root)
            if not packs:
                print("No maps installed. Run photo-atlas maps regions or maps import.")
            for p in packs:
                print(f"{p['name']} · {p['kind']} · z{p['low']}–{p['high']} · "
                      f"{size_text(p['size'])} · {p['id'][:12]}")
        elif args.operation == "import":
            for path in args.files:
                print(import_pack(root, path))
        elif args.operation == "regions":
            for name, (size, _) in sorted(regions().items()):
                print(f"{name:24} {size_text(size)}")
        else:
            print(download(root, args.region, check=args.check, yes=args.yes))
    except (HTTPException, OSError) as exc:
        raise ValueError(f"Map transfer failed: {exc}. Check connectivity or import a local file.") from exc


def byte_range(value, size):
    """A single inclusive HTTP byte range, or None for an unsatisfiable request."""
    if value is None:
        return 0, size-1
    match = re.fullmatch(r"bytes=(\d{0,20})-(\d{0,20})", value.strip())
    if not match:
        return None
    a, b = match.groups()
    if not a:
        return (max(0, size-int(b)), size-1) if b and int(b) else None
    first = int(a)
    last = min(int(b), size-1) if b else size-1
    return (first, last) if first <= last else None


def serve_pack(handler, root, info):
    """Only previously inventoried content hashes are reachable by the browser."""
    try:
        path = folder(root) / f"{info['name']}-{info['id']}.pmtiles"
        if linked(path) or not path.is_file() or path.stat().st_size != info["size"]:
            raise ValueError
        src = path.open("rb")
    except (OSError, ValueError):
        handler.send_error(404)
        return
    with src:
        size = info["size"]
        etag = '"' + info["id"] + '"'
        request = handler.headers.get("Range") if handler.headers.get("If-Range", etag) == etag else None
        bounds = byte_range(request, size)
        if not bounds:
            handler.send_response(416)
            handler.send_header("Content-Range", f"bytes */{size}")
            handler.send_header("Content-Length", "0")
            handler.end_headers()
            return
        first, last = bounds
        length = last - first + 1
        handler.send_response(206 if request else 200)
        handler.send_header("Content-Type", "application/vnd.pmtiles")
        handler.send_header("Content-Length", str(length))
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Cache-Control", "private, no-store")
        handler.send_header("ETag", etag)
        handler.send_header("X-Content-Type-Options", "nosniff")
        if request:
            handler.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        handler.end_headers()
        if handler.command == "HEAD":
            return
        src.seek(first)
        while length:
            data = src.read(min(length, BLOCK))
            if not data:
                return
            try:
                handler.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return
            length -= len(data)
