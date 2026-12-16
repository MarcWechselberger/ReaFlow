"""LED-Ring der Basisstation (WS2812B, 16 LEDs): Ampelfeedback für Tiefe und Volumen.

Aufteilung wie beim OLED:
    neopixel      Treiber, in MicroPython eingebaut, braucht machine
    cycle_fsm.py  Phase der Reanimation
    ledring.py    was der Ring zeigt

Ring zeichnet in jedes Objekt mit NeoPixel-Schnittstelle (np[i] = (r, g, b),
np.write()). machine und neopixel werden erst in create_ring() importiert,
daher läuft Ring auch am PC und lässt sich mit einem Fake testen.

Was der Ring zeigt (laut Projektplan, Zielwerte aus config.py):

    BEREIT       nur die Zielmarken der Tiefe, schwach weiß
    KOMPRESSION  Balken für die Tiefe der letzten Kompression
                 gelb = zu flach, grün = 50-60 mm, rot = zu tief;
                 nicht vollständig entlastet: die ersten RELEASE_LEDS LEDs
                 blau ("nicht zum Nullpunkt zurück"), bis eine Kompression
                 wieder entlastet ist
    PAUSE        Balken für das Volumen der letzten Beatmung (gleiche Farben),
                 vor der ersten Beatmung nur die Zielmarken des Volumens;
                 ab HANDS_OFF_MAX_MS blinkt der ganze Ring rot
    AUSWERTUNG   Anteil der korrekten Zyklen: grün, der Rest rot

Skala: Jede LED steht für DEPTH_STEP_MM bzw. VOLUME_STEP_ML. Damit liegen die
Zielbereiche beider Größen auf denselben LEDs (Nr. 10 bis 12 von 16), und
der Balken muss bei Tiefe und Volumen gleich weit reichen. Noch nicht
erreichte Ziel-LEDs leuchten schwach weiß als Marke.

Anschluss (Projektplan): DIN an GPIO5, Ring an 5 V (VIN) und GND. Flackert
der Ring, einen Pegelwandler (3,3 V -> 5 V) in die Datenleitung setzen.
GPIO5 ist ein Strapping-Pin; beim Booten kann der Ring kurz aufblitzen.
"""

try:
    import config  # auf dem ESP32 liegen alle Dateien flach im Dateisystem
    import protocol
    import cycle_fsm
except ImportError:
    from common import config, protocol
    import cycle_fsm

# Hardware laut Projektplan (Basis, DevKit)
RING_PIN = 5
RING_LEDS = 16

# Einbaulage: welche LED der unterste Punkt des Balkens ist und in welche
# Richtung er wächst. Nach dem Einbau mit tools/test_ledring.py einstellen.
RING_FIRST = 0
RING_REVERSE = False

# Helligkeit 0-255. 16 LEDs voll weiß ziehen fast 1 A aus 5 V und blenden;
# 40 ist am Tisch gut sichtbar und schont Powerbank und Augen.
BRIGHTNESS = 40

# Skala: eine LED pro Schritt. 5 mm und 50 ml legen beide Zielbereiche auf
# die LEDs 10-12; der volle Ring steht für 80 mm bzw. 800 ml.
DEPTH_STEP_MM = 5
VOLUME_STEP_ML = 50

BLINK_MS = 250        # Halbperiode des Hands-off-Alarms (2 Hz)

# So viele LEDs am Balkenanfang werden blau, wenn nicht entlastet wurde.
# Eine echte Kompression reicht immer darüber hinaus (2 LEDs = 10 mm).
RELEASE_LEDS = 2

# Grundfarben bei voller Helligkeit, werden mit BRIGHTNESS skaliert
OFF = (0, 0, 0)
GREEN = (0, 255, 0)
YELLOW = (255, 160, 0)
RED = (255, 0, 0)
BLUE = (0, 0, 255)    # nicht vollständig entlastet
MARK = (40, 40, 40)   # Zielmarke

COLORS = {cycle_fsm.LOW: YELLOW, cycle_fsm.OK: GREEN, cycle_fsm.HIGH: RED}


def create_ring(pin=RING_PIN, n=RING_LEDS):
    """NeoPixel-Treiber für den Ring anlegen und alle LEDs ausschalten."""
    from machine import Pin
    import neopixel

    np = neopixel.NeoPixel(Pin(pin, Pin.OUT), n)
    for i in range(n):
        np[i] = OFF
    np.write()
    return np


