"""Zykluserkennung und Kompressionstiefe aus FSR und MPU6050.

Frei von machine-Importen halten (laeuft auch am PC fuer die Tests).

Prinzip der Tiefenschaetzung
----------------------------
Doppelte Integration der Beschleunigung driftet schnell: schon 0,02 g Fehler
ergeben nach 0,5 s rund 25 mm. Deshalb wird nicht "live" integriert, sondern
pro Kompression ein Fenster aufgezeichnet, das am oberen Umkehrpunkt beginnt
und dort wieder endet (Hand in Ruhe, Geschwindigkeit ~ 0). Am Fensterende wird
ausgewertet:

1. Schwerkraft schaetzen: Ueber ein Fenster mit v_Anfang = v_Ende = 0 ist die
   mittlere Bewegungsbeschleunigung exakt 0. Der Mittelwert des gemessenen
   Beschleunigungsvektors ist also die Schwerkraft in Sensorkoordinaten -
   unabhaengig davon, wie der Puck gerade geneigt ist. Eine Kalibrierung in
   Ruhelage ist damit nicht mehr noetig.
2. Vertikale Beschleunigung: Projektion jedes Messwerts auf die
   Schwerkraftrichtung, minus Betrag der Schwerkraft.
3. Geschwindigkeit integrieren und linear so korrigieren, dass sie am
   Fensterende 0 ist (entfernt Restfehler durch Offset).
4. Weg integrieren und linear so korrigieren, dass der Thorax am Ende wieder
   oben ist.
5. Tiefe = groesster minus kleinster Weg im Fenster.

Fenstergrenzen aus dem FSR
--------------------------
Die Fenster liegen von oberem Umkehrpunkt zu oberem Umkehrpunkt. Den erkennt
man am kleinsten FSR-Wert zwischen zwei Kompressionen.

- Die Messwerte laufen staendig in einen kurzen Vorlaufpuffer. Bei der ersten
  Kompression einer Serie beginnt das Fenster beim letzten FSR-Minimum davor.
- press_threshold zaehlt eine Kompression (Frequenz), rearm_threshold ist die
  Hysterese dafuer.
- Kommt die naechste Kompression, wird beim FSR-Minimum dazwischen geteilt:
  der erste Teil wird ausgewertet, der zweite ist das neue Fenster.
  War dieses Minimum ueber release_threshold -> not_released=True (Leaning).
- Bleibt der FSR nach einer Kompression settle_ms lang unter
  release_threshold (letzte Kompression vor der Beatmung), wird sofort
  ausgewertet.
"""

import math

G = 9.80665


