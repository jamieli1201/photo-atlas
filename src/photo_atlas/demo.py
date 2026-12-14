"""Small synthetic input for the packaged self-test and source demo."""
from PIL import Image
from PIL.TiffImagePlugin import IFDRational


def degrees(value):
    minutes, seconds = divmod(round(abs(value) * 3600000), 60000)
    deg, mins = divmod(minutes, 60)
    return IFDRational(deg), IFDRational(mins), IFDRational(seconds, 1000)


def shot(path, time, gps=None, offset=None, model="iPhone 12 Pro", color="#385d50"):
    tags = Image.Exif()
    tags[272] = model
    if time:
        tags[34665] = {36867: time, **({36881: offset} if offset else {})}
    if gps:
        lat, lon = gps
        tags[34853] = {1: "S" if lat < 0 else "N", 2: degrees(lat),
                       3: "W" if lon < 0 else "E", 4: degrees(lon)}
    Image.new("RGB", (120, 80), color).save(path, "JPEG", exif=tags)


def generate(folder):
    folder.mkdir()
    shot(folder / "first.jpg", "2026:06:18 23:45:00", (37.72, -119.68))
    shot(folder / "middle.jpg", "2026:06:19 00:00:00", model="Sony", color="#cfc496")
    shot(folder / "last.jpg", "2026:06:19 00:15:00", (37.76, -119.58), color="#4a5a73")
    (folder / "notes.txt").write_text("Trip", encoding="utf8")
