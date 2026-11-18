from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from viat.data_audit import _row_from_directory, main as audit_main
from viat.group_learning_curve import (
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    _stratified_holdout,
    _stratified_sample,
    _tp_balance_weights,
    _apply_variance_calibration,
    _fit_band_mixture,
    _predict_model,
    _variance_calibration,
)
from viat.grouping import infer_group_id, stable_group_id


class GroupingTest(unittest.TestCase):
    def test_direction_is_part_of_wave_identity_but_speed_is_not(self):
        base = {
            "SIM2WASS_TP": 8,
            "SIM2WASS_WIND_SPEED": 150,
            "SIM2WASS_WIND_DIR": 0,
            "SIM2WASS_SEED": 11,
            "SIM2WASS_SPEED": 0.5,
        }
        same_wave = dict(base, SIM2WASS_SPEED=6)
        other_direction = dict(base, SIM2WASS_WIND_DIR=60)
        self.assertEqual(
            stable_group_id(base, "a"), stable_group_id(same_wave, "b"))
        self.assertNotEqual(
            stable_group_id(base, "a"), stable_group_id(other_direction, "c"))

    def test_missing_wave_keys_do_not_create_false_group(self):
        self.assertEqual(
            stable_group_id({"SIM2WASS_WIND_DIR": 0, "SIM2WASS_SPEED": 0.5}, "calib"),
            "",
        )

    def test_legacy_wave_name_is_grouped_without_speed(self):
        labels = {"source": "reference sea state tier1_tp6_w2.8_d0_20261019_145107"}
        group = infer_group_id(
            {}, labels, "tier1_speed6_20261019_145107")
        self.assertEqual(group, "ref:tier1_tp6_w2.8_d0_20261019_145107")


