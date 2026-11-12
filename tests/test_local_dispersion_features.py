from __future__ import annotations

import unittest

import numpy as np

from viat.local_dispersion_features import (
    LOCAL_DISPERSION_FEATURE_DIM,
    extract_window_local_dispersion,
)


class LocalDispersionFeatureTest(unittest.TestCase):
    def test_local_dispersion_feature_shape(self):
        frames = np.zeros((8, 3, 192, 192), dtype=np.uint8)
        yy, xx = np.indices((192, 192))
        for i in range(8):
            frames[i, 0] = (
                128 + 30 * np.sin(2 * np.pi * (xx * 0.08 - i * 0.15))
            ).clip(0, 255)
            frames[i, 1:] = frames[i, 0]
        camera = np.eye(4, dtype=np.float64)
        camera[1, 3] = 7.5
        poses = [{
            "cam0_world": camera.tolist(),
            "boat_pose": {"surge_m": 0.5 * i, "sway_m": 0.0},
        } for i in range(8)]
        manifest = {
            "image_width": 192,
            "image_height": 192,
            "fx": 150.0,
            "fy": 150.0,
            "cx": 96.0,
            "cy": 96.0,
        }
        features = extract_window_local_dispersion(
            frames, poses, manifest, image_size=192, fit="crop", dt=0.5)
        self.assertEqual(features.shape, (LOCAL_DISPERSION_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())


if __name__ == "__main__":
    unittest.main()
