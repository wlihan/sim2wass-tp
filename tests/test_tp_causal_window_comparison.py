from __future__ import annotations

import unittest

from viat.tp_causal_window_comparison import decide


class TpCausalWindowComparisonTest(unittest.TestCase):
    def _reference(self):
        return {
            "fusion_external_overall_mae": 0.75,
            "fusion_external_long_mae": 1.10,
        }

    def _candidate(self):
        return {
            "fusion_external_overall_mae": 0.80,
            "fusion_external_long_mae": 1.20,
            "visual_external_overall_mae": 1.00,
            "visual_external_long_mae": 1.50,
            "persistence_external_overall_mae": 1.10,
            "persistence_external_long_mae": 1.28,
            "fusion_external_overall_gain_s": 0.20,
            "fusion_external_long_gain_s": 0.30,
            "fusion_vs_persistence_overall_gain_s": 0.30,
            "fusion_vs_persistence_long_gain_s": 0.08,
            "bootstrap": {"ci_low": 0.04},
        }

    def test_supported_when_all_conditions_pass(self):
        verdict, summary = decide(self._reference(), self._candidate())
        self.assertEqual(verdict, "CAUSAL_25S_SUPPORTED")
        self.assertAlmostEqual(summary["long_degradation_25_vs_30_s"], 0.10)

    def test_long_degradation_can_reject(self):
        candidate = self._candidate()
        candidate["fusion_external_long_mae"] = 1.30
        verdict, summary = decide(self._reference(), candidate)
        self.assertEqual(verdict, "CAUSAL_25S_NOT_SUPPORTED")
        self.assertFalse(summary["checks"]["long_degradation_within_limit"])

    def test_persistence_long_can_reject(self):
        candidate = self._candidate()
        candidate["fusion_vs_persistence_long_gain_s"] = -0.01
        verdict, summary = decide(self._reference(), candidate)
        self.assertEqual(verdict, "CAUSAL_25S_NOT_SUPPORTED")
        self.assertFalse(summary["checks"]["beats_persistence_long"])


if __name__ == "__main__":
    unittest.main()
