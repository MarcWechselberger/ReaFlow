"""
ReaFlow - SDP810-500Pa Hardwaretest

Funktionen:
- I2C-Bus scannen
- Sensor initialisieren
- CRC-Pruefsummen kontrollieren
- Differenzdruck messen
- Temperatur messen
- Nullpunktkalibrierung
- Volumenstrom abschaetzen
- Messbereich ueberwachen
- Minimale und maximale Druckwerte erfassen

Ausfuehrung: ESP32 mit MicroPython
"""

from machine import Pin, I2C
import time
import math


# ==================================================
# KONFIGURATION
# ==================================================

SDA_PIN = 21
SCL_PIN = 22

I2C_FREQUENCY = 100000
SENSOR_ADDRESS = 0x25

CMD_START = 0x3615
CMD_STOP = 0x3FF9

PRESSURE_LIMIT_PA = 500.0

SAMPLE_INTERVAL_MS = 100
CALIBRATION_SAMPLES = 100

# Venturi-Geometrie (vorlaeufige Werte)
D1_MM = 16.0
D2_MM = 10.0

AIR_DENSITY = 1.2
DISCHARGE_COEFFICIENT = 1.0


# ==================================================
# SENSORFUNKTIONEN
# ==================================================

def send_command(i2c, command):
    """Sendet einen 16-Bit-Befehl an den Sensor."""

    data = bytes([
        (command >> 8) & 0xFF,
        command & 0xFF
    ])

    i2c.writeto(SENSOR_ADDRESS, data)


def crc8(data):
    """Sensirion CRC-8: Polynom 0x31, Startwert 0xFF."""

    crc = 0xFF

    for byte in data:
        crc ^= byte

        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ 0x31) & 0xFF
            else:
                crc = (crc << 1) & 0xFF

    return crc


def signed16(msb, lsb):
    """Wandelt zwei Bytes in einen signed Integer um."""

    value = (msb << 8) | lsb

    if value >= 32768:
        value -= 65536

    return value


def read_sensor(i2c):
    """Liest Druck, Temperatur und Skalierungsfaktor."""

    data = i2c.readfrom(SENSOR_ADDRESS, 9)

    # CRC-Pruefung aller drei Datenwoerter
    for index in (0, 3, 6):

        if crc8(data[index:index + 2]) != data[index + 2]:
            raise ValueError(
                "CRC-Fehler bei Byte {}".format(index)
            )

    raw_pressure = signed16(data[0], data[1])
    raw_temperature = signed16(data[3], data[4])

    scale_factor = (data[6] << 8) | data[7]

    if scale_factor == 0:
        raise ValueError("Ungueltiger Skalierungsfaktor")

    pressure_pa = raw_pressure / scale_factor
    temperature_c = raw_temperature / 200.0

    return pressure_pa, temperature_c, scale_factor


# ==================================================
# VENTURI-BERECHNUNG
# ==================================================

def calculate_k():

    d1 = D1_MM / 1000
    d2 = D2_MM / 1000

    a1 = math.pi * d1**2 / 4
    a2 = math.pi * d2**2 / 4

    return (
        60000
        * DISCHARGE_COEFFICIENT
        * a2
        * math.sqrt(
            2 / (
                AIR_DENSITY
                * (1 - (a2 / a1)**2)
            )
        )
    )


def pressure_to_flow(pressure_pa, k):

    if pressure_pa >= 0:
        return k * math.sqrt(pressure_pa)

    return -k * math.sqrt(-pressure_pa)


# ==================================================
# NULLPUNKTKALIBRIERUNG
# ==================================================

def calibrate_zero(i2c):

    print()
    print("Nullpunktkalibrierung startet.")
    print("Keine Luftstroemung erzeugen!")

    time.sleep(3)

    samples = []

    for _ in range(CALIBRATION_SAMPLES):

        pressure, temperature, scale = read_sensor(i2c)

        samples.append(pressure)

        time.sleep_ms(10)

    offset = sum(samples) / len(samples)

    variance = sum(
        (value - offset)**2 for value in samples
    ) / len(samples)

    noise = math.sqrt(variance)

    print("Kalibrierung abgeschlossen.")
    print("Offset: {:.4f} Pa".format(offset))
    print("Rauschen: {:.4f} Pa".format(noise))
    print("Minimum: {:.4f} Pa".format(min(samples)))
    print("Maximum: {:.4f} Pa".format(max(samples)))

    return offset


# ==================================================
# HAUPTPROGRAMM
# ==================================================

