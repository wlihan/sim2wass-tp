from __future__ import annotations

import unittest

from viat.tp_native_blind_anatomy import (
    _bootstrap_difference,
    _metrics,
    _paired_error_difference,
)


class TpNativeBlindAnatomyTest(unittest.TestCase):
    def test_metrics_include_bias_and_hit_rates(self):
        rows = [
            {"error": 0.5, "tp_truth": 5.0},
            {"error": -1.0, "tp_truth": 5.0},
        ]
        metric = _metrics(rows)
        self.assertAlmostEqual(metric["mae"], 0.75)
        self.assertAlmostEqual(metric["bias"], -0.25)
        self.assertAlmostEqual(metric["within_0p5s"], 0.5)
        self.assertAlmostEqual(metric["within_10pct"], 0.5)

    def test_bootstrap_detects_candidate_gain(self):
        rows = []
        for index in range(6):
            truth = 8.0 + index * 0.2
            rows.extend([
                {
                    "method": "combined",
                    "group": f"g{index}",
                    "tp_truth": truth,
                    "error": 0.2,
                },
                {
                    "method": "persistence",
                    "group": f"g{index}",
                    "tp_truth": truth,
                    "error": 1.0,
                },
            ])
        result = _bootstrap_difference(
            rows, "combined", "persistence", repeats=100)
        self.assertAlmostEqual(
            result["reference_minus_candidate_mae_s"], 0.8)
        self.assertEqual(result["candidate_wins"], 6)
        self.assertGreater(result["ci_low_s"], 0)

    def test_paired_native_pose_difference_sign(self):
        native = [
            {
                "method": "combined",
                "group": f"g{index}",
                "tp_truth": "8.0",
                "error": "0.2",
            }
            for index in range(6)
        ]
        pose = [
            {
                "method": "combined",
                "group": f"g{index}",
                "tp_truth": "8.0",
                "error": "0.8",
            }
            for index in range(6)
        ]
        result = _paired_error_difference(
            native, pose, "combined", 7.5, repeats=100)
        self.assertAlmostEqual(
            result["pose_minus_native_mae_s"], 0.6)
        self.assertEqual(result["native_wins"], 6)
        self.assertGreater(result["ci_low_s"], 0)


if __name__ == "__main__":
    unittest.main()