class CompressionProcessor:

    def __init__(
        self,
        press_threshold=700,
        rearm_threshold=500,
        release_threshold=300,
        axis=2,
        ticks_diff=None,
        pre_samples=60,        # Vorlauf (bei 10 ms Takt = 0,6 s)
        settle_ms=150,         # so lange entlastet -> letzte Kompression fertig
        max_cycle_ms=1500,     # spaetestens dann auswerten (= Pause)
        min_track_ms=1000,     # Umkehrpunkt nur so lange nach Druckbeginn suchen
        max_samples=300,       # Notbremse fuer den Speicher
    ):
        self.press_threshold = press_threshold
        self.rearm_threshold = rearm_threshold
        self.release_threshold = release_threshold

        # axis wird nicht mehr gebraucht (Schwerkraftrichtung wird pro
        # Kompression geschaetzt), bleibt fuer main.py erhalten.
        self.axis = axis

        self.diff = ticks_diff or (lambda a, b: a - b)

        self.pre_samples = pre_samples
        self.settle_ms = settle_ms
        self.max_cycle_ms = max_cycle_ms
        self.min_track_ms = min_track_ms
        self.max_samples = max_samples

        self.buf = []              # (t_ms, fsr, ax, ay, az), ax.. in g
        self.pressed = False       # ueber press_threshold (Hysterese)
        self.pending = False       # Kompression im Puffer, noch nicht ausgewertet
        self.min_fsr = None        # kleinster FSR seit dem Wiederscharfmachen
        self.min_idx = 0
        self.rest_since = None

        self.last_press_ms = None
        self.rate_per_min = 0.0
        self.total_compressions = 0
        self.last_depth_mm = None

    # Kompatibilitaet: der Offset aus der Ruhekalibrierung wird nicht mehr
    # gebraucht, weil die Schwerkraft pro Kompression geschaetzt wird.
    def set_accel_offset(self, xyz_g):
        pass

    def update(self, fsr_value, accel_xyz_g, now_ms):
        """Pro Messwert aufrufen. Gibt (depth_mm, rate_per_min, not_released)
        zurueck, sobald eine Kompression ausgewertet ist, sonst None."""

        self.buf.append((now_ms, fsr_value,
                         accel_xyz_g[0], accel_xyz_g[1], accel_xyz_g[2]))
        i = len(self.buf) - 1
        result = None

        # oberen Umkehrpunkt zwischen zwei Kompressionen suchen
        # (<=, damit bei gleichem Wert der spaetere gewinnt)
        if (self.pending and not self.pressed
                and self.diff(now_ms, self.last_press_ms) <= self.min_track_ms):
            if self.min_fsr is None or fsr_value <= self.min_fsr:
                self.min_fsr = fsr_value
                self.min_idx = i

        if not self.pressed and fsr_value >= self.press_threshold:
            # --- neue Kompression ---------------------------------------
            if self.pending:
                result = self._close(self.min_idx)
            else:
                self._trim_to_last_minimum()
            self._register_press(now_ms)

        elif self.pressed and fsr_value <= self.rearm_threshold:
            # --- Hysterese: bereit fuer die naechste Kompression --------
            self.pressed = False
            self.min_fsr = fsr_value
            self.min_idx = i
            self.rest_since = None

        if self.pending and not self.pressed:
            # --- letzte Kompression einer Serie --------------------------
            if fsr_value <= self.release_threshold:
                if self.rest_since is None:
                    self.rest_since = now_ms
                elif self.diff(now_ms, self.rest_since) >= self.settle_ms:
                    result = self._close(len(self.buf) - 1)
            else:
                self.rest_since = None

            if (self.pending
                    and self.diff(now_ms, self.last_press_ms) > self.max_cycle_ms):
                result = self._close(self.min_idx)

        if not self.pending and len(self.buf) > self.pre_samples:
            self.buf = self.buf[-self.pre_samples:]
        elif len(self.buf) > self.max_samples:
            # z. B. Dauerdruck: verwerfen statt Speicher volllaufen lassen
            self.pending = False
            self.buf = self.buf[-self.pre_samples:]

        return result

    # -----------------------------------------------------------------
    # intern
    # -----------------------------------------------------------------

    def _trim_to_last_minimum(self):
        """Fenster beim letzten FSR-Minimum im Vorlauf beginnen lassen."""
        j = 0
        m = None
        for k in range(len(self.buf)):
            f = self.buf[k][1]
            if m is None or f <= m:
                m = f
                j = k
        self.buf = self.buf[j:]

    def _register_press(self, now_ms):
        self.pressed = True
        self.pending = True
        self.min_fsr = None
        self.rest_since = None
        self.total_compressions += 1

        if self.last_press_ms is not None:
            interval = self.diff(now_ms, self.last_press_ms)
            if interval > 0:
                self.rate_per_min = 60000.0 / interval

        self.last_press_ms = now_ms

    def _close(self, k):
        """Fenster buf[0..k] auswerten, buf[k..] bleibt als Vorlauf."""
        window = self.buf[:k + 1]
        not_released = (self.min_fsr is not None
                        and self.min_fsr > self.release_threshold)
        self.buf = self.buf[k:]
        self.pending = False
        self.rest_since = None

        depth_mm = estimate_depth_mm(
            [(s[0], s[2], s[3], s[4]) for s in window], self.diff)
        if depth_mm is None:
            return None
        self.last_depth_mm = depth_mm
        return (depth_mm, self.rate_per_min, not_released)


def estimate_depth_mm(samples, diff=None):
    """Tiefe in mm aus einem Fenster (t_ms, ax, ay, az) in g, das in Ruhe
    beginnt und endet. None, wenn das Fenster unbrauchbar ist."""

    diff = diff or (lambda a, b: a - b)
    n = len(samples)
    if n < 5:
        return None

    t0 = samples[0][0]
    ts = [diff(s[0], t0) / 1000.0 for s in samples]
    total = ts[-1]
    if total <= 0:
        return None

    # 1. Schwerkraft = zeitgewichteter Mittelwert des Beschleunigungsvektors
    gx = gy = gz = 0.0
    for i in range(1, n):
        dt = ts[i] - ts[i - 1]
        a, b = samples[i - 1], samples[i]
        gx += 0.5 * (a[1] + b[1]) * dt
        gy += 0.5 * (a[2] + b[2]) * dt
        gz += 0.5 * (a[3] + b[3]) * dt
    gx /= total
    gy /= total
    gz /= total
    g_norm = math.sqrt(gx * gx + gy * gy + gz * gz)
    if g_norm < 0.5:          # Sensorfehler / freier Fall
        return None
    ux, uy, uz = gx / g_norm, gy / g_norm, gz / g_norm

    # 2. vertikale Bewegungsbeschleunigung in m/s^2
    acc = [((s[1] * ux + s[2] * uy + s[3] * uz) - g_norm) * G for s in samples]

    # 3. Geschwindigkeit (Trapez) + lineare Driftkorrektur auf v_Ende = 0
    vel = [0.0] * n
    for i in range(1, n):
        vel[i] = vel[i - 1] + 0.5 * (acc[i - 1] + acc[i]) * (ts[i] - ts[i - 1])
    v_end = vel[-1]
    for i in range(n):
        vel[i] -= v_end * ts[i] / total

    # 4. Weg (Trapez) + lineare Korrektur auf s_Ende = 0
    pos = [0.0] * n
    for i in range(1, n):
        pos[i] = pos[i - 1] + 0.5 * (vel[i - 1] + vel[i]) * (ts[i] - ts[i - 1])
    p_end = pos[-1]
    p_min = p_max = 0.0
    for i in range(n):
        p = pos[i] - p_end * ts[i] / total
        if p < p_min:
            p_min = p
        if p > p_max:
            p_max = p

    # 5. Hub
    depth_mm = (p_max - p_min) * 1000.0
    if depth_mm > 200.0:
        depth_mm = 200.0
    return depth_mm
