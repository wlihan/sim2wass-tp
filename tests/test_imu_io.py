from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from viat.imu_io import audit_native_imu, load_native_imu, native_imu_available


class ImuIoTest(unittest.TestCase):
    @staticmethod
    def _quaternion_y(angle: float) -> list[float]:
        return [0.0, math.sin(angle / 2.0), 0.0, math.cos(angle / 2.0)]

    def _poses(self, with_quaternion: bool = True) -> list[dict]:
        poses = []
        for index in range(10):
            time_s = index * 0.5
            row = {
                "t_s": time_s,
                "boat_pose": {
                    "roll_rad": 0.0,
                    "pitch_rad": 0.0,
                    "yaw_rad": 0.1 * index,
                    "surge_m": 0.5 * index,
                    "sway_m": 0.0,
                    "heave_m": 0.1 * index,
                },
                "imu_body": {
                    "accelerometer_mps2": [0.1, 9.81, -0.2],
                    "gyroscope_radps": [0.01, 0.02, 0.03],
                },
            }
            if with_quaternion:
                row["boat_pose"]["quaternion_xyzw"] = (
                    self._quaternion_y(0.1 * index))
            poses.append(row)
        return poses

    def _write_run(
        self,
        root: Path,
        *,
        high_rate: bool,
        with_quaternion: bool = True,
    ) -> None:
        (root / "metadata").mkdir(parents=True)
        poses = self._poses(with_quaternion)
        (root / "metadata" / "poses.json").write_text(
            json.dumps(poses), encoding="utf-8")
        manifest = {
            "dt_s": 0.5,
            "imu_sample_rate_hz": 50.0,
            "imu_frame": "BoatProbes local axes",
        }
        (root / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8")
        if not high_rate:
            return
        samples = []
        for index in range(241):
            time_s = index * 0.02
            samples.append({
                "t": time_s,
                "ax": 0.0,
                "ay": 9.81,
                "az": 0.0,
                "gx": 0.0,
                "gy": 0.2,
                "gz": 0.0,
                "acceleration_valid": index > 0,
            })
        payload = {
            "frame": "BoatProbes",
            "sample_rate_hz": 50.0,
            "count": len(samples),
            "samples": samples,
        }
        (root / "metadata" / "imu.json").write_text(
            json.dumps(payload), encoding="utf-8")

    def test_prefers_high_rate_imu(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            self._write_run(run, high_rate=True)
            values = load_native_imu(run)
            self.assertIsNotNone(values)
            self.assertTrue(values["high_rate"])
            self.assertEqual(values["source"], "metadata/imu.json")
            self.assertEqual(values["accelerometer_mps2"].shape, (241, 3))
            self.assertEqual(values["gyroscope_radps"].shape, (241, 3))

    def test_falls_back_to_synchronized_frame_imu(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            self._write_run(run, high_rate=False)
            values = load_native_imu(run)
            self.assertIsNotNone(values)
            self.assertFalse(values["high_rate"])
            self.assertEqual(values["source"], "poses.json:imu_body")
            self.assertEqual(values["accelerometer_mps2"].shape, (10, 3))
            self.assertFalse(values["acceleration_valid"][0])
            self.assertTrue(values["acceleration_valid"][1:].all())
            self.assertTrue(native_imu_available(run))

    def test_legacy_pose_without_imu_returns_none(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            self._write_run(run, high_rate=False)
            poses = self._poses()
            for row in poses:
                row.pop("imu_body")
            (run / "metadata" / "poses.json").write_text(
                json.dumps(poses), encoding="utf-8")
            self.assertIsNone(load_native_imu(run))
            self.assertFalse(native_imu_available(run))

    def test_reads_utf8_bom_imu_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            self._write_run(run, high_rate=True)
            path = run / "metadata" / "imu.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            path.write_text(
                json.dumps(payload), encoding="utf-8-sig")
            values = load_native_imu(run)
            self.assertIsNotNone(values)
            self.assertEqual(values["source"], "metadata/imu.json")

    def test_high_rate_audit_integrates_gyro_against_pose(self):
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            self._write_run(run, high_rate=True)
            audit = audit_native_imu(run)
            self.assertEqual(audit["verdict"], "NATIVE_IMU_PASS")
            self.assertEqual(audit["sample_count"], 241)
            self.assertAlmostEqual(audit["sample_rate_hz"], 50.0)
            self.assertAlmostEqual(
                audit["accelerometer_norm_median_mps2"], 9.81)
            self.assertLess(
                audit["orientation_angle_error_median_deg"], 1.0e-6)
            self.assertTrue(all(audit["checks"].values()))


if __name__ == "__main__":
    unittest.main()
