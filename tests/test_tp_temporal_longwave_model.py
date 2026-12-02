from __future__ import annotations

import unittest

import numpy as np

from viat.tp_temporal_longwave_model import (
    _decision,
    select_longwave_features,
)


class TpTemporalLongwaveModelTest(unittest.TestCase):
    def test_feature_selection_uses_training_groups_and_prunes(self):
        X = np.asarray([
            [0.0, 0.0, 1.0],
            [1.0, 1.0, 0.0],
            [2.0, 2.0, 1.0],
            [3.0, 2.9, 0.0],
            [4.0, 4.0, 1.0],
            [5.0, 5.1, 0.0],
        ])
        truth = np.asarray([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        group_rows = {
            f"g{index}": np.asarray([index]) for index in range(6)
        }
        selected = select_longwave_features(
            X,
            truth,
            group_rows,
            list(group_rows),
            np.asarray([0, 1, 2]),
            ["x0", "x1", "x2"],
            count=2,
            correlation_prune=0.95,
        )
        self.assertEqual(len(selected), 2)
        self.assertEqual(
            [row["name"] for row in selected], ["x0", "x2"])

    def test_decision_supported(self):
        summary = {
            "fusion_mean_overall_gain_s": 0.03,
            "fusion_mean_long_gain_s": 0.08,
            "fusion_worst_split_degradation_s": 0.01,
            "visual+lowwave_all_mean_mae": 0.60,
            "persistence_all_mean_mae": 0.70,
        }
        self.assertEqual(_decision(summary), "LONGWAVE_DEV_SUPPORTED")

    def test_decision_partial(self):
        summary = {
            "fusion_mean_overall_gain_s": 0.01,
            "fusion_mean_long_gain_s": 0.02,
            "fusion_worst_split_degradation_s": 0.01,
            "visual+lowwave_all_mean_mae": 0.68,
            "persistence_all_mean_mae": 0.70,
        }
        self.assertEqual(_decision(summary), "LONGWAVE_DEV_PARTIAL")


if __name__ == "__main__":
    unittest.main()
