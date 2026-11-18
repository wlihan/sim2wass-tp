from __future__ import annotations

import unittest

import numpy as np

from viat.phase_velocity_features import (
    PHASE_VELOCITY_FEATURE_DIM,
    extract_window_phase_velocity,
)


class PhaseVelocityFeatureTest(unittest.TestCase):
    def test_phase_velocity_feature_shape(self):
        frames = np.zeros((4, 3, 192, 192), dtype=np.uint8)
        yy, xx = np.indices((192, 192))
        for i in range(4):
            frames[i, 0] = (
                128 + 30 * np.sin(2 * np.pi * (xx * 0.05 - i * 0.2))
            ).clip(0, 255)
            frames[i, 1:] = frames[i, 0]
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = [{
            "cam0_world": camera.tolist(),
            "boat_pose": {"surge_m": 0.0, "sway_m": 0.0},
        } for _ in range(4)]
        manifest = {
            "image_width": 192,
            "image_height": 192,
            "fx": 150.0,
            "fy": 150.0,
            "cx": 96.0,
            "cy": 96.0,
        }
        features = extract_window_phase_velocity(
            frames, poses, manifest, image_size=192, fit="crop", dt=0.5)
        self.assertEqual(features.shape, (PHASE_VELOCITY_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())


if __name__ == "__main__":
    unittest.main()
