"""CPR-Zustandsmaschine (Bereit, Kompression, Pause, Auswertung). Frei von machine-Importen halten.

Die Basisstation füttert die Maschine mit den Ereignissen der Sensorknoten
und ruft tick() regelmäßig auf. Daraus entstehen die Phasen der Reanimation,
die 30:2-Zyklen samt Hands-off-Zeit und am Ende die Auswertung.

    BEREIT --Kompression--> KOMPRESSION --COMPRESSION_GAP_MS ohne Kompression
       |                       ^   |         oder Beatmung--> PAUSE
       |                       |   +--------------------------+  |
       |                       +---------Kompression-------------+  (Zyklus fertig)
       +--Beatmung--> PAUSE

    KOMPRESSION/PAUSE --SESSION_END_MS ohne Ereignis oder finish()--> AUSWERTUNG
    AUSWERTUNG --Kompression--> neue Reanimation;  reset() --> BEREIT

Ein Zyklus besteht aus einer Kompressionsserie und der folgenden Pause. Er
ist abgeschlossen, sobald die nächste Serie beginnt, denn erst dann steht
die Hands-off-Zeit fest (letzte Kompression bis erste Kompression danach).
Die letzte Serie vor dem Ende zählt deshalb nicht als Zyklus.

Alle Zeiten in ms nach der Uhr der Basisstation (Ankunftszeit der Pakete).
"""

try:
    import config  # auf dem ESP32 liegen alle Dateien flach im Dateisystem
    import protocol
except ImportError:
    from common import config, protocol

# Zustände
READY = "BEREIT"
COMPRESSION = "KOMPRESSION"
PAUSE = "PAUSE"
EVALUATION = "AUSWERTUNG"

# Bewertung eines Einzelwerts
LOW = -1
OK = 0
HIGH = 1


def classify(value, lo, hi):
    """LOW, OK oder HIGH; die Grenzen zählen als OK."""
    if value < lo:
        return LOW
    if value > hi:
        return HIGH
    return OK


def classify_rate(rate_per_min):
    return classify(rate_per_min, config.RATE_MIN, config.RATE_MAX)


def classify_depth(depth_mm):
    return classify(depth_mm, config.DEPTH_MIN_MM, config.DEPTH_MAX_MM)


def classify_volume(volume_ml):
    return classify(volume_ml, config.VOLUME_MIN_ML, config.VOLUME_MAX_ML)


def classify_insufflation(duration_ms):
    return classify(duration_ms, config.INSUFFLATION_MIN_MS,
                    config.INSUFFLATION_MAX_MS)


def _pct(part, whole):
    """Prozent als int, None wenn es nichts zu zählen gab."""
    if not whole:
        return None
    return round(100 * part / whole)


def _default_diff(a, b):
    return a - b


class Cycle:
    """Ein abgeschlossener Zyklus aus Kompressionsserie und Pause."""

    def __init__(self, number, compressions, breaths, hands_off_ms):
        self.number = number
        self.compressions = compressions
        self.breaths = breaths
        self.hands_off_ms = hands_off_ms
        self.compressions_ok = (abs(compressions - config.COMPRESSIONS_PER_CYCLE)
                                <= config.COMPRESSIONS_TOLERANCE)
        self.breaths_ok = breaths == config.BREATHS_PER_CYCLE
        self.hands_off_ok = hands_off_ms <= config.HANDS_OFF_MAX_MS
        self.ok = self.compressions_ok and self.breaths_ok and self.hands_off_ok


class Stats:
    """Zähler über die ganze Reanimation."""

    def __init__(self):
        self.compressions = 0
        self.rate_ok = 0
        self.depth_ok = 0
        self.released_ok = 0
        self.rate_sum = 0.0
        self.depth_sum = 0.0

        self.breaths = 0
        self.volume_ok = 0
        self.insufflation_ok = 0
        self.volume_sum = 0

        self.cycles = 0
        self.cycles_ok = 0
        self.hands_off_total_ms = 0
        self.hands_off_max_ms = 0

    def mean_rate(self):
        return self.rate_sum / self.compressions if self.compressions else None

    def mean_depth_mm(self):
        return self.depth_sum / self.compressions if self.compressions else None

    def mean_volume_ml(self):
        return self.volume_sum / self.breaths if self.breaths else None

    def rate_ok_pct(self):
        return _pct(self.rate_ok, self.compressions)

    def depth_ok_pct(self):
        return _pct(self.depth_ok, self.compressions)

    def released_ok_pct(self):
        return _pct(self.released_ok, self.compressions)

    def volume_ok_pct(self):
        return _pct(self.volume_ok, self.breaths)

    def insufflation_ok_pct(self):
        return _pct(self.insufflation_ok, self.breaths)


