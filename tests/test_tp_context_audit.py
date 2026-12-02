from __future__ import annotations

import unittest

import numpy as np

from viat.tp_context_audit import (
    persistence_predictions,
    pose_motion_metrics,
    spearman,
)


class TpContextAuditTest(unittest.TestCase):
    def test_pose_motion_metrics(self):
        poses = []
        for index in range(3):
            poses.append({
                "boat_pose": {
                    "roll_rad": 0.01 * index,
                    "pitch_rad": -0.02 * index,
                    "yaw_rad": 0.03 * index,
                    "surge_m": 1.0 * index,
                    "sway_m": 2.0 * index,
                    "heave_m": 0.1 * index,
                },
            })
        metrics = pose_motion_metrics(poses, dt_s=0.5)
        self.assertAlmostEqual(metrics["horizontal_speed_mean_mps"], np.sqrt(5.0) / 0.5)
        self.assertGreater(metrics["roll_std_rad"], 0.0)
        self.assertGreater(metrics["heave_ptp_m"], 0.0)

    def test_spearman_detects_reverse_monotonic_relation(self):
        value = spearman(
            np.asarray([1.0, 2.0, 3.0, 4.0]),
            np.asarray([8.0, 6.0, 4.0, 2.0]),
        )
        self.assertAlmostEqual(value, -1.0)

    def test_persistence_uses_most_recent_prior_group(self):
        predictions = persistence_predictions(
            selected=["a", "b"],
            holdout=["c"],
            recorded={"a": "1", "b": "2", "c": "3"},
            group_tp={"a": 5.0, "b": 6.0, "c": 8.0},
            group_hs={"a": 1.0, "b": 1.5, "c": 2.0},
        )
        self.assertEqual(len(predictions), 1)
        self.assertEqual(predictions[0].pred, 6.0)
        self.assertEqual(predictions[0].truth, 8.0)


if __name__ == "__main__":
    unittest.main()
