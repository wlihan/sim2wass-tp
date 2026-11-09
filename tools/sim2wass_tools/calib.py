"""生成 WASS 的标定文件。

文件名与要求来自 WASS 源码（src/wass_prepare/wass_prepare.cpp）：
  intrinsics_00.xml / intrinsics_01.xml   必需，3x3
  distortion_00.xml / distortion_01.xml   可选，缺失则按全零处理（5x1）
  ext_R.xml                               3x3
  ext_T.xml                               3x1

注意：WASS 用 cv::FileStorage 的 getFirstTopLevelNode() 读取，**只取第一个顶层节点，
节点名不影响解析**。这里仍沿用 WASS 自己的命名习惯（intr / dist / R / T）以便对照。
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np


def _write_matrix(path: Path, name: str, mat: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fs = cv2.FileStorage(str(path), cv2.FILE_STORAGE_WRITE)
    if not fs.isOpened():
        raise RuntimeError(f"无法写入 {path}")
    fs.write(name, np.asarray(mat, dtype=np.float64))
    fs.release()


def intrinsics_from_model(model: dict) -> np.ndarray:
    return np.array(
        [
            [model["fx"], 0.0, model["cx"]],
            [0.0, model["fy"], model["cy"]],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def write_calibration(run_dir: Path, manifest: dict) -> dict:
    """按 manifest 写出 WASS 标定目录，返回一份摘要。"""
    run_dir = Path(run_dir)
    cfg = run_dir / "config"

    K = intrinsics_from_model(manifest)
    dist = np.zeros((5, 1), dtype=np.float64)

    baseline = float(manifest["baseline_m"])
    # ext_T 的符号约定（**说明书 SIM2WASS_BRIEF.md 写反了，这里以 WASS 源码为准**）
    #
    # 判据来自 wass_stereo.cpp 的 rectify()：
    #     if( env.T.at<double>(0) > 0 )  ->  "CAM1 (L) --------- CAM0 (R)"
    # 即 WASS 认为 T.x > 0 时 **cam0 是右相机**，也就是
    #     ext_T = cam0 在 cam1 坐标系中的位置
    #
    # 我们的相机支架上 cam0 在 -B/2（左）、cam1 在 +B/2（右），
    # 所以 cam0 相对 cam1 的位置是 x = -B，即 ext_T = [-B, 0, 0]。
    #
    # 若写成 +B（说明书的说法），WASS 会判定左右颠倒，得到负视差；
    # 而 SGBM 只搜索正视差，结果是视差图退化成噪声、点云碎裂、平面拟合失败。
    # 实测：写 +B 时最大连通域 2194 px（占 0.8%）、RANSAC 失败；
    #       写 -B 时最大连通域 1,771,950 px（占 98.4%）、平面拟合成功。
    ext_r = np.eye(3, dtype=np.float64)
    ext_t = np.array([[-baseline], [0.0], [0.0]], dtype=np.float64)

    _write_matrix(cfg / "intrinsics_00.xml", "intr", K)
    _write_matrix(cfg / "intrinsics_01.xml", "intr", K)
    _write_matrix(cfg / "distortion_00.xml", "dist", dist)
    _write_matrix(cfg / "distortion_01.xml", "dist", dist)
    _write_matrix(cfg / "ext_R.xml", "R", ext_r)
    _write_matrix(cfg / "ext_T.xml", "T", ext_t)

    return {
        "calibdir": str(cfg),
        "fx": manifest["fx"],
        "fy": manifest["fy"],
        "cx": manifest["cx"],
        "cy": manifest["cy"],
        "baseline_m": baseline,
    }


def load_manifest(run_dir: Path) -> dict:
    return json.loads((Path(run_dir) / "manifest.json").read_text(encoding="utf-8"))


# 与官方 WASS 默认值一致的立体匹配配置（取自 wass_stereo.cpp 的 INCFG_REQUIRE）。
# 官方随数据分发的 stereo_config.txt 里这些行都是注释掉的，即走源码默认值。
# 官方数据用这套参数得到 99% 的连通域与成功的平面拟合。
STEREO_CONFIG = """\
# WASS 立体匹配配置（sim2wass 生成）
# 取值依据：wass_stereo.cpp 中 INCFG_REQUIRE 的默认值 + 官方随数据分发的 stereo_config.txt

# DENSE_SCALE 不能等于 1.0 以外的“未设置”状态：
# 原版 wass_stereo 在 sgbm_dense_stereo() 里只写了 scale>1.0 与 scale<1.0 两个分支，
# 等于 1.0 时输入图像从未被赋值，随后 resize 得到 0x0 抛异常。
# sim2wass 的 stripwass 构建里已补上恒等分支，故此处可安全使用 1。
DENSE_SCALE=1

MIN_DISPARITY=1
MAX_DISPARITY=640
WINSIZE=13

# 官方 stereo_config.txt 里还有 DISPARITY_OFFSET=-160，那是为 Acqua Alta
# 那套相机标定的残余发散做的补偿；我们的仿真相机光轴严格平行，故不设。
"""


def write_stereo_config(run_dir: Path) -> Path:
    """写出立体匹配配置，使数据集自包含、可被 WASS 直接消费。"""
    cfg = Path(run_dir) / "config" / "stereo_config.txt"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(STEREO_CONFIG, encoding="utf-8")
    return cfg
