"""OLED-Anzeige der Basisstation.

Aufteilung:
    oled.py  Treiber für SH1106/SSD1306, braucht machine und framebuf
    ui.py    was angezeigt wird

Display zeichnet in jedes Objekt mit FrameBuffer-Schnittstelle (fill, text,
hline, fill_rect, show). machine wird erst in create_display() importiert,
daher läuft Display auch am PC und lässt sich mit einem Fake testen.

Bildschirm (128x64, 16 Zeichen pro Zeile, Schrift 8x8 ohne Umlaute):

    Komp ok  Beat --
    ----------------
    Frequenz 110/min
    Tiefe   56.0 mm
    Serie 12   ENTL!     <- invertiert, wenn nicht vollständig entlastet
    ----------------
    Beatm. 2  940 ms
    Volumen  470 ml

"Serie" zählt die Kompressionen seit der letzten Beatmung, "Beatm." die
Beatmungen seit der letzten Kompression. Damit lässt sich der 30:2-Zyklus
schon ablesen, bevor cycle_fsm.py fertig ist.

LED-Ring und Metronom kommen nach M2 dazu.
"""

try:
    import protocol  # auf dem ESP32 liegen alle Dateien flach im Dateisystem
except ImportError:
    from common import protocol

# Pins laut Projektplan (Basis, DevKit)
OLED_SDA = 21
OLED_SCL = 22
OLED_FREQ = 400_000
OLED_CHIP = "ssd1306"  # am 15.12. getestet: mit "sh1106" bleibt unser Display schwarz

REFRESH_MS = 100      # höchstens so oft neu zeichnen
LOGO_MS = 5000        # so lange steht das Startlogo

# Knotenname aus receiver.py -> Kürzel in der Statuszeile
LABELS = (("Kompression", "Komp"), ("Beatmung", "Beat"))


def _default_diff(a, b):
    return a - b


def create_display(sda=OLED_SDA, scl=OLED_SCL, chip=OLED_CHIP, addr=None,
                   freq=OLED_FREQ, flip=False):
    """I2C-Bus öffnen, Display suchen und den Treiber zurückgeben.

    Wirft OSError, wenn am Bus kein Display antwortet.
    """
    from machine import I2C, Pin
    from oled import OLED

    i2c = I2C(0, sda=Pin(sda), scl=Pin(scl), freq=freq)
    found = i2c.scan()
    if addr is None:
        for a in (0x3C, 0x3D):
            if a in found:
                addr = a
                break
    if addr is None or addr not in found:
        raise OSError("kein OLED am I2C-Bus (gefunden: %s)"
                      % [hex(a) for a in found])
    return OLED(i2c, addr=addr, chip=chip, flip=flip)


class Display:
    """Hält den Anzeigezustand und zeichnet ihn bei Änderung neu.

    fb:         Treiber (oled.OLED) oder Fake mit derselben Schnittstelle
    ticks_diff: auf dem ESP32 time.ticks_diff übergeben
    """

    def __init__(self, fb, ticks_diff=None, refresh_ms=REFRESH_MS):
        self.fb = fb
        self.diff = ticks_diff or _default_diff
        self.refresh_ms = refresh_ms
        self.online = {name: False for name, _ in LABELS}

        # Kompression
        self.rate = None
        self.depth = None
        self.not_released = False
        self.series = 0
        # Beatmung
        self.volume = None
        self.duration = None
        self.breaths = 0

        self._in_pause = False
        self._dirty = True
        self._last_show = None

    # --- Eingänge aus main.py ---------------------------------------------

    def on_event(self, ev):
        """Ein Event aus receiver.Receiver.handle() übernehmen."""
        if ev.node in self.online and not self.online[ev.node]:
            self.online[ev.node] = True
            self._dirty = True

        p = ev.packet
        if p.typ == protocol.TYP_COMPRESSION:
            if self._in_pause:
                self._in_pause = False
                self.series = 0
            self.series += 1
            self.rate = protocol.rate_per_min(p)
            self.depth = protocol.depth_mm(p)
            self.not_released = protocol.not_released(p)
            self._dirty = True
        elif p.typ == protocol.TYP_VENTILATION:
            if not self._in_pause:
                self._in_pause = True
                self.breaths = 0
            self.breaths += 1
            self.volume = p.wert1
            self.duration = p.wert2
            self._dirty = True

    def on_timeout(self, name):
        """Ein Knoten ist ausgefallen (receiver.Receiver.check_timeouts())."""
        if self.online.get(name):
            self.online[name] = False
            self._dirty = True

    # --- Zeichnen ---------------------------------------------------------

    def show_logo(self, tagline="CPR-Feedback"):
        """Startlogo aus logo.py (128x48) plus Textzeile darunter anzeigen."""
        import framebuf
        import logo

        img = framebuf.FrameBuffer(bytearray(logo.DATA), logo.WIDTH,
                                   logo.HEIGHT, framebuf.MONO_VLSB)
        fb = self.fb
        fb.fill(0)
        fb.blit(img, 0, 0)
        fb.text(tagline, (128 - 8 * len(tagline)) // 2, 55, 1)
        fb.show()

    def splash(self, line1="ReaFlow", line2="Warte auf Knoten"):
        fb = self.fb
        fb.fill(0)
        fb.text(line1, (128 - 8 * len(line1)) // 2, 20, 1)
        fb.text(line2, (128 - 8 * len(line2)) // 2, 36, 1)
        fb.show()
        self._dirty = False  # stehen lassen, bis das erste Paket kommt

    def lines(self):
        """Die Textzeilen des Bildschirms (auch für Tests)."""
        status = "  ".join(
            "%s %s" % (short, "ok" if self.online[name] else "--")
            for name, short in LABELS)
        rate = "--" if self.rate is None else "%d" % round(self.rate)
        depth = "--" if self.depth is None else "%.1f" % self.depth
        vol = "--" if self.volume is None else "%d" % self.volume
        dur = "--" if self.duration is None else "%d" % self.duration
        return [
            status,
            "Frequenz %3s/min" % rate,
            "Tiefe   %4s mm" % depth,
            "Serie %2d%s" % (self.series, "   ENTL!" if self.not_released else ""),
            "Beatm. %d %4s ms" % (self.breaths, dur),
            "Volumen %4s ml" % vol,
        ]

    def draw(self):
        fb = self.fb
        status, rate, depth, series, breath, vol = self.lines()
        fb.fill(0)
        fb.text(status, 0, 0, 1)
        fb.hline(0, 10, 128, 1)
        fb.text(rate, 0, 13, 1)
        fb.text(depth, 0, 22, 1)
        if self.not_released:
            fb.fill_rect(0, 30, 128, 10, 1)
            fb.text(series, 0, 31, 0)
        else:
            fb.text(series, 0, 31, 1)
        fb.hline(0, 42, 128, 1)
        fb.text(breath, 0, 46, 1)
        fb.text(vol, 0, 56, 1)

    def render(self, now_ms):
        """Neu zeichnen, wenn sich etwas geändert hat und REFRESH_MS vorbei sind.

        Gibt True zurück, wenn das Display aktualisiert wurde.
        """
        if not self._dirty:
            return False
        if (self._last_show is not None
                and self.diff(now_ms, self._last_show) < self.refresh_ms):
            return False
        self.draw()
        self.fb.show()
        self._dirty = False
        self._last_show = now_ms
        return True
