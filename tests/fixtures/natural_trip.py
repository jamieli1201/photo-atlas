"""Claude review fixture: a natural Yosemite day (6 stops, Sony clock +3h 0m 42s, shots spread across each stop,
no near-simultaneous phone/camera pairs). Usage: python tests/fixtures/natural_trip.py OUT_DIR [SEED]. Seeds 7, 11, 23 all fail in 8.1.0 part 1."""
import csv, math, random, sys
from datetime import datetime, timedelta
from pathlib import Path
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
import pillow_heif
from photo_atlas import demo
pillow_heif.register_heif_opener()
random.seed(int(sys.argv[2]) if len(sys.argv) > 2 else 7)
out = Path(sys.argv[1]); phone_dir = out/"iPhone"; sony_dir = out/"Sony a7R VI"; gpx_dir = out/"Optional - GPX hike track"
for d in (phone_dir, sony_dir, gpx_dir): d.mkdir(parents=True, exist_ok=True)
STOPS = [("Tunnel View", 37.71590, -119.67740, "08:05", 18),
         ("El Capitan Meadow", 37.72400, -119.63650, "09:10", 25),
         ("Swinging Bridge", 37.72900, -119.59450, "10:20", 20),
         ("Cook's Meadow", 37.74450, -119.58750, "11:30", 30),
         ("Lower Yosemite Fall", 37.74950, -119.59600, "12:40", 35),
         ("Mirror Lake", 37.74650, -119.55100, "14:30", 40)]
DAY = datetime(2026, 6, 14)
CLOCK = timedelta(hours=3, seconds=42)   # Sony left on Michigan time, plus 42 s of drift
def dms(v):
    v = abs(v); d = int(v); m = int((v-d)*60); s = round(((v-d)*60-m)*60, 2)
    return (IFDRational(d), IFDRational(m), IFDRational(int(s*100), 100))
def jitter(lat, lon, metres):
    a = random.uniform(0, 2*math.pi); r = random.uniform(0, metres)
    return lat + r*math.cos(a)/111320, lon + r*math.sin(a)/(111320*math.cos(math.radians(lat)))
def save(path, img, when, *, phone, lat=None, lon=None, focal=None):
    exif = Image.Exif()
    exif[271] = "Apple" if phone else "SONY"
    exif[272] = "iPhone 17 Pro" if phone else "ILCE-7RM6"
    ifd = {36867: when.strftime("%Y:%m:%d %H:%M:%S"), 33434: IFDRational(1, random.choice([125, 250, 500, 1000])),
           33437: IFDRational(18, 10) if phone else IFDRational(random.choice([40, 56, 80, 110]), 10),
           34855: random.choice([50, 100, 200]) if phone else random.choice([100, 160, 200, 400]),
           37386: IFDRational(focal or (24 if phone else random.choice([24, 35, 50, 70, 70, 70])))}
    if phone:
        ifd[36881] = "-07:00"; ifd[42036] = "iPhone 17 Pro back triple camera 6.86mm f/1.78"
    else:
        ifd[42036] = "FE 24-70mm F2.8 GM II"
    exif[34665] = ifd
    if lat is not None:
        exif[34853] = {1: "N", 2: dms(lat), 3: "W", 4: dms(lon), 5: 0, 6: IFDRational(1200)}
    if path.suffix.upper() == ".HEIC":
        img.save(path, format="HEIF", quality=80, exif=exif.tobytes())
    else:
        img.save(path, "JPEG", quality=88, exif=exif)
