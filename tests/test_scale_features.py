from __future__ import annotations

import unittest
from unittest.mock import patch

import numpy as np

from viat.scale_features import (
    SCALE_FEATURE_DIM,
    _ground_intersections,
    extract_window_scale,
)


class ScaleFeatureTest(unittest.TestCase):
    def test_downward_ray_intersects_mean_sea_plane(self):
        camera = np.eye(4)
        camera[1, 3] = 7.5
        points, _, valid = _ground_intersections(
            np.asarray([[100.0, 150.0]]),
            camera,
            fx=100.0,
            fy=100.0,
            cx=100.0,
            cy=100.0,
        )
        self.assertTrue(valid[0])
        np.testing.assert_allclose(points[0], [0.0, 0.0, 15.0], atol=1e-10)

    def test_scale_window_has_expected_shape(self):
        rng = np.random.default_rng(3)
        frames = rng.integers(
            0, 255, size=(5, 3, 192, 192), dtype=np.uint8)
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = [{"cam0_world": camera.tolist()} for _ in range(5)]
        manifest = {
            "image_width": 192,
            "image_height": 192,
            "fx": 100.0,
            "fy": 100.0,
            "cx": 96.0,
            "cy": 96.0,
        }
        features = extract_window_scale(
            frames, poses, manifest, image_size=192, fit="crop")
        self.assertEqual(features.shape, (SCALE_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())

    def test_warp_source_uses_resized_pixel_coordinates(self):
        frames = np.zeros((5, 3, 192, 192), dtype=np.uint8)
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = [{"cam0_world": camera.tolist()} for _ in range(5)]
        manifest = {
            "image_width": 1920,
            "image_height": 1080,
            "fx": 1000.0,
            "fy": 1000.0,
            "cx": 960.0,
            "cy": 540.0,
        }
        identity = np.eye(3, dtype=np.float64)
        warped = np.zeros((128, 128), dtype=np.float32)

        with (
            patch(
                "viat.scale_features.cv2.getPerspectiveTransform",
                return_value=identity,
            ) as get_perspective,
            patch(
                "viat.scale_features.cv2.warpPerspective",
                return_value=warped,
            ),
        ):
            extract_window_scale(
                frames, poses, manifest, image_size=192, fit="crop")

        source = get_perspective.call_args.args[0]
        self.assertGreaterEqual(float(source.min()), 0.0)
        self.assertLess(float(source.max()), 192.0)


if __name__ == "__main__":
    unittest.main()
