from __future__ import annotations

import numpy as np

from viat.tp_v2 import Rule, apply_rule, select_rule


def test_weighted_rule():
    rule = Rule("w", "weighted", weight=0.5)
    result = apply_rule(rule, np.array([10.0]), np.array([6.0]))
    assert result[0] == 8.0


def test_gate_uses_imu_on_disagreement():
    rule = Rule("g", "gate_imu", tau=2.0)
    result = apply_rule(
        rule,
        np.array([1.7, 8.5]),
        np.array([4.3, 8.7]),
    )
    assert result[0] == 4.3
    assert abs(result[1] - 8.54) < 1e-9


def test_band_gate_keeps_long_visual():
    rule = Rule("b", "gate_band", tau=2.0, band=8.0)
    result = apply_rule(
        rule, np.array([9.5]), np.array([5.0]))
    assert result[0] == 9.5


def test_select_rule_prefers_lower_mae():
    rows = [
        {"tp_cmd": 8.0, "visual": 8.1, "imu": 7.9},
        {"tp_cmd": 6.0, "visual": 6.2, "imu": 5.8},
    ]
    rule, scores = select_rule(rows)
    assert rule.name
    assert scores[0][0].name == rule.name
