"""Fluss, Volumen und Atemzugerkennung.
Frei von machine-Importen halten.
"""

import math


# --------------------------------------------------
# Nullpunktkalibrierung
# --------------------------------------------------

def calibrate_zero(samples):
    """Berechnet den Druckoffset ohne Luftstroemung."""

    if len(samples) == 0:
        raise ValueError("Keine Kalibrierungsdaten vorhanden")

    for sample in samples:
        if not math.isfinite(sample):
            raise ValueError("Ungueltiger Kalibrierungswert")

    return sum(samples) / len(samples)


def correct_pressure(pressure_pa, offset_pa):
    """Entfernt den Druckoffset."""

    return pressure_pa - offset_pa


# --------------------------------------------------
# Venturi-Faktor
# --------------------------------------------------

def calculate_k(d1_mm, d2_mm, rho=1.2, cd=1.0):
    """
    Berechnet den theoretischen Venturi-Faktor.

    d1_mm: Grosser Rohrinnendurchmesser in mm
    d2_mm: Durchmesser der Verengung in mm
    rho: Luftdichte in kg/m^3
    cd: Durchflusskoeffizient

    Rueckgabewert: l/min / sqrt(Pa)
    """

    if not 0 < d2_mm < d1_mm:
        raise ValueError("Ungueltige Rohrdurchmesser")

    if rho <= 0 or cd <= 0:
        raise ValueError("Ungueltige Venturi-Parameter")

    d1 = d1_mm / 1000
    d2 = d2_mm / 1000

    a1 = math.pi * d1 ** 2 / 4
    a2 = math.pi * d2 ** 2 / 4

    k = (
        60000
        * cd
        * a2
        * math.sqrt(
            2 / (rho * (1 - (a2 / a1) ** 2))
        )
    )

    return k


def calibrate_k(k_old, reference_ml, measured_ml):
    """
    Korrigiert den Venturi-Faktor anhand
    eines bekannten Referenzvolumens.
    """

    if k_old <= 0:
        raise ValueError("k muss positiv sein")

    if reference_ml <= 0 or measured_ml <= 0:
        raise ValueError("Volumen muss positiv sein")

    return k_old * reference_ml / measured_ml


# --------------------------------------------------
# Volumenstromberechnung
# --------------------------------------------------

