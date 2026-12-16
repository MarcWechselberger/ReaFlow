"""Metronom und Hands-off-Warnton der Basisstation (passiver Piezo an GPIO25).

Aufteilung wie bei OLED und LED-Ring:
    machine.PWM   Tonerzeugung, nur in create_buzzer()
    cycle_fsm.py  Phase der Reanimation
    metronome.py  wann geklickt und gewarnt wird

Metronome und HandsOffAlarm steuern jedes Objekt mit der Schnittstelle
on(freq) / off(), daher laufen sie auch am PC und lassen sich mit einem Fake
testen. Beide teilen sich einen Buzzer; das geht, weil das Metronom nur in
KOMPRESSION und der Warnton nur in PAUSE spielt.

Verhalten (Projektplan: Kompressionsfrequenz 100-120/min -> Metronom):
    - Klickt in der Phase KOMPRESSION im Takt config.RATE_TARGET (110/min).
    - Der erste Klick kommt mit der ersten Kompression einer Serie, damit
      Takt und Hände von Anfang an zusammenpassen.
    - In BEREIT, PAUSE (Beatmung) und AUSWERTUNG ist es still. Die Pause
      beginnt erst COMPRESSION_GAP_MS nach der letzten Kompression, so lange
      läuft das Metronom noch nach (2-3 Klicks).

Warnton (Projektplan: Hands-off-Zeit unter 10 s, sonst Warnton):
    - Dauert die Pause länger als config.HANDS_OFF_MAX_MS, spielt der Buzzer
      jede Sekunde einen Zweiklang (1000 Hz, dann 1500 Hz), höchstens
      ALARM_REPEATS-mal pro Pause. Der LED-Ring blinkt weiter rot.
    - Er hört mit der nächsten Kompression auf, mit dem Ende der Reanimation
      (Taster oder SESSION_END_MS) oder nach ALARM_REPEATS Wiederholungen.
      So piept er nicht bis zur Auswertung weiter, wenn die Übung eigentlich
      schon vorbei ist. Erst die nächste zu lange Pause warnt wieder.

Timing: Die Hauptschleife wartet höchstens wait_ms() lange auf Funkpakete
und ruft danach update() auf. So kommt jeder Klick auf wenige ms genau,
obwohl recv() sonst bis zu 100 ms blockiert.
"""

try:
    import config  # auf dem ESP32 liegen alle Dateien flach im Dateisystem
    import cycle_fsm
except ImportError:
    from common import config
    import cycle_fsm

BUZZER_PIN = 25       # laut Projektplan (Basis, passiver Buzzer, PWM)
CLICK_HZ = 2000       # Tonhöhe des Klicks, am 16.12. gut hörbar getestet
CLICK_MS = 30         # Länge eines Klicks

# Warnton: Schritte aus (Frequenz oder None für Stille, Dauer in ms), wird
# wiederholt. Zusammen 1 s, wie der Warnton aus tools/test_buzzer.py.
ALARM_PATTERN = ((1000, 150), (1500, 150), (None, 700))
ALARM_REPEATS = 5     # so oft pro Pause, danach still


def _default_diff(a, b):
    return a - b


def _default_add(a, b):
    return a + b


class Buzzer:
    """Passiver Piezo an einem PWM-Pin: on(freq) spielt, off() schweigt."""

    def __init__(self, pin=BUZZER_PIN):
        from machine import PWM, Pin

        self.pwm = PWM(Pin(pin), freq=CLICK_HZ, duty_u16=0)

    def on(self, freq):
        self.pwm.freq(freq)
        self.pwm.duty_u16(32768)  # 50 % = lautester Ton beim Piezo

    def off(self):
        self.pwm.duty_u16(0)


def create_buzzer(pin=BUZZER_PIN):
    return Buzzer(pin)


