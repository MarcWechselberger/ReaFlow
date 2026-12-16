"""Tests für node_compression/depth.py (Tiefenschätzung aus FSR + MPU6050).

Ausführen mit: python tests/test_depth.py

Die Kompressionen werden simuliert: Weg als glatter Hub, daraus die
Beschleunigung, wie sie ein (ggf. geneigter, leicht falsch kalibrierter)
MPU6050 messen würde, plus Rauschen. Der FSR folgt der Kraft.
"""

import math
import os
import random
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "node_compression"))

from depth import CompressionProcessor  # noqa: E402

G = 9.80665


def simulate(depth_mm, n=6, press_s=0.30, cycle_s=0.55, tilt_deg=0.0,
             bias_g=0.0, fsr_base=50, noise_g=0.004, seed=1):
    """Liefert die Ergebnisse (depth_mm, rate, not_released) des Prozessors."""
    random.seed(seed)
    proc = CompressionProcessor()
    th = math.radians(tilt_deg)
    out = []
    t_ms = 0
    while t_ms < (n * cycle_s + 2.0) * 1000:
        t = t_ms / 1000.0
        tc = t % cycle_s
        if tc < press_s and t < n * cycle_s:
            ph = 2 * math.pi * tc / press_s
            f = 0.5 * (1 - math.cos(ph))
            # Weg d = D/4 * (1 - cos)^2 -> glatter Start, Spitze D bei ph = pi
            w = 2 * math.pi / press_s
            acc = (depth_mm / 1000) * 0.5 * w * w * (
                math.sin(ph) ** 2 + (1 - math.cos(ph)) * math.cos(ph))
        else:
            f = 0.0
            acc = 0.0
        sf = 1.0 - acc / G + bias_g
        ax = sf * math.sin(th) + random.gauss(0, noise_g)
        ay = random.gauss(0, noise_g)
        az = sf * math.cos(th) + random.gauss(0, noise_g)
        r = proc.update(int(fsr_base + 1500 * f), (ax, ay, az), t_ms)
        if r is not None:
            out.append(r)
        t_ms += 10
    return out


class TestDepth(unittest.TestCase):

    def assertDepths(self, results, expected_mm, tol_mm, count=6):
        self.assertEqual(len(results), count)
        for depth, _, _ in results:
            self.assertAlmostEqual(depth, expected_mm, delta=tol_mm)

    def test_normale_kompression(self):
        self.assertDepths(simulate(55), 55, 3)

    def test_wenige_mm_ergeben_wenige_mm(self):
        self.assertDepths(simulate(3), 3, 1.5)

    def test_neigung_und_offset_egal(self):
        self.assertDepths(simulate(55, tilt_deg=20, bias_g=0.03), 55, 3)
        self.assertDepths(simulate(3, tilt_deg=15, bias_g=0.02), 3, 1.5)

    def test_langsamer_druck_driftet_nicht(self):
        r = simulate(3, press_s=0.8, cycle_s=1.2, bias_g=0.03)
        self.assertDepths(r, 3, 1.5)

    def test_voll_entlastet(self):
        for _, _, not_released in simulate(55):
            self.assertFalse(not_released)

    def test_leaning(self):
        r = simulate(55, fsr_base=400)
        self.assertDepths(r, 55, 6)
        for _, _, not_released in r:
            self.assertTrue(not_released)

    def test_frequenz(self):
        r = simulate(55)
        self.assertAlmostEqual(r[-1][1], 60 / 0.55, delta=3)

    def test_ohne_druck_keine_kompression(self):
        proc = CompressionProcessor()
        for k in range(300):
            self.assertIsNone(proc.update(100, (0.0, 0.0, 1.0), k * 10))
        self.assertEqual(proc.total_compressions, 0)


if __name__ == "__main__":
    unittest.main()
