from __future__ import annotations

import unittest

import numpy as np

from viat.tp_heave_upper_bound import (
    _decision,
    extract_heave_features,
    window_starts,
)


class TpHeaveUpperBoundTest(unittest.TestCase):
    def test_window_starts_match_cache_protocol(self):
        self.assertEqual(window_starts(180), [0, 32, 64, 96])
        self.assertEqual(window_starts(180, 50), [0, 32, 64, 96, 128])
        self.assertEqual(window_starts(60), [0])

    def test_heave_psd_peak_recovers_synthetic_period(self):
        dt = 0.5
        time = np.arange(60) * dt
        signal = np.sin(2.0 * np.pi * time / 8.0)
        features = extract_heave_features(signal)
        self.assertGreater(features.shape[0], 10)
        peak_period = features[-4]
        self.assertAlmostEqual(peak_period, 8.0, delta=0.8)

    def test_fusion_can_be_selected_as_helpful(self):
        summary = {
            "visual_external_long_mae": 1.8,
            "heave_external_long_mae": 1.2,
            "fusion_development_mean_mae": 0.63,
            "visual_development_mean_mae": 0.64,
            "fusion_worst_split_degradation_s": 0.01,
            "fusion_external_overall_gain_s": 0.05,
            "fusion_external_long_gain_s": 0.10,
            "fusion_external_hit_drop": 0.0,
        }
        self.assertEqual(_decision(summary), "HEAVE_HELPS_VISUAL")

    def test_small_heave_gain_is_not_informative(self):
        summary = {
            "visual_external_long_mae": 1.80,
            "heave_external_long_mae": 1.78,
            "fusion_development_mean_mae": 0.66,
            "visual_development_mean_mae": 0.64,
            "fusion_worst_split_degradation_s": 0.02,
            "fusion_external_overall_gain_s": -0.01,
            "fusion_external_long_gain_s": 0.01,
            "fusion_external_hit_drop": 0.0,
        }
        self.assertEqual(_decision(summary), "HEAVE_NOT_INFORMATIVE")


if __name__ == "__main__":
    unittest.main()