def main():

    print()
    print("=" * 50)
    print("ReaFlow - SDP810 Hardwaretest")
    print("=" * 50)

    # CRC-Selbsttest
    if crc8(bytes([0xBE, 0xEF])) != 0x92:
        raise RuntimeError("CRC-Selbsttest fehlgeschlagen")

    print("[OK] CRC-Selbsttest")

    # I2C initialisieren
    i2c = I2C(
        0,
        sda=Pin(SDA_PIN),
        scl=Pin(SCL_PIN),
        freq=I2C_FREQUENCY
    )

    print("[OK] I2C initialisiert")

    # I2C-Bus scannen
    devices = i2c.scan()

    print("Gefundene I2C-Geraete:")

    for address in devices:
        print("  " + hex(address))

    if SENSOR_ADDRESS not in devices:

        print("[FEHLER] SDP810 nicht gefunden!")
        print("Bitte Verkabelung kontrollieren.")

        return

    print("[OK] SDP810 gefunden: 0x25")

    # Eventuell laufende Messung stoppen
    try:
        send_command(i2c, CMD_STOP)
        time.sleep_ms(20)

    except OSError:
        pass

    # Kontinuierliche Druckmessung starten
    send_command(i2c, CMD_START)

    try:

        time.sleep_ms(100)

        print("[OK] Kontinuierliche Messung gestartet")

        # Erste Messung
        pressure, temperature, scale = read_sensor(i2c)

        print()
        print("Erste Sensordaten:")
        print("Druck: {:.3f} Pa".format(pressure))
        print("Temperatur: {:.2f} C".format(temperature))
        print("Skalierungsfaktor:", scale)

        if scale != 60:
            print("[WARNUNG] Skalierungsfaktor ungleich 60.")
            print("Sensormodell kontrollieren.")

        # Nullpunkt bestimmen
        offset = calibrate_zero(i2c)

        # Theoretischen Venturi-Faktor berechnen
        k = calculate_k()

        print()
        print("Venturi-Faktor k: {:.4f}".format(k))
        print("Volumenstrom ist noch nicht kalibriert.")

        print()
        print("=" * 50)
        print("LIVE-MESSUNG")
        print("Beatmungsbeutel betaetigen.")
        print("Abbruch mit STRG+C")
        print("=" * 50)

        minimum_pressure = float("inf")
        maximum_pressure = float("-inf")

        measurement_count = 0
        error_count = 0

        start_time = time.ticks_ms()

        while True:

            try:

                pressure, temperature, scale = read_sensor(i2c)

                corrected_pressure = pressure - offset

                flow = pressure_to_flow(
                    corrected_pressure,
                    k
                )

                minimum_pressure = min(
                    minimum_pressure,
                    corrected_pressure
                )

                maximum_pressure = max(
                    maximum_pressure,
                    corrected_pressure
                )

                measurement_count += 1

                elapsed = time.ticks_diff(
                    time.ticks_ms(),
                    start_time
                ) / 1000

                # Status bestimmen
                if abs(pressure) >= PRESSURE_LIMIT_PA:
                    status = "MESSBEREICH!"

                elif corrected_pressure > 2:
                    status = "DP POSITIV"

                elif corrected_pressure < -2:
                    status = "DP NEGATIV"

                else:
                    status = "RUHE"

                print(
                    "t={:7.2f}s | "
                    "dp={:+8.3f} Pa | "
                    "Q={:+7.2f} l/min | "
                    "T={:5.2f} C | {}".format(
                        elapsed,
                        corrected_pressure,
                        flow,
                        temperature,
                        status
                    )
                )

            except (OSError, ValueError) as error:

                error_count += 1

                print("[MESSFEHLER]", error)

            time.sleep_ms(SAMPLE_INTERVAL_MS)

    except KeyboardInterrupt:

        print()
        print("=" * 50)
        print("TEST BEENDET")
        print("=" * 50)

        if "measurement_count" in locals():

            print("Gueltige Messungen:", measurement_count)
            print("Messfehler:", error_count)

            if measurement_count > 0:

                print(
                    "Minimaler Druck: {:.3f} Pa".format(
                        minimum_pressure
                    )
                )

                print(
                    "Maximaler Druck: {:.3f} Pa".format(
                        maximum_pressure
                    )
                )

    finally:

        try:
            send_command(i2c, CMD_STOP)
            print("[OK] Sensor gestoppt")

        except OSError:
            print("[WARNUNG] Sensor konnte nicht gestoppt werden")


if __name__ == "__main__":
    main()