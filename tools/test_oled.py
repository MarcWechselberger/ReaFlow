"""ReaFlow - OLED-Hardwaretest für die Basisstation.

Läuft auf dem ESP32, ohne Funk und ohne Sensorknoten. Auf dem Board müssen
oled.py, ui.py, protocol.py und receiver.py liegen.

Ausführen vom PC aus (die Datei wird nicht aufs Board kopiert):
    mpremote run tools/test_oled.py

Schritte:
    1. I2C-Bus scannen         -> Adresse 0x3c (oder 0x3d) muss auftauchen
    2. Rahmen + Text zeichnen  -> alle vier Rahmenkanten müssen sichtbar sein
    3. Anzeige mit Testwerten  -> Bildschirm wie im Normalbetrieb, Zeile
                                  "Serie" weiß hinterlegt
"""

import time

from machine import I2C, Pin

import protocol
import ui
from receiver import Event

print("1) I2C-Scan an SDA=%d, SCL=%d ..." % (ui.OLED_SDA, ui.OLED_SCL))
i2c = I2C(0, sda=Pin(ui.OLED_SDA), scl=Pin(ui.OLED_SCL), freq=ui.OLED_FREQ)
found = i2c.scan()
print("   gefunden:", [hex(a) for a in found])
if not (0x3C in found or 0x3D in found):
    raise SystemExit("   FEHLER: kein OLED. Verkabelung (SDA/SCL vertauscht?), "
                     "3,3 V und GND prüfen.")

print("2) Rahmen und Text (Chip: %s) ..." % ui.OLED_CHIP)
fb = ui.create_display()
fb.fill(0)
fb.rect(0, 0, 128, 64, 1)
fb.text("ReaFlow", 36, 20, 1)
fb.text("OLED-Test", 28, 36, 1)
t0 = time.ticks_ms()
fb.show()
print("   show() dauerte %d ms" % time.ticks_diff(time.ticks_ms(), t0))
print("   Sind alle 4 Kanten des Rahmens sichtbar? Wenn links/rechts etwas")
print("   fehlt oder Pixelmüll am Rand steht: OLED_CHIP in ui.py ändern.")
time.sleep(4)

print("3) Anzeige mit Testwerten ...")
d = ui.Display(fb, ticks_diff=time.ticks_diff)
d.splash()
time.sleep(2)

for i in range(12):
    d.on_event(Event("Kompression",
                     protocol.unpack(protocol.compression(i, 0, 50 + i, 110,
                                                          not_released=(i == 11))),
                     0, 0, False))
d.on_event(Event("Beatmung",
                 protocol.unpack(protocol.ventilation(1, 0, 470, 940)),
                 0, 0, False))
d.render(time.ticks_ms())
print("   Erwartet:")
for line in d.lines():
    print("   |%-16s|" % line)
print("   Zeile 'Serie' sollte weiß hinterlegt sein (nicht entlastet).")
time.sleep(4)

print("   Ausfall Beatmung simulieren ...")
d.on_timeout("Beatmung")
time.sleep_ms(ui.REFRESH_MS)
d.render(time.ticks_ms())
print("   Statuszeile sollte jetzt 'Beat --' zeigen.")
print("Fertig.")
