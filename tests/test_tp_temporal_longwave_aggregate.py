from __future__ import annotations

import unittest

import numpy as np

from viat.tp_temporal_longwave_aggregate import (
    LONGWAVE_AGGREGATE_DIM,
    aggregate_longwave_features,
)


class TpTemporalLongwaveAggregateTest(unittest.TestCase):
    def test_aggregate_shape_and_names(self):
        X = np.zeros((5, 310), dtype=np.float32)
        X[:, 0:39] = 6.0
        X[:, 39:78] = 5.0
        bands = X[:, 117:273].reshape(5, 39, 4)
        bands[:, :, 0] = 0.1
        bands[:, :, 1] = 0.2
        bands[:, :, 2] = 0.3
        bands[:, :, 3] = 0.4
        features, names = aggregate_longwave_features(X)
        self.assertEqual(features.shape, (5, LONGWAVE_AGGREGATE_DIM))
        self.assertEqual(len(names), LONGWAVE_AGGREGATE_DIM)
        self.assertTrue(np.isfinite(features).all())

    def test_aggregate_rejects_short_visual_matrix(self):
        with self.assertRaises(ValueError):
            aggregate_longwave_features(np.zeros((5, 100)))


if __name__ == "__main__":
    unittest.main()