class DirectoryAuditTest(unittest.TestCase):
    def _args(self):
        return argparse.Namespace(
            relabel="missing",
            write_labels=False,
            label_tolerance=0.25,
            min_cycles=3.0,
            hash_files=False,
        )

    def test_valid_existing_label_remains_usable_without_buoy_recompute(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "tier1_tp6_w2.8_d0_20261019_145107"
            (run / "input" / "cam0").mkdir(parents=True)
            (run / "input" / "cam0" / "0000.png").write_bytes(b"not-decoded-here")
            (run / "truth").mkdir()
            (run / "manifest.json").write_text(
                json.dumps({"frame_count": 1, "dt_s": 0.5}), encoding="utf-8")
            (run / "params.json").write_text(
                json.dumps({
                    "SIM2WASS_TP": 6,
                    "SIM2WASS_SPEED": 0.5,
                    "SIM2WASS_WIND_DIR": 0,
                }),
                encoding="utf-8",
            )
            (run / "truth" / "labels.json").write_text(
                json.dumps({"tp_s": 6.1, "hs_m": 1.2}), encoding="utf-8")
            row, _ = _row_from_directory(run, self._args())
            self.assertEqual(row["status"], "usable")
            self.assertIn("missing_buoy_truth", row["warnings"])
            self.assertTrue(row["group_id"].startswith("wave_"))

    def test_registry_audit_keeps_unresolved_groups_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            registry = {
                "runs": [
                    {
                        "name": "calib_tp6",
                        "path": str(root / "missing" / "calib_tp6"),
                        "group_id": "",
                        "tp_s": None,
                        "hs_m": None,
                        "wave_dir_deg": 0,
                        "speed_mps": 0.5,
                        "dt_s": 0.5,
                        "frames_cam0": 10,
                        "manifest_sha256": "x",
                        "labels_sha256": "",
                        "buoy_sha256": "",
                        "grid_sha256": "",
                    }
                ]
            }
            registry_path = root / "registry.json"
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            output = root / "audit.json"
            code = audit_main([
                "--registry-json", str(registry_path),
                "--relabel", "none",
                "--output-json", str(output),
                "--output-csv", str(root / "runs.csv"),
                "--groups-csv", str(root / "groups.csv"),
                "--report", str(root / "audit.md"),
            ])
            self.assertEqual(code, 0)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(payload["resolved_group_count"], 0)
            self.assertEqual(payload["runs"][0]["errors"], "group_unresolved;invalid_tp;invalid_hs")

    def test_reference_linked_speed_run_is_not_relabelled_from_its_own_buoy(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "tp_pilot_tp4_d0_u6_20261102_151136"
            (run / "input" / "cam0").mkdir(parents=True)
            (run / "input" / "cam0" / "0000.png").write_bytes(b"x")
            (run / "truth").mkdir()
            (run / "manifest.json").write_text(
                json.dumps({"frame_count": 1, "dt_s": 0.5}), encoding="utf-8")
            (run / "params.json").write_text(
                json.dumps({
                    "SIM2WASS_SPEED": 6,
                    "SIM2WASS_WIND_DIR": 0,
                    "SIM2WASS_GROUP_ID": "reference-group",
                }),
                encoding="utf-8",
            )
            (run / "truth" / "labels.json").write_text(
                json.dumps({
                    "tp_s": 4.98,
                    "hs_m": 1.5,
                    "source": "reference sea state tp_pilot_tp4_d0_u0.5",
                    "sea_state_group_id": "reference-group",
                }),
                encoding="utf-8",
            )
            # Invalid buoy content proves that the linked speed observation is
            # not relabelled from its encounter-frequency record.
            (run / "truth" / "buoy.json").write_text("{}", encoding="utf-8")
            args = self._args()
            args.relabel = "all"
            row, _ = _row_from_directory(run, args)
            self.assertEqual(row["status"], "usable")
            self.assertEqual(row["group_id"], "reference-group")
            self.assertFalse(row["label_reestimated"])


class LearningCurveHelpersTest(unittest.TestCase):
    def test_group_metric_and_ridge(self):
        X = np.array([[0.0], [1.0], [2.0], [3.0]])
        truth = np.array([4.0, 4.0, 8.0, 8.0])
        run_group = np.array(["a", "a", "b", "b"])
        group_rows = {
            "a": np.array([0, 1]),
            "b": np.array([2, 3]),
        }
        model = _ridge_fit(X, truth, 0.0)
        pred = _ridge_predict(X, model)
        result = _group_metric(["a", "b"], group_rows, truth, pred)
        self.assertEqual(result["n"], 2)
        self.assertTrue(np.isfinite(result["mae"]))
        self.assertGreaterEqual(result["mae"], 0.0)

    def test_sampling_keeps_holdout_outside_training(self):
        groups = {f"g{i}": float(i) for i in range(10)}
        hs = {group: float(i % 3) for i, group in enumerate(groups)}
        holdout = _stratified_holdout(groups, 0.2, 7, secondary=hs)
        sample = _stratified_sample(groups, 5, 11, set(holdout))
        self.assertEqual(len(holdout), 2)
        self.assertEqual(len(sample), 5)
        self.assertFalse(set(holdout) & set(sample))

    def test_tp_balance_weights_equalize_sparse_bins(self):
        group_rows = {
            "short": np.array([0]),
            "mid1": np.array([1]),
            "mid2": np.array([2]),
            "long": np.array([3]),
        }
        group_tp = {"short": 4.0, "mid1": 6.0, "mid2": 6.5, "long": 9.0}
        weights = _tp_balance_weights(
            list(group_rows), group_rows, group_tp, n_rows=4)
        self.assertGreater(weights[0], weights[1])
        self.assertGreater(weights[3], weights[1])
        self.assertAlmostEqual(float(weights.mean()), 1.0)

    def test_variance_calibration_expands_compressed_predictions(self):
        group_rows = {
            "a": np.array([0, 1]),
            "b": np.array([2, 3]),
            "c": np.array([4, 5]),
            "d": np.array([6, 7]),
            "e": np.array([8, 9]),
        }
        truth = np.repeat([3.0, 4.0, 6.0, 8.0, 9.0], 2)
        # One compact feature carries the rank order but has compressed range.
        X = (truth - 6.0)[:, None] * 0.25
        params = _variance_calibration(
            list(group_rows), group_rows, truth, X, lam=0.1)
        self.assertGreater(params[2], 1.0)
        calibrated = _apply_variance_calibration(
            np.asarray([3.75, 6.75]), params)
        self.assertLess(calibrated[0], calibrated[1])

    def test_band_mixture_predicts_without_group_leakage(self):
        groups = {
            f"g{i}": np.asarray([2 * i, 2 * i + 1]) for i in range(9)
        }
        truth = np.repeat([3.5, 4.5, 5.5, 6.5, 7.5, 8.5, 9.0, 3.0, 8.0], 2)
        X = np.column_stack([truth, truth ** 2])
        model = _fit_band_mixture(
            list(groups), groups, truth, X, lam=0.1)
        pred = _predict_model(np.asarray([[6.0, 36.0], [8.0, 64.0]]), model)
        self.assertTrue(np.isfinite(pred).all())
        self.assertLess(pred[0], pred[1])


if __name__ == "__main__":
    unittest.main()
