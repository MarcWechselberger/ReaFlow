"""Tests für node_base/ui.py (Anzeigelogik ohne Hardware).

Ausführen mit: python tests/test_ui.py
"""

import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "node_base"))

from common import protocol as p  # noqa: E402
from receiver import Event  # noqa: E402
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


def comp(depth=55.0, rate=110, not_released=False, node="Kompression"):
    return Event(node, p.unpack(p.compression(1, 0, depth, rate, not_released)),
                 0, 0, False)


def vent(vol=500, dur=1000):
    return Event("Beatmung", p.unpack(p.ventilation(1, 0, vol, dur)), 0, 0, False)


def beat(node):
    return Event(node, p.unpack(p.heartbeat(1, 0)), 0, 0, False)


class TestDisplay(unittest.TestCase):
    def setUp(self):
        self.fb = FakeFB()
        self.d = ui.Display(self.fb)

    def test_initial_lines(self):
        lines = self.d.lines()
        self.assertEqual(lines[0], "Komp --  Beat --")
        self.assertIn("--", lines[1])
        for line in lines:
            self.assertLessEqual(len(line), 16)

    def test_compression_values(self):
        self.d.on_event(comp(56.0, 110))
        lines = self.d.lines()
        self.assertEqual(lines[0], "Komp ok  Beat --")
        self.assertEqual(lines[1], "Frequenz 110/min")
        self.assertEqual(lines[2], "Tiefe   56.0 mm")
        self.assertEqual(lines[3], "Serie  1")

    def test_ventilation_values(self):
        self.d.on_event(vent(470, 940))
        lines = self.d.lines()
        self.assertEqual(lines[4], "Beatm. 1  940 ms")
        self.assertEqual(lines[5], "Volumen  470 ml")

    def test_series_and_breath_counters_reset_on_phase_change(self):
        for _ in range(30):
            self.d.on_event(comp())
        self.assertEqual(self.d.series, 30)
        self.d.on_event(vent())
        self.d.on_event(vent())
        self.assertEqual(self.d.breaths, 2)
        self.assertEqual(self.d.series, 30)  # bleibt in der Pause sichtbar
        self.d.on_event(comp())
        self.assertEqual(self.d.series, 1)
        self.assertEqual(self.d.breaths, 2)  # letzte Pause bleibt sichtbar
        self.d.on_event(vent())
        self.assertEqual(self.d.breaths, 1)

    def test_not_released_is_inverted(self):
        self.d.on_event(comp(not_released=True))
        self.d.render(0)
        self.assertTrue(self.fb.rects)
        row = [t for t in self.fb.texts if t[0].startswith("Serie")][0]
        self.assertIn("ENTL!", row[0])
        self.assertEqual(row[3], 0)  # schwarz auf weiß
        self.assertLessEqual(len(row[0]), 16)

    def test_heartbeat_and_timeout_update_status(self):
        self.d.on_event(beat("Beatmung"))
        self.assertTrue(self.d.online["Beatmung"])
        self.d.on_timeout("Beatmung")
        self.assertFalse(self.d.online["Beatmung"])
        self.assertTrue(self.d.lines()[0].endswith("Beat --"))

    def test_unknown_node_does_not_crash(self):
        self.d.on_event(beat("aa:bb:cc:dd:ee:ff"))
        self.d.on_timeout("aa:bb:cc:dd:ee:ff")
        self.assertEqual(self.d.lines()[0], "Komp --  Beat --")

    def test_render_only_when_dirty_and_throttled(self):
        self.assertTrue(self.d.render(0))
        self.assertFalse(self.d.render(500))          # nichts geändert
        self.d.on_event(comp())
        self.assertFalse(self.d.render(50))           # zu früh (< 100 ms)
        self.assertTrue(self.d.render(100))
        self.assertEqual(self.fb.shows, 2)

    def test_splash_stays_until_first_packet(self):
        self.d.splash()
        self.assertFalse(self.d.render(0))
        self.assertFalse(self.d.render(1000))
        self.d.on_event(beat("Kompression"))
        self.assertTrue(self.d.render(2000))

    def test_long_values_fit(self):
        self.d.on_event(comp(depth=999.9, rate=999, not_released=True))
        self.d.on_event(vent(9999, 9999))
        self.d.render(0)  # FakeFB.text prüft die Zeilenbreite


if __name__ == "__main__":
    unittest.main()
