"""Fluss, Volumen und Atemzugerkennung. Frei von machine-Importen halten."""

import math


# --------------------------------------------------
# Nullpunktkalibrierung
# --------------------------------------------------

def calibrate_zero(samples):
    """Berechnet den Druckoffset ohne Luftstroemung."""

    if len(samples) == 0:
        raise ValueError("Keine Kalibrierungsdaten vorhanden")

    return sum(samples) / len(samples)


def correct_pressure(pressure_pa, offset_pa):
    """Entfernt den Druckoffset."""

    return pressure_pa - offset_pa


# --------------------------------------------------
# Volumenstromberechnung
# --------------------------------------------------

def pressure_to_flow(pressure_pa, k):
    """
    Berechnet den Volumenstrom aus dem Differenzdruck.

    Q = k * sqrt(abs(dp))

    Rueckgabewert: l/min
    """

    if pressure_pa >= 0:
        return k * math.sqrt(pressure_pa)

    return -k * math.sqrt(-pressure_pa)


# --------------------------------------------------
# Volumenintegration
# --------------------------------------------------

def integrate_volume(previous_flow, current_flow, dt_ms):
    """
    Berechnet das Teilvolumen mittels Trapezregel.

    Volumenstrom: l/min
    Zeitintervall: ms
    Rueckgabewert: ml
    """

    average_flow = (previous_flow + current_flow) / 2

    return average_flow * dt_ms / 60


# --------------------------------------------------
# Beatmungserkennung
# --------------------------------------------------

class BreathDetector:

    IDLE = 0
    BREATHING = 1

    def __init__(
        self,
        k,
        offset_pa=0.0,
        start_threshold=5.0,
        stop_threshold=3.0,
        min_duration_ms=50,
        max_gap_ms=100
    ):

        if k <= 0:
            raise ValueError("k muss positiv sein")

        if not 0 <= stop_threshold < start_threshold:
            raise ValueError("Ungueltige Schwellenwerte")

        self.k = k
        self.offset_pa = offset_pa

        self.start_threshold = start_threshold
        self.stop_threshold = stop_threshold
        self.min_duration_ms = min_duration_ms
        self.max_gap_ms = max_gap_ms

        self.reset()

    def reset(self):
        """Setzt die Beatmungserkennung zurueck."""

        self.state = self.IDLE

        self.volume_ml = 0.0
        self.peak_flow_lpm = 0.0
        self.duration_ms = 0

        self.previous_flow = 0.0
        self.current_flow = 0.0

    def update(self, pressure_pa, dt_ms):
        """
        Verarbeitet einen neuen Druckmesswert.

        Parameter:
            pressure_pa: Differenzdruck in Pa
            dt_ms: Zeit seit letzter Messung in ms

        Rueckgabe:
            None, solange keine Beatmung abgeschlossen ist.
            Dictionary nach abgeschlossener Beatmung.
        """

        # Ungueltige oder zu grosse Messintervalle
        if dt_ms <= 0 or dt_ms > self.max_gap_ms:
            self.reset()
            return None

        # 1. Druckoffset entfernen
        corrected_pressure = correct_pressure(
            pressure_pa,
            self.offset_pa
        )

        # 2. Volumenstrom berechnen
        self.current_flow = pressure_to_flow(
            corrected_pressure,
            self.k
        )

        # Nur positive Stroemung integrieren
        flow = max(0.0, self.current_flow)

        result = None

        # ------------------------------------------
        # Zustand: Keine aktive Beatmung
        # ------------------------------------------

        if self.state == self.IDLE:

            if flow >= self.start_threshold:

                self.state = self.BREATHING

                self.volume_ml = integrate_volume(
                    self.previous_flow,
                    flow,
                    dt_ms
                )

                self.duration_ms = dt_ms
                self.peak_flow_lpm = flow

        # ------------------------------------------
        # Zustand: Aktive Beatmung
        # ------------------------------------------

        elif self.state == self.BREATHING:

            # Volumen integrieren
            self.volume_ml += integrate_volume(
                self.previous_flow,
                flow,
                dt_ms
            )

            # Beatmungsdauer aktualisieren
            self.duration_ms += dt_ms

            # Maximalen Volumenstrom speichern
            self.peak_flow_lpm = max(
                self.peak_flow_lpm,
                flow
            )

            # Beatmungsende erkennen
            if flow <= self.stop_threshold:

                # Kurze Stoerungen verwerfen
                if self.duration_ms >= self.min_duration_ms:

                    result = {
                        "volume_ml": round(self.volume_ml, 1),
                        "duration_ms": self.duration_ms,
                        "peak_flow_lpm": round(
                            self.peak_flow_lpm, 1
                        )
                    }

                # Naechste Beatmung vorbereiten
                self.state = self.IDLE
                self.volume_ml = 0.0
                self.duration_ms = 0
                self.peak_flow_lpm = 0.0

        self.previous_flow = flow

        return result

    def is_breathing(self):
        """Gibt an, ob gerade eine Beatmung stattfindet."""

        return self.state == self.BREATHING

    def get_current_flow(self):
        """Gibt den aktuellen Volumenstrom zurueck."""

        return self.current_flow