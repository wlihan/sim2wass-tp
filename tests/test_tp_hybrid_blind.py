from __future__ import annotations

import unittest

from viat.tp_hybrid_blind import _decision


class TpHybridBlindTest(unittest.TestCase):
    def _summary(self):
        return {
            "visual_overall_mae": 1.0,
            "visual_long_mae": 1.5,
            "persistence_overall_mae": 1.3,
            "persistence_long_mae": 1.2,
            "true_fusion_overall_mae": 0.75,
            "true_fusion_long_mae": 1.1,
            "combined_overall_mae": 0.82,
            "combined_long_mae": 1.18,
        }

    def test_supported_when_all_blind_gates_pass(self):
        verdict, checks = _decision(self._summary())
        self.assertEqual(verdict, "HYBRID_BLIND_SUPPORTED")
        self.assertTrue(all(checks.values()))

    def test_partial_when_visual_beaten_but_persistence_not(self):
        summary = self._summary()
        summary["combined_long_mae"] = 1.25
        verdict, _ = _decision(summary)
        self.assertEqual(verdict, "HYBRID_BLIND_PARTIAL")

    def test_not_supported_when_visual_not_beaten(self):
        summary = self._summary()
        summary["combined_overall_mae"] = 1.1
        verdict, _ = _decision(summary)
        self.assertEqual(verdict, "HYBRID_BLIND_NOT_SUPPORTED")


if __name__ == "__main__":
    unittest.main()
