from __future__ import annotations

import unittest

import numpy as np

from viat.dispersion_features import (
    DISPERSION_FEATURE_DIM,
    extract_window_dispersion,
)


class DispersionFeatureTest(unittest.TestCase):
    def test_dispersion_window_feature_shape(self):
        rng = np.random.default_rng(7)
        frames = rng.integers(
            0, 255, size=(8, 3, 192, 192), dtype=np.uint8)
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = []
        for i in range(8):
            pose = camera.copy()
            pose[2, 3] = 0.5 * i
            poses.append({
                "cam0_world": pose.tolist(),
                "boat_pose": {
                    "surge_m": 0.5 * i,
                    "sway_m": 0.0,
                },
            })
        manifest = {
            "image_width": 192,
            "image_height": 192,
            "fx": 150.0,
            "fy": 150.0,
            "cx": 96.0,
            "cy": 96.0,
        }
        features = extract_window_dispersion(
            frames, poses, manifest, image_size=192, fit="crop", dt=0.5)
        self.assertEqual(features.shape, (DISPERSION_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())


if __name__ == "__main__":
    unittest.main()