answers = []; ip = 4100; dsc = 2300; idx = 0
for s, (name, lat, lon, hhmm, minutes) in enumerate(STOPS):
    h, m = map(int, hhmm.split(":")); t0 = DAY.replace(hour=h, minute=m)
    look = demo.landmark(s) if s in (0, 3) else demo.scene(idx)
    for k in range(random.randint(3, 5)):
        when = t0 + timedelta(minutes=random.uniform(0, minutes))
        plat, plon = jitter(lat, lon, 25)
        ext = ".HEIC" if k % 2 else ".JPG"
        save(phone_dir/f"IMG_{ip}{ext}", (look if k == 0 else demo.scene(idx+k)), when, phone=True, lat=plat, lon=plon); ip += 1
    for k in range(random.randint(8, 12)):
        when = t0 + timedelta(minutes=random.uniform(0, minutes))
        burst = 3 if k == 2 else 1
        for b in range(burst):
            tl, tn = jitter(lat, lon, 40)
            img = (look.rotate(2).crop((20, 14, 700, 460)) if k == 0 and s in (0, 3) else demo.scene(idx+20+k))
            w = when + timedelta(seconds=b*0.4)
            f = sony_dir/f"DSC0{dsc}.JPG"
            save(f, img, w + CLOCK, phone=False)
            answers.append([f.name, round(tl, 5), round(tn, 5), w.strftime("%Y-%m-%d %H:%M:%S"), name]); dsc += 1
    idx += 7
# Walking Cook's Meadow -> Lower Yosemite Fall with only the camera out (between two phone stops)
for k in range(5):
    w = DAY.replace(hour=12, minute=0) + timedelta(minutes=k*8)   # walk matches the GPX track timing
    f = (w - DAY.replace(hour=11, minute=55)).total_seconds() / 2580
    lat = 37.74450 + (37.74950-37.74450)*f + 0.0004*math.sin(f*9); lon = -119.58750 + (-119.59600+119.58750)*f
    fn = sony_dir/f"DSC0{dsc}.JPG"; save(fn, demo.scene(90+k), w + CLOCK, phone=False)
    answers.append([fn.name, round(lat, 5), round(lon, 5), w.strftime("%Y-%m-%d %H:%M:%S"), "Walk to Lower Yosemite Fall"]); dsc += 1
# Next morning: camera only, no phone photos nearby -> should stay Unknown
for k in range(4):
    w = DAY + timedelta(days=1, hours=6, minutes=10+k*9)
    fn = sony_dir/f"DSC0{dsc}.JPG"; save(fn, demo.scene(110+k), w + CLOCK, phone=False)
    answers.append([fn.name, "", "", w.strftime("%Y-%m-%d %H:%M:%S"), "Sunrise, no phone photos (should stay Unknown)"]); dsc += 1
# GPX: afternoon hike Cook's Meadow -> Lower Fall -> Mirror Lake, UTC times
pts = [(37.74450, -119.58750, "11:30"), (37.74450, -119.58750, "11:55"), (37.74950, -119.59600, "12:38"), (37.74950, -119.59600, "13:15"), (37.74650, -119.55100, "14:28"), (37.74650, -119.55100, "15:10")]
xml = ['<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="Test trip"><trk><name>Valley loop</name><trkseg>']
for (a, b, ta), (c, d, tb) in zip(pts, pts[1:]):
    t1 = DAY.replace(hour=int(ta[:2]), minute=int(ta[3:])); t2 = DAY.replace(hour=int(tb[:2]), minute=int(tb[3:]))
    n = int((t2-t1).total_seconds()//20)
    for i in range(n):
        f = i/n; when = t1 + timedelta(seconds=20*i) + timedelta(hours=7)
        xml.append(f'<trkpt lat="{a+(c-a)*f+0.0004*math.sin(f*9):.6f}" lon="{b+(d-b)*f:.6f}"><time>{when:%Y-%m-%dT%H:%M:%S}Z</time></trkpt>')
xml.append("</trkseg></trk></gpx>"); (gpx_dir/"valley-loop.gpx").write_text("\n".join(xml))
with (out/"answer-key.csv").open("w", newline="") as fh:
    w = csv.writer(fh); w.writerow(["sony_file", "true_lat", "true_lon", "true_local_time_PDT", "where"]); w.writerows(answers)
print(len(list(phone_dir.iterdir())), "iPhone,", len(list(sony_dir.iterdir())), "Sony,", len(answers), "answers")
