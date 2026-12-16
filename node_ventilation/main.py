"""Hauptschleife des Beatmungsknotens (Flow-Adapter, ESP32-DevKit).

Stand M2:
- Differenzdruckmessung mit SDP810
- Automatische Nullpunktkalibrierung
- Druckmessung mit 100 Hz
- Volumenstromberechnung
- Volumenintegration
- Automatische Beatmungserkennung
- ESP-NOW-Uebertragung echter Beatmungsdaten
- Periodische Lebenszeichen
- Behandlung von Sensorfehlern
"""

import time

from machine import Pin, I2C

import config
import radio

from sdp8xx import SDP810
from sender import Sender
from flow import BreathDetector, calibrate_zero


# --------------------------------------------------
# Sensorinitialisierung
# --------------------------------------------------

def init_sensor():
    """Initialisiert die I2C-Kommunikation und den SDP810."""

    print("Initialisiere SDP810 ...")

    i2c = I2C(
        0,
        sda=Pin(config.SDP810_SDA_PIN),
        scl=Pin(config.SDP810_SCL_PIN),
        freq=config.SDP810_I2C_FREQ
    )

    sensor = SDP810(
        i2c,
        address=config.SDP810_I2C_ADDRESS
    )

    # Eventuell laufende Messung beenden
    try:
        sensor.stop()

    except OSError:
        pass

    time.sleep_ms(20)

    # Kontinuierliche Druckmessung starten
    sensor.start()

    time.sleep_ms(100)

    # Kommunikation ueberpruefen
    pressure = sensor.read_pressure()

    print("SDP810 erfolgreich gestartet")
    print("Aktueller Druck: %.3f Pa" % pressure)

    return sensor


# --------------------------------------------------
# Nullpunktkalibrierung
# --------------------------------------------------

def calibrate_sensor(sensor, tx):
    """Ermittelt den Druckoffset ohne Luftstroemung."""

    print()
    print("Nullpunktkalibrierung")
    print("Keine Luft durch den Adapter stroemen lassen!")

    # Wartezeit vor der Kalibrierung
    for _ in range(20):

        tx.tick(time.ticks_ms())
        time.sleep_ms(100)

    samples = []

    for _ in range(config.ZERO_CALIBRATION_SAMPLES):

        tx.tick(time.ticks_ms())

        pressure = sensor.read_pressure()

        if abs(pressure) >= config.PRESSURE_LIMIT_PA:
            raise ValueError("Druckmessbereich erreicht")

        samples.append(pressure)

        time.sleep_ms(config.VENTILATION_SAMPLE_MS)

    offset = calibrate_zero(samples)

    print("Kalibrierung abgeschlossen")
    print("Druckoffset: %.4f Pa" % offset)
    print("Minimalwert: %.4f Pa" % min(samples))
    print("Maximalwert: %.4f Pa" % max(samples))
    print()

    return offset


# --------------------------------------------------
# Beatmungserkennung initialisieren
# --------------------------------------------------

def init_detector(offset):
    """Erstellt den Beatmungsdetektor mit der Konfiguration."""

    detector = BreathDetector(

        k=config.VENTURI_K,

        offset_pa=offset,

        start_threshold=config.BREATH_START_THRESHOLD,

        stop_threshold=config.BREATH_STOP_THRESHOLD,

        min_duration_ms=config.BREATH_MIN_DURATION_MS,

        max_gap_ms=config.BREATH_MAX_GAP_MS,

        pressure_limit_pa=config.PRESSURE_LIMIT_PA,

        filter_alpha=config.BREATH_FILTER_ALPHA,

        start_confirm_ms=config.BREATH_START_CONFIRM_MS,

        stop_confirm_ms=config.BREATH_STOP_CONFIRM_MS
    )

    return detector


# --------------------------------------------------
# Sensor-Neustart bei Kommunikationsfehlern
# --------------------------------------------------

def restart_sensor(sensor):
    """Versucht, die kontinuierliche Messung neu zu starten."""

    print("Versuche SDP810 neu zu starten ...")

    try:

        try:
            sensor.stop()

        except OSError:
            pass

        time.sleep_ms(20)

        sensor.start()

        time.sleep_ms(100)

        sensor.read_pressure()

        print("SDP810 wieder erreichbar")

        return True

    except (OSError, ValueError) as error:

        print("Sensor-Neustart fehlgeschlagen:", error)

        return False


# --------------------------------------------------
# Hauptprogramm
# --------------------------------------------------

