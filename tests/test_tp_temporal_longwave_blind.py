from __future__ import annotations

import unittest

from viat.tp_temporal_longwave_blind import _decision


class TpTemporalLongwaveBlindTest(unittest.TestCase):
    def _summary(self):
        return {
            "core_groups": 16,
            "long_groups": 6,
            "visual_overall_mae": 1.00,
            "visual_long_mae": 1.50,
            "visual+longwave24_overall_mae": 0.95,
            "visual+longwave24_long_mae": 1.40,
            "persistence_overall_mae": 1.10,
            "persistence_long_mae": 1.45,
            "overall_gain_s": 0.05,
            "long_gain_s": 0.10,
            "overall_bootstrap": {"ci_low": 0.01},
            "long_bootstrap": {"ci_low": 0.02},
        }

    def test_supported_when_all_checks_pass(self):
        verdict, checks = _decision(self._summary())
        self.assertEqual(verdict, "LONGWAVE_BLIND_SUPPORTED")
        self.assertTrue(all(checks.values()))

    def test_partial_when_visual_gain_but_persistence_fails(self):
        summary = self._summary()
        summary["persistence_long_mae"] = 1.35
        verdict, checks = _decision(summary)
        self.assertEqual(verdict, "LONGWAVE_BLIND_PARTIAL")
        self.assertFalse(checks["fusion_beats_persistence_long"])

    def test_insufficient_groups(self):
        summary = self._summary()
        summary["long_groups"] = 5
        verdict, _ = _decision(summary)
        self.assertEqual(verdict, "LONGWAVE_BLIND_INSUFFICIENT")


if __name__ == "__main__":
    unittest.main()
