"""Tests für node_base/metronome.py (Taktlogik ohne Hardware).

Ausführen mit: python tests/test_metronome.py
"""

import os
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "node_base"))

from common import config  # noqa: E402
import cycle_fsm  # noqa: E402
import metronome  # noqa: E402


class FakeBuzzer:
    """Protokolliert Ein- und Ausschalten mit der Zeit aus dem Test."""

    def __init__(self):
        self.now = 0
        self.log = []
        self.playing = False

    def on(self, freq):
        self.playing = True
        self.log.append(("on", self.now, freq))

    def off(self):
        self.playing = False
        self.log.append(("off", self.now))

    def ons(self):
        return [e[1] for e in self.log if e[0] == "on"]


class Base(unittest.TestCase):
    def setUp(self):
        self.bz = FakeBuzzer()
        self.fsm = cycle_fsm.CycleFSM()
        self.m = metronome.Metronome(self.bz, self.fsm)

    def run_until(self, t0, t1, step=1):
        """Hauptschleife nachspielen: update() im ms-Raster."""
        t = t0
        while t <= t1:
            self.bz.now = t
            self.m.update(t)
            t += step
        return t1

    def compress(self, t):
        self.bz.now = t
        self.fsm.on_compression(t, 55.0, 110)
        self.m.update(t)


class TestTiming(Base):
    def test_period_from_config(self):
        self.assertEqual(self.m.period_ms, round(60000 / config.RATE_TARGET))
        self.assertEqual(self.m.period_ms, 545)

    def test_silent_when_ready(self):
        self.run_until(0, 3000)
        self.assertEqual(self.bz.ons(), [])
        self.assertIsNone(self.m.wait_ms(3000))

    def test_first_click_with_first_compression(self):
        self.compress(1000)
        self.assertEqual(self.bz.ons(), [1000])

    def test_clicks_in_target_rate(self):
        self.compress(1000)
        self.run_until(1001, 2700)       # ohne tick() bleibt die Phase
        ons = self.bz.ons()
        self.assertEqual(ons[:4], [1000, 1545, 2090, 2635])

    def test_click_length(self):
        self.compress(0)
        self.run_until(1, 100)
        self.assertEqual(self.bz.log[:2], [("on", 0, metronome.CLICK_HZ),
                                           ("off", metronome.CLICK_MS)])

    def test_no_drift_with_coarse_loop(self):
        """Auch bei 7-ms-Schleife bleibt der Takt auf dem Raster."""
        self.compress(0)
        for k in range(1, 20):
            self.fsm.on_compression(545 * k, 55.0, 110)
        self.run_until(1, 545 * 19, step=7)
        for k, t in enumerate(self.bz.ons()):
            self.assertLess(t - 545 * k, 7)

    def test_resync_after_hang(self):
        self.compress(0)
        self.fsm.on_compression(1500, 55.0, 110)
        self.bz.now = 2000                 # Schleife hing 2 s
        self.m.update(2000)
        self.assertEqual(self.bz.ons(), [0, 2000])
        self.assertEqual(self.m.wait_ms(2000), metronome.CLICK_MS)  # Klick läuft
        self.bz.now = 2030
        self.m.update(2030)
        self.assertEqual(self.m.wait_ms(2030), 515)        # nächster bei 2545


class TestPhases(Base):
    def test_stops_in_pause_and_restarts_with_series(self):
        self.compress(0)
        self.run_until(1, 2000)            # Pause beginnt erst nach 1500 ms Lücke
        self.fsm.tick(2000)
        self.assertEqual(self.fsm.state, cycle_fsm.PAUSE)
        self.run_until(2000, 6000)
        clicks_in_pause = [t for t in self.bz.ons() if t >= 2000]
        self.assertEqual(clicks_in_pause, [])
        self.assertFalse(self.bz.playing)
        self.compress(6100)
        self.assertEqual(self.bz.ons()[-1], 6100)

    def test_stop_cuts_running_click(self):
        self.compress(0)
        self.fsm.finish()
        self.bz.now = 5
        self.m.update(5)
        self.assertFalse(self.bz.playing)
        self.assertIsNone(self.m.wait_ms(5))

    def test_disabled(self):
        self.m.enabled = False
        self.compress(0)
        self.run_until(1, 2000)
        self.assertEqual(self.bz.ons(), [])


class TestWait(Base):
    def test_wait_until_off_then_next(self):
        self.compress(0)
        self.assertEqual(self.m.wait_ms(0), metronome.CLICK_MS)
        self.assertEqual(self.m.wait_ms(10), metronome.CLICK_MS - 10)
        self.bz.now = 30
        self.m.update(30)
        self.assertEqual(self.m.wait_ms(30), 515)
        self.assertEqual(self.m.wait_ms(600), 0)    # überfällig -> sofort


