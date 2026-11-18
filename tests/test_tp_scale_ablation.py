from __future__ import annotations

import unittest

import numpy as np

from viat.tp_scale_ablation import FeatureVariant, variant_matrix


class TpScaleAblationTest(unittest.TestCase):
    def test_temporal_only_variant_keeps_shape(self):
        temporal = np.zeros((4, 273), dtype=np.float32)
        scale = np.zeros((4, 37), dtype=np.float32)
        result = variant_matrix(
            temporal, scale, FeatureVariant("temporal", ()))
        self.assertEqual(result.shape, (4, 273))

    def test_direction_variant_selects_last_two_columns(self):
        temporal = np.zeros((3, 273), dtype=np.float32)
        scale = np.arange(3 * 37, dtype=np.float32).reshape(3, 37)
        result = variant_matrix(
            temporal, scale, FeatureVariant("direction", (35, 36)))
        self.assertEqual(result.shape, (3, 275))
        np.testing.assert_array_equal(result[:, -2:], scale[:, 35:37])

    def test_mismatched_window_count_is_rejected(self):
        with self.assertRaises(ValueError):
            variant_matrix(
                np.zeros((3, 273), dtype=np.float32),
                np.zeros((4, 37), dtype=np.float32),
                FeatureVariant("full", tuple(range(37))),
            )


if __name__ == "__main__":
    unittest.main()
