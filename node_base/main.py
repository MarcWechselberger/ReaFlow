"""Hauptschleife der Basisstation (ESP-NOW-Empfang, CPR-Zustandsmaschine).

Empfängt die Pakete der Sensorknoten, gibt sie an die Zustandsmaschine
(cycle_fsm.py) weiter und zeigt Live-Werte, Pausen und am Ende die
Auswertung am OLED. Der LED-Ring (ledring.py) gibt Ampelfeedback für Tiefe
und Volumen und blinkt rot, wenn die Pause zu lang wird. Das Metronom
(metronome.py) klickt während der Kompressionen im Zieltakt; dauert die
Pause länger als 10 s, ertönt ein Warnton. Im Terminal
erscheinen Pakete, Phasenwechsel und abgeschlossene Zyklen. Ohne OLED,
LED-Ring oder Buzzer läuft alles außer der jeweiligen Ausgabe weiter.

Taster (GPIO27 gegen GND): während einer Reanimation beendet er sie und
zeigt die Auswertung, sonst setzt er auf "Bereit" zurück.

Auf das Board kopieren (flach, ohne Ordner):
    mpremote cp common/protocol.py common/config.py common/radio.py node_base/receiver.py node_base/cycle_fsm.py node_base/oled.py node_base/logo.py node_base/ui.py node_base/ledring.py node_base/metronome.py node_base/main.py :
"""

import time

from machine import Pin

import config
import cycle_fsm
import ledring
import metronome
import radio
import ui
from receiver import Receiver, format_event

RECV_TIMEOUT_MS = 100  # so oft wird spätestens auf Ausfälle und Pausen geprüft
BUTTON_PIN = 27        # laut Projektplan, interner Pull-up, gegen GND schalten
DEBOUNCE_MS = 300
# OLED.show() braucht über I2C 32 ms (gemessen am 16.12.). Steht ein Klick
# so kurz bevor (oder läuft gerade), wird erst in der nächsten Runde gezeichnet.
RENDER_GUARD_MS = 40


def next_sound_ms(sounds, now, limit):
    """ms bis zum nächsten Tonwechsel von Metronom oder Warnton, höchstens limit."""
    for s in sounds:
        wait = s.wait_ms(now)
        if wait is not None and wait < limit:
            limit = wait
    return limit


def print_cycle(now, c):
    print("%8d ms  ZYKLUS %d: %d Kompressionen%s, %d Beatmungen%s, "
          "Hands-off %.1f s%s  -> %s"
          % (now, c.number,
             c.compressions, "" if c.compressions_ok else " (!)",
             c.breaths, "" if c.breaths_ok else " (!)",
             c.hands_off_ms / 1000, "" if c.hands_off_ok else " (!)",
             "OK" if c.ok else "NICHT OK"))


def report_state(now, fsm, old_state, old_cycles):
    """Phasenwechsel und neue Zyklen im Terminal ausgeben."""
    if len(fsm.cycles) != old_cycles and fsm.last_cycle:
        print_cycle(now, fsm.last_cycle)
    if fsm.state != old_state:
        print("%8d ms  PHASE: %s" % (now, fsm.state))
        if fsm.state == cycle_fsm.EVALUATION:
            for line in ui.evaluation_lines(fsm):
                print("            " + line)


def main():
    fsm = cycle_fsm.CycleFSM(ticks_diff=time.ticks_diff)

    # Logo vor dem Funkstart zeigen, damit in den 5 s keine Pakete verfallen
    try:
        disp = ui.Display(ui.create_display(), fsm, ticks_diff=time.ticks_diff)
        disp.show_logo()
        time.sleep_ms(ui.LOGO_MS)
        disp.splash()
    except OSError as err:
        print("OLED nicht verfügbar:", err)
        disp = None

    try:
        ring = ledring.Ring(ledring.create_ring(), fsm, ticks_diff=time.ticks_diff)
        ring.render(time.ticks_ms())
    except Exception as err:  # z. B. ValueError bei falschem Pin
        print("LED-Ring nicht verfügbar:", err)
        ring = None

    # Warnton zuerst: Endet die Pause mit einer Kompression, schaltet sein
    # stop() den Buzzer aus, bevor das Metronom den ersten Klick spielt.
    try:
        buzzer = metronome.create_buzzer()
        sounds = (
            metronome.HandsOffAlarm(buzzer, fsm, ticks_diff=time.ticks_diff,
                                    ticks_add=time.ticks_add),
            metronome.Metronome(buzzer, fsm, ticks_diff=time.ticks_diff,
                                ticks_add=time.ticks_add),
        )
    except Exception as err:
        print("Buzzer nicht verfügbar:", err)
        sounds = ()

    button = Pin(BUTTON_PIN, Pin.IN, Pin.PULL_UP)
    button_was_down = False
    last_press_ms = time.ticks_ms()

    e = radio.setup("Basisstation")
    rx = Receiver(
        names={
            config.MAC_COMPRESSION: "Kompression",
            config.MAC_VENTILATION: "Beatmung",
        },
        ticks_diff=time.ticks_diff,
    )
    print("Warte auf Pakete ...")

    while True:
        mac, msg = e.recv(next_sound_ms(sounds, time.ticks_ms(), RECV_TIMEOUT_MS))
        now = time.ticks_ms()
        old_state, old_cycles = fsm.state, len(fsm.cycles)

        if msg:
            ev = rx.handle(mac, msg, now)
            if ev:
                print(format_event(ev))
                fsm.on_event(ev)
                if disp:
                    disp.on_event(ev)
                if ring:
                    ring.on_event(ev)

        for name in rx.check_timeouts(now):
            print("%8d ms  AUSFALL: %s sendet seit %d s nichts"
                  % (now, name, rx.timeout_ms // 1000))
            if disp:
                disp.on_timeout(name)

        down = button.value() == 0
        if (down and not button_was_down
                and time.ticks_diff(now, last_press_ms) > DEBOUNCE_MS):
            last_press_ms = now
            if fsm.state in (cycle_fsm.COMPRESSION, cycle_fsm.PAUSE):
                print("%8d ms  TASTER: Reanimation beendet" % now)
                fsm.finish()
            else:
                print("%8d ms  TASTER: zurückgesetzt" % now)
                fsm.reset()
        button_was_down = down

        fsm.tick(now)
        report_state(now, fsm, old_state, old_cycles)
        for s in sounds:
            s.update(time.ticks_ms())
        if next_sound_ms(sounds, time.ticks_ms(), RENDER_GUARD_MS) < RENDER_GUARD_MS:
            continue  # Ton steht an: Anzeige wartet eine Runde
        if disp:
            disp.render(now)
        if ring:
            ring.render(now)


main()