class AlarmBase(unittest.TestCase):
    def setUp(self):
        self.bz = FakeBuzzer()
        self.fsm = cycle_fsm.CycleFSM()
        self.alarm = metronome.HandsOffAlarm(self.bz, self.fsm)
        self.metro = metronome.Metronome(self.bz, self.fsm)

    def step(self, t):
        """Wie main.py: tick, dann erst Warnton, dann Metronom."""
        self.bz.now = t
        self.fsm.tick(t)
        self.alarm.update(t)
        self.metro.update(t)

    def run_until(self, t0, t1, step=1):
        for t in range(t0, t1 + 1, step):
            self.step(t)

    def pause_from(self, t):
        """Kompression bei t, danach Pause; Hands-off zählt ab t."""
        self.bz.now = t
        self.fsm.on_compression(t, 55.0, 110)
        self.step(t + 1501)
        self.assertEqual(self.fsm.state, cycle_fsm.PAUSE)
        return t


class TestHandsOffAlarm(AlarmBase):
    def test_silent_up_to_limit(self):
        t0 = self.pause_from(0)
        self.run_until(1600, t0 + config.HANDS_OFF_MAX_MS)
        tones = [e for e in self.bz.log if e[0] == "on" and e[1] > 1000]
        self.assertEqual(tones, [])
        self.assertIsNone(self.alarm.wait_ms(t0 + config.HANDS_OFF_MAX_MS))

    def test_starts_after_limit_with_two_tones(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start - 5, start + 999)
        on = [(e[1], e[2]) for e in self.bz.log if e[0] == "on" and e[1] > 1000]
        self.assertEqual(on, [(start, 1000), (start + 150, 1500)])
        self.assertIn(("off", start + 300), self.bz.log)
        self.assertEqual(self.alarm.alarms, 1)

    def test_repeats_every_second(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start, start + 3500, step=5)
        self.assertEqual(self.alarm.alarms, 4)
        starts = [e[1] for e in self.bz.log if e[0] == "on" and e[2] == 1000
                  and e[1] > 1000]
        self.assertEqual(starts, [start, start + 1000, start + 2000, start + 3000])

    def test_compression_ends_alarm_and_metronome_clicks(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start, start + 50)               # erster Ton läuft
        self.bz.now = start + 60
        self.fsm.on_compression(start + 60, 55.0, 110)
        self.step(start + 60)
        self.assertFalse(self.alarm.running)
        self.assertTrue(self.bz.playing)                # Metronom-Klick
        self.assertEqual(self.bz.log[-1], ("on", start + 60, metronome.CLICK_HZ))

    def test_finish_ends_alarm(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start, start + 50)
        self.fsm.finish()
        self.step(start + 51)
        self.assertFalse(self.bz.playing)
        self.assertIsNone(self.alarm.wait_ms(start + 51))

    def test_wait_ms_follows_pattern(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.step(start)
        self.assertEqual(self.alarm.wait_ms(start), 150)
        self.step(start + 150)
        self.assertEqual(self.alarm.wait_ms(start + 150), 150)
        self.step(start + 300)
        self.assertEqual(self.alarm.wait_ms(start + 300), 700)

    def test_resync_after_hang(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.step(start)
        self.step(start + 5000)                          # Schleife hing 5 s
        self.assertEqual(self.alarm.alarms, 2)
        self.assertEqual(self.alarm.wait_ms(start + 5000), 150)

    def test_stops_after_repeats(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start, start + 15000, step=5)
        self.assertEqual(self.alarm.alarms, metronome.ALARM_REPEATS)
        self.assertFalse(self.bz.playing)
        self.assertIsNone(self.alarm.wait_ms(start + 15000))
        last_on = [e[1] for e in self.bz.log if e[0] == "on"][-1]
        self.assertEqual(last_on, start + 4150)         # 2. Ton des 5. Musters

    def test_next_pause_warns_again(self):
        t0 = self.pause_from(0)
        start = t0 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start, start + 8000, step=5)
        self.assertEqual(self.alarm.alarms, 5)
        t1 = self.pause_from(start + 8000)              # neue Serie, neue Pause
        start2 = t1 + config.HANDS_OFF_MAX_MS + 1
        self.run_until(start2, start2 + 10, step=5)
        self.assertEqual(self.alarm.alarms, 6)
        self.assertTrue(self.bz.playing)

    def test_disabled(self):
        self.alarm.enabled = False
        t0 = self.pause_from(0)
        self.run_until(t0 + 9000, t0 + 13000, step=5)
        self.assertEqual(self.alarm.alarms, 0)


if __name__ == "__main__":
    unittest.main()
