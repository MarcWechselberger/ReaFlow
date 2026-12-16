"""Tests für node_base/cycle_fsm.py und die Zielwerte in common/config.py.

Ausführen mit: python tests/test_cycle_fsm.py
"""

import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "node_base"))

from common import config  # noqa: E402
import cycle_fsm as f  # noqa: E402

INTERVAL_MS = 60000 // 110   # 110/min


class Sim:
    """Spielt eine Reanimation in die Zustandsmaschine ein und tickt mit."""

    def __init__(self, fsm, t=10000):
        self.fsm = fsm
        self.t = t

    def advance(self, ms, step=20):
        end = self.t + ms
        while self.t < end:
            self.t = min(self.t + step, end)
            self.fsm.tick(self.t)

    def compressions(self, n, depth=55, rate=110, not_released_every=0):
        for i in range(n):
            nr = bool(not_released_every) and (i + 1) % not_released_every == 0
            self.fsm.on_compression(self.t, depth, rate, nr)
            if i < n - 1:
                self.advance(INTERVAL_MS)

    def breaths(self, n, gap_ms=2500, volume=550, duration=1000):
        for i in range(n):
            self.fsm.on_ventilation(self.t, volume, duration)
            if i < n - 1:
                self.advance(gap_ms)

    def cycle(self, n=30, pause_ms=6000, breaths=2, **kw):
        """Serie, Pause mit Beatmungen; endet pause_ms nach der letzten Kompression."""
        self.compressions(n, **kw)
        self.advance(1500)                    # Hände weg, Beutel ansetzen
        self.breaths(breaths)
        rest = pause_ms - 1500 - (breaths - 1) * 2500
        self.advance(rest)


class TestConfig(unittest.TestCase):
    def test_ranges_are_consistent(self):
        self.assertLess(config.RATE_MIN, config.RATE_MAX)
        self.assertTrue(config.RATE_MIN <= config.RATE_TARGET <= config.RATE_MAX)
        self.assertLess(config.DEPTH_MIN_MM, config.DEPTH_MAX_MM)
        self.assertLess(config.VOLUME_MIN_ML, config.VOLUME_MAX_ML)
        self.assertLess(config.INSUFFLATION_MIN_MS, config.INSUFFLATION_MAX_MS)
        self.assertLess(config.CCF_MIN_PCT, config.CCF_GOOD_PCT)

    def test_gap_detects_pause_but_not_slow_compressions(self):
        slowest_interval = 60000 / (config.RATE_MIN * 0.8)  # 20 % zu langsam
        self.assertGreater(config.COMPRESSION_GAP_MS, slowest_interval)
        self.assertLess(config.COMPRESSION_GAP_MS, config.HANDS_OFF_MAX_MS)


class TestClassify(unittest.TestCase):
    def test_bounds_inclusive(self):
        self.assertEqual(f.classify_rate(100), f.OK)
        self.assertEqual(f.classify_rate(120), f.OK)
        self.assertEqual(f.classify_rate(99.9), f.LOW)
        self.assertEqual(f.classify_rate(121), f.HIGH)
        self.assertEqual(f.classify_depth(50), f.OK)
        self.assertEqual(f.classify_depth(45), f.LOW)
        self.assertEqual(f.classify_depth(65), f.HIGH)
        self.assertEqual(f.classify_volume(300), f.LOW)
        self.assertEqual(f.classify_volume(800), f.HIGH)
        self.assertEqual(f.classify_insufflation(1000), f.OK)
        self.assertEqual(f.classify_insufflation(2000), f.HIGH)


