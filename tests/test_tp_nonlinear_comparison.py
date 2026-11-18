from __future__ import annotations

import unittest

import numpy as np

from viat.tp_nonlinear_comparison import (
    ModelSpec,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    model_specs,
    paired_bootstrap_abs_difference,
)


class TpNonlinearComparisonTest(unittest.TestCase):
    def test_ridge_recovers_linear_signal(self):
        rng = np.random.default_rng(7)
        X = rng.normal(size=(20, 4))
        y = X @ np.asarray([1.0, -2.0, 0.5, 0.0]) + 3.0
        model = _ridge_fit(X, y, 1e-8)
        prediction = _ridge_predict(X, model)
        np.testing.assert_allclose(prediction, y, atol=1e-6)

    def test_group_metric_aggregates_windows(self):
        groups = {
            "a": np.asarray([0, 1]),
            "b": np.asarray([2, 3]),
        }
        truth = np.asarray([4.0, 4.0, 6.0, 6.0])
        pred = np.asarray([4.5, 4.5, 5.0, 5.0])
        metrics = _group_metric(["a", "b"], groups, truth, pred)
        self.assertAlmostEqual(metrics["mae"], 0.75)

    def test_model_specs_include_all_families(self):
        families = {spec.family for spec in model_specs(310)}
        self.assertEqual(
            families,
            {
                "ridge",
                "kernel_rbf",
                "hist_gradient_boosting",
                "extra_trees",
            },
        )

    def test_paired_bootstrap_prefers_lower_candidate_error(self):
        rows = []
        for index in range(8):
            group = f"g{index}"
            rows.extend([
                {
                    "model": "ridge",
                    "group": group,
                    "tp_truth": 5.0 + (index >= 6),
                    "error": 1.0,
                },
                {
                    "model": "candidate",
                    "group": group,
                    "tp_truth": 5.0 + (index >= 6),
                    "error": 0.2,
                },
            ])
        result = paired_bootstrap_abs_difference(
            rows, "candidate", repeats=200, seed=3)
        self.assertGreater(result["mean_reference_minus_candidate"], 0.0)
        self.assertEqual(result["n_groups"], 8)


if __name__ == "__main__":
    unittest.main()
