"""Hauptschleife des Kompressionsknotens (Hand-Puck, XIAO ESP32-S3).

Stand M1: Testsender ohne Sensoren. Simuliert 30 Kompressionen mit etwa
110/min und wechselnder Tiefe, dann 5 s Pause für die Beatmungen, und
wiederholt das. Jede siebte Kompression ist als nicht entlastet markiert.
Dazu jede Sekunde ein Lebenszeichen.

Auf das Board kopieren (flach, ohne Ordner):
    mpremote cp common/protocol.py common/config.py common/sender.py common/radio.py node_compression/main.py :


import time

import radio
from sender import Sender

RATE_PER_MIN = 110
INTERVAL_MS = 60000 // RATE_PER_MIN  # Abstand zweier Kompressionen
COMPRESSIONS_PER_CYCLE = 30
PAUSE_MS = 5000


def test_depth_mm(n):
    Tiefe der n-ten Kompression: läuft zwischen 45 und 64 mm hin und her.
    return 45 + (n * 3) % 20


def main():
    e = radio.setup("Kompression")
    peer = radio.base_peer(e)
    tx = Sender(lambda data: e.send(peer, data), ticks_diff=time.ticks_diff)

    n = 0                    # Kompressionen im aktuellen Zyklus
    total = 0
    next_ms = time.ticks_ms()
    print("Sende Testpakete ...")

    while True:
        now = time.ticks_ms()
        tx.tick(now)

        if time.ticks_diff(now, next_ms) >= 0:
            total += 1
            depth = test_depth_mm(total)
            released = total % 7 != 0
            ok = tx.compression(now, depth, RATE_PER_MIN, not_released=not released)
            print("#%-5d Kompression %2d/%d  %d mm%s%s"
                  % (tx.seq - 1, n + 1, COMPRESSIONS_PER_CYCLE, depth,
                     "" if released else "  nicht entlastet",
                     "" if ok else "  SENDEFEHLER"))
            n += 1
            if n < COMPRESSIONS_PER_CYCLE:
                next_ms = time.ticks_add(next_ms, INTERVAL_MS)
            else:
                n = 0
                next_ms = time.ticks_add(next_ms, PAUSE_MS)
                print("Pause (gesendet %d, Fehler %d)" % (tx.sent, tx.failed))

        time.sleep_ms(5)


main()
"""

"""Hauptprogramm des Kompressionsknotens."""

import time

from machine import Pin, ADC, I2C

import radio
from sender import Sender

from mpu6050 import MPU6050
from depth import CompressionProcessor


# ---------------------------------------------------------
# PINBELEGUNG
# ---------------------------------------------------------

PIN_SDA = 5
PIN_SCL = 6
PIN_FSR = 1

I2C_ID = 0


# ---------------------------------------------------------
# EINSTELLUNGEN
# ---------------------------------------------------------

FSR_PRESS_THRESHOLD = 700
FSR_REARM_THRESHOLD = 500
FSR_RELEASE_THRESHOLD = 300

SAMPLE_INTERVAL_MS = 10

IMU_AXIS = 2


# ---------------------------------------------------------
# SENSOREN INITIALISIEREN
# ---------------------------------------------------------

def setup_sensors():

    print("Initialisiere Sensoren ...")

    # MPU6050
    i2c = I2C(
        I2C_ID,
        scl=Pin(PIN_SCL),
        sda=Pin(PIN_SDA),
        freq=400000
    )

    devices = i2c.scan()

    print("I2C-Geraete:", devices)

    if 0x68 not in devices:
        raise RuntimeError(
            "MPU6050 wurde nicht gefunden!"
        )

    imu = MPU6050(i2c)

    # FSR 406
    fsr = ADC(Pin(PIN_FSR))

    fsr.atten(ADC.ATTN_11DB)
    fsr.width(ADC.WIDTH_12BIT)

    print("FSR initialisiert!")

    return imu, fsr


# ---------------------------------------------------------
# HAUPTPROGRAMM
# ---------------------------------------------------------

def main():

    print()
    print("================================")
    print("     REAFLOW KOMPRESSIONSNODE")
    print("================================")

    # Sensoren starten
    imu, fsr = setup_sensors()

    # MPU6050 kalibrieren
    print()
    print("MPU6050-Kalibrierung")
    print("Sensor ruhig in Messlage halten!")

    offset = imu.calibrate_accel(samples=100)

    print("Kalibrierung abgeschlossen.")
    print("Offset:", offset)

    # Kompressionsverarbeitung
    processor = CompressionProcessor(
        press_threshold=FSR_PRESS_THRESHOLD,
        rearm_threshold=FSR_REARM_THRESHOLD,
        release_threshold=FSR_RELEASE_THRESHOLD,
        axis=IMU_AXIS,
        ticks_diff=time.ticks_diff
    )

    processor.set_accel_offset(offset)

    # -----------------------------------------------------
    # ESP-NOW starten
    # -----------------------------------------------------

    print()
    print("Starte ESP-NOW ...")

    e = radio.setup("Kompression")

    peer = radio.base_peer(e)

    tx = Sender(
        lambda data: e.send(peer, data),
        ticks_diff=time.ticks_diff
    )

    print()
    print("================================")
    print("KOMPRESSIONSNODE BEREIT")
    print("Warte auf Kompressionen ...")
    print("================================")

    # -----------------------------------------------------
    # MESSLOOP
    # -----------------------------------------------------

    last_sample = time.ticks_ms()

    while True:

        now = time.ticks_ms()

        # Lebenszeichen an Basisstation senden
        tx.tick(now)

        # Sensoren im festen Intervall auslesen
        if time.ticks_diff(
            now,
            last_sample
        ) >= SAMPLE_INTERVAL_MS:

            last_sample = now

            # FSR lesen
            fsr_value = fsr.read()

            # MPU6050 lesen
            ax, ay, az, gx, gy, gz = imu.read()

            # Kompression verarbeiten
            event = processor.update(
                fsr_value,
                (ax, ay, az),
                now
            )

            # -------------------------------------------------
            # Wenn eine Kompression abgeschlossen ist
            # -------------------------------------------------

            if event is not None:

                depth_mm, rate, not_released = event

                # Messdaten an Basisstation senden
                success = tx.compression(
                    now,
                    depth_mm,
                    rate,
                    not_released=not_released
                )

                # Terminalausgabe
                print()
                print("--------------------------------")

                print(
                    "Kompression:",
                    processor.total_compressions
                )

                print(
                    "FSR:",
                    fsr_value
                )

                print(
                    "Tiefe (Schaetzung):",
                    round(depth_mm, 1),
                    "mm"
                )

                print(
                    "Frequenz:",
                    round(rate, 1),
                    "pro Minute"
                )

                print(
                    "Entlastet:",
                    not not_released
                )

                if success:
                    print("ESP-NOW: erfolgreich gesendet")
                else:
                    print("ESP-NOW: SENDEN FEHLGESCHLAGEN")

                print("--------------------------------")

        time.sleep_ms(2)


# ---------------------------------------------------------
# START
# ---------------------------------------------------------

main()