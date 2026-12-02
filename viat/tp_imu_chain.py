"""Validate a complete simulated IMU-to-heave-to-Tp processing chain."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from scipy.signal import detrend

from .imu_io import load_native_imu
from .tp_context_audit import default_splits, is_main_run
from .tp_error_anatomy import _read_csv, _write_csv
from .tp_external_validation import (
    _metrics as _external_metrics,
    _persistence_rows,
    load_validation_data,
)
from .tp_heave_upper_bound import (
    DT_S,
    LAMBDA,
    build_development_heave,
    build_validation_heave,
    extract_heave_features,
    window_starts,
)
from .tp_nonlinear_comparison import (
    _group_indices,
    _group_metric,
    _ridge_fit,
    _ridge_predict,
    load_data,
)


GRAVITY = 9.81
SEQUENCE_LENGTH = 60
HEAVE_HIGHPASS_HZ = 0.05
ATTITUDE_ALPHA = 0.05
ACCEL_BIAS = np.asarray([0.03, -0.02, 0.03], dtype=np.float64)
ACCEL_NOISE = 0.03
ACCEL_BIAS_WALK = 1.0e-5
GYRO_BIAS = np.asarray([0.002, -0.0015, 0.002], dtype=np.float64)
GYRO_NOISE = 0.005
GYRO_BIAS_WALK = 1.0e-5


def rotation_matrix(roll: float, pitch: float, yaw: float) -> np.ndarray:
    cr, sr = math.cos(roll), math.sin(roll)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cy, sy = math.cos(yaw), math.sin(yaw)
    ry = np.asarray([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]])
    rx = np.asarray([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]])
    rz = np.asarray([[cr, -sr, 0.0], [sr, cr, 0.0], [0.0, 0.0, 1.0]])
    return ry @ rx @ rz


def _wrap_angle(value: np.ndarray | float):
    return (value + np.pi) % (2.0 * np.pi) - np.pi


def _tilt_from_accel(accel: np.ndarray) -> tuple[float, float]:
    roll = math.atan2(-float(accel[0]), float(accel[1]))
    pitch = math.atan2(
        float(accel[2]),
        math.hypot(float(accel[0]), float(accel[1])),
    )
    return roll, pitch


def _native_tilt_from_accel(accel: np.ndarray) -> tuple[float, float]:
    """Tilt in Unity boat axes (x=pitch, y=up, z=roll)."""

    roll = math.atan2(float(accel[0]), float(accel[1]))
    pitch = -math.atan2(
        float(accel[2]),
        math.hypot(float(accel[0]), float(accel[1])),
    )
    return roll, pitch


def _native_imu_simulation(
    poses: list[dict],
    run_dir: Path,
) -> dict[str, np.ndarray] | None:
    values = load_native_imu(run_dir)
    if values is None or not values["high_rate"]:
        return None

    time_s = np.asarray(values["time_s"], dtype=np.float64)
    accel = np.asarray(
        values["accelerometer_mps2"], dtype=np.float64)
    gyro = np.asarray(values["gyroscope_radps"], dtype=np.float64)
    valid = np.asarray(values["acceleration_valid"], dtype=bool)
    valid_indices = np.flatnonzero(valid)
    if len(valid_indices) < 2:
        raise ValueError("native IMU has too few valid acceleration samples")

    vertical_acceleration = np.full(len(time_s), np.nan, dtype=np.float64)
    estimated_roll = np.full(len(time_s), np.nan, dtype=np.float64)
    estimated_pitch = np.full(len(time_s), np.nan, dtype=np.float64)
    start = int(valid_indices[0])
    roll, pitch = _native_tilt_from_accel(accel[start])
    estimated_roll[start] = roll
    estimated_pitch[start] = pitch
    rotation = rotation_matrix(roll, pitch, 0.0)
    vertical_acceleration[start] = (
        float(rotation[1] @ accel[start]) - GRAVITY)

    for index in range(start + 1, len(time_s)):
        dt = float(time_s[index] - time_s[index - 1])
        if dt <= 0.0:
            raise ValueError("native IMU timestamps are not increasing")
        # Unity body axes: +z is roll and +x is pitch.
        roll_prediction = roll + float(gyro[index - 1, 2]) * dt
        pitch_prediction = pitch + float(gyro[index - 1, 0]) * dt
        roll_observation, pitch_observation = _native_tilt_from_accel(
            accel[index])
        roll = roll_prediction + ATTITUDE_ALPHA * float(_wrap_angle(
            roll_observation - roll_prediction))
        pitch = pitch_prediction + ATTITUDE_ALPHA * float(_wrap_angle(
            pitch_observation - pitch_prediction))
        estimated_roll[index] = roll
        estimated_pitch[index] = pitch
        rotation = rotation_matrix(roll, pitch, 0.0)
        vertical_acceleration[index] = (
            float(rotation[1] @ accel[index]) - GRAVITY)

    pose_time = np.asarray([
        float(row["t_s"]) for row in poses
    ], dtype=np.float64)
    synchronized_dt = float(np.median(np.diff(pose_time)))
    if synchronized_dt <= 0.0:
        raise ValueError("pose timestamps are not increasing")
    max_gap = max(0.04, 2.0 * float(np.median(np.diff(time_s))))
    gaps = np.empty(len(pose_time), dtype=np.float64)
    acceleration_at_pose = np.empty(len(pose_time), dtype=np.float64)
    force_at_pose = np.empty((len(pose_time), 3), dtype=np.float64)
    rate_at_pose = np.empty((len(pose_time), 3), dtype=np.float64)
    roll_at_pose = np.empty(len(pose_time), dtype=np.float64)
    pitch_at_pose = np.empty(len(pose_time), dtype=np.float64)
    for index, timestamp in enumerate(pose_time):
        in_window = (
            (time_s > timestamp - synchronized_dt - 1.0e-9)
            & (time_s <= timestamp + 1.0e-9)
            & np.isfinite(vertical_acceleration)
        )
        if int(in_window.sum()) < 2:
            raise ValueError(
                "native IMU does not cover a synchronized pose interval")
        acceleration_at_pose[index] = vertical_acceleration[
            in_window].mean()
        force_at_pose[index] = accel[in_window].mean(axis=0)
        rate_at_pose[index] = gyro[in_window].mean(axis=0)
        roll_at_pose[index] = estimated_roll[in_window].mean()
        pitch_at_pose[index] = estimated_pitch[in_window].mean()
        previous_index = int(np.searchsorted(
            time_s, timestamp + 1.0e-9, side="right") - 1)
        previous_index = max(previous_index, 0)
        gaps[index] = abs(time_s[previous_index] - timestamp)
    if float(gaps.max()) > max_gap:
        raise ValueError(
            "native IMU does not cover all synchronized pose timestamps")

    return {
        "vertical_acceleration": acceleration_at_pose,
        "specific_force_body": force_at_pose,
        "angular_rate_body": rate_at_pose,
        "roll_estimated": roll_at_pose,
        "pitch_estimated": pitch_at_pose,
        "roll_true": np.asarray([
            float(row["boat_pose"]["roll_rad"]) for row in poses
        ], dtype=np.float64),
        "pitch_true": np.asarray([
            float(row["boat_pose"]["pitch_rad"]) for row in poses
        ], dtype=np.float64),
        "time_alignment_error_s": gaps,
    }


def load_run_imu(
    poses: list[dict],
    realistic: bool,
    seed: int,
    run_dir: Path,
    imu_mode: str = "auto",
) -> tuple[dict[str, np.ndarray], str]:
    """Prefer high-rate simulator IMU and retain the legacy diagnostic fallback."""

    if imu_mode not in {"auto", "native", "pose"}:
        raise ValueError(f"unknown IMU mode: {imu_mode}")
    if imu_mode != "pose":
        native = _native_imu_simulation(poses, run_dir)
        if native is not None:
            return native, "metadata/imu.json"
        if imu_mode == "native":
            raise ValueError(f"native IMU unavailable: {run_dir}")
    return simulate_imu(poses, realistic, seed), "pose-derived"


def simulate_imu(
    poses: list[dict],
    realistic: bool,
    seed: int,
    dt_s: float = DT_S,
) -> dict[str, np.ndarray]:
    """Generate body specific force/gyro and estimate vertical acceleration."""
    n_frames = len(poses)
    roll = np.asarray([
        float(row["boat_pose"]["roll_rad"]) for row in poses])
    pitch = np.asarray([
        float(row["boat_pose"]["pitch_rad"]) for row in poses])
    yaw = np.asarray([
        float(row["boat_pose"]["yaw_rad"]) for row in poses])
    position = np.asarray([
        [
            float(row["boat_pose"]["surge_m"]),
            float(row["boat_pose"]["heave_m"]),
            float(row["boat_pose"]["sway_m"]),
        ]
        for row in poses
    ], dtype=np.float64)
    acceleration = np.gradient(
        np.gradient(position, dt_s, axis=0), dt_s, axis=0)
    rotations = np.asarray([
        rotation_matrix(roll[index], pitch[index], yaw[index])
        for index in range(n_frames)
    ])
    specific_force_world = acceleration + np.asarray([0.0, GRAVITY, 0.0])
    specific_force_body = np.einsum(
        "nji,nj->ni", rotations, specific_force_world)
    angular_rate = np.gradient(
        np.column_stack([roll, pitch, yaw]), dt_s, axis=0)

    rng = np.random.default_rng(seed)
    if realistic:
        accel_bias = ACCEL_BIAS[None, :] + np.cumsum(
            rng.normal(0.0, ACCEL_BIAS_WALK, (n_frames, 3)),
            axis=0,
        )
        gyro_bias = GYRO_BIAS[None, :] + np.cumsum(
            rng.normal(0.0, GYRO_BIAS_WALK, (n_frames, 3)),
            axis=0,
        )
        measured_force = (
            specific_force_body
            + accel_bias
            + rng.normal(0.0, ACCEL_NOISE, (n_frames, 3))
        )
        measured_rate = (
            angular_rate
            + gyro_bias
            + rng.normal(0.0, GYRO_NOISE, (n_frames, 3))
        )
        roll_est = np.empty(n_frames)
        pitch_est = np.empty(n_frames)
        roll_est[0], pitch_est[0] = _tilt_from_accel(measured_force[0])
        for index in range(1, n_frames):
            roll_pred = roll_est[index - 1] + measured_rate[index - 1, 0] * dt_s
            pitch_pred = (
                pitch_est[index - 1] + measured_rate[index - 1, 1] * dt_s)
            roll_obs, pitch_obs = _tilt_from_accel(measured_force[index])
            roll_est[index] = roll_pred + ATTITUDE_ALPHA * _wrap_angle(
                roll_obs - roll_pred)
            pitch_est[index] = pitch_pred + ATTITUDE_ALPHA * _wrap_angle(
                pitch_obs - pitch_pred)
    else:
        measured_force = specific_force_body
        measured_rate = angular_rate
        roll_est = roll.copy()
        pitch_est = pitch.copy()

    estimated_rotations = np.asarray([
        rotation_matrix(roll_est[index], pitch_est[index], 0.0)
        for index in range(n_frames)
    ])
    estimated_world_force = np.einsum(
        "nij,nj->ni", estimated_rotations, measured_force)
    return {
        "vertical_acceleration": estimated_world_force[:, 1] - GRAVITY,
        "specific_force_body": measured_force,
        "angular_rate_body": measured_rate,
        "roll_estimated": roll_est,
        "pitch_estimated": pitch_est,
        "roll_true": roll,
        "pitch_true": pitch,
    }


def frequency_integrate_acceleration(
    acceleration: np.ndarray,
    dt_s: float = DT_S,
) -> np.ndarray:
    values = np.asarray(acceleration, dtype=np.float64)
    values = values - values.mean()
    n_frames = len(values)
    if n_frames < 4:
        raise ValueError("at least four samples are required")
    frequency = np.fft.rfftfreq(n_frames, dt_s)
    spectrum = np.fft.rfft(values)
    output_spectrum = np.zeros_like(spectrum, dtype=np.complex128)
    band = (
        (frequency >= HEAVE_HIGHPASS_HZ)
        & (frequency <= 0.8)
    )
    omega = 2.0 * np.pi * frequency[band]
    output_spectrum[band] = -spectrum[band] / (omega ** 2)
    return detrend(
        np.fft.irfft(output_spectrum, n=n_frames),
        type="linear",
    )


def run_heave_features(
    poses: list[dict],
    realistic: bool,
    seed: int,
    run_dir: Path | None = None,
    imu_mode: str = "auto",
) -> tuple[np.ndarray, list[dict[str, object]]]:
    if run_dir is None:
        simulation = simulate_imu(poses, realistic, seed)
        imu_source = "pose-derived"
    else:
        simulation, imu_source = load_run_imu(
            poses, realistic, seed, run_dir, imu_mode)
    vertical_acceleration = simulation["vertical_acceleration"]
    true_heave = np.asarray([
        float(row["boat_pose"]["heave_m"]) for row in poses])
    features = []
    diagnostics = []
    for start in window_starts(len(poses), SEQUENCE_LENGTH):
        estimated = frequency_integrate_acceleration(
            vertical_acceleration[start:start + SEQUENCE_LENGTH])
        truth = detrend(
            true_heave[start:start + SEQUENCE_LENGTH], type="linear")
        correlation = float(np.corrcoef(truth, estimated)[0, 1])
        scale_ratio = float(
            estimated.std() / max(truth.std(), 1e-12))
        diagnostics.append({
            "imu_source": imu_source,
            "window_start": start,
            "heave_waveform_correlation": correlation,
            "heave_std_ratio": scale_ratio,
            "roll_rmse_rad": float(np.sqrt(np.mean(
                _wrap_angle(
                    simulation["roll_estimated"][start:start + SEQUENCE_LENGTH]
                    - simulation["roll_true"][start:start + SEQUENCE_LENGTH]
                ) ** 2))),
            "pitch_rmse_rad": float(np.sqrt(np.mean(
                _wrap_angle(
                    simulation["pitch_estimated"][start:start + SEQUENCE_LENGTH]
                    - simulation["pitch_true"][start:start + SEQUENCE_LENGTH]
                ) ** 2))),
        })
        features.append(extract_heave_features(
            estimated, SEQUENCE_LENGTH))
    return np.stack(features), diagnostics


def _build_heave_matrix(
    audit_runs: Path,
    audit_groups: Path,
    validation: bool,
    realistic: bool,
    seed: int,
    imu_mode: str = "auto",
) -> tuple[np.ndarray, list[dict[str, object]]]:
    if validation:
        visual = load_validation_data(audit_runs, audit_groups)
        candidates = {
            row["group_id"] for row in _read_csv(audit_groups)
            if row["candidate"].lower() == "true"
        }
        runs = [
            row for row in _read_csv(audit_runs)
            if row["status"] == "usable" and row["group_id"] in candidates
        ]
    else:
        visual = load_data(audit_runs, audit_groups)
        runs = [
            row for row in _read_csv(audit_runs)
            if row["status"] == "usable"
            and row["group_id"]
            and is_main_run(row["name"])
        ]
    matrices = []
    diagnostic_rows = []
    for run_index, run in enumerate(runs):
        path = Path(run["path"])
        poses = json.loads(
            (path / "metadata" / "poses.json").read_text(encoding="utf-8"))
        features, diagnostics = run_heave_features(
            poses,
            realistic,
            seed + 1000 + run_index,
            run_dir=path,
            imu_mode=imu_mode,
        )
        temporal_count = len(np.load(
            path / "cache" / "temporal_cam0_s192_T60_S32_c00000.npy",
            mmap_mode="r",
        ))
        if len(features) != temporal_count:
            raise ValueError(f"{run['name']}: IMU/cache window mismatch")
        matrices.append(features)
        diagnostic_rows.extend([
            {
                "run": run["name"],
                "group": run["group_id"],
                "realistic": realistic,
                **row,
            }
            for row in diagnostics
        ])
    matrix = np.concatenate(matrices, axis=0)
    if len(matrix) != len(visual["truth"]):
        raise ValueError("IMU/visual row count mismatch")
    return matrix, diagnostic_rows


def _model_metric(
    groups: list[str],
    group_rows: dict[str, np.ndarray],
    truth: np.ndarray,
    prediction: np.ndarray,
) -> dict[str, float | int]:
    return _group_metric(groups, group_rows, truth, prediction)


def _predict(
    X_train: np.ndarray,
    y_train: np.ndarray,
    X_all: np.ndarray,
    rows: np.ndarray,
) -> np.ndarray:
    model = _ridge_fit(X_train, y_train, LAMBDA)
    output = np.full(len(X_all), np.nan, dtype=np.float64)
    output[rows] = _ridge_predict(X_all[rows], model)
    return output


def run(
    reports: Path,
    development_audit_runs: Path,
    development_audit_groups: Path,
    validation_audit_runs: Path,
    validation_audit_groups: Path,
    reference_json: Path,
    seed: int = 20261118,
) -> tuple[
    list[dict[str, object]],
    list[dict[str, object]],
    list[dict[str, object]],
    dict[str, object],
]:
    development = load_data(
        development_audit_runs, development_audit_groups)
    true_heave = build_development_heave(
        development_audit_runs, development_audit_groups)
    ideal_heave, ideal_dev_diag = _build_heave_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        realistic=False,
        seed=seed,
    )
    realistic_heave, realistic_dev_diag = _build_heave_matrix(
        development_audit_runs,
        development_audit_groups,
        validation=False,
        realistic=True,
        seed=seed,
    )
    visual = development["X"]
    matrices = {
        "visual": visual,
        "true_fusion": np.concatenate([visual, true_heave], axis=1),
        "ideal_fusion": np.concatenate([visual, ideal_heave], axis=1),
        "realistic_fusion": np.concatenate(
            [visual, realistic_heave], axis=1),
    }

    split_rows = []
    for split in default_splits(reports):
        summary = _read_csv(split.summary)
        if len(summary) != 1:
            raise ValueError(f"{split.summary}: expected one summary row")
        selected = summary[0]["selected"].split(";")
        holdout = summary[0]["holdout"].split(";")
        train_rows = _group_indices(selected, development["group_rows"])
        test_rows = _group_indices(holdout, development["group_rows"])
        for method, matrix in matrices.items():
            prediction = _predict(
                matrix[train_rows],
                development["truth"][train_rows],
                matrix,
                test_rows,
            )
            metric = _model_metric(
                holdout,
                development["group_rows"],
                development["truth"],
                prediction,
            )
            split_rows.append({
                "split": split.name,
                "method": method,
                **metric,
            })

    validation = load_validation_data(
        validation_audit_runs, validation_audit_groups)
    true_validation_heave = build_validation_heave(
        validation_audit_runs, validation_audit_groups)
    ideal_validation_heave, ideal_val_diag = _build_heave_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        realistic=False,
        seed=seed,
    )
    realistic_validation_heave, realistic_val_diag = _build_heave_matrix(
        validation_audit_runs,
        validation_audit_groups,
        validation=True,
        realistic=True,
        seed=seed,
    )
    validation_matrices = {
        "visual": validation["X"],
        "true_fusion": np.concatenate(
            [validation["X"], true_validation_heave], axis=1),
        "ideal_fusion": np.concatenate(
            [validation["X"], ideal_validation_heave], axis=1),
        "realistic_fusion": np.concatenate(
            [validation["X"], realistic_validation_heave], axis=1),
    }
    development_rows = _group_indices(
        sorted(development["group_rows"]), development["group_rows"])
    validation_rows = _group_indices(
        sorted(validation["group_rows"]), validation["group_rows"])
    external_rows = []
    prediction_rows = []
    external_metrics = {}
    for method, matrix in validation_matrices.items():
        model = _ridge_fit(
            matrices[method][development_rows],
            development["truth"][development_rows],
            LAMBDA,
        )
        prediction = np.full(
            len(validation["truth"]), np.nan, dtype=np.float64)
        prediction[validation_rows] = _ridge_predict(
            matrix[validation_rows], model)
        for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
            groups = [
                group for group in sorted(validation["group_rows"])
                if float(validation["group_tp"][group]) >= min_tp
            ]
            metric = _model_metric(
                groups,
                validation["group_rows"],
                validation["truth"],
                prediction,
            )
            external_metrics[(method, subset)] = metric
            external_rows.append({
                "method": method,
                "subset": subset,
                **metric,
            })
        prediction_rows.extend([
            {
                "method": method,
                "group": group,
                "tp_truth": float(np.mean(validation["truth"][rows])),
                "tp_pred": float(np.mean(prediction[rows])),
                "error": float(
                    np.mean(prediction[rows])
                    - np.mean(validation["truth"][rows])),
            }
            for group, rows in sorted(validation["group_rows"].items())
        ])

    persistence = _persistence_rows(validation, development)
    for subset, min_tp in (("all", 0.0), ("tp>=7.5", 7.5)):
        metric = _external_metrics(persistence, min_tp)
        external_metrics[("persistence", subset)] = metric
        external_rows.append({
            "method": "persistence",
            "subset": subset,
            **metric,
        })

    reference_data = json.loads(reference_json.read_text(encoding="utf-8"))
    true_all = external_metrics[("true_fusion", "all")]
    true_long = external_metrics[("true_fusion", "tp>=7.5")]
    if (
        abs(float(true_all["mae"])
            - float(reference_data["fusion_external_overall_mae"])) > 1e-4
        or abs(float(true_long["mae"])
               - float(reference_data["fusion_external_long_mae"])) > 1e-4
    ):
        raise ValueError("true-heave fusion does not reproduce T013")
    realistic_all = external_metrics[("realistic_fusion", "all")]
    realistic_long = external_metrics[("realistic_fusion", "tp>=7.5")]
    visual_all = external_metrics[("visual", "all")]
    visual_long = external_metrics[("visual", "tp>=7.5")]
    persistence_all = external_metrics[("persistence", "all")]
    persistence_long = external_metrics[("persistence", "tp>=7.5")]
    overall_degradation = (
        float(realistic_all["mae"]) - float(true_all["mae"]))
    long_degradation = (
        float(realistic_long["mae"]) - float(true_long["mae"]))
    upper_bound_ok = (
        overall_degradation <= 0.10
        and long_degradation <= 0.20
    )
    beats_all = (
        float(realistic_all["mae"]) < float(visual_all["mae"])
        and float(realistic_long["mae"]) < float(visual_long["mae"])
        and float(realistic_all["mae"]) < float(persistence_all["mae"])
        and float(realistic_long["mae"]) < float(persistence_long["mae"])
    )
    if upper_bound_ok and beats_all:
        verdict = "IMU_CHAIN_SUPPORTED"
    elif upper_bound_ok:
        verdict = "IMU_CHAIN_PARTIAL"
    else:
        verdict = "IMU_CHAIN_NOT_SUPPORTED"

    diagnostics = [
        *ideal_dev_diag,
        *realistic_dev_diag,
        *ideal_val_diag,
        *realistic_val_diag,
    ]
    realistic_validation_diag = [
        row for row in realistic_val_diag
    ]
    summary = {
        "verdict": verdict,
        "overall_degradation_vs_true_heave_s": overall_degradation,
        "long_degradation_vs_true_heave_s": long_degradation,
        "true_fusion_overall_mae": float(true_all["mae"]),
        "true_fusion_long_mae": float(true_long["mae"]),
        "realistic_fusion_overall_mae": float(realistic_all["mae"]),
        "realistic_fusion_long_mae": float(realistic_long["mae"]),
        "visual_overall_mae": float(visual_all["mae"]),
        "visual_long_mae": float(visual_long["mae"]),
        "persistence_overall_mae": float(persistence_all["mae"]),
        "persistence_long_mae": float(persistence_long["mae"]),
        "realistic_validation_median_waveform_correlation": float(
            np.median([
                float(row["heave_waveform_correlation"])
                for row in realistic_validation_diag
            ])),
        "realistic_validation_median_std_ratio": float(np.median([
            float(row["heave_std_ratio"])
            for row in realistic_validation_diag
        ])),
        "realistic_validation_median_roll_rmse_rad": float(np.median([
            float(row["roll_rmse_rad"])
            for row in realistic_validation_diag
        ])),
        "realistic_validation_median_pitch_rmse_rad": float(np.median([
            float(row["pitch_rmse_rad"])
            for row in realistic_validation_diag
        ])),
    }
    return split_rows, external_rows, diagnostics, summary


def _report(
    split_rows: list[dict[str, object]],
    external_rows: list[dict[str, object]],
    summary: dict[str, object],
) -> str:
    lines = [
        "# T016: 完整 IMU 到 heave 链路",
        "",
        "日期：2026-11-18",
        "",
        "## 结论",
        "",
        f"- Verdict：`{summary['verdict']}`。",
        "- True-heave fusion 上界 overall/long："
        f"`{float(summary['true_fusion_overall_mae']):.4f}` / "
        f"`{float(summary['true_fusion_long_mae']):.4f} s`。",
        "- Realistic IMU fusion overall/long："
        f"`{float(summary['realistic_fusion_overall_mae']):.4f}` / "
        f"`{float(summary['realistic_fusion_long_mae']):.4f} s`；"
        "相对上界退化 "
        f"`{float(summary['overall_degradation_vs_true_heave_s']):+.4f}` / "
        f"`{float(summary['long_degradation_vs_true_heave_s']):+.4f} s`。",
        "- 重建 heave 窗口波形中位相关："
        f"`{float(summary['realistic_validation_median_waveform_correlation']):.3f}`；"
        "幅度比中位数："
        f"`{float(summary['realistic_validation_median_std_ratio']):.3f}`。",
        "- 姿态误差中位数：roll "
        f"`{float(summary['realistic_validation_median_roll_rmse_rad']):.4f} rad`，"
        "pitch "
        f"`{float(summary['realistic_validation_median_pitch_rmse_rad']):.4f} rad`。",
        "",
        "## tpblind",
        "",
        "| method | subset | n | MAE | RMSE | MAPE | R2 | Bias | ≤0.5 s | ≤10% |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in external_rows:
        lines.append(
            f"| {row['method']} | {row['subset']} | {row['n']} | "
            f"{float(row['mae']):.4f} | {float(row['rmse']):.4f} | "
            f"{float(row['mape']):.1%} | {float(row['r2']):.3f} | "
            f"{float(row['bias']):+.3f} | "
            f"{float(row['within_0p5s']):.1%} | "
            f"{float(row['within_10pct']):.1%} |")

    lines += [
        "",
        "## 判定",
        "",
        "- Realistic IMU fusion 相对 true-heave 上界 overall 退化≤0.10 s、"
        "long 退化≤0.20 s。",
        "- 同时需优于 visual 和 persistence 的 overall/long，才为完整链路通过。",
        "",
        "## 限制",
        "",
        "- 传感器数据由仿真世界位置/姿态二次差分生成，不是硬件驱动输出。",
        "- 未使用磁力计；yaw 不影响垂直比力投影。",
        "- tpblind 已查看，本报告是链路诊断而非新盲测。",
        "- 未调滤波截止频率、姿态 alpha 或噪声参数。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports"))
    parser.add_argument(
        "--development-audit-runs",
        type=Path,
        default=Path("reports/data_audit_runs.csv"),
    )
    parser.add_argument(
        "--development-audit-groups",
        type=Path,
        default=Path("reports/data_audit_groups.csv"),
    )
    parser.add_argument(
        "--validation-audit-runs",
        type=Path,
        default=Path("reports/tpblind_audit_20261118_runs.csv"),
    )
    parser.add_argument(
        "--validation-audit-groups",
        type=Path,
        default=Path("reports/tpblind_audit_20261118_groups.csv"),
    )
    parser.add_argument(
        "--reference-json",
        type=Path,
        default=Path("reports/tp_blind_fusion_20261118.json"),
    )
    parser.add_argument(
        "--split-output",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118_splits.csv"),
    )
    parser.add_argument(
        "--external-output",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118_external.csv"),
    )
    parser.add_argument(
        "--diagnostics-output",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118_diagnostics.csv"),
    )
    parser.add_argument(
        "--summary-output",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118.json"),
    )
    parser.add_argument(
        "--report-output",
        type=Path,
        default=Path("reports/tp_imu_chain_20261118.md"),
    )
    parser.add_argument("--seed", type=int, default=20261118)
    args = parser.parse_args(argv)

    split_rows, external_rows, diagnostics, summary = run(
        args.reports,
        args.development_audit_runs,
        args.development_audit_groups,
        args.validation_audit_runs,
        args.validation_audit_groups,
        args.reference_json,
        args.seed,
    )
    _write_csv(args.split_output, split_rows)
    _write_csv(args.external_output, external_rows)
    _write_csv(args.diagnostics_output, diagnostics)
    args.summary_output.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    args.report_output.write_text(
        _report(split_rows, external_rows, summary), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"report -> {args.report_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
