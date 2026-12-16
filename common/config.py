"""Zielwerte und Schwellen (Frequenz, Tiefe, Entlastung, Hands-off, Volumen, Insufflationsdauer).

Außerdem die Funkeinstellungen, die alle drei Knoten teilen.
"""

# --- Funk (ESP-NOW) -------------------------------------------------------
# Am Integrationstermin (30.11.) festlegen. Alle Knoten müssen denselben
# WLAN-Kanal nutzen.
WIFI_CHANNEL = 1

# MAC-Adressen der Knoten als 6 Bytes, z. B. b"\x24\x0a\xc4\x12\x34\x56".
# Jeder Knoten gibt seine MAC beim Start aus. Solange ein Eintrag leer ist,
# zeigt die Basisstation den Absender als MAC-Adresse an.
MAC_COMPRESSION = b"\xdc\xb4\xd9;$\xb8"
MAC_VENTILATION = b"\x8c\x94\xdfG\xbc8"
MAC_BASE = b"\x8c\x94\xdfG\xbc\xa4"

# ==================================================
# Beatmungsknoten (Teil B)
# ==================================================

# SDP810
SDP810_I2C_ADDRESS = 0x25
SDP810_SDA_PIN = 21
SDP810_SCL_PIN = 22
SDP810_I2C_FREQ = 100000

# Druckmessung
PRESSURE_LIMIT_PA = 500.0
VENTILATION_SAMPLE_MS = 10
ZERO_CALIBRATION_SAMPLES = 100

# Venturi-Geometrie
VENTURI_D1_MM = 16.0
VENTURI_D2_MM = 10.0
AIR_DENSITY = 1.2
DISCHARGE_COEFFICIENT = 1.0

# Venturi-Kalibrierung
VENTURI_K = 6.61

# Beatmungserkennung
BREATH_START_THRESHOLD = 5.0
BREATH_STOP_THRESHOLD = 3.0
BREATH_MIN_DURATION_MS = 50
BREATH_MAX_GAP_MS = 100

# Signalfilterung
BREATH_FILTER_ALPHA = 1.0

# Bestaetigungszeiten
BREATH_START_CONFIRM_MS = 50
BREATH_STOP_CONFIRM_MS = 50