from __future__ import annotations

import unittest

import numpy as np

from viat.tp_temporal_ablation import (
    BAND_POWER,
    ENTROPY,
    PEAK,
    VARIANTS,
    band_indices,
    temporal_matrix,
)


class TpTemporalAblationTest(unittest.TestCase):
    def test_blocks_partition_temporal_features(self):
        self.assertEqual(len(PEAK), 39)
        self.assertEqual(len(ENTROPY), 39)
        self.assertEqual(len(BAND_POWER), 156)
        self.assertEqual(
            len(PEAK) + len(ENTROPY) + len(BAND_POWER) + 39,
            273,
        )

    def test_band_indices_have_fixed_stride(self):
        self.assertEqual(band_indices(3)[:3], (120, 124, 128))

    def test_all_variant_preserves_shape(self):
        temporal = np.zeros((4, 273), dtype=np.float32)
        variant = next(item for item in VARIANTS if item.name == "temporal_all")
        self.assertEqual(temporal_matrix(temporal, variant).shape, (4, 273))


if __name__ == "__main__":
    unittest.main()