def pressure_to_flow(pressure_pa, k):
    """
    Berechnet den Volumenstrom aus dem Differenzdruck.

    Q = k * sqrt(abs(dp))

    Rueckgabewert: l/min

    Das Vorzeichen entspricht dem Druckvorzeichen.
    Es ist kein sicherer Nachweis der Stroemungsrichtung.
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
# Tiefpassfilter
# --------------------------------------------------

class LowPassFilter:
    """
    Exponentieller Tiefpassfilter.

    alpha = 1.0: Keine Filterung
    Kleineres alpha: Staerkere Filterung
    """

    def __init__(self, alpha=1.0):

        if not 0 < alpha <= 1:
            raise ValueError("alpha muss zwischen 0 und 1 liegen")

        self.alpha = alpha
        self.value = None

    def update(self, value):

        if self.value is None:
            self.value = value

        else:
            self.value = (
                self.alpha * value
                + (1 - self.alpha) * self.value
            )

        return self.value

    def reset(self):
        self.value = None


# --------------------------------------------------
# Beatmungserkennung
# --------------------------------------------------

class BreathDetector:

    IDLE = 0
    BREATHING = 1
    START_PENDING = 2
    END_PENDING = 3

    def __init__(
        self,
        k,
        offset_pa=0.0,
        start_threshold=5.0,
        stop_threshold=3.0,
        min_duration_ms=50,
        max_gap_ms=100,
        pressure_limit_pa=500.0,
        filter_alpha=1.0,
        start_confirm_ms=50,
        stop_confirm_ms=50
    ):

        if not math.isfinite(k) or k <= 0:
            raise ValueError("k muss positiv sein")

        if not math.isfinite(offset_pa):
            raise ValueError("Ungueltiger Druckoffset")

        if not 0 <= stop_threshold < start_threshold:
            raise ValueError("Ungueltige Schwellenwerte")

        if min_duration_ms <= 0 or max_gap_ms <= 0:
            raise ValueError("Ungueltige Zeitparameter")

        if start_confirm_ms <= 0 or stop_confirm_ms <= 0:
            raise ValueError("Ungueltige Bestaetigungszeit")

        if pressure_limit_pa <= 0:
            raise ValueError("Ungueltiger Druckmessbereich")

        self.k = k
        self.offset_pa = offset_pa

        self.start_threshold = start_threshold
        self.stop_threshold = stop_threshold

        self.min_duration_ms = min_duration_ms
        self.max_gap_ms = max_gap_ms

        self.pressure_limit_pa = pressure_limit_pa

        self.start_confirm_ms = start_confirm_ms
        self.stop_confirm_ms = stop_confirm_ms

        self.pressure_filter = LowPassFilter(filter_alpha)

        self.reset()

    # --------------------------------------------------
    # Ruecksetzen
    # --------------------------------------------------

    def _clear_breath(self):
        """Setzt nur die Daten der aktuellen Beatmung zurueck."""

        self.state = self.IDLE

        self.volume_ml = 0.0
        self.peak_flow_lpm = 0.0
        self.duration_ms = 0

        self.start_pending_ms = 0
        self.end_pending_ms = 0

        self.end_volume_ml = 0.0
        self.end_duration_ms = 0
        self.end_peak_flow_lpm = 0.0

    def reset(self):
        """Setzt die gesamte Beatmungserkennung zurueck."""

        self._clear_breath()

        self.previous_flow = 0.0
        self.current_flow = 0.0

        self.corrected_pressure = 0.0
        self.filtered_pressure = 0.0

        self.pressure_filter.reset()

    # --------------------------------------------------
    # Interne Hilfsfunktionen
    # --------------------------------------------------

    def _integrate(self, flow, dt_ms):
        """Aktualisiert Volumen, Dauer und Spitzenfluss."""

        self.volume_ml += integrate_volume(
            self.previous_flow,
            flow,
            dt_ms
        )

        self.duration_ms += dt_ms

        self.peak_flow_lpm = max(
            self.peak_flow_lpm,
            flow
        )

    def _finish_breath(self):
        """Erstellt das Ergebnis einer abgeschlossenen Beatmung."""

        result = None

        if self.end_duration_ms >= self.min_duration_ms:

            result = {
                "volume_ml": round(self.end_volume_ml, 1),

                "duration_ms": self.end_duration_ms,

                "peak_flow_lpm": round(
                    self.end_peak_flow_lpm, 1
                )
            }

        self._clear_breath()

        return result

    # --------------------------------------------------
    # Verarbeitung eines Messwerts
    # --------------------------------------------------

    def update(self, pressure_pa, dt_ms):
        """
        Verarbeitet einen neuen Druckmesswert.

        pressure_pa: Differenzdruck in Pa
        dt_ms: Zeit seit letzter Messung in ms

        Rueckgabe:
            None, solange keine Beatmung abgeschlossen ist.
            Dictionary nach abgeschlossener Beatmung.
        """

        # 1. Messintervall kontrollieren

        if (
            not math.isfinite(dt_ms)
            or dt_ms <= 0
            or dt_ms > self.max_gap_ms
        ):
            self.reset()
            return None

        # 2. Druckmesswert kontrollieren

        if not math.isfinite(pressure_pa):

            self.reset()

            raise ValueError("Ungueltiger Druckmesswert")

        if abs(pressure_pa) >= self.pressure_limit_pa:

            self.reset()

            raise ValueError("Druckmessbereich erreicht")

        # 3. Druckoffset entfernen

        self.corrected_pressure = correct_pressure(
            pressure_pa,
            self.offset_pa
        )

        # 4. Drucksignal filtern

        self.filtered_pressure = self.pressure_filter.update(
            self.corrected_pressure
        )

        # 5. Volumenstrom berechnen

        self.current_flow = pressure_to_flow(
            self.filtered_pressure,
            self.k
        )

        # Nur positive Druckdifferenzen integrieren

        flow = max(0.0, self.current_flow)

        result = None

        # ------------------------------------------
        # Zustand: Keine aktive Beatmung
        # ------------------------------------------

        if self.state == self.IDLE:

            if flow >= self.start_threshold:

                self.state = self.START_PENDING

                self.start_pending_ms = dt_ms

                self._integrate(flow, dt_ms)

                if self.start_pending_ms >= self.start_confirm_ms:
                    self.state = self.BREATHING

        # ------------------------------------------
        # Zustand: Beatmungsbeginn bestaetigen
        # ------------------------------------------

        elif self.state == self.START_PENDING:

            if flow >= self.start_threshold:

                self.start_pending_ms += dt_ms

                self._integrate(flow, dt_ms)

                if self.start_pending_ms >= self.start_confirm_ms:

                    self.state = self.BREATHING

            else:

                # Zu kurzer Impuls: Beatmung verwerfen

                self._clear_breath()

        # ------------------------------------------
        # Zustand: Aktive Beatmung
        # ------------------------------------------

        elif self.state == self.BREATHING:

            self._integrate(flow, dt_ms)

            if flow <= self.stop_threshold:

                self.state = self.END_PENDING

                self.end_pending_ms = 0

                # Ergebnis am vermuteten Ende speichern

                self.end_volume_ml = self.volume_ml
                self.end_duration_ms = self.duration_ms
                self.end_peak_flow_lpm = self.peak_flow_lpm

        # ------------------------------------------
        # Zustand: Beatmungsende bestaetigen
        # ------------------------------------------

        elif self.state == self.END_PENDING:

            self._integrate(flow, dt_ms)

            if flow <= self.stop_threshold:

                self.end_pending_ms += dt_ms

                if self.end_pending_ms >= self.stop_confirm_ms:

                    result = self._finish_breath()

            else:

                # Nur kurzer Einbruch des Volumenstroms.
                # Beatmung wird fortgesetzt.

                self.state = self.BREATHING
                self.end_pending_ms = 0

        self.previous_flow = flow

        return result

    # --------------------------------------------------
    # Statusinformationen
    # --------------------------------------------------

    def is_breathing(self):
        """Gibt an, ob eine bestaetigte Beatmung aktiv ist."""

        return self.state in (
            self.BREATHING,
            self.END_PENDING
        )

    def get_current_flow(self):
        """Gibt den aktuellen Volumenstrom zurueck."""

        return self.current_flow

    def get_current_volume(self):
        """Gibt das bisher integrierte Volumen zurueck."""

        return self.volume_ml

    def get_current_duration(self):
        """Gibt die bisherige Beatmungsdauer zurueck."""

        return self.duration_ms

    def get_corrected_pressure(self):
        """Gibt den nullpunktkorrigierten Druck zurueck."""

        return self.corrected_pressure

    def get_filtered_pressure(self):
        """Gibt den gefilterten Druck zurueck."""

        return self.filtered_pressure

    def get_state(self):
        """Gibt den aktuellen Zustand als Text zurueck."""

        if self.state == self.IDLE:
            return "IDLE"

        if self.state == self.START_PENDING:
            return "START_PENDING"

        if self.state == self.BREATHING:
            return "BREATHING"

        if self.state == self.END_PENDING:
            return "END_PENDING"

        return "UNKNOWN"