class TestTransitions(unittest.TestCase):
    def setUp(self):
        self.fsm = f.CycleFSM()
        self.sim = Sim(self.fsm)

    def test_starts_ready(self):
        self.assertEqual(self.fsm.state, f.READY)
        self.assertFalse(self.fsm.tick(0))
        self.assertIsNone(self.fsm.ccf_pct(0))

    def test_first_compression_starts_session(self):
        self.assertTrue(self.fsm.on_compression(100, 55, 110))
        self.assertEqual(self.fsm.state, f.COMPRESSION)
        self.assertEqual(self.fsm.start_ms, 100)

    def test_gap_switches_to_pause_from_last_compression(self):
        self.sim.compressions(5)
        last = self.sim.t
        self.sim.advance(config.COMPRESSION_GAP_MS - 20)
        self.assertEqual(self.fsm.state, f.COMPRESSION)
        self.sim.advance(100)
        self.assertEqual(self.fsm.state, f.PAUSE)
        self.assertEqual(self.fsm.pause_start_ms, last)

    def test_breath_switches_to_pause_immediately(self):
        self.sim.compressions(30)
        last = self.sim.t
        self.sim.advance(300)
        self.assertTrue(self.fsm.on_ventilation(self.sim.t, 500, 1000))
        self.assertEqual(self.fsm.state, f.PAUSE)
        self.assertEqual(self.fsm.pause_start_ms, last)

    def test_cycle_closed_by_next_compression(self):
        self.sim.cycle(pause_ms=6000)
        self.assertIsNone(self.fsm.last_cycle)        # noch offen
        self.fsm.on_compression(self.sim.t, 55, 110)
        c = self.fsm.last_cycle
        self.assertEqual((c.number, c.compressions, c.breaths), (1, 30, 2))
        self.assertEqual(c.hands_off_ms, 6000)
        self.assertTrue(c.ok)
        self.assertEqual(self.fsm.series, 1)

    def test_bad_cycles(self):
        self.sim.cycle(n=20)                          # zu wenige Kompressionen
        self.sim.cycle(n=30, breaths=1)               # nur eine Beatmung
        self.sim.cycle(n=30, pause_ms=12000)          # Pause zu lang
        self.sim.compressions(1)
        ok = [(c.compressions_ok, c.breaths_ok, c.hands_off_ok, c.ok)
              for c in self.fsm.cycles]
        self.assertEqual(ok, [(False, True, True, False),
                              (True, False, True, False),
                              (True, True, False, False)])
        self.assertEqual(self.fsm.stats.cycles_ok, 0)
        self.assertEqual(self.fsm.stats.hands_off_max_ms, 12000)

    def test_compression_tolerance(self):
        self.sim.cycle(n=30 - config.COMPRESSIONS_TOLERANCE)
        self.sim.compressions(1)
        self.assertTrue(self.fsm.last_cycle.compressions_ok)

    def test_hands_off_live_and_alarm(self):
        self.sim.compressions(30)
        self.sim.advance(5000)
        self.assertEqual(self.fsm.hands_off_ms(self.sim.t), 5000)
        self.assertFalse(self.fsm.hands_off_exceeded(self.sim.t))
        self.sim.advance(5100)
        self.assertTrue(self.fsm.hands_off_exceeded(self.sim.t))

    def test_session_end_after_timeout(self):
        self.sim.compressions(30)
        last = self.sim.t
        self.sim.advance(config.SESSION_END_MS + 200)
        self.assertEqual(self.fsm.state, f.EVALUATION)
        self.assertEqual(self.fsm.end_ms, last)

    def test_finish_by_button(self):
        self.assertFalse(self.fsm.finish())           # BEREIT: nichts zu tun
        self.sim.compressions(10)
        self.assertTrue(self.fsm.finish())
        self.assertEqual(self.fsm.state, f.EVALUATION)

    def test_new_compression_after_evaluation_starts_over(self):
        self.sim.compressions(10)
        self.fsm.finish()
        self.sim.advance(1000)
        self.fsm.on_compression(self.sim.t, 55, 110)
        self.assertEqual(self.fsm.state, f.COMPRESSION)
        self.assertEqual(self.fsm.stats.compressions, 1)

    def test_start_with_breaths(self):
        self.sim.breaths(2)
        self.assertEqual(self.fsm.state, f.PAUSE)
        self.sim.advance(2000)
        self.fsm.on_compression(self.sim.t, 55, 110)
        self.assertEqual(self.fsm.cycles, [])         # kein Zyklus ohne Serie
        self.assertEqual(self.fsm.stats.hands_off_total_ms, 4500)

    def test_ticks_overflow(self):
        mask = (1 << 30) - 1                          # ticks_ms-Periode ESP32

        def ticks_diff(a, b):
            d = (a - b) & mask
            return d - (mask + 1) if d > mask // 2 else d

        fsm = f.CycleFSM(ticks_diff=ticks_diff)
        t = mask - 1000
        fsm.on_compression(t, 55, 110)
        t2 = (t + 1000 + config.COMPRESSION_GAP_MS) & mask   # nach dem Überlauf
        self.assertTrue(fsm.tick(t2))
        self.assertEqual(fsm.state, f.PAUSE)
        self.assertEqual(fsm.hands_off_ms(t2), 1000 + config.COMPRESSION_GAP_MS)


class TestTwoMinuteScenario(unittest.TestCase):
    """Abnahmeszenario M3: 2 min Reanimation 30:2 werden vollständig erkannt."""

    def test_two_minutes_30_2(self):
        fsm = f.CycleFSM()
        sim = Sim(fsm)
        start = sim.t
        n_cycles = 0
        while sim.t - start < 120000:
            sim.cycle(pause_ms=6000, not_released_every=10)
            n_cycles += 1
        sim.compressions(30, not_released_every=10)
        fsm.finish()

        s = fsm.stats
        self.assertEqual(fsm.state, f.EVALUATION)
        self.assertEqual(s.cycles, n_cycles)
        self.assertEqual(s.cycles_ok, n_cycles)
        self.assertEqual(s.compressions, 30 * (n_cycles + 1))
        self.assertEqual(s.breaths, 2 * n_cycles)
        self.assertEqual(s.rate_ok_pct(), 100)
        self.assertEqual(s.depth_ok_pct(), 100)
        self.assertEqual(s.released_ok_pct(), 90)
        self.assertEqual(s.volume_ok_pct(), 100)
        # je Zyklus ~15,8 s Kompression und 6 s Pause -> CCF ~ 73 %
        ccf = fsm.ccf_pct()
        self.assertTrue(70 <= ccf <= 76, ccf)
        self.assertEqual(s.hands_off_max_ms, 6000)


if __name__ == "__main__":
    unittest.main()
