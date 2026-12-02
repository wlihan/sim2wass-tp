from __future__ import annotations

import unittest

from viat.tp_longwave_generalization import (
    _decision,
    deduplicate_predictions,
    group_gains,
)


class TpLongwaveGeneralizationTest(unittest.TestCase):
    def test_deduplicate_predictions(self):
        rows = [
            {"group": "a", "tp_truth": "4.0", "tp_pred": "3.0", "error": "-1.0"},
            {"group": "a", "tp_truth": "4.0", "tp_pred": "5.0", "error": "1.0"},
        ]
        output = deduplicate_predictions(rows)
        self.assertAlmostEqual(output["a"]["tp_pred"], 4.0)
        self.assertAlmostEqual(output["a"]["error"], 0.0)

    def test_group_gains_sign(self):
        visual = {"a": {"error": 1.0}}
        candidate = {"a": {"error": 0.2}}
        self.assertAlmostEqual(group_gains(visual, candidate)["a"], 0.8)

    def test_decision_not_replicated(self):
        summary = {
            "development_mean_gain_s": 0.025,
            "blind_mean_gain_s": 0.005,
            "blind_win_rate": 0.55,
        }
        self.assertEqual(_decision(summary), "DEV_GAIN_NOT_REPLICATED")


if __name__ == "__main__":
    unittest.main()
