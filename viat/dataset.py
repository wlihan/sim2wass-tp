"""把 sim2wass 的数据集目录读成 ViAt 的窗口样本。

一个 run 目录 = 一个海况（论文里 47 个海况之一）。

输入（见 docs/dataset_format.md）：
  manifest.json            帧数、dt、相机内参
  input/cam0/*.png         图像序列
  metadata/poses.json      每帧 boat_pose.{roll_rad,pitch_rad,yaw_rad,heave_m}
  truth/grid.json + Z_meters.bin + stats.json   真值波面与统计

输出：
  RunData   -- 一个海况的整段数据（图像、姿态、标量标签）
  WindowIndex -- 从 RunData 切出来的一个 T 帧窗口
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset

from . import labeling
from .config import ViAtConfig


@dataclass
class RunData:
    """一个海况（一次 Unity 导出）的全部数据。"""
    run_id: str
    name: str
    dt: float
    attitudes: np.ndarray          # [N,3] float32 (rad)，顺序 (roll, pitch, yaw)
    frames: np.ndarray             # [N,3,S,S] uint8，值域 0..255
    velocities: np.ndarray         # [N,2] 世界系速度 (vx, vz)，m/s
    tgt_hs: float                  # 有效波高真值（米）
    tgt_tp: float                  # 谱峰周期真值（秒）
    tgt_dir_deg: float             # 主波向真值（世界系，传播方向，deg）
    image_stats: np.ndarray        # [N,3] 每帧梯度/亮度和/亮度平方和
    sea_state_group_id: str        # 同一片仿真波浪的防泄漏分组
    temporal_features: np.ndarray | None = None  # [n_windows,273] 时序谱特征
    recorded_at: str = ""          # 记录时间（用于 persistence 基线排序）
    label_detail: dict = field(default_factory=dict)
    path: str = ""
    n_frames: int = 0


def _cache_tag(image_size: int, fit: str, crop_bottom: float, cam: str) -> str:
    crop = int(round(max(0.0, crop_bottom) * 10000))
    return f"{cam}_s{image_size}_{fit}_c{crop:05d}"


def frame_cache_paths(run_dir: str | Path, image_size: int, fit: str,
                      crop_bottom: float = 0.0, cam: str = "cam0",
                      cache_dir: str = "cache") -> tuple[Path, Path, Path]:
    base = Path(run_dir) / cache_dir / _cache_tag(image_size, fit, crop_bottom, cam)
    return (base.with_suffix(".npy"),
            base.with_name(base.name + "_stats.npy"),
            base.with_name(base.name + "_meta.json"))


def _preprocess_frame(fp: Path, image_size: int, fit: str,
                      crop_bottom: float = 0.0) -> np.ndarray:
    """读一帧 PNG，并执行与训练完全相同的裁剪、缩放和 RGB 转换。"""
    bgr = cv2.imread(str(fp), cv2.IMREAD_COLOR)
    if bgr is None:
        raise IOError(f"读不了图像：{fp}")
    if crop_bottom and crop_bottom > 0:
        h = bgr.shape[0]
        bgr = bgr[:max(1, int(h * (1.0 - crop_bottom))), :]
    if fit == "crop":
        h, w = bgr.shape[:2]
        s = min(h, w)
        y0, x0 = (h - s) // 2, (w - s) // 2
        bgr = bgr[y0:y0 + s, x0:x0 + s]
    interp = cv2.INTER_AREA if bgr.shape[0] > image_size else cv2.INTER_LINEAR
    bgr = cv2.resize(bgr, (image_size, image_size), interpolation=interp)
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    return np.ascontiguousarray(np.transpose(rgb, (2, 0, 1)), dtype=np.uint8)


def _frame_stats(chw: np.ndarray) -> np.ndarray:
    """用累计和保存统计量，使任意时间窗的均值和标准差仍可精确恢复。"""
    rgb = np.asarray(chw, dtype=np.float32).transpose(1, 2, 0) / 255.0
    g = rgb.mean(axis=2)
    gx = np.abs(np.diff(g, axis=1)).mean() if g.shape[1] > 1 else 0.0
    gy = np.abs(np.diff(g, axis=0)).mean() if g.shape[0] > 1 else 0.0
    return np.array([
        0.5 * (gx + gy),
        g.sum(dtype=np.float64),
        np.square(g).sum(dtype=np.float64),
    ], dtype=np.float64)


def _load_frames_from_png(cam_dir: Path, image_size: int, fit: str,
                          crop_bottom: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    files = sorted(cam_dir.glob("*.png"))
    if not files:
        raise FileNotFoundError(f"目录里没有 png：{cam_dir}")
    first = _preprocess_frame(files[0], image_size, fit, crop_bottom)
    out = np.empty((len(files),) + first.shape, dtype=np.uint8)
    stats = np.empty((len(files), 3), dtype=np.float64)
    out[0] = first
    stats[0] = _frame_stats(first)
    for i, fp in enumerate(files[1:], start=1):
        out[i] = _preprocess_frame(fp, image_size, fit, crop_bottom)
        stats[i] = _frame_stats(out[i])
    return out, stats


def build_frame_cache(run_dir: str | Path, image_size: int, fit: str = "crop",
                      crop_bottom: float = 0.0, cam: str = "cam0",
                      cache_dir: str = "cache", force: bool = False
                      ) -> tuple[Path, Path]:
    """把 PNG 序列一次写成 memmap，并缓存物理统计量。"""
    run_dir = Path(run_dir)
    cam_dir = run_dir / "input" / cam
    files = sorted(cam_dir.glob("*.png"))
    if not files:
        raise FileNotFoundError(f"目录里没有 png：{cam_dir}")

    frame_path, stats_path, meta_path = frame_cache_paths(
        run_dir, image_size, fit, crop_bottom, cam, cache_dir)
    if frame_path.exists() and stats_path.exists() and meta_path.exists() and not force:
        return frame_path, stats_path

    frame_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_frame = frame_path.with_name(frame_path.name + ".tmp")
    tmp_stats = stats_path.with_name(stats_path.name + ".tmp")
    tmp_meta = meta_path.with_name(meta_path.name + ".tmp")

    first = _preprocess_frame(files[0], image_size, fit, crop_bottom)
    data = np.lib.format.open_memmap(
        tmp_frame, mode="w+", dtype=np.uint8, shape=(len(files),) + first.shape)
    stats = np.empty((len(files), 3), dtype=np.float64)
    data[0] = first
    stats[0] = _frame_stats(first)
    for i, fp in enumerate(files[1:], start=1):
        data[i] = _preprocess_frame(fp, image_size, fit, crop_bottom)
        stats[i] = _frame_stats(data[i])
    data.flush()
    del data
    with tmp_stats.open("wb") as fh:
        np.save(fh, stats)

    meta = {
        "version": 1,
        "run": run_dir.name,
        "cam": cam,
        "image_size": image_size,
        "fit": fit,
        "crop_bottom": crop_bottom,
        "frame_count": len(files),
        "shape": [len(files), *first.shape],
        "source_bytes": [int(fp.stat().st_size) for fp in files],
    }
    tmp_meta.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp_frame, frame_path)
    os.replace(tmp_stats, stats_path)
    os.replace(tmp_meta, meta_path)
    return frame_path, stats_path


def _load_frame_cache(run_dir: Path, image_size: int, fit: str, crop_bottom: float,
                      cam: str, cache_dir: str) -> tuple[np.ndarray, np.ndarray] | None:
    frame_path, stats_path, meta_path = frame_cache_paths(
        run_dir, image_size, fit, crop_bottom, cam, cache_dir)
    if not (frame_path.exists() and stats_path.exists() and meta_path.exists()):
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("image_size") != image_size or meta.get("fit") != fit:
        return None
    frames = np.load(frame_path, mmap_mode="r")
    stats = np.load(stats_path)
    if frames.ndim != 4 or frames.shape[0] != stats.shape[0]:
        return None
    return frames, stats


def _load_frames(cam_dir: Path, image_size: int, fit: str, crop_bottom: float = 0.0,
                 run_dir: Path | None = None, cam: str = "cam0",
                 cache_dir: str = "cache", cache_frames: bool = False
                 ) -> tuple[np.ndarray, np.ndarray]:
    """优先读缓存；否则直接读 PNG，或按配置建立缓存。"""
    run_dir = run_dir or cam_dir.parent.parent
    cached = _load_frame_cache(run_dir, image_size, fit, crop_bottom, cam, cache_dir)
    if cached is not None:
        return cached
    if cache_frames:
        frame_path, stats_path = build_frame_cache(
            run_dir, image_size, fit, crop_bottom, cam, cache_dir)
        return np.load(frame_path, mmap_mode="r"), np.load(stats_path)
    return _load_frames_from_png(cam_dir, image_size, fit, crop_bottom)


def _stable_group_id(params: dict, name: str) -> str:
    explicit = str(params.get("SIM2WASS_GROUP_ID", "")).strip()
    if explicit:
        return explicit
    # 船速和观测方向属于同一条波浪的观测条件，不进入分组键，
    # 避免相近纹理被拆到训练和测试两侧。
    keys = (
        "SIM2WASS_TP", "SIM2WASS_WIND_SPEED", "SIM2WASS_SPECTRUM_SIGMA",
        "SIM2WASS_WAVE_WEIGHT", "SIM2WASS_NORM_STRENGTH", "SIM2WASS_NORM_SCALE",
        "SIM2WASS_SEED",
    )
    payload = {k: str(params[k]) for k in keys if params.get(k) not in (None, "")}
    if not payload:
        return name
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "wave_" + hashlib.sha1(raw).hexdigest()[:12]


def _float_param(params: dict, key: str, default: float = float("nan")) -> float:
    try:
        return float(params.get(key, default))
    except (TypeError, ValueError):
        return default


def load_run(run_dir: str | Path, cfg: ViAtConfig) -> RunData:
    """读一个 run 目录。"""
    run_dir = Path(run_dir)
    name = run_dir.name

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    dt = float(manifest.get("dt_s", 0.5))
    params_path = run_dir / "params.json"
    params = json.loads(params_path.read_text(encoding="utf-8")) if params_path.exists() else {}

    poses = json.loads((run_dir / "metadata" / "poses.json").read_text(encoding="utf-8"))
    attitudes = np.array(
        [[p["boat_pose"]["roll_rad"], p["boat_pose"]["pitch_rad"], p["boat_pose"]["yaw_rad"]]
         for p in poses],
        dtype=np.float32,
    )

    frames, image_stats = _load_frames(
        run_dir / "input" / cfg.cam, cfg.image_size, cfg.fit,
        getattr(cfg, "crop_bottom", 0.0), run_dir=run_dir, cam=cfg.cam,
        cache_dir=getattr(cfg, "cache_dir", "cache"),
        cache_frames=getattr(cfg, "cache_frames", False),
    )
    n = min(len(frames), len(attitudes))
    frames, attitudes, image_stats = frames[:n], attitudes[:n], image_stats[:n]
    temporal_features = None
    if getattr(cfg, "use_temporal_spectral", False):
        from .temporal_features import load_or_build
        temporal_features = load_or_build(
            run_dir, frames, dt, cfg.image_size, cfg.sequence_length, cfg.stride,
            getattr(cfg, "crop_bottom", 0.0), cfg.cam,
            getattr(cfg, "cache_dir", "cache"),
        )

    detail = {}
    z = None
    grid_path = run_dir / "truth" / "grid.json"
    if grid_path.exists():
        grid = json.loads(grid_path.read_text(encoding="utf-8"))
        zbin = run_dir / "truth" / "Z_meters.bin"
        if zbin.exists():
            z = np.fromfile(zbin, dtype="<f4").reshape(
                grid["count"], grid["ny"], grid["nx"]).astype(np.float64)
            z = z[:n]

    stats_path = run_dir / "truth" / "stats.json"
    hs_grid_var = float(json.loads(stats_path.read_text(encoding="utf-8"))["hs_full_m"]) \
        if stats_path.exists() else 0.0
    if hs_grid_var == 0.0 and z is not None:
        # 没跑过 tools/build_dataset.py（没有 stats.json）时，直接从真值网格算
        hs_grid_var = labeling.grid_hs(z)

    # 定点虚拟浮标的垂荡时序（本次导出若带了 truth/buoy.json）
    buoy_heave, buoy_dt = None, dt
    buoy_path = run_dir / "truth" / "buoy.json"
    if buoy_path.exists():
        bj = json.loads(buoy_path.read_text(encoding="utf-8"))
        rows = []
        for r in bj.get("heave_m", []):
            if r and all(isinstance(v, (int, float)) for v in r):
                rows.append([float(v) for v in r])
        if rows:
            buoy_heave = np.asarray(rows, dtype=np.float64)      # [count, n_buoys]
            buoy_dt = float(bj.get("dt_s", dt))
            detail["buoy_world_xz"] = bj.get("world_xz")

    # 浮标位置（用于阵列反演）
    buoy_pos = np.asarray(detail.get("buoy_world_xz") or [], dtype=np.float64)

    # ---- Hs / Tp：优先用浮标阵列的谱估计 ----
    arr_est = None
    if buoy_heave is not None and buoy_pos.ndim == 2 and buoy_heave.shape[0] >= 64:
        from .array_truth import estimate_from_array
        arr_est = estimate_from_array(buoy_heave, buoy_pos, buoy_dt)
        tgt_hs = float(arr_est["hs_m"])
        tgt_tp = float(arr_est["tp_s"])
        detail["array_est"] = arr_est
        detail["label_source"] = "buoy array (spectral Hs/Tp)"
    else:
        # 退化路径：单点浮标或真值网格
        if buoy_heave is not None and buoy_heave.shape[0] >= 16:
            hs_list = [labeling.spectral_hs(buoy_heave[:, k], 1.0 / buoy_dt)["hs"]
                       for k in range(buoy_heave.shape[1])]
            hs_list = [v for v in hs_list if v > 0]
            tgt_hs = float(np.median(hs_list)) if hs_list else hs_grid_var
            tp_list = [labeling.spectral_hs(buoy_heave[:, k], 1.0 / buoy_dt)["tp"]
                       for k in range(buoy_heave.shape[1])]
            tp_list = [v for v in tp_list if v > 0]
            tgt_tp = float(np.median(tp_list)) if tp_list else 0.0
            detail["label_source"] = "single buoy (spectral)"
        else:
            tgt_hs = hs_grid_var
            tgt_tp = 0.0
            detail["label_source"] = "grid variance (fallback)"

    # ---- 波向真值：直接取仿真设定值（方案 A）----
    tgt_dir_deg = float(params.get("SIM2WASS_WIND_DIR", 0.0))
    detail["direction_source"] = "simulation WIND_DIR (world frame, propagation)"
    sea_state_group_id = _stable_group_id(params, name)
    detail["sea_state_group_id"] = sea_state_group_id
    detail["commanded_speed_mps"] = _float_param(params, "SIM2WASS_SPEED")
    detail["wave_direction_deg"] = tgt_dir_deg
    detail["group_params"] = {
        k: params.get(k) for k in (
            "SIM2WASS_TP", "SIM2WASS_WIND_SPEED", "SIM2WASS_SPECTRUM_SIGMA",
            "SIM2WASS_WAVE_WEIGHT", "SIM2WASS_SEED",
        ) if params.get(k) is not None
    }

    # ---- 可选：外部标签覆盖（用于船速研究集：海况不变，但高速时浮标会飘出查询域）----
    labels_path = run_dir / "truth" / "labels.json"
    if labels_path.exists():
        ov = json.loads(labels_path.read_text(encoding="utf-8"))
        tgt_hs = float(ov.get("hs_m", tgt_hs))
        tgt_tp = float(ov.get("tp_s", tgt_tp))
        tgt_dir_deg = float(ov.get("direction_deg", tgt_dir_deg))
        detail["label_source"] = "truth/labels.json (reference sea state)"
    else:
        # 首次计算后缓存，避免每次训练都重跑阵列谱估计
        labels_path.parent.mkdir(parents=True, exist_ok=True)
        labels_path.write_text(json.dumps({
            "hs_m": tgt_hs, "tp_s": tgt_tp, "direction_deg": tgt_dir_deg,
            "source": detail.get("label_source", "computed"),
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---- 船速（世界系 vx, vz）：供网络做遭遇频率修正 ----
    surge = np.asarray([p["boat_pose"].get("surge_m", 0.0) for p in poses], dtype=np.float64)
    sway = np.asarray([p["boat_pose"].get("sway_m", 0.0) for p in poses], dtype=np.float64)
    velocities = np.zeros((n, 2), dtype=np.float32)
    if n >= 2:
        velocities[:-1, 0] = np.diff(surge) / dt
        velocities[:-1, 1] = np.diff(sway) / dt
        velocities[-1] = velocities[-2]

    detail.update({
        "hs_grid_var": hs_grid_var,
        "heave_std": float(np.std([p["boat_pose"].get("heave_m", 0.0) for p in poses])),
    })

    return RunData(
        run_id=name, name=name, dt=dt,
        attitudes=attitudes, frames=frames, velocities=velocities,
        image_stats=image_stats, sea_state_group_id=sea_state_group_id,
        temporal_features=temporal_features,
        tgt_hs=tgt_hs, tgt_tp=tgt_tp, tgt_dir_deg=tgt_dir_deg,
        recorded_at=str(params.get("_recorded_at", "")),
        label_detail=detail,
        path=str(run_dir), n_frames=int(n),
    )


@dataclass
class WindowIndex:
    run_idx: int
    start: int


class WindowDataset(Dataset):
    """每个样本 = T 帧图像 + T 帧运动学(8维) + 四维标签。

    运动学 = [sin/cos(roll,pitch,yaw), vx, vz]
    标签   = [Hs, Tp, sin(dir), cos(dir)]
    """

    def __init__(self, runs: list[RunData], windows: list[WindowIndex], cfg: ViAtConfig):
        self.runs = runs
        self.windows = windows
        self.cfg = cfg
        self.T = cfg.sequence_length

    def __len__(self) -> int:
        return len(self.windows)

    def __getitem__(self, i: int):
        w = self.windows[i]
        run = self.runs[w.run_idx]
        s = w.start
        imgs = run.frames[s:s + self.T]                       # [T,3,S,S] uint8
        atts = run.attitudes[s:s + self.T]                    # [T,3]
        vel = run.velocities[s:s + self.T]                    # [T,2]
        x = torch.from_numpy(np.array(imgs, dtype=np.float32, copy=True)).div_(255.0)
        parts = [np.sin(atts), np.cos(atts)]
        if self.cfg.use_velocity:
            parts.append(vel)
        kin = np.concatenate(parts, axis=1).astype(np.float32)
        # 图像物理统计量（窗口级）：梯度能量 / 亮度 / 对比度
        if getattr(self.cfg, "use_image_stats", True):
            st = np.asarray(run.image_stats[s:s + self.T], dtype=np.float64)
            px = self.T * self.cfg.image_size * self.cfg.image_size
            mean = st[:, 1].sum() / px
            second = st[:, 2].sum() / px
            std = np.sqrt(max(second - mean * mean, 0.0))
            stats = torch.tensor([st[:, 0].mean(), mean, std], dtype=torch.float32)
            kin = np.concatenate([kin, np.tile(stats.numpy(), (self.T, 1))], axis=1)
        if getattr(self.cfg, "use_orientation", True):
            g = torch.from_numpy(imgs).float().mean(dim=1) / 255.0   # [T,S,S]
            gx = g[:, :, 1:] - g[:, :, :-1]
            gy = g[:, 1:, :] - g[:, :-1, :]
            gx = gx[:, :-1, :]
            gy = gy[:, :, :-1]
            wt = torch.sqrt(gx * gx + gy * gy) + 1e-8
            th = torch.atan2(gy, gx)
            C = (wt * torch.cos(2 * th)).sum() / wt.sum()
            S = (wt * torch.sin(2 * th)).sum() / wt.sum()
            ori = torch.tensor([C, S, torch.sqrt(C * C + S * S)], dtype=torch.float32)
            kin = np.concatenate([kin, np.tile(ori.numpy(), (self.T, 1))], axis=1)
        if getattr(self.cfg, "use_temporal_spectral", False):
            if run.temporal_features is None:
                raise RuntimeError(f"{run.name} 缺少 temporal feature cache")
            wi = s // max(1, self.cfg.stride)
            freq = run.temporal_features[wi]
            kin = np.concatenate([kin, np.tile(freq, (self.T, 1))], axis=1)
        a = torch.from_numpy(np.ascontiguousarray(kin))
        n_kin = 8 if self.cfg.use_velocity else 6
        n_img = (3 if getattr(self.cfg, "use_image_stats", True) else 0) + \
                (3 if getattr(self.cfg, "use_orientation", True) else 0) + \
                (self.cfg.temporal_features
                 if getattr(self.cfg, "use_temporal_spectral", False) else 0)
        if self.cfg.ablate == "image_only":
            a = a.clone()
            a[:, :n_kin] = 0                 # 屏蔽姿态/速度，保留图像统计量
        elif self.cfg.ablate == "kinematics_only":
            x = torch.zeros_like(x)          # 屏蔽图像，只留运动学
            if n_img:
                a = a.clone()
                a[:, -n_img:] = 0            # 图像统计量/方向也来自图像，必须清掉
        rad = np.radians(run.tgt_dir_deg)
        y = torch.tensor([run.tgt_hs, run.tgt_tp, np.sin(rad), np.cos(rad)],
                         dtype=torch.float32)
        return x, a, y, w.run_idx


def build_windows(runs: list[RunData], cfg: ViAtConfig) -> list[WindowIndex]:
    """把每个海况切成若干重叠窗口（论文 2.4 的滑窗思路）。"""
    T, S = cfg.sequence_length, max(1, cfg.stride)
    windows: list[WindowIndex] = []
    for ri, run in enumerate(runs):
        for start in range(0, run.n_frames - T + 1, S):
            windows.append(WindowIndex(ri, start))
    return windows


def load_runs(run_dirs, cfg: ViAtConfig) -> list[RunData]:
    return [load_run(d, cfg) for d in run_dirs]


def default_dataset_dirs(root: str | Path = ".", pattern: str = "paperb_run_*") -> list[Path]:
    """默认取 datasets/ 下匹配 pattern 的目录。"""
    base = Path(root) / "datasets"
    return sorted(p for p in base.glob(pattern) if (p / "manifest.json").exists())
