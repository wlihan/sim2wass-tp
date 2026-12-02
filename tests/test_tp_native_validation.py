from __future__ import annotations

import unittest

from viat.tp_native_validation import _decision


class TpNativeValidationTest(unittest.TestCase):
    def _summary(self):
        return {
            "combined_overall_mae": 1.20,
            "combined_long_mae": 1.40,
            "visual_overall_mae": 1.80,
            "visual_long_mae": 1.98,
            "persistence_overall_mae": 2.55,
            "persistence_long_mae": 2.23,
            "true_fusion_overall_mae": 1.15,
            "true_fusion_long_mae": 1.10,
        }

    def test_native_chain_partial_when_long_upper_bound_fails(self):
        verdict, checks = _decision(4, 2, True, self._summary())
        self.assertEqual(verdict, "NATIVE_DIAG_PARTIAL")
        self.assertTrue(checks["combined_beats_visual_long"])
        self.assertFalse(checks["within_true_upper_long"])

    def test_native_chain_supported_when_all_checks_pass(self):
        summary = self._summary()
        summary["combined_long_mae"] = 1.25
        verdict, checks = _decision(4, 2, True, summary)
        self.assertEqual(verdict, "NATIVE_DIAG_SUPPORTED")
        self.assertTrue(all(checks.values()))

    def test_native_chain_insufficient_without_long_groups(self):
        verdict, _ = _decision(4, 1, True, self._summary())
        self.assertEqual(verdict, "NATIVE_DIAG_INSUFFICIENT")

    def test_native_chain_not_supported_when_visual_not_beaten(self):
        summary = self._summary()
        summary["combined_overall_mae"] = 2.0
        verdict, _ = _decision(4, 2, True, summary)
        self.assertEqual(verdict, "NATIVE_DIAG_NOT_SUPPORTED")


if __name__ == "__main__":
    unittest.main()
