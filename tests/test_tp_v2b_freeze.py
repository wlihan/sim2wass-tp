from __future__ import annotations

from pathlib import Path

import numpy as np

from viat.tp_v2b_freeze import predict_artifact


def test_v2b_artifact_prediction_shape():
    artifact = Path("models/tp_v2b_visual_imu_20261212.npz")
    visual = np.zeros((2, 546), dtype=np.float32)
    imu = np.zeros((2, 68), dtype=np.float32)
    pred = predict_artifact(artifact, visual, imu)
    assert pred.shape == (2,)
    assert np.isfinite(pred).all()
