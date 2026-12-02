"""Read and audit simulator-native body-frame IMU samples."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np


MIN_HIGH_RATE_HZ = 20.0
MAX_RATE_RELATIVE_ERROR = 0.05
MAX_GRAVITY_NORM_ERROR_MPS2 = 1.0
MAX_MEDIAN_ORIENTATION_ERROR_DEG = 2.0
MAX_P95_ORIENTATION_ERROR_DEG = 5.0


def _read_json(path: Path):
    # Unity's Encoding.UTF8 historically emitted a BOM. Accept it for existing
    # runs while all new exports are UTF-8 without BOM.
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _frame_imu(poses: list[dict]) -> dict | None:
    if not poses or not all(
        isinstance(row.get("imu_body"), dict)
        and len(row["imu_body"].get("accelerometer_mps2", [])) == 3
        and len(row["imu_body"].get("gyroscope_radps", [])) == 3
        for row in poses
    ):
        return None
    # The first synchronized sample has no previous velocity and its acceleration
    # is therefore a zero placeholder. Gyroscope and pose remain valid.
    acceleration_valid = np.ones(len(poses), dtype=bool)
    if len(poses):
        acceleration_valid[0] = False
    return {
        "native": True,
        "high_rate": False,
        "source": "poses.json:imu_body",
        "time_s": np.asarray(
            [float(row["t_s"]) for row in poses], dtype=np.float64),
        "accelerometer_mps2": np.asarray([
            row["imu_body"]["accelerometer_mps2"] for row in poses
        ], dtype=np.float64),
        "gyroscope_radps": np.asarray([
            row["imu_body"]["gyroscope_radps"] for row in poses
        ], dtype=np.float64),
        "acceleration_valid": acceleration_valid,
        "declared_sample_rate_hz": float("nan"),
        "frame": "",
    }


def load_native_imu(run_dir: str | Path) -> dict | None:
    """Prefer metadata/imu.json, with poses.json frame IMU as a legacy fallback."""

    root = Path(run_dir)
    imu_path = root / "metadata" / "imu.json"
    if imu_path.exists():
        payload = _read_json(imu_path)
        samples = payload.get("samples")
        if not isinstance(samples, list) or not samples:
            raise ValueError("metadata/imu.json has no samples")
        required = ("t", "ax", "ay", "az", "gx", "gy", "gz")
        if not all(all(key in sample for key in required) for sample in samples):
            raise ValueError("metadata/imu.json is missing IMU sample fields")
        return {
            "native": True,
            "high_rate": True,
            "source": "metadata/imu.json",
            "time_s": np.asarray(
                [float(sample["t"]) for sample in samples], dtype=np.float64),
            "accelerometer_mps2": np.asarray([
                [sample["ax"], sample["ay"], sample["az"]]
                for sample in samples
            ], dtype=np.float64),
            "gyroscope_radps": np.asarray([
                [sample["gx"], sample["gy"], sample["gz"]]
                for sample in samples
            ], dtype=np.float64),
            "acceleration_valid": np.asarray([
                bool(sample.get("acceleration_valid", True))
                for sample in samples
            ], dtype=bool),
            "declared_sample_rate_hz": float(
                payload.get("sample_rate_hz", float("nan"))),
            "frame": str(payload.get("frame", "")),
        }

    poses_path = root / "metadata" / "poses.json"
    if not poses_path.exists():
        return None
    return _frame_imu(_read_json(poses_path))


def native_imu_available(run_dir: str | Path) -> bool:
    return load_native_imu(run_dir) is not None


def _valid_pose_quaternions(poses: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    times = []
    quaternions = []
    for index, row in enumerate(poses):
        values = row.get("boat_pose", {}).get("quaternion_xyzw")
        if not isinstance(values, list) or len(values) != 4:
            raise ValueError(
                f"poses.json frame {index} has no quaternion_xyzw")
        quaternion = np.asarray(values, dtype=np.float64)
        if not np.isfinite(quaternion).all():
            raise ValueError(
                f"poses.json frame {index} has a non-finite quaternion")
        norm = float(np.linalg.norm(quaternion))
        if norm <= 1.0e-12:
            raise ValueError(
                f"poses.json frame {index} has a zero quaternion")
        times.append(float(row["t_s"]))
        quaternions.append(quaternion / norm)
    return (
        np.asarray(times, dtype=np.float64),
        np.asarray(quaternions, dtype=np.float64),
    )


def _quaternion_multiply(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    lx, ly, lz, lw = left
    rx, ry, rz, rw = right
    return np.asarray([
        lw * rx + lx * rw + ly * rz - lz * ry,
        lw * ry - lx * rz + ly * rw + lz * rx,
        lw * rz + lx * ry - ly * rx + lz * rw,
        lw * rw - lx * rx - ly * ry - lz * rz,
    ], dtype=np.float64)


def _quaternion_from_rotation_vector(vector: np.ndarray) -> np.ndarray:
    angle = float(np.linalg.norm(vector))
    if angle <= 1.0e-12:
        return np.asarray([0.0, 0.0, 0.0, 1.0], dtype=np.float64)
    axis = vector / angle
    return np.concatenate([
        axis * math.sin(angle / 2.0),
        [math.cos(angle / 2.0)],
    ])


def _quaternion_angle_deg(left: np.ndarray, right: np.ndarray) -> float:
    left = left / np.linalg.norm(left)
    right = right / np.linalg.norm(right)
    cosine = min(1.0, abs(float(np.dot(left, right))))
    return math.degrees(2.0 * math.acos(cosine))


def _integrate_gyro_between_poses(
    pose_times: np.ndarray,
    pose_quaternions: np.ndarray,
    imu_times: np.ndarray,
    gyro: np.ndarray,
) -> tuple[list[float], float]:
    errors = []
    longest_step = 0.0
    for index in range(len(pose_times) - 1):
        start = float(pose_times[index])
        end = float(pose_times[index + 1])
        if end <= start:
            continue
        predicted = pose_quaternions[index].copy()
        cursor = start

        sample_indices = np.nonzero(
            (imu_times > start + 1.0e-9)
            & (imu_times <= end + 1.0e-9)
        )[0]
        for sample_index in sample_indices:
            target = float(imu_times[sample_index])
            if target <= cursor + 1.0e-9:
                continue
            rate_index = int(np.searchsorted(
                imu_times, cursor, side="right") - 1)
            rate_index = max(rate_index, 0)
            dt = target - cursor
            longest_step = max(longest_step, dt)
            delta = _quaternion_from_rotation_vector(
                gyro[rate_index] * dt)
            predicted = _quaternion_multiply(predicted, delta)
            cursor = target

        if end > cursor + 1.0e-9:
            rate_index = int(np.searchsorted(
                imu_times, cursor, side="right") - 1)
            rate_index = max(rate_index, 0)
            dt = end - cursor
            longest_step = max(longest_step, dt)
            delta = _quaternion_from_rotation_vector(
                gyro[rate_index] * dt)
            predicted = _quaternion_multiply(predicted, delta)

        errors.append(
            _quaternion_angle_deg(
                predicted, pose_quaternions[index + 1]))
    return errors, longest_step


def audit_native_imu(
    run_dir: str | Path,
    expected_dt_s: float | None = None,
) -> dict:
    root = Path(run_dir)
    run_manifest = _read_json(root / "manifest.json")
    poses = _read_json(root / "metadata" / "poses.json")
    values = load_native_imu(root)
    if values is None:
        raise ValueError("run does not contain native IMU samples")

    accel = np.asarray(values["accelerometer_mps2"], dtype=np.float64)
    gyro = np.asarray(values["gyroscope_radps"], dtype=np.float64)
    time_s = np.asarray(values["time_s"], dtype=np.float64)
    acceleration_valid = np.asarray(
        values["acceleration_valid"], dtype=bool)
    if len(accel) != len(time_s) or len(gyro) != len(time_s):
        raise ValueError("native IMU sample count mismatch")
    if not (
        np.isfinite(accel).all()
        and np.isfinite(gyro).all()
        and np.isfinite(time_s).all()
    ):
        raise ValueError("native IMU contains non-finite values")
    if len(time_s) < 2:
        raise ValueError("native IMU needs at least two samples")
    dt = np.diff(time_s)
    monotonic_time = bool(np.all(dt > 0.0))
    if not monotonic_time:
        raise ValueError("native IMU timestamps are not strictly increasing")

    declared_rate = float(values["declared_sample_rate_hz"])
    manifest_rate = float(run_manifest.get("imu_sample_rate_hz", 0.0))
    if expected_dt_s is None:
        if declared_rate > 0.0:
            expected_dt_s = 1.0 / declared_rate
        elif manifest_rate > 0.0:
            expected_dt_s = 1.0 / manifest_rate
        else:
            expected_dt_s = float(run_manifest.get("dt_s", 0.5))
    expected_dt_s = float(expected_dt_s)
    if expected_dt_s <= 0.0:
        raise ValueError("expected_dt_s must be positive")

    median_dt = float(np.median(dt))
    sample_rate_hz = 1.0 / median_dt
    expected_rate_hz = 1.0 / expected_dt_s
    rate_relative_error = abs(
        sample_rate_hz - expected_rate_hz) / expected_rate_hz
    valid_accel = accel[acceleration_valid]
    if len(valid_accel) == 0:
        raise ValueError("native IMU has no valid accelerometer samples")
    accel_norm_median = float(np.median(
        np.linalg.norm(valid_accel, axis=1)))

    pose_times, pose_quaternions = _valid_pose_quaternions(poses)
    orientation_errors, integration_longest_step = (
        _integrate_gyro_between_poses(
            pose_times, pose_quaternions, time_s, gyro))
    orientation_median = (
        float(np.median(orientation_errors))
        if orientation_errors else None
    )
    orientation_p95 = (
        float(np.percentile(orientation_errors, 95))
        if orientation_errors else None
    )
    orientation_max = (
        float(np.max(orientation_errors))
        if orientation_errors else None
    )

    manifest_frame = str(run_manifest.get("imu_frame", ""))
    imu_frame = str(values["frame"])
    frame_contract = bool(
        imu_frame
        and manifest_frame.startswith(imu_frame + " "))
    checks = {
        "high_rate_source": bool(values["high_rate"]),
        "sample_rate_at_least_20_hz": (
            sample_rate_hz >= MIN_HIGH_RATE_HZ),
        "sample_rate_matches_metadata": (
            rate_relative_error <= MAX_RATE_RELATIVE_ERROR),
        "finite_and_monotonic": True,
        "gravity_norm_median": (
            abs(accel_norm_median - 9.81)
            <= MAX_GRAVITY_NORM_ERROR_MPS2),
        "frame_contract": frame_contract,
        "orientation_median": (
            orientation_median is not None
            and orientation_median
            <= MAX_MEDIAN_ORIENTATION_ERROR_DEG),
        "orientation_p95": (
            orientation_p95 is not None
            and orientation_p95 <= MAX_P95_ORIENTATION_ERROR_DEG),
    }
    return {
        "run": root.name,
        "verdict": (
            "NATIVE_IMU_PASS"
            if all(checks.values())
            else "NATIVE_IMU_FAIL"
        ),
        "checks": checks,
        "source": values["source"],
        "high_rate": bool(values["high_rate"]),
        "sample_count": int(len(time_s)),
        "frame_count": int(len(poses)),
        "acceleration_valid_count": int(acceleration_valid.sum()),
        "median_dt_s": median_dt,
        "min_dt_s": float(np.min(dt)),
        "max_dt_s": float(np.max(dt)),
        "sample_rate_hz": sample_rate_hz,
        "declared_sample_rate_hz": declared_rate,
        "manifest_sample_rate_hz": manifest_rate,
        "expected_sample_rate_hz": expected_rate_hz,
        "rate_relative_error": rate_relative_error,
        "accelerometer_norm_median_mps2": accel_norm_median,
        "gyroscope_norm_median_radps": float(np.median(
            np.linalg.norm(gyro, axis=1))),
        "pose_quaternion_count": int(len(pose_quaternions)),
        "orientation_pose_pairs": int(len(orientation_errors)),
        "orientation_integration_longest_step_s": (
            integration_longest_step),
        "orientation_angle_error_median_deg": orientation_median,
        "orientation_angle_error_p95_deg": orientation_p95,
        "orientation_angle_error_max_deg": orientation_max,
        "imu_frame": imu_frame,
        "manifest_imu_frame": manifest_frame,
    }


def _optional_number(value: float | None, digits: int = 4) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _report(audit: dict) -> str:
    checks = audit["checks"]
    check_lines = [
        f"- `{name}`: {'PASS' if passed else 'FAIL'}"
        for name, passed in checks.items()
    ]
    return "\n".join([
        "# Native IMU Smoke Audit",
        "",
        f"- verdict: `{audit['verdict']}`",
        f"- source: `{audit['source']}`",
        f"- samples: `{audit['sample_count']}` "
        f"({audit['acceleration_valid_count']} with valid acceleration)",
        f"- synchronized pose frames: `{audit['frame_count']}`",
        f"- sample rate: `{audit['sample_rate_hz']:.3f} Hz` "
        f"(median dt `{audit['median_dt_s']:.6f} s`)",
        f"- dt range: `{audit['min_dt_s']:.6f}`–"
        f"`{audit['max_dt_s']:.6f} s`",
        f"- accelerometer norm median: "
        f"`{audit['accelerometer_norm_median_mps2']:.4f} m/s²`",
        f"- gyroscope norm median: "
        f"`{audit['gyroscope_norm_median_radps']:.4f} rad/s`",
        f"- integrated-gyro vs pose angle error (median / p95 / max): "
        f"`{_optional_number(audit['orientation_angle_error_median_deg'])} / "
        f"{_optional_number(audit['orientation_angle_error_p95_deg'])} / "
        f"{_optional_number(audit['orientation_angle_error_max_deg'])} deg`",
        "",
        "## Checks",
        "",
        *check_lines,
        "",
        "The orientation check initializes every synchronized pose interval "
        "from `poses.json`, integrates the high-rate body-frame gyroscope, and "
        "compares the result with the next pose quaternion. This isolated test "
        "does not hide accumulated drift inside the model.",
        "",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument(
        "--output-json",
        type=Path,
        default=Path("reports/imu_native_smoke_audit.json"),
    )
    parser.add_argument(
        "--output-report",
        type=Path,
        default=Path("reports/imu_native_smoke_audit.md"),
    )
    parser.add_argument("--expected-dt-s", type=float, default=None)
    args = parser.parse_args(argv)
    audit = audit_native_imu(args.run, args.expected_dt_s)
    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_report.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(
        json.dumps(audit, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.output_report.write_text(_report(audit), encoding="utf-8")
    print(json.dumps(audit, indent=2, ensure_ascii=False))
    return 0 if audit["verdict"] == "NATIVE_IMU_PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
