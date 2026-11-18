"""WASS 流程封装。

本模块不依赖任何 GUI 框架，可单独在命令行里调用与测试。
所有耗时的外部命令都通过 subprocess 跑，并把 stdout/stderr 逐行回调给 on_line。

五个入口与脚本/工具的对应关系：
  build_dataset  -> tools/build_dataset.py
  reconstruct    -> scripts/run_wass_sequence.sh
  grid           -> thirdparty/wass/gridding 的 wassgridsurface（setup + grid）
  compare        -> scripts/compare_result.py 的 hs_of / cut_lateral
  sweep          -> 复用 reconstruct + grid + compare
"""

from __future__ import annotations

import itertools
import json
import os
import select
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
WASS_BUILD = ROOT / "stripwass" / "build"
GRIDDING = ROOT / "thirdparty" / "wass" / "gridding"
RUN_WASS = ROOT / "scripts" / "run_wass_sequence.sh"
CONFIGS = ROOT / "configs"
DEFAULT_SIM_CONFIG = CONFIGS / "sim.env"
UNITY_BIN = Path.home() / "Unity/Hub/Editor/2022.3.61f1/Editor/Unity"
UNITY_PROJECT = ROOT / "sim"
LOGS = ROOT / "logs"

# 用当前解释器（conda 环境里的 python）去跑 wassgridsurface，保证依赖一致
PYTHON = sys.executable

LineFn = Callable[[str], None]


def _run(cmd: list[str], cwd: Path, on_line: LineFn | None,
         cancel: Callable[[], bool] | None = None,
         env: dict[str, str] | None = None) -> int:
    """跑一个命令，把 stdout/stderr 逐段回调。返回退出码。

    注意：run_wass_sequence.sh 用 `\r` 输出进度（不带换行），
    所以这里按字节块读取、同时以 `\r` 和 `\n` 分段，否则进度行会被吞掉。
    """
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
    )
    buf = ""
    # 不能只等 EOF 就收工：Unity 会派生一个长期存活的后台进程
    # （UnityPackageManager），它继承了我们的 stdout 管道，于是即使 Unity 自己
    # 已经退出，管道也不会 EOF，读循环会一直挂住。所以以"子进程是否退出"为准，
    # 退出后再给一小段宽限期把残留输出排空。
    exited_reads = 0
    while True:
        if cancel is not None and cancel():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            if on_line:
                on_line("[已取消]")
            proc.stdout.close()
            return -9

        # 用 select 带超时地等输出，让取消信号在无输出的长任务里也能及时生效
        ready, _, _ = select.select([proc.stdout], [], [], 0.5)
        if not ready:
            if proc.poll() is not None:
                exited_reads += 1
                if exited_reads >= 4:   # 已退出 2 秒还读不到 EOF，认定是残留管道
                    break
            continue
        exited_reads = 0
        # 必须用 os.read 直接读文件描述符：proc.stdout 是带缓冲的文件对象，
        # 它的 read(n) 会一直等到读满 n 字节或遇到 EOF 才返回。
        # Unity 那种"子进程退了但后台进程还占着管道"的情况下永远等不到 EOF，
        # 于是一行日志都出不来、整个界面卡死。
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        buf += chunk.decode("utf-8", "replace")
        while "\r" in buf or "\n" in buf:
            idx = min(i for i in (buf.find("\r"), buf.find("\n")) if i >= 0)
            line, buf = buf[:idx], buf[idx + 1 :]
            if line.strip() and on_line:
                on_line(line.rstrip("\r\n"))
    if buf.strip() and on_line:
        on_line(buf.rstrip("\r\n"))
    rc = proc.wait()
    proc.stdout.close()
    return rc


