from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from viat.tp_imu_chain import (
    _native_tilt_from_accel,
    frequency_integrate_acceleration,
    load_run_imu,
    rotation_matrix,
)


class TpImuChainTest(unittest.TestCase):
    def test_level_rotation_is_identity(self):
        self.assertTrue(np.allclose(
            rotation_matrix(0.0, 0.0, 0.0),
            np.eye(3),
        ))

    def test_frequency_integration_recovers_sine_heave(self):
        dt = 0.5
        time = np.arange(60) * dt
        amplitude = 0.25
        frequency = 0.20
        heave = amplitude * np.sin(2.0 * np.pi * frequency * time)
        acceleration = -(2.0 * np.pi * frequency) ** 2 * heave
        estimated = frequency_integrate_acceleration(acceleration, dt)
        self.assertGreater(
            np.corrcoef(heave, estimated)[0, 1], 0.95)
        self.assertAlmostEqual(
            estimated.std() / heave.std(), 1.0, delta=0.05)

    def test_rotation_90_degree_yaw_maps_forward_to_right(self):
        matrix = rotation_matrix(0.0, 0.0, np.pi / 2.0)
        self.assertTrue(np.allclose(
            matrix @ np.asarray([0.0, 0.0, 1.0]),
            np.asarray([1.0, 0.0, 0.0]),
            atol=1e-12,
        ))

    def test_native_tilt_uses_unity_pitch_and_roll_signs(self):
        roll = 0.10
        pitch = 0.05
        specific_force = (
            rotation_matrix(roll, pitch, 0.3).T
            @ np.asarray([0.0, 9.81, 0.0])
        )
        estimated_roll, estimated_pitch = _native_tilt_from_accel(
            specific_force)
        self.assertAlmostEqual(estimated_roll, roll, places=12)
        self.assertAlmostEqual(estimated_pitch, pitch, places=12)

    def test_load_run_imu_prefers_high_rate_native_file(self):
        poses = [
            {
                "t_s": 0.2 + 0.2 * index,
                "boat_pose": {
                    "roll_rad": 0.0,
                    "pitch_rad": 0.0,
                    "yaw_rad": 0.0,
                    "surge_m": 0.0,
                    "heave_m": 0.0,
                    "sway_m": 0.0,
                },
            }
            for index in range(5)
        ]
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            (run / "metadata").mkdir()
            samples = []
            for index in range(51):
                samples.append({
                    "t": 0.02 * index,
                    "ax": 0.0,
                    "ay": 9.81,
                    "az": 0.0,
                    "gx": 0.0,
                    "gy": 0.0,
                    "gz": 0.0,
                    "acceleration_valid": index > 0,
                })
            (run / "metadata" / "imu.json").write_text(
                json.dumps({
                    "frame": "BoatProbes",
                    "sample_rate_hz": 50.0,
                    "count": len(samples),
                    "samples": samples,
                }),
                encoding="utf-8",
            )
            simulation, source = load_run_imu(
                poses, realistic=True, seed=0, run_dir=run)
            self.assertEqual(source, "metadata/imu.json")
            self.assertEqual(
                simulation["vertical_acceleration"].shape, (5,))
            self.assertTrue(np.allclose(
                simulation["vertical_acceleration"], 0.0, atol=1e-9))
            _, pose_source = load_run_imu(
                poses,
                realistic=True,
                seed=0,
                run_dir=run,
                imu_mode="pose",
            )
            self.assertEqual(pose_source, "pose-derived")

    def test_load_run_imu_averages_high_rate_samples_before_two_hz(self):
        poses = [
            {
                "t_s": 0.5 + 0.5 * index,
                "boat_pose": {"roll_rad": 0.0, "pitch_rad": 0.0},
            }
            for index in range(4)
        ]
        with tempfile.TemporaryDirectory() as temporary:
            run = Path(temporary)
            (run / "metadata").mkdir()
            samples = []
            for index in range(106):
                alternating = 0.5 if index % 2 else -0.5
                samples.append({
                    "t": 0.02 * index,
                    "ax": 0.0,
                    "ay": 9.81 + alternating,
                    "az": 0.0,
                    "gx": 0.0,
                    "gy": 0.0,
                    "gz": 0.0,
                    "acceleration_valid": index > 0,
                })
            (run / "metadata" / "imu.json").write_text(
                json.dumps({
                    "frame": "BoatProbes",
                    "sample_rate_hz": 50.0,
                    "count": len(samples),
                    "samples": samples,
                }),
                encoding="utf-8",
            )
            simulation, source = load_run_imu(
                poses, realistic=True, seed=0, run_dir=run)
            self.assertEqual(source, "metadata/imu.json")
            self.assertLess(
                float(np.max(np.abs(
                    simulation["vertical_acceleration"]))),
                0.03,
            )

    def test_load_run_imu_falls_back_without_high_rate_file(self):
        poses = [
            {
                "t_s": 0.5 * index,
                "boat_pose": {
                    "roll_rad": 0.0,
                    "pitch_rad": 0.0,
                    "yaw_rad": 0.0,
                    "surge_m": 0.0,
                    "heave_m": 0.0,
                    "sway_m": 0.0,
                },
            }
            for index in range(10)
        ]
        with tempfile.TemporaryDirectory() as temporary:
            _, source = load_run_imu(
                poses, realistic=False, seed=0, run_dir=Path(temporary))
            self.assertEqual(source, "pose-derived")


if __name__ == "__main__":
    unittest.main()
