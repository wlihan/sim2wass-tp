from __future__ import annotations

import unittest

import numpy as np

from viat.tp_error_anatomy import (
    Prediction,
    prediction_metrics,
    speed_category,
    validate_prediction_pair,
)


class TpErrorAnatomyTest(unittest.TestCase):
    def test_metrics_match_definition(self):
        metrics = prediction_metrics([4.0, 6.0], [4.5, 5.0])
        self.assertAlmostEqual(metrics["mae"], 0.75)
        self.assertAlmostEqual(metrics["bias"], -0.25)
        self.assertAlmostEqual(metrics["within_0p5s"], 0.5)
        self.assertAlmostEqual(metrics["within_10pct"], 0.0)

    def test_speed_categories(self):
        self.assertEqual(speed_category("0"), "stationary")
        self.assertEqual(speed_category("0.5"), "single_speed")
        self.assertEqual(speed_category("0.5;3;6"), "speed_sweep")
        self.assertEqual(speed_category(""), "unknown")

    def test_prediction_pair_requires_same_truth(self):
        temporal = [Prediction("g", 5.0, 4.8, 1.0)]
        matching = [Prediction("g", 5.0, 4.7, 1.0)]
        mismatched = [Prediction("g", 5.1, 4.7, 1.0)]
        validate_prediction_pair(temporal, matching)
        with self.assertRaises(ValueError):
            validate_prediction_pair(temporal, mismatched)

    def test_r2_is_nan_for_constant_truth(self):
        metrics = prediction_metrics([5.0, 5.0], [4.8, 5.2])
        self.assertTrue(np.isnan(metrics["r2"]))


if __name__ == "__main__":
    unittest.main()