def main():

    print()
    print("========================================")
    print("ReaFlow - Beatmungsknoten")
    print("M2 - Echte Beatmungsdaten")
    print("========================================")
    print()

    # ----------------------------------------------
    # ESP-NOW initialisieren
    # ----------------------------------------------

    e = radio.setup("Beatmung")

    peer = radio.base_peer(e)

    tx = Sender(
        lambda data: e.send(peer, data),
        ticks_diff=time.ticks_diff
    )

    print("ESP-NOW initialisiert")

    # ----------------------------------------------
    # Sensor initialisieren
    # ----------------------------------------------

    sensor = init_sensor()

    try:

        # ------------------------------------------
        # Nullpunktkalibrierung
        # ------------------------------------------

        offset = calibrate_sensor(sensor, tx)

        # ------------------------------------------
        # Beatmungserkennung initialisieren
        # ------------------------------------------

        detector = init_detector(offset)

        print("Venturi-Faktor: %.4f" % config.VENTURI_K)

        print(
            "Messintervall: %d ms"
            % config.VENTILATION_SAMPLE_MS
        )

        print(
            "Startschwelle: %.1f l/min"
            % config.BREATH_START_THRESHOLD
        )

        print(
            "Stoppschwelle: %.1f l/min"
            % config.BREATH_STOP_THRESHOLD
        )

        print()
        print("Messung gestartet")
        print("Warte auf Beatmung ...")
        print()

        # ------------------------------------------
        # Laufzeitvariablen
        # ------------------------------------------

        total_breaths = 0

        sensor_errors = 0

        consecutive_errors = 0

        last_sample_ms = time.ticks_ms()

        sensor_ready = True

        next_retry_ms = last_sample_ms

        # ------------------------------------------
        # Kontinuierliche Hauptschleife
        # ------------------------------------------

        while True:

            now = time.ticks_ms()

            # Lebenszeichen an Basisstation senden
            tx.tick(now)

            # --------------------------------------
            # Sensor-Wiederverbindung
            # --------------------------------------

            if not sensor_ready:

                if time.ticks_diff(now, next_retry_ms) >= 0:

                    sensor_ready = restart_sensor(sensor)

                    if sensor_ready:

                        detector.reset()

                        consecutive_errors = 0

                        last_sample_ms = time.ticks_ms()

                    else:

                        next_retry_ms = time.ticks_add(
                            time.ticks_ms(),
                            1000
                        )

                time.sleep_ms(5)

                continue

            # --------------------------------------
            # Abtastintervall ueberpruefen
            # --------------------------------------

            dt_ms = time.ticks_diff(
                now,
                last_sample_ms
            )

            if dt_ms < config.VENTILATION_SAMPLE_MS:

                time.sleep_ms(1)

                continue

            # --------------------------------------
            # Differenzdruck messen
            # --------------------------------------

            try:

                pressure = sensor.read_pressure()

                sample_ms = time.ticks_ms()

                dt_ms = time.ticks_diff(
                    sample_ms,
                    last_sample_ms
                )

                last_sample_ms = sample_ms

                consecutive_errors = 0

            except (OSError, ValueError) as error:

                sensor_errors += 1

                consecutive_errors += 1

                detector.reset()

                last_sample_ms = time.ticks_ms()

                print("Sensorfehler:", error)

                # Nach drei Fehlern Sensor neu starten
                if consecutive_errors >= 3:

                    sensor_ready = False

                    next_retry_ms = time.ticks_add(
                        time.ticks_ms(),
                        500
                    )

                continue

            # --------------------------------------
            # Druckmesswert auswerten
            # --------------------------------------

            try:

                result = detector.update(
                    pressure,
                    dt_ms
                )

            except ValueError as error:

                detector.reset()

                print("Messwert verworfen:", error)

                continue

            # --------------------------------------
            # Abgeschlossene Beatmung verarbeiten
            # --------------------------------------

            if result is not None:

                total_breaths += 1

                volume = result["volume_ml"]

                duration = result["duration_ms"]

                peak_flow = result["peak_flow_lpm"]

                # ESP-NOW-Paket senden
                ok = tx.ventilation(

                    sample_ms,

                    int(round(volume)),

                    int(round(duration))
                )

                # ----------------------------------
                # Terminalausgabe
                # ----------------------------------

                print()
                print("--------------------------------")

                print("Beatmung #%d" % total_breaths)

                print("Volumen:    %.1f ml" % volume)

                print("Dauer:      %d ms" % duration)

                print("Peak Flow:  %.1f l/min" % peak_flow)

                print(
                    "ESP-NOW:    %s"
                    % ("OK" if ok else "SENDEFEHLER")
                )

                print("Gesendet:   %d" % tx.sent)

                print("Sendefehler: %d" % tx.failed)

                print("Sensorfehler: %d" % sensor_errors)

                print("--------------------------------")

    except KeyboardInterrupt:

        print()
        print("Messung beendet")

    finally:

        try:
            sensor.stop()

        except OSError:
            pass

        print("SDP810 gestoppt")


main()