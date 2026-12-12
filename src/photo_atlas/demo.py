"""Generate small, deterministic synthetic photos with real EXIF fields."""
import math
import random
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PIL.TiffImagePlugin import IFDRational

START = datetime(2026, 6, 18, 9, 0)
ERROR = timedelta(hours=3, seconds=6)
STOPS = [
    (37.7156, -119.6772), (37.7179, -119.6652), (37.7288, -119.6288),
    (37.7391, -119.5982), (37.7420, -119.5738)
]


def degrees(value):
    minutes, seconds = divmod(round(abs(value) * 3600000), 60000)
    deg, mins = divmod(minutes, 60)
    return IFDRational(deg), IFDRational(mins), IFDRational(seconds, 1000)


def scene(index: int) -> Image.Image:
    """A synthetic layered mountain scene for testing thumbnail selection."""
    rng = random.Random(index)
    sky, haze, ridge, pines = [
        ("#f7d59f", "#df9f6a", "#995f52", "#383445"),
        ("#accfdb", "#8caeb9", "#476a82", "#183848"),
        ("#eac7ba", "#bc959b", "#79667f", "#373658"),
        ("#cce0d4", "#8bb9aa", "#467573", "#183943"),
    ][index % 4]
    image = Image.new("RGB", (720, 480), sky)
    draw = ImageDraw.Draw(image)
    x = rng.randrange(100, 620)
    draw.ellipse((x - 48, 66, x + 48, 162), "#fff4d0")
    for y, color in [(166, haze), (250, ridge), (350, pines)]:
        phase = rng.random() * 6
        line = [(j, int(y + math.sin(j / 80 + phase) * 55 + rng.uniform(-24, 24)))
                for j in range(0, 721, 18)]
        draw.polygon(line + [(720, 480), (0, 480)], color)
    for x in range(0, 720, 16):
        top = rng.randrange(265, 425)
        draw.polygon([(x, top), (x - 25, 445), (x + 25, 445)], pines)
    return image


def landmark(index):
    image = scene(index)
    draw = ImageDraw.Draw(image)
    rng = random.Random(index)
    label = ["VALLEY LOOP", "TUNNEL VIEW", "EAGLE PEAK", "FALLS TRAIL", "NORTH DOME"][index]
    for x in (150, 550):
        draw.rectangle((x, 220, x + 22, 480), "#593f2a")
    draw.rounded_rectangle((81, 98, 639, 328), 12, "#533c28", "#fffbe0", 6)
    draw.text((360, 172), label, font=ImageFont.load_default(60), anchor="mm", fill="#fffbe0")
    draw.line((105, 215, 615, 215), fill="#fffbe0", width=3)
    draw.text((350, 270), f"Trail {index+1}     {rng.randint(2, 9)}.{index} mi    >",
              font=ImageFont.load_default(40), anchor="mm", fill="#fffbe0")
    return image


def generate(folder: Path, *, ai=False):
    folder.mkdir(parents=True, exist_ok=True)

    def write(name, time, index, point=None):
        path = folder / (name + ".jpg")
        exif = Image.Exif()
        exif[271] = "Synthetic"
        exif[272] = "Demo Phone" if point else "Demo Camera"
        exif[34665] = {
            36867: time.strftime("%Y:%m:%d %H:%M:%S"),
            33434: IFDRational(1, 250), 33437: IFDRational(4),
            34855: 100, 37386: IFDRational(24 if point else 70),
            42036: "24 mm" if point else "24-70 mm",
        }
        if point:
            lat, lon = point
            exif[34853] = {1: "N" if lat >= 0 else "S", 2: degrees(lat),
                           3: "E" if lon >= 0 else "W", 4: degrees(lon)}
        try:
            with path.open("xb") as stream:
                image = landmark(index) if ai and index < 5 else scene(index)
                if ai and point is None and index < 5:
                    image = image.rotate(2).crop((28, 18, 700, 460))
                image.save(stream, "JPEG", quality=86, exif=exif)
        except FileExistsError:
            pass

    for i, point in enumerate(STOPS):
        moment = START + timedelta(minutes=[0, 13, 47, 69, 94][i])
        write(f"Phone-{i+1}a", moment, i, point)
        write(f"Phone-{i+1}b", moment + timedelta(seconds=70), i + (30 if ai else 1), point)
        write(f"Camera-{i+1}a", moment + ERROR, i)
        write(f"Camera-{i+1}b", moment + ERROR + timedelta(seconds=35), i + 8)
    for i in range(3):
        write(f"Unknown-{i+1}", START + ERROR + timedelta(days=2, hours=i), i + 20)


