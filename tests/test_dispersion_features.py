from __future__ import annotations

import unittest
from unittest.mock import patch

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

    def test_cube_warp_uses_resized_pixel_coordinates(self):
        frames = np.zeros((2, 3, 192, 192), dtype=np.uint8)
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = [
            {
                "cam0_world": camera.tolist(),
                "boat_pose": {"surge_m": 0.0, "sway_m": 0.0},
            }
            for _ in range(2)
        ]
        manifest = {
            "image_width": 1920,
            "image_height": 1080,
            "fx": 1000.0,
            "fy": 1000.0,
            "cx": 960.0,
            "cy": 540.0,
        }
        identity = np.eye(3, dtype=np.float64)
        warped = np.zeros((64, 64), dtype=np.float32)

        with (
            patch(
                "viat.dispersion_features.cv2.getPerspectiveTransform",
                return_value=identity,
            ) as get_perspective,
            patch(
                "viat.dispersion_features.cv2.warpPerspective",
                return_value=warped,
            ),
        ):
            extract_window_dispersion(
                frames, poses, manifest, image_size=192, fit="crop", dt=0.5)

        source = get_perspective.call_args.args[0]
        self.assertGreaterEqual(float(source.min()), 0.0)
        self.assertLess(float(source.max()), 192.0)


if __name__ == "__main__":
    unittest.main()
