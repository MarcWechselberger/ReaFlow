"""ReaFlow - OLED-Hardwaretest für die Basisstation.

Läuft auf dem ESP32, ohne Funk und ohne Sensorknoten. Auf dem Board müssen
oled.py, logo.py, ui.py, cycle_fsm.py, config.py, protocol.py und
receiver.py liegen.

Ausführen vom PC aus (die Datei wird nicht aufs Board kopiert):
    mpremote run tools/test_oled.py

Schritte:
    1. I2C-Bus scannen         -> Adresse 0x3c (oder 0x3d) muss auftauchen
    2. Rahmen + Text zeichnen  -> alle vier Rahmenkanten müssen sichtbar sein
    3. Startlogo               -> Logo und Textzeile "CPR-Feedback"
    4. Anzeige mit Testwerten  -> Bildschirm wie im Normalbetrieb, Zeile
                                  "Serie" weiß hinterlegt
    5. Auswertung              -> 8 Zeilen mit den Kennzahlen
"""

import time

from machine import I2C, Pin

import cycle_fsm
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

print("3) Startlogo ...")
d = ui.Display(fb, cycle_fsm.CycleFSM(ticks_diff=time.ticks_diff),
               ticks_diff=time.ticks_diff)
d.show_logo()
print("   Logo oben, darunter 'CPR-Feedback'.")
time.sleep(3)
d.splash()
time.sleep(2)


def feed(packet):
    """Wie main.py: erst Zustandsmaschine, dann Anzeige."""
    now = time.ticks_ms()
    node = ("Kompression" if packet.typ == protocol.TYP_COMPRESSION
            else "Beatmung")
    ev = Event(node, packet, now, 0, False)
    d.fsm.on_event(ev)
    d.on_event(ev)
    return now


def show_expected():
    now = time.ticks_ms()
    d.render(now)
    lines, inverted = d.lines(now)
    print("   Erwartet:")
    for i, line in enumerate(lines):
        print("   |%-16s|%s" % (line, "  <- invertiert" if i in inverted else ""))


print("4) Live-Anzeige mit Testwerten ...")
# Beatmung zuerst: danach beginnt mit der ersten Kompression die Serie
feed(protocol.unpack(protocol.ventilation(1, 0, 470, 940)))
for i in range(12):
    feed(protocol.unpack(protocol.compression(i, 0, 50 + i, 110,
                                              not_released=(i == 11))))
    time.sleep_ms(20)
show_expected()
print("   Zeile 'Serie' sollte weiß hinterlegt sein (nicht entlastet).")
time.sleep(4)

print("   Ausfall Beatmung simulieren ...")
d.on_timeout("Beatmung")
time.sleep_ms(ui.REFRESH_MS)
d.render(time.ticks_ms())
print("   Statuszeile sollte jetzt 'Beat --' zeigen.")
time.sleep(3)

print("5) Auswertung ...")
d.fsm.finish()
time.sleep_ms(ui.REFRESH_MS)
show_expected()
print("   8 Zeilen ohne Trennlinien, nichts abgeschnitten.")
print("Fertig.")
