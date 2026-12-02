from __future__ import annotations

import unittest

from viat.tp_observation_geometry import _decision


class TpObservationGeometryTest(unittest.TestCase):
    def test_geometry_limited(self):
        rows = [
            {
                "tp_s": "8.0",
                "wavelength_m": "100.0",
                "single_aperture_m": "15.0",
                "single_aperture_over_half_wavelength": "0.30",
                "half_wavelength_reached": False,
                "cycles_in_30s": "3.75",
            }
        ]
        self.assertEqual(_decision(rows), "GEOMETRY_LIMITED")

    def test_insufficient_long_data(self):
        self.assertEqual(_decision([]), "GEOMETRY_INSUFFICIENT_DATA")


if __name__ == "__main__":
    unittest.main()