def scale(color, brightness=BRIGHTNESS):
    """Farbe auf die Helligkeit 0-255 herunterrechnen."""
    return tuple(c * brightness // 255 for c in color)


def bar_length(value, step, n=RING_LEDS):
    """Wie viele LEDs der Balken für value belegt (0 bis n)."""
    if value is None or value <= 0:
        return 0
    return min(n, int(value / step + 0.5))


def target_leds(lo, hi, step, n=RING_LEDS):
    """Indizes der LEDs, die den Zielbereich lo..hi markieren."""
    first = max(1, bar_length(lo, step, n))
    last = max(first, bar_length(hi, step, n))
    return range(first - 1, last)


def bar(value, level, lo, hi, step, n=RING_LEDS):
    """Balkenbild: value in der Ampelfarbe zu level, dahinter die Zielmarken."""
    frame = [OFF] * n
    for i in target_leds(lo, hi, step, n):
        frame[i] = MARK
    color = COLORS[level]
    for i in range(bar_length(value, step, n)):
        frame[i] = color
    return frame


def depth_bar(depth_mm, n=RING_LEDS):
    level = cycle_fsm.OK if depth_mm is None else cycle_fsm.classify_depth(depth_mm)
    return bar(depth_mm, level, config.DEPTH_MIN_MM, config.DEPTH_MAX_MM,
               DEPTH_STEP_MM, n)


def volume_bar(volume_ml, n=RING_LEDS):
    level = cycle_fsm.OK if volume_ml is None else cycle_fsm.classify_volume(volume_ml)
    return bar(volume_ml, level, config.VOLUME_MIN_ML, config.VOLUME_MAX_ML,
               VOLUME_STEP_ML, n)


def share(pct, n=RING_LEDS):
    """Anteil pct (0-100) grün, der Rest rot; ohne Wert alles aus."""
    if pct is None:
        return [OFF] * n
    good = min(n, max(0, int(pct * n / 100 + 0.5)))
    return [GREEN] * good + [RED] * (n - good)


def _default_diff(a, b):
    return a - b


class Ring:
    """Zeigt Tiefe, Volumen, Hands-off-Alarm und Auswertung am LED-Ring.

    np:         Treiber (neopixel.NeoPixel) oder Fake mit derselben Schnittstelle
    fsm:        cycle_fsm.CycleFSM, liefert Phase und Auswertung
    ticks_diff: auf dem ESP32 time.ticks_diff übergeben
    """

    def __init__(self, np, fsm, ticks_diff=None, n=RING_LEDS,
                 first=RING_FIRST, reverse=RING_REVERSE, brightness=BRIGHTNESS):
        self.np = np
        self.fsm = fsm
        self.diff = ticks_diff or _default_diff
        self.n = n
        self.first = first
        self.reverse = reverse
        self.brightness = brightness

        # letzte Messwerte, bleiben bis zum nächsten Paket stehen
        self.depth = None
        self.not_released = False
        self.volume = None

        self._shown = None

    # --- Eingänge aus main.py ---------------------------------------------

    def on_event(self, ev):
        """Ein Event aus receiver.Receiver.handle() übernehmen."""
        p = ev.packet
        if p.typ == protocol.TYP_COMPRESSION:
            self.depth = protocol.depth_mm(p)
            self.not_released = protocol.not_released(p)
        elif p.typ == protocol.TYP_VENTILATION:
            self.volume = p.wert1

    # --- Bildinhalt -------------------------------------------------------

    def frame(self, now_ms):
        """Liste mit n Farben (unskaliert), Index 0 = Balkenanfang."""
        fsm = self.fsm
        n = self.n
        if fsm.state == cycle_fsm.EVALUATION:
            s = fsm.stats
            pct = s.depth_ok_pct() if not s.cycles else round(
                100 * s.cycles_ok / s.cycles)
            return share(pct, n)

        if fsm.state == cycle_fsm.PAUSE:
            if (fsm.hands_off_exceeded(now_ms)
                    and (fsm.hands_off_ms(now_ms) // BLINK_MS) % 2 == 0):
                return [RED] * n
            return volume_bar(self.volume if fsm.breaths else None, n)

        if fsm.state == cycle_fsm.COMPRESSION:
            frame = depth_bar(self.depth, n)
            if self.not_released:
                frame[:RELEASE_LEDS] = [BLUE] * RELEASE_LEDS
            return frame

        return depth_bar(None, n)  # BEREIT: nur Zielmarken

    # --- Ausgabe ----------------------------------------------------------

    def _index(self, i):
        if self.reverse:
            i = self.n - 1 - i
        return (self.first + i) % self.n

    def write(self, frame):
        """frame (logische Reihenfolge, unskaliert) auf den Ring schreiben."""
        for i, color in enumerate(frame):
            self.np[self._index(i)] = scale(color, self.brightness)
        self.np.write()
        self._shown = tuple(frame)

    def render(self, now_ms):
        """Ring neu schreiben, wenn sich das Bild geändert hat.

        Gibt True zurück, wenn geschrieben wurde. Das Schreiben dauert bei
        16 LEDs rund 0,5 ms, deshalb nur bei Änderungen.
        """
        frame = self.frame(now_ms)
        if tuple(frame) == self._shown:
            return False
        self.write(frame)
        return True

    def off(self):
        """Alle LEDs aus (z. B. beim Beenden)."""
        self.write([OFF] * self.n)
