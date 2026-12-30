from __future__ import annotations

import numpy as np

from viat.tp_imu90_fusion import (
    FusionRun,
    apply_rao_correction,
    matrix,
    psd_features,
    series_features,
)


def _dummy_run(group: str = "g1") -> FusionRun:
    frequency = np.linspace(0.0, 1.0, 91)
    return FusionRun(
        name="r",
        group=group,
        tp_cmd=6.0,
        hs_m=1.0,
        speed=0.5,
        imu_source="pose-derived",
        visual=np.zeros((1, 546), dtype=np.float32),
        imu_heave=np.ones(34, dtype=np.float32),
        imu_acc=np.ones(34, dtype=np.float32),
        imu_psd=np.ones(91),
        buoy_psd=np.full(91, 2.0),
        frequency=frequency,
        boat_true=np.ones(34, dtype=np.float32),
        buoy_true=np.ones(34, dtype=np.float32),
    )


def test_psd_feature_dimension():
    frequency = np.linspace(0.0, 1.0, 91)
    feature = psd_features(frequency, np.ones(91))
    assert feature.shape == (34,)
    assert np.isfinite(feature).all()


def test_series_features_on_sine():
    time = np.arange(180) * 0.5
    values = np.sin(2 * np.pi * time / 8.0)
    feature = series_features(values)
    assert feature.shape == (34,)
    assert np.isfinite(feature).all()


def test_matrix_dimensions():
    run = _dummy_run()
    for variant, width in (
        ("visual", 546),
        ("visual+imu_heave", 580),
        ("visual+imu_acc", 580),
        ("visual+imu_both", 614),
        ("imu_heave_only", 34),
        ("buoy_true_only", 34),
    ):
        X, truth, group_rows, group_tp = matrix([run], variant)
        assert X.shape == (1, width)
        assert truth.tolist() == [6.0]
        assert set(group_rows) == {"g1"}
        assert group_tp["g1"] == 6.0


def test_rao_correction_sets_features():
    dev = _dummy_run("dev")
    external = _dummy_run("ext")
    correction = apply_rao_correction([dev, external], {"dev"})
    assert correction.shape == (29,)
    assert np.isfinite(correction).all()
    assert dev.imu_rao is not None and dev.imu_rao.shape == (34,)
    assert external.imu_rao is not None and external.imu_rao.shape == (34,)
