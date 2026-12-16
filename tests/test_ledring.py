"""Tests für node_base/ledring.py (Ringlogik ohne Hardware).

Ausführen mit: python tests/test_ledring.py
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
import ledring as lr  # noqa: E402
from ledring import BLUE, GREEN, MARK, OFF, RED, YELLOW  # noqa: E402


class FakeNeoPixel:
    """Merkt sich die LED-Farben und zählt write()."""

    def __init__(self, n=16):
        self.buf = [None] * n
        self.writes = 0

    def __setitem__(self, i, color):
        assert 0 <= i < len(self.buf)
        assert all(0 <= c <= 255 for c in color)
        self.buf[i] = color

    def write(self):
        self.writes += 1


def comp(t, depth=55.0, rate=110, not_released=False):
    return Event("Kompression",
                 p.unpack(p.compression(1, t, depth, rate, not_released)),
                 t, 0, False)


def vent(t, vol=550, dur=1000):
    return Event("Beatmung", p.unpack(p.ventilation(1, t, vol, dur)), t, 0, False)


def count(frame, color):
    return sum(1 for c in frame if c == color)


class TestScale(unittest.TestCase):
    def test_bar_length(self):
        self.assertEqual(lr.bar_length(None, 5), 0)
        self.assertEqual(lr.bar_length(0, 5), 0)
        self.assertEqual(lr.bar_length(55, 5), 11)
        self.assertEqual(lr.bar_length(52.4, 5), 10)
        self.assertEqual(lr.bar_length(200, 5), 16)

    def test_targets_share_leds(self):
        """Tiefe und Volumen haben ihre Zielmarken auf denselben LEDs."""
        depth = lr.target_leds(config.DEPTH_MIN_MM, config.DEPTH_MAX_MM,
                               lr.DEPTH_STEP_MM)
        vol = lr.target_leds(config.VOLUME_MIN_ML, config.VOLUME_MAX_ML,
                             lr.VOLUME_STEP_ML)
        self.assertEqual(list(depth), [9, 10, 11])
        self.assertEqual(list(depth), list(vol))

    def test_depth_colors(self):
        f = lr.depth_bar(30)
        self.assertEqual(count(f, YELLOW), 6)
        self.assertEqual(count(f, MARK), 3)
        f = lr.depth_bar(55)
        self.assertEqual(f[:11], [GREEN] * 11)
        self.assertEqual(f[11], MARK)
        f = lr.depth_bar(70)
        self.assertEqual(count(f, RED), 14)
        self.assertEqual(count(f, MARK), 0)

    def test_limits_are_ok(self):
        self.assertEqual(count(lr.depth_bar(config.DEPTH_MIN_MM), GREEN), 10)
        self.assertEqual(count(lr.depth_bar(config.DEPTH_MAX_MM), GREEN), 12)

    def test_volume_colors(self):
        self.assertEqual(count(lr.volume_bar(300), YELLOW), 6)
        self.assertEqual(count(lr.volume_bar(550), GREEN), 11)
        self.assertEqual(count(lr.volume_bar(800), RED), 16)

    def test_share(self):
        self.assertEqual(lr.share(None), [OFF] * 16)
        self.assertEqual(lr.share(100), [GREEN] * 16)
        f = lr.share(75)
        self.assertEqual((count(f, GREEN), count(f, RED)), (12, 4))

    def test_scale(self):
        self.assertEqual(lr.scale((255, 160, 0), 40), (40, 25, 0))
        self.assertEqual(lr.scale((255, 255, 255), 0), (0, 0, 0))


class Base(unittest.TestCase):
    def setUp(self):
        self.np = FakeNeoPixel()
        self.fsm = cycle_fsm.CycleFSM()
        self.ring = lr.Ring(self.np, self.fsm, brightness=255)

    def feed(self, ev):
        """Wie main.py: erst Zustandsmaschine, dann Ring."""
        self.fsm.on_event(ev)
        self.ring.on_event(ev)
        self.fsm.tick(ev.arrival_ms)

    def series(self, t, n, **kw):
        for _ in range(n):
            self.feed(comp(t, **kw))
            t += 545
        return t - 545


class TestPhases(Base):
    def test_ready_shows_markers_only(self):
        f = self.ring.frame(0)
        self.assertEqual(count(f, MARK), 3)
        self.assertEqual(count(f, OFF), 13)

    def test_compression_shows_last_depth(self):
        self.feed(comp(0, depth=55.0))
        self.assertEqual(count(self.ring.frame(0), GREEN), 11)
        self.feed(comp(545, depth=40.0))
        self.assertEqual(count(self.ring.frame(545), YELLOW), 8)

    def test_not_released_blue_start(self):
        self.feed(comp(0, depth=55.0, not_released=True))
        f = self.ring.frame(0)
        self.assertEqual(f[:2], [BLUE, BLUE])
        self.assertEqual(f[2:11], [GREEN] * 9)   # Balkenende = Tiefe bleibt
        self.assertEqual(f[11], MARK)

    def test_not_released_with_wrong_depth(self):
        self.feed(comp(0, depth=70.0, not_released=True))
        f = self.ring.frame(0)
        self.assertEqual((count(f, BLUE), count(f, RED)), (2, 12))

    def test_blue_until_released_again(self):
        self.feed(comp(0, not_released=True))
        self.feed(comp(545, not_released=True))
        self.assertEqual(count(self.ring.frame(545), BLUE), 2)
        self.feed(comp(1090))
        self.assertEqual(count(self.ring.frame(1090), BLUE), 0)

    def test_no_blue_outside_compression(self):
        last = self.series(1000, 30, not_released=True)
        self.fsm.tick(last + 2000)
        self.assertEqual(count(self.ring.frame(last + 2000), BLUE), 0)

    def test_pause_before_and_after_breath(self):
        last = self.series(1000, 30)
        self.fsm.tick(last + 2000)
        self.assertEqual(self.fsm.state, cycle_fsm.PAUSE)
        f = self.ring.frame(last + 2000)
        self.assertEqual((count(f, MARK), count(f, OFF)), (3, 13))
        self.feed(vent(last + 2500, vol=650))
        self.assertEqual(count(self.ring.frame(last + 2500), RED), 13)

    def test_volume_of_previous_pause_not_shown(self):
        last = self.series(1000, 30)
        self.feed(vent(last + 2000, vol=550))
        last = self.series(last + 5000, 30)
        self.fsm.tick(last + 2000)
        self.assertEqual(count(self.ring.frame(last + 2000), GREEN), 0)

    def test_hands_off_blinks_red(self):
        last = self.series(1000, 30)
        self.fsm.tick(last + 2000)
        over = last + config.HANDS_OFF_MAX_MS + 1
        frames = [self.ring.frame(over + k * lr.BLINK_MS) for k in range(4)]
        self.assertEqual(sum(1 for f in frames if f == [RED] * 16), 2)
        self.assertNotEqual(self.ring.frame(over - 2), [RED] * 16)

    def test_evaluation_shows_cycle_share(self):
        t = 1000
        for _ in range(2):                          # zwei korrekte Zyklen
            t = self.series(t, 30)
            self.feed(vent(t + 2000))
            self.feed(vent(t + 4000))
            t += 6000
        t = self.series(t, 30)
        self.feed(vent(t + 2000))                   # dritter: nur 1 Beatmung
        t = self.series(t + 6000, 30)
        self.fsm.finish()
        f = self.ring.frame(t)
        self.assertEqual((count(f, GREEN), count(f, RED)), (11, 5))

    def test_evaluation_without_cycles_uses_depth(self):
        self.series(0, 10, depth=55.0)
        self.series(10000, 10, depth=30.0)
        self.fsm.finish()
        f = self.ring.frame(20000)
        self.assertEqual((count(f, GREEN), count(f, RED)), (8, 8))


class TestOutput(Base):
    def test_writes_only_on_change(self):
        self.assertTrue(self.ring.render(0))
        self.assertFalse(self.ring.render(10))
        self.assertEqual(self.np.writes, 1)
        self.feed(comp(20))
        self.assertTrue(self.ring.render(20))
        self.assertEqual(self.np.writes, 2)

    def test_brightness_applied(self):
        ring = lr.Ring(self.np, self.fsm, brightness=40)
        self.feed(comp(0, depth=55.0))
        ring.on_event(comp(0, depth=55.0))
        ring.render(0)
        self.assertEqual(self.np.buf[0], (0, 40, 0))

    def test_orientation(self):
        ring = lr.Ring(self.np, self.fsm, first=4, reverse=True, brightness=255)
        ring.write([GREEN] + [OFF] * 15)
        self.assertEqual(self.np.buf[3], GREEN)  # (4 + 15) % 16
        self.assertEqual(self.np.buf.count(GREEN), 1)
        ring = lr.Ring(self.np, self.fsm, first=4, brightness=255)
        ring.write([OFF, GREEN] + [OFF] * 14)
        self.assertEqual(self.np.buf[5], GREEN)

    def test_off(self):
        self.ring.render(0)
        self.ring.off()
        self.assertEqual(self.np.buf, [OFF] * 16)


if __name__ == "__main__":
    unittest.main()
