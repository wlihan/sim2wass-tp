from __future__ import annotations

import unittest

from viat.tp_geometry_sweep import _decision


class TpGeometrySweepTest(unittest.TestCase):
    def test_candidate_reaches_half_wavelength(self):
        rows = [{"half_wavelength_reached": True}]
        self.assertEqual(
            _decision(rows), "CANDIDATE_REACHES_HALF_WAVELENGTH")

    def test_no_candidate(self):
        rows = [{"half_wavelength_reached": False}]
        self.assertEqual(
            _decision(rows), "NO_CANDIDATE_REACHES_HALF_WAVELENGTH")


if __name__ == "__main__":
    unittest.main()