def _read_ini_kv(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _write_ini_kv(path: Path, kv: dict[str, str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"{k}={v}" for k, v in kv.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 步骤 0：仿真导出（Unity 侧）
# ---------------------------------------------------------------------------

# 参数文件 configs/sim.env 里的顺序 = 界面表单的顺序
SIM_KEYS = [
    "SIM2WASS_BASELINE", "SIM2WASS_CAMY", "SIM2WASS_CAMZ", "SIM2WASS_PITCH",
    "SIM2WASS_WIND_SPEED", "SIM2WASS_WIND_DIR",
    "SIM2WASS_SUN_ELEV", "SIM2WASS_SUN_AZIM",
    "SIM2WASS_NORM_STRENGTH", "SIM2WASS_NORM_SCALE",
    "SIM2WASS_SPEED", "SIM2WASS_FRAMES", "SIM2WASS_DT", "SIM2WASS_WARMUP",
    "SIM2WASS_RUNNAME",
    "SIM2WASS_TRUTH_FWD", "SIM2WASS_TRUTH_SIZEX", "SIM2WASS_TRUTH_SIZEY",
    "SIM2WASS_TRUTH_NX", "SIM2WASS_TRUTH_NY",
]


def load_sim_config(path: Path | None = None) -> dict[str, str]:
    return _read_ini_kv(path or DEFAULT_SIM_CONFIG)


def update_sim_config(kv: dict[str, str], path: Path | None = None) -> Path:
    """就地改写参数文件里已有的键，保留注释、空行与原有顺序。

    参数文件里写了几十行中文注释，直接整体重写会把它们全冲掉，
    所以只替换命中行，新键追加到末尾。
    """
    path = path or DEFAULT_SIM_CONFIG
    remaining = dict(kv)
    out: list[str] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if s.startswith("#") or "=" not in s:
            out.append(raw)
            continue
        key = s.split("=", 1)[0].strip()
        if key in remaining:
            out.append(f"{key}={remaining.pop(key)}")
        else:
            out.append(raw)
    if remaining:
        out += ["", "# 由界面追加的参数"]
        out += [f"{k}={v}" for k, v in remaining.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path


def _sim_env(cfg: dict[str, str]) -> dict[str, str]:
    env = dict(os.environ)
    env.update({k: str(v) for k, v in cfg.items() if k.startswith("SIM2WASS_")})
    return env


def unity_guard() -> str | None:
    """跑 Unity 批处理之前的前置检查。返回 None 表示可以跑，否则返回错误原因。"""
    if not UNITY_BIN.is_file():
        return f"找不到 Unity 编辑器：{UNITY_BIN}"
    try:
        ps = subprocess.run(["ps", "-eo", "args="], capture_output=True, text=True).stdout
    except OSError:
        ps = ""
    for line in ps.splitlines():
        if "Editor/Unity" in line and str(UNITY_PROJECT) in line:
            return ("已有一个 Unity 实例占着本工程（多半是你手动打开的编辑器）。\n"
                    "批处理导出需要独占工程，请先关掉那个窗口再试。")
    return None


def clear_stale_unity_lock(on_line: LineFn | None = None) -> None:
    """清掉上次批处理被强杀留下的锁文件。调用前必须先确认没有 Unity 在跑。"""
    lock = UNITY_PROJECT / "Temp" / "UnityLockfile"
    if not lock.exists():
        return
    LOGS.mkdir(parents=True, exist_ok=True)
    dst = LOGS / f"UnityLockfile.stale.{int(lock.stat().st_mtime)}"
    shutil.move(str(lock), str(dst))
    if on_line:
        on_line(f"[清理] 残留的 Unity 锁文件已挪到 {dst}")


def _unity_cmd(method: str, batchmode: bool) -> list[str]:
    cmd = [str(UNITY_BIN)]
    if batchmode:
        cmd += ["-batchmode", "-quit"]
    cmd += ["-projectPath", str(UNITY_PROJECT),
            "-executeMethod", f"Sim2Wass.EditorTools.BuildPaperBScene.{method}",
            "-logFile", "-"]
    return cmd


def save_run_params(dataset: Path, cfg: dict[str, str], source: Path | None = None) -> Path:
    """把这次生效的参数写进数据集目录，保证以后查得回"这份数据是怎么来的"。"""
    import datetime

    dataset.mkdir(parents=True, exist_ok=True)
    if source is not None and source.is_file():
        shutil.copyfile(source, dataset / "sim.env")
    payload = {k: cfg.get(k, "") for k in SIM_KEYS}
    payload["_recorded_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    (dataset / "params.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dataset / "params.json"


def sim_export(
    cfg: dict[str, str],
    steps: tuple[str, ...] = ("build", "record"),
    on_line: LineFn | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """跑「构建场景 -> 记录数据」。steps 可取 ("build",) / ("record",) / 两者。"""
    err = unity_guard()
    if err:
        raise RuntimeError(err)
    clear_stale_unity_lock(on_line)

    env = _sim_env(cfg)
    env.setdefault("DISPLAY", ":1")
    run_name = cfg.get("SIM2WASS_RUNNAME", "run_000")
    frames = cfg.get("SIM2WASS_FRAMES", "?")

    if "build" in steps:
        if on_line:
            on_line("[1/2] 构建场景（参数在这一步写进 PaperB.unity）")
        rc = _run(_unity_cmd("Build", batchmode=True), ROOT, on_line, cancel, env)
        if rc != 0:
            return rc

    if "record" in steps:
        if on_line:
            on_line(f"[2/2] 导出数据：{frames} 帧 -> datasets/{run_name}"
                    "（会开一个 Unity 窗口，跑完自动退出，期间别关它）")
        rc = _run(_unity_cmd("RunRecord", batchmode=False), ROOT, on_line, cancel, env)
        if rc != 0:
            return rc

    save_run_params(ROOT / "datasets" / run_name, cfg, DEFAULT_SIM_CONFIG)
    if on_line:
        on_line(f"[参数] 已写入 datasets/{run_name}/params.json")
    return 0


# ---------------------------------------------------------------------------
# 步骤 1：数据集整理
# ---------------------------------------------------------------------------


def build_dataset(run_dir: Path, on_line: LineFn | None = None,
                  cancel: Callable[[], bool] | None = None) -> int:
    """等价于 `python tools/build_dataset.py <run_dir>`。"""
    return _run([PYTHON, str(ROOT / "tools" / "build_dataset.py"), str(run_dir)], ROOT, on_line, cancel)


# ---------------------------------------------------------------------------
# 步骤 2：WASS 立体重建
# ---------------------------------------------------------------------------


def load_stereo_config(dataset: Path) -> dict[str, str]:
    return _read_ini_kv(dataset / "config" / "stereo_config.txt")


def reconstruct(
    dataset: Path,
    out_dir: Path,
    frames: int,
    overrides: dict[str, str] | None = None,
    on_line: LineFn | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """跑 prepare+stereo。overrides 覆盖数据集自带的 stereo_config.txt。"""
    base = _read_ini_kv(dataset / "config" / "stereo_config.txt")
    cfg = dict(base)
    cfg.update(overrides or {})

    # 覆盖配置写到 out_dir 下的临时文件，绝不修改数据集
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = out_dir / "_stereo_config_override.txt"
    _write_ini_kv(cfg_path, cfg)

    cmd = [str(RUN_WASS), str(dataset), str(out_dir), str(frames), str(cfg_path)]
    return _run(cmd, ROOT, on_line, cancel)


# ---------------------------------------------------------------------------
# 步骤 3：网格化
# ---------------------------------------------------------------------------


@dataclass
class GridConfig:
    area_center_x: float = 0.0
    area_center_y: float = -20.0
    area_size: float = 30.0
    n: int = 256


def grid(
    run_dir: Path,
    out_dir: Path,
    cfg: GridConfig,
    baseline: float,
    fps: float,
    image_width: int,
    image_height: int,
    on_line: LineFn | None = None,
    cancel: Callable[[], bool] | None = None,
) -> int:
    """先 setup 再 grid，在 out_dir 下产出 config.mat 与 gridded.nc。"""
    # wassgridsurface 的 cwd 是 GRIDDING，相对路径会从那里解析，必须转成绝对路径
    run_dir = run_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    gridconfig = out_dir / "gridconfig.txt"
    gridconfig.write_text(
        "[Area]\n"
        f"area_center_x={cfg.area_center_x}\n"
        f"area_center_y={cfg.area_center_y}\n"
        f"area_size={cfg.area_size}\n"
        f"N={cfg.n}\n",
        encoding="utf-8",
    )

    workdir = run_dir / "output"
    common = [str(workdir), str(out_dir), "-b", str(baseline), "-f", str(fps),
              "-Iw", str(image_width), "-Ih", str(image_height)]

    rc = _run([PYTHON, "-m", "wassgridsurface", *common, "--action", "setup",
               "--gridconfig", str(gridconfig)], GRIDDING, on_line, cancel)
    if rc != 0:
        return rc
    return _run([PYTHON, "-m", "wassgridsurface", *common, "--action", "grid",
                 "--gridsetup", str(out_dir / "config.mat")], GRIDDING, on_line, cancel)


# ---------------------------------------------------------------------------
# 步骤 4：对比
# ---------------------------------------------------------------------------


@dataclass
class CompareResult:
    truth_hs: float
    recon_hs: float
    deviation_pct: float
    near: float
    far: float
    lat_lo: float
    lat_hi: float
    target_dx: float


def compare(truth_nc: Path, recon_nc: Path, near: float = 15.0, far: float = 35.0) -> CompareResult:
    import importlib.util

    spec = importlib.util.spec_from_file_location("compare_result", ROOT / "scripts" / "compare_result.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 先探明两者的覆盖范围，再取公共区域
    _, _, tf0, tf1, tl0, tl1 = mod.hs_of(str(truth_nc), near, far, None, "truth")
    _, _, rf0, rf1, rl0, rl1 = mod.hs_of(str(recon_nc), near, far, None, "wass")
    near_c = max(near, tf0, rf0)
    far_c = min(far, tf1, rf1)
    lat_lo = max(tl0, rl0)
    lat_hi = min(tl1, rl1)

    # 以真值网格步长为统一分辨率
    import netCDF4 as nc
    import numpy as np

    with nc.Dataset(str(truth_nc)) as ds:
        xt = np.array(ds.variables["X_grid"][:]) / 1000.0
    target_dx = float(abs(xt[0, 1] - xt[0, 0]))

    hs_t, _ = mod.cut_lateral(str(truth_nc), "truth", near_c, far_c, lat_lo, lat_hi, target_dx)
    hs_r, _ = mod.cut_lateral(str(recon_nc), "wass", near_c, far_c, lat_lo, lat_hi, target_dx)

    dev = abs(hs_r - hs_t) / hs_t * 100.0 if hs_t > 0 else float("nan")
    return CompareResult(hs_t, hs_r, dev, near_c, far_c, lat_lo, lat_hi, target_dx)


# ---------------------------------------------------------------------------
# 步骤 5：参数扫描
# ---------------------------------------------------------------------------


@dataclass
class SweepRow:
    params: dict[str, str] = field(default_factory=dict)
    match_time_median_s: float = float("nan")
    truth_hs: float = float("nan")
    recon_hs: float = float("nan")
    deviation_pct: float = float("nan")


def expand_param_grid(param_grid: dict[str, list[str]]) -> list[dict[str, str]]:
    """把 {参数: [候选值,...]} 展开成笛卡尔积。"""
    if not param_grid:
        return [{}]
    keys = list(param_grid)
    combos = []
    for values in itertools.product(*(param_grid[k] for k in keys)):
        combos.append(dict(zip(keys, values)))
    return combos


def sweep(
    dataset: Path,
    frames: int,
    param_grid: dict[str, list[str]],
    grid_cfg: GridConfig,
    near: float,
    far: float,
    on_row: Callable[[SweepRow], None] | None = None,
    on_line: LineFn | None = None,
    keep_intermediate: bool = True,
    cancel: Callable[[], bool] | None = None,
) -> list[SweepRow]:
    """对笛卡尔积里的每组参数跑「重建 → 网格化 → 对比」。"""
    import re

    on_line = on_line or (lambda _s: None)

    truth_nc = dataset / "truth" / "gridded.nc"
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    baseline = float(manifest["baseline_m"])
    fps = float(manifest["fps"])
    iw = int(manifest["image_width"])
    ih = int(manifest["image_height"])

    rows: list[SweepRow] = []
    sweep_root = dataset.parent / "runs" / "sweep"
    for i, combo in enumerate(expand_param_grid(param_grid)):
        tag = "_".join(f"{k}{v}" for k, v in combo.items()) or "base"
        run_dir = sweep_root / f"{i:03d}_{tag}"
        on_line(f"[扫描 {i+1}] 参数 {combo}")

        rc = reconstruct(dataset, run_dir, frames, combo, on_line, cancel)
        if rc != 0:
            rows.append(SweepRow(params=combo))
            if on_row:
                on_row(rows[-1])
            continue

        # 匹配耗时中位数：跳过首帧（含先验初始化）
        times = []
        for log in sorted(run_dir.glob("output/*_wd/wass_stereo_log.txt")):
            text = log.read_text(encoding="utf-8", errors="ignore")
            m = re.search(r"Strip-wise Stereo\s*\|\s*([0-9.]+)", text)
            if m:
                times.append(float(m.group(1)))
        time_med = float(sorted(times[1:])[len(times[1:]) // 2]) if len(times) > 1 else float("nan")

        grid_dir = run_dir / "grid"
        rc = grid(run_dir, grid_dir, grid_cfg, baseline, fps, iw, ih, on_line, cancel)
        recon_nc = grid_dir / "gridded.nc"
        if rc != 0 or not recon_nc.exists():
            rows.append(SweepRow(params=combo, match_time_median_s=time_med))
            if on_row:
                on_row(rows[-1])
            continue

        res = compare(truth_nc, recon_nc, near, far)
        rows.append(SweepRow(combo, time_med, res.truth_hs, res.recon_hs, res.deviation_pct))
        if on_row:
            on_row(rows[-1])

    return rows


def rows_to_jsonable(rows: list[SweepRow]) -> list[dict]:
    return [asdict(r) for r in rows]