class Metronome:
    """Klickt während der Kompressionsphase im Zieltakt.

    buzzer:     Buzzer oder Fake mit on(freq) und off()
    fsm:        cycle_fsm.CycleFSM, liefert die Phase
    ticks_diff, ticks_add: auf dem ESP32 time.ticks_diff / time.ticks_add
    """

    def __init__(self, buzzer, fsm, ticks_diff=None, ticks_add=None,
                 rate=config.RATE_TARGET, click_ms=CLICK_MS, freq=CLICK_HZ):
        self.buzzer = buzzer
        self.fsm = fsm
        self.diff = ticks_diff or _default_diff
        self.add = ticks_add or _default_add
        self.period_ms = round(60000 / rate)
        self.click_ms = click_ms
        self.freq = freq
        self.enabled = True

        self.running = False
        self.next_ms = None     # nächster Klick
        self.off_ms = None      # Ende des laufenden Klicks, None = still
        self.clicks = 0

    def update(self, now_ms):
        """Regelmäßig aufrufen: startet und beendet Klicks.

        Gibt True zurück, wenn gerade ein Klick begonnen hat.
        """
        if self.off_ms is not None and self.diff(now_ms, self.off_ms) >= 0:
            self.buzzer.off()
            self.off_ms = None

        active = self.enabled and self.fsm.state == cycle_fsm.COMPRESSION
        if not active:
            if self.running:
                self.stop()
            return False

        if not self.running:
            self.running = True
            self.next_ms = now_ms
        if self.diff(now_ms, self.next_ms) < 0:
            return False

        self.buzzer.on(self.freq)
        self.off_ms = self.add(now_ms, self.click_ms)
        self.clicks += 1
        self.next_ms = self.add(self.next_ms, self.period_ms)
        if self.diff(self.next_ms, now_ms) <= 0:
            # Schleife hing länger als eine Periode: neu ansetzen statt nachholen
            self.next_ms = self.add(now_ms, self.period_ms)
        return True

    def wait_ms(self, now_ms):
        """ms bis zum nächsten Ereignis (Klick an oder aus), None wenn still."""
        times = []
        if self.off_ms is not None:
            times.append(self.diff(self.off_ms, now_ms))
        if self.running:
            times.append(self.diff(self.next_ms, now_ms))
        if not times:
            return None
        return max(0, min(times))

    def stop(self):
        """Sofort still; der nächste Start beginnt mit einem Klick."""
        self.buzzer.off()
        self.running = False
        self.next_ms = None
        self.off_ms = None


class HandsOffAlarm:
    """Warnton, solange die Pause länger als HANDS_OFF_MAX_MS dauert.

    buzzer:     Buzzer oder Fake mit on(freq) und off()
    fsm:        cycle_fsm.CycleFSM, liefert Phase und Hands-off-Zeit
    ticks_diff, ticks_add: auf dem ESP32 time.ticks_diff / time.ticks_add
    """

    def __init__(self, buzzer, fsm, ticks_diff=None, ticks_add=None,
                 pattern=ALARM_PATTERN, repeats=ALARM_REPEATS):
        self.buzzer = buzzer
        self.fsm = fsm
        self.diff = ticks_diff or _default_diff
        self.add = ticks_add or _default_add
        self.pattern = pattern
        self.period_ms = sum(ms for _, ms in pattern)
        self.repeats = repeats
        self.enabled = True

        self.running = False
        self.done = False       # Wiederholungen dieser Pause aufgebraucht
        self.count = 0          # Muster in dieser Pause
        self.step = 0           # nächster Schritt im Muster
        self.next_ms = None     # wann er beginnt
        self.alarms = 0         # wie oft das Muster begonnen hat

    def update(self, now_ms):
        """Regelmäßig aufrufen. Gibt True zurück, wenn ein Muster begonnen hat."""
        active = (self.enabled and self.fsm.state == cycle_fsm.PAUSE
                  and self.fsm.hands_off_exceeded(now_ms))
        if not active:
            if self.running:
                self.stop()
            self.done = False
            self.count = 0
            return False
        if self.done:
            return False

        if not self.running:
            self.running = True
            self.step = 0
            self.next_ms = now_ms
        if self.diff(self.next_ms, now_ms) < -self.period_ms:
            # Schleife hing länger als ein Muster: neu ansetzen statt nachholen
            self.step = 0
            self.next_ms = now_ms

        started = False
        while self.diff(now_ms, self.next_ms) >= 0:
            if self.step == 0 and self.count >= self.repeats:
                self.stop()
                self.done = True
                return started
            freq, ms = self.pattern[self.step]
            if freq:
                self.buzzer.on(freq)
            else:
                self.buzzer.off()
            if self.step == 0:
                self.alarms += 1
                self.count += 1
                started = True
            self.next_ms = self.add(self.next_ms, ms)
            self.step = (self.step + 1) % len(self.pattern)
        return started

    def wait_ms(self, now_ms):
        """ms bis zum nächsten Tonwechsel, None wenn still."""
        if not self.running:
            return None
        return max(0, self.diff(self.next_ms, now_ms))

    def stop(self):
        """Sofort still; ein neuer Alarm beginnt wieder mit dem ersten Ton."""
        self.buzzer.off()
        self.running = False
        self.next_ms = None
