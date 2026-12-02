from __future__ import annotations

import unittest

import numpy as np

from viat.tp_acceleration_spectrum import (
    _decision,
    acceleration_equivalent_features,
)


class TpAccelerationSpectrumTest(unittest.TestCase):
    def test_acceleration_spectrum_recovers_synthetic_period(self):
        dt = 0.5
        time = np.arange(60) * dt
        frequency = 0.2
        heave = 0.2 * np.sin(2.0 * np.pi * frequency * time)
        acceleration = -(2.0 * np.pi * frequency) ** 2 * heave
        features = acceleration_equivalent_features(acceleration)
        self.assertTrue(np.isfinite(features).all())
        self.assertAlmostEqual(float(features[-4]), 1.0 / frequency, delta=0.4)

    def test_acc_spectrum_can_be_selected(self):
        summary = {
            "integrated_overall_mae": 0.84,
            "integrated_long_mae": 1.23,
            "visual_overall_mae": 0.99,
            "visual_long_mae": 1.53,
            "persistence_long_mae": 1.21,
            "acc_overall_mae": 0.83,
            "acc_long_mae": 1.18,
            "combined_overall_mae": 0.82,
            "combined_long_mae": 1.16,
        }
        self.assertEqual(
            _decision(summary), "ACCEL_SPECTRUM_SUPPORTED")

    def test_combined_can_be_selected_when_acc_alone_fails(self):
        summary = {
            "integrated_overall_mae": 0.84,
            "integrated_long_mae": 1.23,
            "visual_overall_mae": 0.99,
            "visual_long_mae": 1.53,
            "persistence_long_mae": 1.21,
            "acc_overall_mae": 0.87,
            "acc_long_mae": 1.25,
            "combined_overall_mae": 0.83,
            "combined_long_mae": 1.18,
        }
        self.assertEqual(
            _decision(summary), "ACCEL_PLUS_INTEGRATION_SUPPORTED")


if __name__ == "__main__":
    unittest.main()
