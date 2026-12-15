"""Erzeugt das ReaFlow-Startlogo (128x48, 1 Bit) als node_base/logo.py und Vorschau-PNG.

Läuft am PC (CPython), braucht Pillow und die Windows-Schrift Arial Bold:
    pip install pillow
    python tools/make_logo.py node_base/logo.py logo_vorschau.png

Die Zeile "CPR-Feedback" darunter zeichnet ui.py zur Laufzeit mit dem
eingebauten 8x8-Font.
"""
import math
import sys

from PIL import Image, ImageDraw, ImageFont

W, H = 128, 48           # Logo; darunter bleibt Platz für die Textzeile (8x8-Font)
img = Image.new("1", (W, H), 0)
d = ImageDraw.Draw(img)
d.fontmode = "1"         # ohne Kantenglättung -> scharfe Pixel

# --- Herz -------------------------------------------------------------------
r = 11
d.ellipse((4, 6, 4 + 2 * r, 6 + 2 * r), fill=1)
d.ellipse((22, 6, 22 + 2 * r, 6 + 2 * r), fill=1)
d.polygon([(4, 20), (44, 20), (24, 43)], fill=1)

# --- EKG-Linie: Basislinie y=26, im Herz schwarz, außerhalb weiß ---------------
BASE = 29
ecg = [(0, BASE), (9, BASE), (12, BASE - 4), (15, BASE), (18, BASE),
       (22, BASE - 15), (26, BASE + 9), (29, BASE - 3), (32, BASE),
       (46, BASE)]
heart = img.copy()
line = Image.new("1", (W, H), 0)
ImageDraw.Draw(line).line(ecg, fill=1, width=2)
# innerhalb des Herzens invertieren, außerhalb einfach zeichnen
px, hp, lp = img.load(), heart.load(), line.load()
for y in range(H):
    for x in range(W):
        if lp[x, y]:
            px[x, y] = 0 if hp[x, y] else 1

# --- Flusslinie: zwei Atemkurven (die "2" im 30:2-Zyklus) -------------------
pts = []
for x in range(46, 128):
    y = BASE
    for start in (64, 96):                   # zwei Beatmungen
        if start <= x <= start + 26:
            t = (x - start) / 26
            y = BASE - 8 * math.sin(math.pi * t) ** 2
    pts.append((x, round(y)))
d.line(pts, fill=1, width=2)

# --- Schriftzug ----------------------------------------------------------------
font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 17)
text = "ReaFlow"
bbox = d.textbbox((0, 0), text, font=font)
tw = bbox[2] - bbox[0]
x0 = 48 + (W - 48 - tw) // 2 - bbox[0]
d.text((x0, 3 - bbox[1]), text, font=font, fill=1)
print("Schrifthoehe:", bbox[3] - bbox[1]); print("Schriftbreite:", tw, "px, x =", x0 + bbox[0], "bis", x0 + bbox[2])

# --- Ausgabe ---------------------------------------------------------------------
out_py, out_png = sys.argv[1], sys.argv[2]
img.resize((W * 6, H * 6), Image.NEAREST).save(out_png)

px = img.load()
data = bytearray()
for page in range(H // 8):                 # MONO_VLSB: Byte = 8 Pixel senkrecht
    for x in range(W):
        b = 0
        for bit in range(8):
            if px[x, page * 8 + bit]:
                b |= 1 << bit
        data.append(b)

with open(out_py, "w", encoding="utf-8", newline="\n") as f:
    f.write('"""ReaFlow-Startlogo als 1-Bit-Bitmap (MONO_VLSB, %dx%d).\n\n' % (W, H))
    f.write("Erzeugt mit tools/make_logo.py; nicht von Hand bearbeiten.\n")
    f.write("Links Herz mit EKG-Zacke (Kompression), rechts zwei Atemkurven (Beatmung, 30:2).\n")
    f.write('"""\n\n')
    f.write("WIDTH = %d\nHEIGHT = %d\n\n" % (W, H))
    f.write("DATA = (\n")
    for i in range(0, len(data), 16):
        f.write('    b"' + "".join("\\x%02x" % v for v in data[i:i + 16]) + '"\n')
    f.write(")\n")
print("geschrieben:", out_py, len(data), "Byte")
