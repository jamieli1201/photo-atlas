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
