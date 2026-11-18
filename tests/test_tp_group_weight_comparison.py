from __future__ import annotations

import unittest

import numpy as np

from viat.tp_group_weight_comparison import _decision, group_window_weights


class TpGroupWeightComparisonTest(unittest.TestCase):
    def test_group_window_weights_equalize_group_totals(self):
        group_rows = {
            "short": np.asarray([0, 1, 2, 3]),
            "long": np.asarray([4, 5, 6, 7, 8, 9, 10, 11]),
        }
        weights = group_window_weights(group_rows, ["short", "long"], 12)
        self.assertAlmostEqual(float(weights[:4].sum()), 1.0)
        self.assertAlmostEqual(float(weights[4:].sum()), 1.0)
        self.assertAlmostEqual(float(weights[0]), 0.25)
        self.assertAlmostEqual(float(weights[4]), 0.125)

    def test_group_window_weights_ignore_unselected_groups(self):
        group_rows = {
            "train": np.asarray([0, 1]),
            "holdout": np.asarray([2, 3]),
        }
        weights = group_window_weights(group_rows, ["train"], 4)
        self.assertEqual(float(weights[2:].sum()), 0.0)

    def test_candidate_requires_development_and_external_gain(self):
        split_rows = []
        external_rows = []
        for split in ("a", "b"):
            split_rows.extend([
                {"split": split, "method": "window_equal", "mae": 0.65},
                {"split": split, "method": "group_balanced", "mae": 0.64},
            ])
        external_rows.extend([
            {
                "subset": "all", "method": "window_equal",
                "mae": 1.3, "within_0p5s": 0.11,
            },
            {
                "subset": "all", "method": "group_balanced",
                "mae": 1.2, "within_0p5s": 0.12,
            },
            {
                "subset": "tp>=7.5", "method": "window_equal",
                "mae": 1.8,
            },
            {
                "subset": "tp>=7.5", "method": "group_balanced",
                "mae": 1.7,
            },
        ])
        verdict, contrasts = _decision(split_rows, external_rows)
        self.assertEqual(verdict, "GROUP_WEIGHT_CANDIDATE")
        self.assertAlmostEqual(contrasts["development_gain_s"], 0.01)

    def test_external_only_when_one_split_degrades_too_much(self):
        split_rows = [
            {"split": "a", "method": "window_equal", "mae": 0.60},
            {"split": "a", "method": "group_balanced", "mae": 0.65},
            {"split": "b", "method": "window_equal", "mae": 0.60},
            {"split": "b", "method": "group_balanced", "mae": 0.55},
        ]
        external_rows = [
            {"subset": "all", "method": "window_equal",
             "mae": 1.3, "within_0p5s": 0.1},
            {"subset": "all", "method": "group_balanced",
             "mae": 1.2, "within_0p5s": 0.1},
            {"subset": "tp>=7.5", "method": "window_equal", "mae": 1.8},
            {"subset": "tp>=7.5", "method": "group_balanced", "mae": 1.7},
        ]
        verdict, _ = _decision(split_rows, external_rows)
        self.assertEqual(verdict, "EXTERNAL_ONLY")


if __name__ == "__main__":
    unittest.main()
