"""Zielwerte und Schwellen (Frequenz, Tiefe, Entlastung, Hands-off, Volumen, Insufflationsdauer).

Außerdem die Funkeinstellungen, die alle drei Knoten teilen.

Quelle der Zielwerte: ERC-Leitlinien 2021, Basic Life Support Erwachsene
(Olasveengen et al., Resuscitation 161, 2021). Werte mit "Vorschlag" sind
keine Leitlinienwerte, sondern Projektentscheidungen; das Team legt sie
gemeinsam fest und ändert sie nur gemeinsam.

Konvention: Grenzen sind inklusiv, d. h. MIN <= Wert <= MAX gilt als gut.
Einheiten stehen im Namen (_MM, _MS, _ML, _N, _PCT).
"""

# --- Funk (ESP-NOW) -------------------------------------------------------
# Alle Knoten müssen denselben WLAN-Kanal nutzen.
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
# --- Kompression ------------------------------------------------------------
RATE_MIN = 100            # /min (ERC: 100-120/min)
RATE_MAX = 120
RATE_TARGET = 110         # /min, Takt des Metronoms (Mitte des Zielbereichs)

DEPTH_MIN_MM = 50         # mm (ERC: 5-6 cm, nicht mehr als 6 cm)
DEPTH_MAX_MM = 60

# Vollständige Entlastung (ERC: "den Thorax nach jeder Kompression vollständig
# entlasten"). In Studien gilt eine Restkraft ab etwa 2,5 kg als "Leaning".
# Der Kompressionsknoten entscheidet damit und setzt im Paket das Flag
# FLAG_NOT_RELEASED; die Basisstation wertet nur das Flag aus.
RELEASE_MAX_N = 25        # N Restkraft zwischen zwei Kompressionen

# --- Beatmung ---------------------------------------------------------------
VOLUME_MIN_ML = 500       # ml (ERC: so viel, dass sich der Thorax sichtbar
VOLUME_MAX_ML = 600       # hebt; entspricht etwa 6-7 ml/kg, ca. 500-600 ml)

# ERC: Insufflation über etwa 1 s. Toleranz +-0,5 s (Vorschlag).
INSUFFLATION_MIN_MS = 500
INSUFFLATION_MAX_MS = 1500

# --- 30:2-Zyklus ------------------------------------------------------------
COMPRESSIONS_PER_CYCLE = 30   # ERC: 30 Kompressionen ...
BREATHS_PER_CYCLE = 2         # ... dann 2 Beatmungen
# So viele Kompressionen Abweichung gelten noch als korrekter Zyklus
# (Vorschlag: Mitzählen unter Stress ist ungenau, 28-32 ist in Ordnung).
COMPRESSIONS_TOLERANCE = 2

# Hands-off-Zeit: von der letzten Kompression einer Serie bis zur ersten der
# nächsten. ERC: Unterbrechung für 2 Beatmungen höchstens 10 s.
HANDS_OFF_MAX_MS = 10000

# Compression Fraction: Anteil der Zeit mit Kompressionen an der gesamten
# Reanimationszeit. Mindestens 60 %, besser über 80 % (Vorschlag in Anlehnung
# an AHA/ERC-Empfehlungen zur Minimierung von Unterbrechungen).
CCF_MIN_PCT = 60
CCF_GOOD_PCT = 80

# --- Phasenerkennung in cycle_fsm.py (Vorschläge) -----------------------------
# Kommt so lange keine Kompression, beginnt die Pause. Bei 100/min liegen
# 600 ms zwischen zwei Kompressionen; 1500 ms sind also sicher eine Pause.
COMPRESSION_GAP_MS = 1500
# Ohne Kompression und Beatmung so lange -> Reanimation gilt als beendet,
# die Auswertung wird angezeigt.
SESSION_END_MS = 30000
