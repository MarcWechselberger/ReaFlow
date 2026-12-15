"""Hauptschleife der Basisstation (ESP-NOW-Empfang).

Empfängt die Pakete der Sensorknoten, decodiert sie, gibt sie im Terminal
aus und zeigt sie live am OLED. Fällt ein Knoten 3 s lang aus, erscheint
eine Meldung. Ohne angeschlossenes OLED läuft die Terminalausgabe weiter.

Auf das Board kopieren (flach, ohne Ordner):
    mpremote cp common/protocol.py common/config.py node_base/receiver.py node_base/oled.py node_base/logo.py node_base/ui.py node_base/main.py :
"""

import time

import espnow
import network

import config
import ui
from receiver import Receiver, format_event, mac_str

RECV_TIMEOUT_MS = 100  # so oft wird spätestens auf Ausfälle geprüft


def setup_radio():
    sta = network.WLAN(network.STA_IF)
    sta.active(True)
    sta.disconnect()  # ESP-NOW braucht keine WLAN-Verbindung
    sta.config(channel=config.WIFI_CHANNEL)
    e = espnow.ESPNow()
    e.active(True)
    print("Basisstation MAC:", mac_str(sta.config("mac")),
          " Kanal:", config.WIFI_CHANNEL)
    return e


def main():
    # Logo vor dem Funkstart zeigen, damit in den 5 s keine Pakete verfallen
    try:
        disp = ui.Display(ui.create_display(), ticks_diff=time.ticks_diff)
        disp.show_logo()
        time.sleep_ms(ui.LOGO_MS)
        disp.splash()
    except OSError as err:
        print("OLED nicht verfügbar:", err)
        disp = None

    e = setup_radio()
    rx = Receiver(
        names={
            config.MAC_COMPRESSION: "Kompression",
            config.MAC_VENTILATION: "Beatmung",
        },
        ticks_diff=time.ticks_diff,
    )
    print("Warte auf Pakete ...")

    while True:
        mac, msg = e.recv(RECV_TIMEOUT_MS)
        now = time.ticks_ms()
        if msg:
            ev = rx.handle(mac, msg, now)
            if ev:
                print(format_event(ev))
                if disp:
                    disp.on_event(ev)
        for name in rx.check_timeouts(now):
            print("%8d ms  AUSFALL: %s sendet seit %d s nichts"
                  % (now, name, rx.timeout_ms // 1000))
            if disp:
                disp.on_timeout(name)
        if disp:
            disp.render(now)


main()
