from __future__ import annotations

import unittest

import numpy as np

from viat.tp_external_validation import _metrics, feature_shift


class TpExternalValidationTest(unittest.TestCase):
    def test_metrics_filter_long_subset(self):
        rows = [
            {"model": "x", "group": "a", "tp_truth": 5.0,
             "tp_pred": 5.2, "error": 0.2},
            {"model": "x", "group": "b", "tp_truth": 8.0,
             "tp_pred": 7.0, "error": -1.0},
        ]
        metrics = _metrics(rows, 7.5)
        self.assertEqual(metrics["n"], 1)
        self.assertAlmostEqual(metrics["mae"], 1.0)
        self.assertAlmostEqual(metrics["bias"], -1.0)

    def test_feature_shift_reports_dimensions(self):
        development = {
            "X": np.asarray([
                [0.0, 1.0], [0.2, 1.1], [0.4, 0.9],
            ]),
            "group_rows": {
                "a": np.asarray([0]),
                "b": np.asarray([1]),
                "c": np.asarray([2]),
            },
            "group_tp": {"a": 4.0, "b": 6.0, "c": 8.0},
            "hs": np.asarray([1.0, 1.2, 1.4]),
        }
        validation = {
            "X": np.asarray([[0.5, 1.2], [0.7, 1.3]]),
            "group_rows": {
                "v1": np.asarray([0]),
                "v2": np.asarray([1]),
            },
            "group_tp": {"v1": 4.0, "v2": 8.0},
            "group_hs": {"v1": 1.0, "v2": 1.4},
        }
        summary, rows = feature_shift(development, validation)
        self.assertEqual(summary["n_features"], 2)
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            summary["conditional_validation_groups_with_match"], 2)
        self.assertIn(
            "conditional_nearest_distance_ratio", summary)

    def test_feature_shift_conditions_nearest_neighbor_on_tp_hs(self):
        development = {
            "X": np.asarray([[0.0], [1.0], [2.0]]),
            "group_rows": {
                "a": np.asarray([0]),
                "b": np.asarray([1]),
                "c": np.asarray([2]),
            },
            "group_tp": {"a": 6.0, "b": 6.1, "c": 6.2},
            "hs": np.asarray([1.0, 1.0, 1.0]),
        }
        validation = {
            "X": np.asarray([[5.0]]),
            "group_rows": {"v": np.asarray([0])},
            "group_tp": {"v": 6.1},
            "group_hs": {"v": 1.0},
        }
        summary, _ = feature_shift(development, validation)
        self.assertEqual(
            summary["conditional_validation_groups_with_match"], 1)
        self.assertAlmostEqual(
            summary["conditional_nearest_distance_ratio"], 3.0)


if __name__ == "__main__":
    unittest.main()
