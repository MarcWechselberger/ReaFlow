"""ReaFlow - Buzzer-Hardwaretest für die Basisstation.

Läuft auf dem ESP32, ohne Funk und ohne weitere Dateien auf dem Board.

Ausführen vom PC aus (die Datei wird nicht aufs Board kopiert):
    mpremote run tools/test_buzzer.py

Schritte:
    1. Tonleiter 500 / 1000 / 2000 / 4000 Hz -> vier verschieden hohe Töne.
                                                Klingen alle gleich, ist es
                                                ein aktiver Buzzer.
    2. Metronom 110/min, 8 Schläge           -> kurze Klicks im CPR-Takt
    3. Warnton                               -> 3 x zweistimmiger Alarm
"""

import time

from machine import PWM, Pin

BUZZER_PIN = 25   # laut Projektplan (Basis, passiver Buzzer, PWM)
RATE = 110        # /min, wie config.RATE_TARGET


def tone(pwm, freq, ms):
    pwm.freq(freq)
    pwm.duty_u16(32768)   # 50 % = lautester Ton beim Piezo
    time.sleep_ms(ms)
    pwm.duty_u16(0)


pwm = PWM(Pin(BUZZER_PIN), freq=1000, duty_u16=0)
try:
    print("1) Tonleiter an GPIO%d ..." % BUZZER_PIN)
    for f in (500, 1000, 2000, 4000):
        print("   %d Hz" % f)
        tone(pwm, f, 400)
        time.sleep_ms(200)

    print("2) Metronom %d/min, 8 Schläge ..." % RATE)
    period = 60000 // RATE
    for _ in range(8):
        t0 = time.ticks_ms()
        tone(pwm, 2000, 30)
        time.sleep_ms(period - time.ticks_diff(time.ticks_ms(), t0))

    print("3) Warnton ...")
    for _ in range(3):
        tone(pwm, 1000, 150)
        tone(pwm, 1500, 150)
        time.sleep_ms(200)
finally:
    pwm.deinit()
    Pin(BUZZER_PIN, Pin.OUT, value=0)
print("Fertig.")
