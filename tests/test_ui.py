"""Tests für node_base/ui.py (Anzeigelogik ohne Hardware).

Ausführen mit: python tests/test_ui.py
"""

import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "node_base"))

from common import config  # noqa: E402
from common import protocol as p  # noqa: E402
from receiver import Event  # noqa: E402
import cycle_fsm  # noqa: E402
import ui  # noqa: E402


class FakeFB:
    """Merkt sich, was gezeichnet wurde, statt es anzuzeigen."""

    def __init__(self):
        self.texts = []
        self.rects = []
        self.shows = 0

    def fill(self, c):
        self.texts = []
        self.rects = []

    def text(self, s, x, y, c=1):
        assert 0 <= x and x + 8 * len(s) <= 128, "Zeile zu lang: %r" % s
        assert 0 <= y <= 56
        self.texts.append((s, x, y, c))

    def hline(self, x, y, w, c):
        pass

    def fill_rect(self, x, y, w, h, c):
        self.rects.append((x, y, w, h, c))

    def show(self):
        self.shows += 1

    def row(self, prefix):
        return [t for t in self.texts if t[0].startswith(prefix)][0]


def comp(t, depth=55.0, rate=110, not_released=False, node="Kompression"):
    return Event(node, p.unpack(p.compression(1, t, depth, rate, not_released)),
                 t, 0, False)


def vent(t, vol=500, dur=1000):
    return Event("Beatmung", p.unpack(p.ventilation(1, t, vol, dur)), t, 0, False)


def beat(t, node):
    return Event(node, p.unpack(p.heartbeat(1, t)), t, 0, False)


class Base(unittest.TestCase):
    def setUp(self):
        self.fb = FakeFB()
        self.fsm = cycle_fsm.CycleFSM()
        self.d = ui.Display(self.fb, self.fsm)

    def feed(self, ev):
        """Wie main.py: erst Zustandsmaschine, dann Anzeige."""
        self.fsm.on_event(ev)
        self.d.on_event(ev)
        self.fsm.tick(ev.arrival_ms)

    def series(self, t, n, **kw):
        for i in range(n):
            self.feed(comp(t, **kw))
            t += 545
        return t - 545  # Zeit der letzten Kompression


class TestLiveScreen(Base):
    def test_initial_lines(self):
        lines, inv = self.d.lines(0)
        self.assertEqual(lines[0], "Komp --  Beat --")
        self.assertEqual(lines[3], "Bereit")
        self.assertEqual(inv, ())
        for line in lines:
            self.assertLessEqual(len(line), 16)

    def test_compression_values(self):
        self.feed(comp(0, 56.0, 110))
        lines, _ = self.d.lines(0)
        self.assertEqual(lines[0], "Komp ok  Beat --")
        self.assertEqual(lines[1], "Frequenz 110/min")
        self.assertEqual(lines[2], "Tiefe   56.0 mm")
        self.assertEqual(lines[3], "Serie  1")

    def test_ventilation_values(self):
        self.feed(vent(0, 470, 940))
        lines, _ = self.d.lines(0)
        self.assertEqual(lines[4], "Beatm. 1  940 ms")
        self.assertEqual(lines[5], "Volumen  470 ml")

    def test_series_and_pause_from_fsm(self):
        last = self.series(1000, 30)
        self.assertEqual(self.d.lines(last)[0][3], "Serie 30")
        self.feed(vent(last + 1500))
        self.feed(vent(last + 4000))
        lines, inv = self.d.lines(last + 5000)
        self.assertEqual(lines[3], "Pause      5 s")
        self.assertEqual(lines[4][:8], "Beatm. 2")
        self.assertEqual(inv, ())
        self.feed(comp(last + 6000))
        self.assertEqual(self.d.lines(last + 6000)[0][3], "Serie  1")

    def test_hands_off_alarm_inverted(self):
        last = self.series(1000, 30)
        self.fsm.tick(last + 2000)
        t = last + config.HANDS_OFF_MAX_MS + 500
        lines, inv = self.d.lines(t)
        self.assertEqual(lines[3], "Pause     10 s")
        self.assertEqual(inv, (3,))
        self.d.render(t)
        self.assertEqual(self.fb.row("Pause")[3], 0)  # schwarz auf weiß

    def test_not_released_is_inverted(self):
        self.feed(comp(0, not_released=True))
        self.d.render(0)
        self.assertTrue(self.fb.rects)
        row = self.fb.row("Serie")
        self.assertIn("ENTL!", row[0])
        self.assertEqual(row[3], 0)
        self.assertLessEqual(len(row[0]), 16)

    def test_heartbeat_and_timeout_update_status(self):
        self.feed(beat(0, "Beatmung"))
        self.assertTrue(self.d.online["Beatmung"])
        self.d.on_timeout("Beatmung")
        self.assertTrue(self.d.lines(0)[0][0].endswith("Beat --"))

    def test_unknown_node_does_not_crash(self):
        self.feed(beat(0, "aa:bb:cc:dd:ee:ff"))
        self.d.on_timeout("aa:bb:cc:dd:ee:ff")
        self.assertEqual(self.d.lines(0)[0][0], "Komp --  Beat --")


class TestRender(Base):
    def test_only_on_change_and_throttled(self):
        self.assertTrue(self.d.render(0))
        self.assertFalse(self.d.render(500))          # nichts geändert
        self.feed(comp(10))
        self.assertFalse(self.d.render(50))           # zu früh (< 100 ms)
        self.assertTrue(self.d.render(100))
        self.assertEqual(self.fb.shows, 2)

    def test_pause_redraws_once_per_second(self):
        last = self.series(0, 30)
        self.fsm.tick(last + 2000)
        shows = 0
        for t in range(last + 2000, last + 5000, 50):
            shows += self.d.render(t)
        self.assertEqual(shows, 3)                    # bei 2 s, 3 s und 4 s

    def test_splash_stays_until_first_packet(self):
        self.d.splash()
        self.assertFalse(self.d.render(0))
        self.assertFalse(self.d.render(1000))
        self.feed(beat(1500, "Kompression"))
        self.assertTrue(self.d.render(2000))

    def test_long_values_fit(self):
        self.feed(comp(0, depth=999.9, rate=999, not_released=True))
        self.feed(vent(0, 9999, 9999))
        self.d.render(0)  # FakeFB.text prüft die Zeilenbreite


class TestEvaluationScreen(Base):
    def test_evaluation_after_session_end(self):
        t = 1000
        for _ in range(2):
            last = self.series(t, 30)
            self.feed(vent(last + 1500))
            self.feed(vent(last + 4000))
            t = last + 6000
        last = self.series(t, 30, not_released=True)
        self.fsm.finish()

        lines, inv = self.d.lines(last + 100)
        self.assertEqual(len(lines), 8)
        self.assertEqual(lines[0][:10], "Auswertung")
        self.assertEqual(lines[1], "Zyklen ok    2/2")
        self.assertEqual(lines[2], "Frequenz    100%")
        self.assertEqual(lines[4], "Entlastung   67%")
        self.assertEqual(lines[6], "Pause max    6 s")
        for line in lines:
            self.assertEqual(len(line), 16, line)
        self.d.render(last + 100)
        self.assertEqual(len(self.fb.texts), 8)

    def test_evaluation_without_breaths(self):
        self.series(0, 10)
        self.fsm.finish()
        lines = ui.evaluation_lines(self.fsm)
        self.assertEqual(lines[5], "Volumen       --")
        self.assertEqual(lines[1], "Zyklen ok    0/0")


if __name__ == "__main__":
    unittest.main()
