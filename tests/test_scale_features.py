from __future__ import annotations

import unittest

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


if __name__ == "__main__":
    unittest.main()
