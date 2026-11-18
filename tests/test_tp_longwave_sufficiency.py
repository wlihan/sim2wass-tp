from __future__ import annotations

import unittest

from viat.tp_longwave_sufficiency import _decision


class TpLongwaveSufficiencyTest(unittest.TestCase):
    def _rows(self):
        return [
            {
                "source": "development",
                "tp_truth": 8.0 + index * 0.1,
                "aperture_m": 16.0,
                "wavelength_m": 100.0,
                "cycles_in_30s": 3.7,
            }
            for index in range(10)
        ]

    def _correlations(self, feature_rho=0.1, motion_rho=0.1):
        rows = []
        for feature in (
            "roll_std_rad",
            "pitch_std_rad",
            "heave_std_m",
            "horizontal_speed_mean_mps",
        ):
            rows.append({
                "subset": "all_long",
                "feature": feature,
                "spearman_abs_error": motion_rho,
                "bootstrap_ci_low": -0.2,
                "bootstrap_ci_high": 0.4,
            })
        rows.append({
            "subset": "all_long",
            "feature": "matched_feature_distance",
            "spearman_abs_error": feature_rho,
            "bootstrap_ci_low": 0.2 if feature_rho >= 0.5 else -0.2,
            "bootstrap_ci_high": 0.7,
        })
        return rows

    def test_spatial_rule_when_all_long_groups_sub_half_wavelength(self):
        verdict, diagnostics = _decision(
            self._rows(), self._correlations())
        self.assertEqual(verdict, "SPATIAL_OBSERVABILITY")
        self.assertEqual(
            diagnostics["aperture_below_half_wavelength_fraction"], 1.0)

    def test_feature_and_spatial_rules_produce_mixed(self):
        verdict, _ = _decision(
            self._rows(), self._correlations(feature_rho=0.7))
        self.assertEqual(verdict, "MIXED")

    def test_missing_correlation_is_inconclusive(self):
        rows = self._rows()
        for row in rows:
            row["aperture_m"] = float("nan")
        verdict, _ = _decision(rows, self._correlations())
        self.assertEqual(verdict, "INCONCLUSIVE")


if __name__ == "__main__":
    unittest.main()
