from __future__ import annotations

import unittest

import numpy as np

from viat.temporal_features_v2 import (
    TEMPORAL_INTERP_FEATURE_DIM,
    TEMPORAL_V2_FEATURE_DIM,
    extract_window_features_v2,
    extract_window_features_interp,
)


class TemporalFeaturesV2Test(unittest.TestCase):
    def test_enhanced_temporal_feature_shape(self):
        frames = np.zeros((60, 3, 192, 192), dtype=np.uint8)
        yy, xx = np.indices((192, 192))
        for i in range(60):
            frames[i, 0] = (
                128 + 30 * np.sin(2 * np.pi * (xx * 0.04 - i / 12.0))
            ).clip(0, 255)
            frames[i, 1:] = frames[i, 0]
        features, direct_tp = extract_window_features_v2(frames, dt=0.5)
        self.assertEqual(features.shape, (TEMPORAL_V2_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())
        self.assertGreater(direct_tp, 0)

    def test_interpolated_feature_keeps_original_dimension(self):
        frames = np.zeros((60, 3, 192, 192), dtype=np.uint8)
        yy, xx = np.indices((192, 192))
        for i in range(60):
            frames[i, 0] = (
                128 + 30 * np.sin(2 * np.pi * (xx * 0.04 - i / 12.0))
            ).clip(0, 255)
            frames[i, 1:] = frames[i, 0]
        features, _ = extract_window_features_interp(frames, dt=0.5)
        self.assertEqual(features.shape, (TEMPORAL_INTERP_FEATURE_DIM,))
        self.assertTrue(np.isfinite(features).all())


if __name__ == "__main__":
    unittest.main()
