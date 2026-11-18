"""论文 2.5 节的回归指标 + Table 3 的统计检验。"""

from __future__ import annotations

import numpy as np


def rmse(truth, pred) -> float:
    truth, pred = np.asarray(truth, float), np.asarray(pred, float)
    return float(np.sqrt(np.mean((truth - pred) ** 2)))


def mae(truth, pred) -> float:
    truth, pred = np.asarray(truth, float), np.asarray(pred, float)
    return float(np.mean(np.abs(truth - pred)))


def r2(truth, pred) -> float:
    truth, pred = np.asarray(truth, float), np.asarray(pred, float)
    ss_res = np.sum((truth - pred) ** 2)
    ss_tot = np.sum((truth - truth.mean()) ** 2)
    # 单组留出时真实值可能完全相同，此时 R2 没有定义，不能伪报为 0。
    return float(1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else float("nan")


def bias(truth, pred) -> float:
    truth, pred = np.asarray(truth, float), np.asarray(pred, float)
    return float(np.mean(pred - truth))


def evaluate(truth, pred) -> dict:
    return {"n": int(len(truth)), "rmse": rmse(truth, pred), "mae": mae(truth, pred),
            "r2": r2(truth, pred), "bias": bias(truth, pred)}


def evaluate_by_sea_state(truth, pred, run_ids) -> dict:
    """同一海况内先平均，每个海况只贡献一条记录（避免重复样本放大样本量）。"""
    truth = np.asarray(truth, float)
    pred = np.asarray(pred, float)
    run_ids = np.asarray(run_ids)
    t_mean, p_mean = [], []
    for rid in np.unique(run_ids):
        m = run_ids == rid
        t_mean.append(truth[m].mean())
        p_mean.append(pred[m].mean())
    return evaluate(t_mean, p_mean)


def format_metrics(m: dict) -> str:
    return (f"N={m['n']:5d}  RMSE={m['rmse']:.4f} m  MAE={m['mae']:.4f} m  "
            f"R2={m['r2']:.4f}  Bias={m['bias']:+.4f} m")


def evaluate_multi(truth: np.ndarray, pred: np.ndarray) -> dict:
    """三任务评估。truth/pred: [N,4] = [Hs, Tp, sin(dir), cos(dir)]。"""
    truth = np.asarray(truth, float)
    pred = np.asarray(pred, float)
    out = {
        "hs": evaluate(truth[:, 0], pred[:, 0]),
        "tp": evaluate(truth[:, 1], pred[:, 1]),
    }
    td = np.degrees(np.arctan2(truth[:, 2], truth[:, 3]))
    pd = np.degrees(np.arctan2(pred[:, 2], pred[:, 3]))
    err = (pd - td + 180.0) % 360.0 - 180.0
    out["dir"] = {
        "n": int(err.size),
        "mae_deg": float(np.mean(np.abs(err))),
        "rmse_deg": float(np.sqrt(np.mean(err ** 2))),
        "bias_deg": float(np.mean(err)),
        "within_10deg": float(np.mean(np.abs(err) <= 10.0)),
    }
    return out


def format_multi(m: dict) -> str:
    h, t, d = m["hs"], m["tp"], m["dir"]
    return (f"Hs: RMSE={h['rmse']:.3f}m MAE={h['mae']:.3f}m R2={h['r2']:.3f} | "
            f"Tp: RMSE={t['rmse']:.3f}s MAE={t['mae']:.3f}s R2={t['r2']:.3f} | "
            f"Dir: MAE={d['mae_deg']:.1f}° <10°={100*d['within_10deg']:.0f}%")


def wilcoxon_signed_rank(baseline, proposed) -> dict:
    """配对 Wilcoxon 符号秩检验（论文 Table 3）。差值 = baseline - proposed。"""
    from scipy.stats import wilcoxon
    d = np.asarray(baseline, float) - np.asarray(proposed, float)
    d = d[np.abs(d) > 1e-12]
    if d.size == 0:
        return {"n": 0, "statistic": float("nan"), "p_value": float("nan")}
    try:
        res = wilcoxon(d, alternative="greater")
        return {"n": int(d.size), "statistic": float(res.statistic), "p_value": float(res.pvalue)}
    except Exception as e:                                    # 样本过少/全等
        return {"n": int(d.size), "statistic": float("nan"),
                "p_value": float("nan"), "note": str(e)}


def holm_bonferroni(p_values) -> np.ndarray:
    """Holm 逐步降级多重比较校正（保证单调不减，截到 1）。"""
    p = np.asarray(p_values, float)
    m = p.size
    order = np.argsort(p)
    adj = np.empty(m)
    running = 0.0
    for i, idx in enumerate(order):
        running = max(running, (m - i) * p[idx])
        adj[idx] = min(1.0, running)
    return adj
