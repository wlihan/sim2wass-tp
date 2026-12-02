from __future__ import annotations

import unittest

from viat.tp_native_blind import _decision


class TpNativeBlindTest(unittest.TestCase):
    def _summary(self):
        return {
            "combined_overall_mae": 0.98,
            "combined_long_mae": 1.63,
            "visual_overall_mae": 1.17,
            "visual_long_mae": 1.95,
            "persistence_overall_mae": 1.53,
            "persistence_long_mae": 1.49,
            "true_fusion_overall_mae": 0.95,
            "true_fusion_long_mae": 1.51,
        }

    def test_partial_when_long_loses_to_persistence(self):
        verdict, checks = _decision(16, 6, True, self._summary())
        self.assertEqual(verdict, "NATIVE_BLIND_PARTIAL")
        self.assertFalse(checks["combined_beats_persistence_long"])
        self.assertTrue(checks["within_true_upper_long"])

    def test_supported_when_all_gates_pass(self):
        summary = self._summary()
        summary["combined_long_mae"] = 1.45
        verdict, checks = _decision(16, 6, True, summary)
        self.assertEqual(verdict, "NATIVE_BLIND_SUPPORTED")
        self.assertTrue(all(checks.values()))

    def test_insufficient_before_comparing_metrics(self):
        verdict, _ = _decision(11, 6, True, self._summary())
        self.assertEqual(verdict, "NATIVE_BLIND_INSUFFICIENT")

    def test_not_supported_without_visual_gain(self):
        summary = self._summary()
        summary["combined_overall_mae"] = 1.30
        verdict, _ = _decision(16, 6, True, summary)
        self.assertEqual(verdict, "NATIVE_BLIND_NOT_SUPPORTED")


if __name__ == "__main__":
    unittest.main()
