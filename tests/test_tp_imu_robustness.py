from __future__ import annotations

import unittest

import numpy as np

from viat.tp_imu_robustness import corrupt_heave


class TpImuRobustnessTest(unittest.TestCase):
    def test_noise_is_deterministic(self):
        heave = np.sin(np.linspace(0.0, 10.0, 180))
        first = corrupt_heave(heave, {"noise_std_m": 0.02}, 7)
        second = corrupt_heave(heave, {"noise_std_m": 0.02}, 7)
        self.assertTrue(np.array_equal(first, second))
        self.assertFalse(np.array_equal(first, heave))

    def test_latency_uses_edge_padding_without_wrap(self):
        heave = np.arange(20, dtype=np.float64)
        shifted = corrupt_heave(heave, {"latency_s": 1.0}, 1)
        self.assertEqual(shifted[0], 0.0)
        self.assertEqual(shifted[2], 0.0)
        self.assertEqual(shifted[-1], 17.0)

    def test_dropout_preserves_length(self):
        heave = np.arange(180, dtype=np.float64)
        corrupted = corrupt_heave(heave, {"dropout": 0.2}, 3)
        self.assertEqual(corrupted.shape, heave.shape)
        self.assertTrue(np.isfinite(corrupted).all())


if __name__ == "__main__":
    unittest.main()