class CycleFSM:
    """Zustandsmaschine für eine Reanimation im Verhältnis 30:2.

    ticks_diff: auf dem ESP32 time.ticks_diff übergeben (Überlauf von ticks_ms)

    Die Eingänge on_compression(), on_ventilation(), tick() und finish()
    geben True zurück, wenn sich der Zustand geändert hat. Ein gerade
    abgeschlossener Zyklus steht danach in last_cycle.
    """

    def __init__(self, ticks_diff=None):
        self.diff = ticks_diff or _default_diff
        self.reset()

    def reset(self):
        """Zurück auf BEREIT, alle Zähler löschen (z. B. per Taster)."""
        self.state = READY
        self.stats = Stats()
        self.cycles = []          # abgeschlossene Zyklen
        self.last_cycle = None

        self.series = 0           # Kompressionen der laufenden/letzten Serie
        self.breaths = 0          # Beatmungen der laufenden/letzten Pause

        self.start_ms = None      # erstes Ereignis der Reanimation
        self.end_ms = None        # Ende für die Auswertung
        self.last_compression_ms = None
        self.last_activity_ms = None
        self.pause_start_ms = None

    # --- Eingänge -----------------------------------------------------------

    def on_event(self, ev):
        """Ein Event aus receiver.Receiver.handle() verarbeiten.

        Lebenszeichen ändern nichts. Gibt True bei Zustandswechsel zurück.
        """
        p = ev.packet
        if p.typ == protocol.TYP_COMPRESSION:
            return self.on_compression(ev.arrival_ms, protocol.depth_mm(p),
                                       protocol.rate_per_min(p),
                                       protocol.not_released(p))
        if p.typ == protocol.TYP_VENTILATION:
            return self.on_ventilation(ev.arrival_ms, p.wert1, p.wert2)
        return False

    def on_compression(self, now_ms, depth_mm, rate_per_min, not_released=False):
        """Eine erkannte Kompression (Paket vom Kompressionsknoten)."""
        changed = False
        if self.state == EVALUATION:
            self.reset()
        if self.state == READY:
            self._begin(now_ms)
            self.state = COMPRESSION
            changed = True
        elif self.state == PAUSE:
            self._close_pause(now_ms)
            self.state = COMPRESSION
            changed = True

        self.series += 1
        self.last_compression_ms = now_ms
        self.last_activity_ms = now_ms

        s = self.stats
        s.compressions += 1
        s.rate_sum += rate_per_min
        s.depth_sum += depth_mm
        if classify_rate(rate_per_min) == OK:
            s.rate_ok += 1
        if classify_depth(depth_mm) == OK:
            s.depth_ok += 1
        if not not_released:
            s.released_ok += 1
        return changed

    def on_ventilation(self, now_ms, volume_ml, duration_ms):
        """Eine erkannte Beatmung (Paket vom Beatmungsknoten)."""
        changed = False
        if self.state == EVALUATION:
            self.reset()
        if self.state == READY:
            # Begonnen mit Beatmung statt Kompression: die Zeit bis zur ersten
            # Kompression zählt als Hands-off, aber nicht als Zyklus.
            self._begin(now_ms)
            self._enter_pause(now_ms)
            changed = True
        elif self.state == COMPRESSION:
            self._enter_pause(self.last_compression_ms)
            changed = True

        self.breaths += 1
        self.last_activity_ms = now_ms

        s = self.stats
        s.breaths += 1
        s.volume_sum += volume_ml
        if classify_volume(volume_ml) == OK:
            s.volume_ok += 1
        if classify_insufflation(duration_ms) == OK:
            s.insufflation_ok += 1
        return changed

    def tick(self, now_ms):
        """Regelmäßig aufrufen (z. B. jede Hauptschleife): erkennt Pause und Ende."""
        if self.state == COMPRESSION:
            if self.diff(now_ms, self.last_compression_ms) > config.COMPRESSION_GAP_MS:
                self._enter_pause(self.last_compression_ms)
                return True
        if self.state == PAUSE:
            if self.diff(now_ms, self.last_activity_ms) > config.SESSION_END_MS:
                return self.finish()
        return False

    def finish(self):
        """Reanimation beenden und auswerten (Timeout oder Taster)."""
        if self.state not in (COMPRESSION, PAUSE):
            return False
        # Die Pause nach der letzten Serie ist das Ende, keine Unterbrechung.
        self.end_ms = self.last_compression_ms or self.last_activity_ms
        self.state = EVALUATION
        return True

    # --- Abfragen für Anzeige und Feedback ------------------------------------

    def hands_off_ms(self, now_ms):
        """Laufende Hands-off-Zeit in der Pause, sonst 0."""
        if self.state != PAUSE:
            return 0
        return max(0, self.diff(now_ms, self.pause_start_ms))

    def hands_off_exceeded(self, now_ms):
        """True, wenn die laufende Pause länger als HANDS_OFF_MAX_MS dauert."""
        return self.hands_off_ms(now_ms) > config.HANDS_OFF_MAX_MS

    def duration_ms(self, now_ms=None):
        """Dauer der Reanimation; in der Auswertung bis end_ms, sonst bis now_ms."""
        if self.start_ms is None:
            return 0
        end = self.end_ms if self.state == EVALUATION else now_ms
        if end is None:
            return 0
        return max(0, self.diff(end, self.start_ms))

    def ccf_pct(self, now_ms=None):
        """Compression Fraction in Prozent, None solange es nichts zu messen gibt.

        Anteil der Zeit ohne Unterbrechung an der Dauer der Reanimation.
        Während einer laufenden Pause zählt deren bisherige Dauer mit.
        """
        total = self.duration_ms(now_ms)
        if total <= 0:
            return None
        off = self.stats.hands_off_total_ms
        if self.state == PAUSE and now_ms is not None:
            off += self.hands_off_ms(now_ms)
        return _pct(total - off, total)

    # --- intern -------------------------------------------------------------

    def _begin(self, now_ms):
        self.start_ms = now_ms
        self.end_ms = None

    def _enter_pause(self, since_ms):
        self.state = PAUSE
        self.pause_start_ms = since_ms
        self.breaths = 0

    def _close_pause(self, now_ms):
        """Die Pause endet mit einer Kompression: Hands-off buchen, Zyklus schließen."""
        hands_off = max(0, self.diff(now_ms, self.pause_start_ms))
        s = self.stats
        s.hands_off_total_ms += hands_off
        if self.series > 0:
            cycle = Cycle(len(self.cycles) + 1, self.series, self.breaths, hands_off)
            self.cycles.append(cycle)
            self.last_cycle = cycle
            s.cycles += 1
            if cycle.ok:
                s.cycles_ok += 1
            if hands_off > s.hands_off_max_ms:
                s.hands_off_max_ms = hands_off
        self.series = 0
