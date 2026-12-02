from __future__ import annotations

import unittest

from viat.tp_generalization_learning_curve import (
    _aggregate,
    _decision,
    stratified_group_sample,
)


class TpGeneralizationLearningCurveTest(unittest.TestCase):
    def test_stratified_sampling_is_deterministic_and_unique(self):
        groups = {
            f"g{index:02d}": 3.0 + index * 0.2 for index in range(30)
        }
        hs = {
            group: 0.5 + (index % 9) * 0.2
            for index, group in enumerate(sorted(groups))
        }
        first = stratified_group_sample(groups, hs, 12, 7)
        second = stratified_group_sample(groups, hs, 12, 7)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 12)
        self.assertEqual(len(set(first)), 12)

    def test_stratified_sampling_rejects_invalid_count(self):
        with self.assertRaises(ValueError):
            stratified_group_sample({"a": 5.0}, {"a": 1.0}, 2, 1)

    def test_data_quantity_decision_uses_pre_registered_final_interval(self):
        rows = []
        for size, mae in ((72, 1.30), (96, 1.25), (114, 1.20)):
            rows.append({
                "training_groups": size,
                "mae_mean": mae,
                "mae_q025": mae,
                "long_mae_mean": mae + 0.5,
            })
        decision, contrasts = _decision(rows)
        self.assertEqual(decision, "DATA_QUANTITY_SUPPORTED")
        self.assertAlmostEqual(contrasts["mae_72_minus_114_s"], 0.10)

    def test_plateau_decision_when_final_gain_is_small(self):
        rows = []
        for size, mae in ((72, 1.21), (96, 1.205), (114, 1.20)):
            rows.append({
                "training_groups": size,
                "mae_mean": mae,
                "mae_q025": mae,
                "long_mae_mean": mae + 0.5,
            })
        decision, _ = _decision(rows)
        self.assertEqual(decision, "PLATEAU_OR_STRUCTURE")

    def test_aggregate_preserves_exact_size_counts(self):
        rows = [
            {
                "training_groups": 12,
                "repeat": repeat,
                "training_rows": 48,
                "mae": 1.0 + repeat / 100,
                "rmse": 1.2,
                "mape": 0.2,
                "r2": 0.1,
                "bias": 0.0,
                "within_0p5s": 0.2,
                "within_10pct": 0.3,
                "long_mae": 2.0,
                "long_bias": -0.5,
                "long_r2": 0.0,
                "long_within_0p5s": 0.0,
                "long_within_10pct": 0.0,
            }
            for repeat in range(3)
        ]
        aggregate = _aggregate(rows)
        self.assertEqual(aggregate[0]["training_groups"], 12)
        self.assertEqual(aggregate[0]["repeats"], 3)


if __name__ == "__main__":
    unittest.main()
