"""ReaFlow - LED-Ring-Hardwaretest für die Basisstation.

Läuft auf dem ESP32, ohne Funk und ohne Sensorknoten. Auf dem Board müssen
ledring.py, cycle_fsm.py, config.py, protocol.py und receiver.py liegen.

Ausführen vom PC aus (die Datei wird nicht aufs Board kopiert):
    mpremote run tools/test_ledring.py

Schritte:
    1. Grundfarben rot, grün, blau  -> alle 16 LEDs in derselben Farbe.
                                       Falsche Farben: Ring ist kein GRB-Typ.
    2. Lauflicht von LED 0 aufwärts -> zeigt, wo der Balken beginnt und in
                                       welche Richtung er wächst. Danach
                                       RING_FIRST/RING_REVERSE in ledring.py
                                       so setzen, dass Schritt 3 unten beginnt.
    3. Tiefe 30 / 55 / 70 mm        -> gelber, grüner, roter Balken
    4. Nicht entlastet, 55 mm       -> grüner Balken, die ersten 2 LEDs blau
    5. Hands-off-Alarm              -> Ring blinkt rot
"""

import time

import cycle_fsm
import ledring
import protocol
from receiver import Event

print("1) Grundfarben an GPIO%d, %d LEDs ..." % (ledring.RING_PIN, ledring.RING_LEDS))
np = ledring.create_ring()
for name, color in (("rot", (255, 0, 0)), ("grün", (0, 255, 0)), ("blau", (0, 0, 255))):
    print("   " + name)
    for i in range(ledring.RING_LEDS):
        np[i] = ledring.scale(color)
    np.write()
    time.sleep(1)

print("2) Lauflicht (physische Reihenfolge, LED 0 zuerst) ...")
for i in range(ledring.RING_LEDS):
    for k in range(ledring.RING_LEDS):
        np[k] = ledring.scale(ledring.MARK if k < i else ledring.OFF)
    np[i] = ledring.scale((255, 255, 255))
    np.write()
    print("   LED %d" % i)
    time.sleep_ms(300)

print("3) Tiefenbalken ...")
fsm = cycle_fsm.CycleFSM(ticks_diff=time.ticks_diff)
ring = ledring.Ring(np, fsm, ticks_diff=time.ticks_diff)
for depth in (30.0, 55.0, 70.0):
    t = time.ticks_ms()
    ev = Event("Kompression",
               protocol.unpack(protocol.compression(1, 0, depth, 110)), t, 0, False)
    fsm.on_event(ev)
    ring.on_event(ev)
    ring.render(t)
    print("   %.0f mm: %d LEDs, erwartet %s" % (
        depth, ledring.bar_length(depth, ledring.DEPTH_STEP_MM),
        ("gelb", "grün", "rot")[cycle_fsm.classify_depth(depth) + 1]))
    time.sleep(2)

print("4) Nicht entlastet (55 mm) ...")
t = time.ticks_ms()
ev = Event("Kompression",
           protocol.unpack(protocol.compression(2, 0, 55.0, 110, not_released=True)),
           t, 0, False)
fsm.on_event(ev)
ring.on_event(ev)
ring.render(t)
print("   erwartet: %d LEDs blau, danach grün bis LED 11" % ledring.RELEASE_LEDS)
time.sleep(2)

print("5) Hands-off-Alarm (Pause simuliert) ...")
fsm.tick(time.ticks_add(fsm.last_compression_ms, 2000))
fsm.pause_start_ms = time.ticks_add(time.ticks_ms(), -11000)
end = time.ticks_add(time.ticks_ms(), 3000)
while time.ticks_diff(end, time.ticks_ms()) > 0:
    ring.render(time.ticks_ms())
    time.sleep_ms(20)

ring.off()
print("Fertig.")
