"""OLED-Anzeige der Basisstation.

Aufteilung:
    oled.py       Treiber für SH1106/SSD1306, braucht machine und framebuf
    cycle_fsm.py  Phase, Zyklen und Auswertung der Reanimation
    ui.py         was angezeigt wird

Display zeichnet in jedes Objekt mit FrameBuffer-Schnittstelle (fill, text,
hline, fill_rect, show). machine wird erst in create_display() importiert,
daher läuft Display auch am PC und lässt sich mit einem Fake testen.

Live-Bildschirm (128x64, 16 Zeichen pro Zeile, Schrift 8x8 ohne Umlaute):

    Komp ok  Beat ok
    ----------------
    Frequenz 110/min
    Tiefe   56.0 mm
    Serie 12   ENTL!     <- KOMPRESSION; invertiert, wenn nicht entlastet
    Pause       4 s      <- PAUSE; invertiert ab HANDS_OFF_MAX_MS
    ----------------
    Beatm. 2  940 ms
    Volumen  470 ml

Nach dem Ende der Reanimation (AUSWERTUNG):

    Auswertung  2:26
    Zyklen ok    5/6
    Frequenz    100%     <- Anteil der Kompressionen im Zielbereich
    Tiefe        95%
    Entlastung   90%
    Volumen     100%
    Pause max    6 s
    CCF          75%
"""

try:
    import protocol  # auf dem ESP32 liegen alle Dateien flach im Dateisystem
    import cycle_fsm
except ImportError:
    from common import protocol
    import cycle_fsm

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


def _pct_str(pct):
    return "--" if pct is None else "%d%%" % pct


def evaluation_lines(fsm):
    """Die Auswertung als 8 Zeilen zu höchstens 16 Zeichen (auch fürs Terminal)."""
    s = fsm.stats
    secs = fsm.duration_ms() // 1000
    return [
        "Auswertung %2d:%02d" % (secs // 60, secs % 60),
        "Zyklen ok %6s" % ("%d/%d" % (s.cycles_ok, s.cycles)),
        "Frequenz %7s" % _pct_str(s.rate_ok_pct()),
        "Tiefe %10s" % _pct_str(s.depth_ok_pct()),
        "Entlastung %5s" % _pct_str(s.released_ok_pct()),
        "Volumen %8s" % _pct_str(s.volume_ok_pct()),
        "Pause max %4d s" % (s.hands_off_max_ms // 1000),
        "CCF %12s" % _pct_str(fsm.ccf_pct()),
    ]


class Display:
    """Zeichnet Live-Werte und Auswertung, sobald sich der Bildinhalt ändert.

    fb:         Treiber (oled.OLED) oder Fake mit derselben Schnittstelle
    fsm:        cycle_fsm.CycleFSM, liefert Phase, Serie und Auswertung
    ticks_diff: auf dem ESP32 time.ticks_diff übergeben
    """

    def __init__(self, fb, fsm, ticks_diff=None, refresh_ms=REFRESH_MS):
        self.fb = fb
        self.fsm = fsm
        self.diff = ticks_diff or _default_diff
        self.refresh_ms = refresh_ms
        self.online = {name: False for name, _ in LABELS}

        # letzte Messwerte, bleiben bis zum nächsten Paket stehen
        self.rate = None
        self.depth = None
        self.not_released = False
        self.volume = None
        self.duration = None

        self._hold_splash = False
        self._shown = None        # zuletzt gezeichneter Inhalt
        self._last_show = None

    # --- Eingänge aus main.py ---------------------------------------------

    def on_event(self, ev):
        """Ein Event aus receiver.Receiver.handle() übernehmen."""
        self._hold_splash = False
        if ev.node in self.online:
            self.online[ev.node] = True

        p = ev.packet
        if p.typ == protocol.TYP_COMPRESSION:
            self.rate = protocol.rate_per_min(p)
            self.depth = protocol.depth_mm(p)
            self.not_released = protocol.not_released(p)
        elif p.typ == protocol.TYP_VENTILATION:
            self.volume = p.wert1
            self.duration = p.wert2

    def on_timeout(self, name):
        """Ein Knoten ist ausgefallen (receiver.Receiver.check_timeouts())."""
        if name in self.online:
            self.online[name] = False

    # --- Bildinhalt -------------------------------------------------------

    def lines(self, now_ms):
        """(Zeilen, invertierte Zeilennummern) des aktuellen Bildschirms."""
        fsm = self.fsm
        if fsm.state == cycle_fsm.EVALUATION:
            return evaluation_lines(fsm), ()

        status = "  ".join(
            "%s %s" % (short, "ok" if self.online[name] else "--")
            for name, short in LABELS)
        rate = "--" if self.rate is None else "%d" % round(self.rate)
        depth = "--" if self.depth is None else "%.1f" % self.depth
        vol = "--" if self.volume is None else "%d" % self.volume
        dur = "--" if self.duration is None else "%d" % self.duration

        inverted = ()
        if fsm.state == cycle_fsm.PAUSE:
            phase = "Pause %6d s" % (fsm.hands_off_ms(now_ms) // 1000)
            if fsm.hands_off_exceeded(now_ms):
                inverted = (3,)
        elif fsm.state == cycle_fsm.COMPRESSION:
            phase = "Serie %2d%s" % (fsm.series,
                                     "   ENTL!" if self.not_released else "")
            if self.not_released:
                inverted = (3,)
        else:
            phase = "Bereit"

        return [
            status,
            "Frequenz %3s/min" % rate,
            "Tiefe   %4s mm" % depth,
            phase,
            "Beatm. %d %4s ms" % (fsm.breaths, dur),
            "Volumen %4s ml" % vol,
        ], inverted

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
        """Startbildschirm; bleibt stehen, bis das erste Paket kommt."""
        fb = self.fb
        fb.fill(0)
        fb.text(line1, (128 - 8 * len(line1)) // 2, 20, 1)
        fb.text(line2, (128 - 8 * len(line2)) // 2, 36, 1)
        fb.show()
        self._hold_splash = True
        self._shown = None

    def _row(self, text, y, inverted):
        if inverted:
            self.fb.fill_rect(0, y - 1, 128, 10, 1)
            self.fb.text(text, 0, y, 0)
        else:
            self.fb.text(text, 0, y, 1)

    def draw(self, lines, inverted):
        fb = self.fb
        fb.fill(0)
        if len(lines) == 8:                       # Auswertung
            for i, text in enumerate(lines):
                self._row(text, 8 * i, i in inverted)
            return
        ys = (0, 13, 22, 31, 46, 56)
        for i, text in enumerate(lines):
            self._row(text, ys[i], i in inverted)
        fb.hline(0, 10, 128, 1)
        fb.hline(0, 42, 128, 1)

    def render(self, now_ms):
        """Neu zeichnen, wenn sich der Inhalt geändert hat und REFRESH_MS vorbei sind.

        Gibt True zurück, wenn das Display aktualisiert wurde.
        """
        if self._hold_splash:
            return False
        if (self._last_show is not None
                and self.diff(now_ms, self._last_show) < self.refresh_ms):
            return False
        lines, inverted = self.lines(now_ms)
        content = (lines, inverted)
        if content == self._shown:
            return False
        self.draw(lines, inverted)
        self.fb.show()
        self._shown = content
        self._last_show = now_ms
        return True
