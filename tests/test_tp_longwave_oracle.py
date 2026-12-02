from __future__ import annotations

import unittest

import numpy as np

from viat.tp_longwave_oracle import psd_oracle_metrics, roi_slices


class TpLongwaveOracleTest(unittest.TestCase):
    def test_psd_oracle_detects_known_frequency(self):
        dt = 0.5
        time = np.arange(240) * dt
        signal = np.sin(2.0 * np.pi * 0.125 * time)
        metrics = psd_oracle_metrics(signal, dt, 0.125)
        self.assertGreater(metrics["true_frequency_percentile"], 0.90)
        self.assertGreater(metrics["local_log_contrast"], 0.0)

    def test_roi_slices_are_nine_nonoverlapping_fixed_regions(self):
        slices = roi_slices()
        self.assertEqual(len(slices), 9)
        self.assertEqual(len({(item[0].start, item[1].start) for item in slices}), 9)

    def test_out_of_band_frequency_is_rejected(self):
        with self.assertRaises(ValueError):
            psd_oracle_metrics(
                np.ones(240), 0.5, 0.01)


if __name__ == "__main__":
    unittest.main()
