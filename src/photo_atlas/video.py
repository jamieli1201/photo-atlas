"""Read a small subset of QuickTime/MP4 metadata without reading video frames."""
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO, Iterator


def atoms(stream: BinaryIO, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """Yield bounded payload ranges, including large-size boxes."""
    while start + 8 <= end:
        stream.seek(start)
        header = stream.read(8)
        if len(header) != 8:
            return
        size = int.from_bytes(header[:4], "big")
        if size == 1:
            size = int.from_bytes(stream.read(8), "big")
        elif size == 0:
            size = end - start
        payload = stream.tell()
        if start + size > end or start + size < payload:
            return
        yield header[4:], payload, start + size
        start += size


def read_video(path: Path) -> dict:
    result = {}
    with path.open("rb") as stream:
        for tag, begin, end in atoms(stream, 0, path.stat().st_size):
            if tag != b"moov":
                continue
            for name, first, last in atoms(stream, begin, end):
                stream.seek(first)
                if name == b"mvhd":
                    data = stream.read(min(32, last - first))
                    width = 8 if data[:1] == b"\x01" else 4
                    scale_at = 4 + 2 * width
                    if len(data) < scale_at + 4 + width:
                        continue
                    created = int.from_bytes(data[4:4 + width], "big")
                    if 0 < created < 200_000_000_000:
                        date = datetime(1904, 1, 1) + timedelta(seconds=created)
                        result["CreateDate"] = date.strftime("%Y:%m:%d %H:%M:%S")
                        result["OffsetTimeOriginal"] = "+00:00"
                    scale = int.from_bytes(data[scale_at:scale_at + 4], "big")
                    if scale:
                        start = scale_at + 4
                        result["Duration"] = int.from_bytes(data[start:start + width], "big") / scale
                elif name in (b"udta", b"meta"):
                    data = stream.read(min(last - first, 2_000_000))
                    if b"\xa9xyz" in data or b"location.ISO6709" in data:
                        coords = re.search(rb"([+-]\d{2}\.\d+)([+-]\d{3}\.\d+)", data)
                        if coords:
                            result["GPSLatitude"], result["GPSLongitude"] = map(float, coords.groups())
            break
    return result
