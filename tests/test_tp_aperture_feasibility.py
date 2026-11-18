from __future__ import annotations

import unittest

import numpy as np

from viat.tp_aperture_feasibility import anchor_coordinates, world_aperture


class TpApertureFeasibilityTest(unittest.TestCase):
    def test_world_aperture_uses_union_bounds(self):
        points = np.asarray([
            [-1.0, 0.0], [1.0, 0.0], [1.0, 2.0], [-1.0, 2.0],
            [3.0, 0.0], [5.0, 0.0], [5.0, 2.0], [3.0, 2.0],
        ])
        lateral, forward, span, area, aperture = world_aperture(points)
        self.assertAlmostEqual(lateral, 6.0)
        self.assertAlmostEqual(forward, 2.0)
        self.assertAlmostEqual(span, np.hypot(6.0, 2.0))
        self.assertAlmostEqual(area, 12.0)
        self.assertAlmostEqual(aperture, np.sqrt(12.0))

    def test_anchor_rotation_maps_world_axes(self):
        camera = np.eye(4)
        camera[0, 3] = 10.0
        quad = np.asarray([[12.0, 5.0], [14.0, 5.0]])
        local = anchor_coordinates([quad], 0, camera)[0]
        np.testing.assert_allclose(local, [[2.0, 5.0], [4.0, 5.0]])


if __name__ == "__main__":
    unittest.main()