def explorer(root):
    """A second visit, an evening stay and a timed drive with a recording gap."""
    from contextlib import closing
    from . import gpx, library
    db = root / "library"
    folder = root / "autumn"
    folder.mkdir(exist_ok=True)
    start = datetime(2026, 10, 10, 17)
    route = [(0, STOPS[0]), (480, STOPS[0]), (1200, STOPS[1]), (1620, STOPS[1]),
             (1860, STOPS[2]), (2220, STOPS[2]), (2460, STOPS[3]), (2700, STOPS[4]),
             (3300, STOPS[4]), (14*3600, STOPS[4]), (14*3600+480, STOPS[4])]
    for i, (delay, (lat, lon)) in enumerate(route):
        path = folder / f"Return-{i+1:02}.jpg"
        exif = Image.Exif()
        exif[272] = "Demo Phone"
        exif[34665] = {
            36867: (start+timedelta(seconds=delay)).strftime("%Y:%m:%d %H:%M:%S"),
            33434: IFDRational(1, 500), 33437: IFDRational(28 if i % 2 else 56, 10),
            34855: 200 if i % 2 else 400, 37386: IFDRational(70 if i < 4 else 35),
            42036: "24-70 mm",
        }
        exif[34853] = {1: "N", 2: degrees(lat), 3: "W", 4: degrees(lon)}
        if not path.exists():
            with path.open("xb") as stream:
                scene(40+i).save(stream, "JPEG", quality=86, exif=exif)
    library.import_files(db, library.scan(folder, db), trip="Autumn return")

    def track(name, base, schedule, trip):
        path = root / (name+".gpx")
        if not path.exists():
            xml = ['<gpx version="1.1" creator="Photo Atlas"><trk><trkseg>']
            for (t, a), (u, b) in zip(schedule, schedule[1:]):
                if name == "return" and t == 2460:
                    continue  # A missing recording between two public viewpoints.
                step = u-t if u-t >= 3600 or (name == "return" and t == 2220) else 15
                for dt in range(t, u, step):
                    f = (dt-t)/(u-t)
                    lat = a[0] + (b[0]-a[0])*f
                    if a != b:
                        lat += .001 * math.sin(f * math.pi * 2)
                    lon = a[1] + (b[1]-a[1])*f
                    when = base + timedelta(hours=7, seconds=dt)
                    xml.append(f'<trkpt lat="{lat}" lon="{lon}"><time>{when.isoformat()}Z</time></trkpt>')
            dt, (lat, lon) = schedule[-1]
            when = base + timedelta(hours=7, seconds=dt)
            xml.append(f'<trkpt lat="{lat}" lon="{lon}"><time>{when.isoformat()}Z</time></trkpt>')
            xml.append("</trkseg></trk></gpx>")
            with path.open("x", encoding="utf-8") as stream:
                stream.write("".join(xml))
        gpx.ingest(db, [path], trip, "-07:00")

    track("valley", START, [(m*60+s, STOPS[i]) for i, m in enumerate([0, 13, 47, 69, 94])
                            for s in (0, 120)], "Demo trip")
    track("return", start, route, "Autumn return")
    with closing(library.connect(db)) as conn, conn:
        conn.execute("""INSERT OR IGNORE INTO ratings SELECT id, 5 FROM media
                     WHERE name IN ('Return-01.jpg','Phone-2a.jpg','Return-06.jpg')""")
