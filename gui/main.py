"""WASS 流程桌面工具 —— 主界面。"""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure

from . import pipeline, viz
from .widgets import LogPane, TaskThread

ROOT = Path(__file__).resolve().parents[1]
DATASETS = ROOT / "datasets"
RUNS = ROOT / "runs"

# 重建表单里展示的立体匹配参数（只挑关键的，避免表单过长）
STEREO_KEYS = [
    "STRIP_ENABLED", "STRIP_N", "STRIP_KS", "STRIP_DOWNSAMPLE", "STRIP_OVERLAP",
    "STRIP_CONSISTENCY_THRESHOLD", "STRIP_GRADIENT_THRESHOLD", "STRIP_RMIN",
    "STRIP_SIGMA_MAX_REL", "STRIP_PARTITION_STRATEGY",
    "MIN_DISPARITY", "MAX_DISPARITY", "WINSIZE", "DENSE_SCALE",
]

SWEEP_KEYS = ["STRIP_N", "STRIP_KS", "STRIP_DOWNSAMPLE", "STRIP_SIGMA_MAX_REL", "STRIP_OVERLAP"]

# 仿真页的表单：分组 -> [(参数名, 中文标签, 提示)]
# 顺序与 configs/sim.env 一致，方便两边对照着看。
SIM_FIELDS = [
    ("观测几何（决定看到哪片水、深度分辨率多高）", [
        ("SIM2WASS_BASELINE", "双目基线 (m)",
         "直接决定深度分辨率 ΔZ = Z²/(f·B)·Δd。太小远处全是噪声，太大匹配不上。\n"
         "论文 B 用 1.87~2.55 m；本工程实测 0.8 m 不够用（可用距离上限仅 12 m）。"),
        ("SIM2WASS_CAMY", "相机高度 (m)", "相机在船体局部坐标里的高度。抬高能看见更近水面，但船体更易入画。"),
        ("SIM2WASS_CAMZ", "相机前后 (m)", "沿船头方向的位置（+Z 为船头）。"),
        ("SIM2WASS_PITCH", "俯角 (度)",
         "正 = 朝下。小俯角看得远但深度误差大，大俯角看得近但船体遮挡。\n"
         "当前 32° 是实测选定值：覆盖约 6~30 m，船体零遮挡。"),
    ]),
    ("海况与光照（决定水面纹理够不够匹配）", [
        ("SIM2WASS_WIND_SPEED", "风速 (km/h)",
         "波谱能量由风速注入，这是控制浪高最直接的旋钮，范围 0~150。\n"
         "150 是 Crest 演示场景原本的全局风速，保持它 = 不改海况。"),
        ("SIM2WASS_WIND_DIR", "主浪向 (度)", "从 +X 轴起算，-180~180。"),
        ("SIM2WASS_SUN_ELEV", "太阳高度角 (度)", "抬高能把镜面反射从地平线铺开，消除过曝白带。"),
        ("SIM2WASS_SUN_AZIM", "太阳方位角 (度)", "决定太阳从哪个方向照过来。"),
        ("SIM2WASS_NORM_STRENGTH", "法线强度", "调大让水面出现高频明暗，SGBM 才有东西可匹配；过大会变噪点。"),
        ("SIM2WASS_NORM_SCALE", "法线尺度", "细节法线的重复频率。"),
    ]),
    ("记录（导出多少帧、多久一帧）", [
        ("SIM2WASS_SPEED", "船速 (m/s)", "沿预建缓弧路径行进的速度。"),
        ("SIM2WASS_FRAMES", "帧数", "论文 B 用 300 帧；验证阶段 32 帧够算 Hs。"),
        ("SIM2WASS_DT", "采样周期 (s)", "0.5 = 2 Hz，论文 B 的采集频率。决定能解析的最高频率 1/(2·DT)。"),
        ("SIM2WASS_WARMUP", "预热帧数", "开始记录前空跑多少帧，等海面与船体稳定。"),
        ("SIM2WASS_RUNNAME", "输出目录名", "落在 datasets/<这个名字>/，别和已有数据集重名。"),
    ]),
    ("波面真值网格（评价重建精度的基准）", [
        ("SIM2WASS_TRUTH_FWD", "网格中心前向距离 (m)",
         "硬约束：TRUTH_FWD - TRUTH_SIZEX/2 >= 15，整片网格必须落在船体扰动区之外。\n"
         "船上的 SphereWaterInteraction 会把周围约 10 m 的水面抬高约 1 m，混进来会让真值虚高。"),
        ("SIM2WASS_TRUTH_SIZEX", "网格前向覆盖 (m)", "真值网格应大致落在相机有效观测区内，否则真值与重建不在看同一片水。"),
        ("SIM2WASS_TRUTH_SIZEY", "网格横向覆盖 (m)", ""),
        ("SIM2WASS_TRUTH_NX", "网格点数 NX", "点数超过 4096 会撞上 Crest 批量查询的环形缓冲上限。"),
        ("SIM2WASS_TRUTH_NY", "网格点数 NY", "同上。"),
    ]),
]


def _fmt_hs(v):
    return "—" if v is None or v != v else f"{v:.3f} m"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("sim2wass —— WASS 流程工作台")
        self.resize(1280, 820)

        self._task: TaskThread | None = None
        self._sim_edits: dict[str, QLineEdit] = {}
        self._stereo_edits: dict[str, QLineEdit] = {}
        self._sweep_edits: dict[str, QLineEdit] = {}

        central = QSplitter(Qt.Horizontal)
        self.setCentralWidget(central)

        # ---------- 左栏：数据集选择 + 步骤 ----------
        left = QWidget()
        left_layout = QVBoxLayout(left)

        top = QHBoxLayout()
        top.addWidget(QLabel("数据集:"))
        self.dataset_combo = QComboBox()
        self.dataset_combo.setEditable(True)
        self.dataset_combo.setMinimumWidth(220)
        top.addWidget(self.dataset_combo, 1)
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self._browse_dataset)
        top.addWidget(browse_btn)
        refresh_btn = QPushButton("刷新")
        refresh_btn.clicked.connect(self._refresh_datasets)
        top.addWidget(refresh_btn)
        left_layout.addLayout(top)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("运行目录:"))
        self.out_edit = QLineEdit()
        out_row.addWidget(self.out_edit, 1)
        left_layout.addLayout(out_row)

        self.steps = QTabWidget()
        left_layout.addWidget(self.steps, 1)
        self._build_step_tabs()

        self.cancel_btn = QPushButton("取消当前任务")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self._cancel_task)
        left_layout.addWidget(self.cancel_btn)

        central.addWidget(left)

        # ---------- 右栏：日志 + 结果 ----------
        right = QSplitter(Qt.Vertical)
        self.log = LogPane()
        right.addWidget(self.log)

        self.results = QTabWidget()
        self._summary_label = QLabel("尚未对比")
        self._summary_label.setAlignment(Qt.AlignTop)
        self.results.addTab(self._summary_label, "对比摘要")
        self.surface_canvas = self._make_canvas()
        self.results.addTab(self.surface_canvas, "三维波面")
        self.spectrum_canvas = self._make_canvas()
        self.results.addTab(self.spectrum_canvas, "一维谱")
        self.image_label = QLabel("无预览")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.results.addTab(self.image_label, "图像预览")
        self.sweep_table = QTableWidget()
        self.results.addTab(self.sweep_table, "扫描结果")
        right.addWidget(self.results)

        central.addWidget(right)
        central.setSizes([460, 820])

        self._refresh_datasets()
        self._on_dataset_changed()
        self.dataset_combo.currentTextChanged.connect(self._on_dataset_changed)

    # ------------------------------------------------------------------ 工具

    @staticmethod
    def _make_canvas():
        fig = Figure(figsize=(7, 4), dpi=100)
        canvas = FigureCanvasQTAgg(fig)
        return canvas

    def dataset_dir(self) -> Path | None:
        text = self.dataset_combo.currentText().strip()
        if not text:
            return None
        p = Path(text)
        return p if p.is_absolute() and p.is_dir() else DATASETS / text

    def run_dir(self) -> Path:
        name = self.out_edit.text().strip() or "run"
        p = Path(name)
        return p if p.is_absolute() else RUNS / name

    def manifest(self) -> dict:
        d = self.dataset_dir()
        if d is None:
            return {}
        p = d / "manifest.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _refresh_datasets(self):
        current = self.dataset_combo.currentText()
        self.dataset_combo.clear()
        if DATASETS.exists():
            for d in sorted(DATASETS.iterdir()):
                if (d / "manifest.json").exists():
                    self.dataset_combo.addItem(d.name)
        if current:
            self.dataset_combo.setCurrentText(current)

    def _browse_dataset(self):
        d = QFileDialog.getExistingDirectory(self, "选择数据集目录", str(DATASETS))
        if d:
            self.dataset_combo.setCurrentText(d)

    def _on_dataset_changed(self):
        d = self.dataset_dir()
        if d is None:
            return
        self.out_edit.setText(d.name + "_run")
        cfg = pipeline.load_stereo_config(d)
        for key, edit in self._stereo_edits.items():
            edit.setText(cfg.get(key, ""))
        m = self.manifest()
        if m:
            self.baseline_spin.setValue(float(m.get("baseline_m", 2.0)))
            self.fps_spin.setValue(float(m.get("fps", 2.0)))
            self.iw_spin.setValue(int(m.get("image_width", 2208)))
            self.ih_spin.setValue(int(m.get("image_height", 1242)))

    # ------------------------------------------------------------------ 任务

    def _start_task(self, fn, on_done, label: str):
        if self._task is not None and self._task.isRunning():
            QMessageBox.information(self, "任务运行中", "已有任务在运行，请先取消或等待完成。")
            return
        self.log.append(f"== {label} ==")
        self._set_running(True)
        self._task = TaskThread(fn, parent=self)
        self._task.line.connect(self.log.append)
        self._task.failed.connect(lambda msg: self._on_failed(label, msg))
        self._task.done.connect(lambda result: self._on_done(label, on_done, result))
        self._task.start()

    def _on_failed(self, label, msg):
        self.log.append(f"[{label}] 失败: {msg}")
        self._set_running(False)

    def _on_done(self, label, on_done, result):
        self.log.append(f"[{label}] 完成")
        self._set_running(False)
        if on_done:
            on_done(result)

    def _cancel_task(self):
        if self._task is not None and self._task.isRunning():
            self._task.cancel()
            self.log.append("[用户] 已请求取消…")

    def _set_running(self, running: bool):
        self.cancel_btn.setEnabled(running)

    # ------------------------------------------------------------------ 各步骤

    def _build_step_tabs(self):
        self.steps.addTab(self._build_sim_tab(), "⓪ 仿真导出")
        self.steps.addTab(self._build_dataset_tab(), "① 数据集整理")
        self.steps.addTab(self._build_reconstruct_tab(), "② 立体重建")
        self.steps.addTab(self._build_grid_tab(), "③ 网格化")
        self.steps.addTab(self._build_compare_tab(), "④ 对比")
        self.steps.addTab(self._build_sweep_tab(), "⑤ 参数扫描")

    def _tab(self, form_rows, button, button_text):
        w = QWidget()
        layout = QVBoxLayout(w)
        form = QFormLayout()
        for label, widget in form_rows:
            form.addRow(label, widget)
        layout.addLayout(form)
        layout.addWidget(button)
        layout.addStretch(1)
        button.clicked.connect(button_text)
        return w

    def _build_sim_tab(self):
        """Unity 侧参数表单：改这里 = 改 configs/sim.env。"""
        inner = QWidget()
        layout = QVBoxLayout(inner)
        cfg = pipeline.load_sim_config()
        for group_title, fields in SIM_FIELDS:
            box = QGroupBox(group_title)
            form = QFormLayout(box)
            for key, label, tip in fields:
                edit = QLineEdit(cfg.get(key, ""))
                if tip:
                    edit.setToolTip(tip)
                self._sim_edits[key] = edit
                form.addRow(label, edit)
            layout.addWidget(box)

        note = QLabel(
            "这些参数在【构建场景】那一步被写进 PaperB.unity，所以改了参数必须重新构建才生效"
            "（「构建 + 导出」会按顺序做完两件事）。\n"
            "注意：构建会覆盖场景文件，在 Unity 编辑器里手动拖出来的改动会被冲掉。")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.sim_out_label = QLabel()
        self.sim_out_label.setWordWrap(True)
        layout.addWidget(self.sim_out_label)

        save_btn = QPushButton("保存参数（写回 configs/sim.env）")
        save_btn.clicked.connect(self._save_sim_config)
        full_btn = QPushButton("构建 + 导出")
        full_btn.clicked.connect(lambda: self._run_sim(("build", "record")))
        build_btn = QPushButton("只构建场景（先看画面）")
        build_btn.clicked.connect(lambda: self._run_sim(("build",)))
        record_btn = QPushButton("只导出数据（场景没改过）")
        record_btn.clicked.connect(lambda: self._run_sim(("record",)))
        for b in (full_btn, build_btn, record_btn, save_btn):
            layout.addWidget(b)
        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        self._sim_edits["SIM2WASS_RUNNAME"].textChanged.connect(self._refresh_sim_out_label)
        self._refresh_sim_out_label()
        return scroll

    def _refresh_sim_out_label(self):
        name = self._sim_edits["SIM2WASS_RUNNAME"].text().strip() or "?"
        self.sim_out_label.setText(f"将导出到：datasets/{name}/")

    def _sim_collect(self) -> dict[str, str]:
        return {k: e.text().strip() for k, e in self._sim_edits.items() if e.text().strip()}

    def _save_sim_config(self):
        path = pipeline.update_sim_config(self._sim_collect())
        self.log.append(f"[参数] 已写回 {path}")

    def _run_sim(self, steps):
        cfg = self._sim_collect()
        name = cfg.get("SIM2WASS_RUNNAME", "")
        if not name:
            QMessageBox.warning(self, "缺少输出目录名", "请填写 SIM2WASS_RUNNAME。")
            return
        err = pipeline.unity_guard()
        if err:
            QMessageBox.warning(self, "Unity 不可用", err)
            return
        # 表单里的值先落盘，保证命令行和界面看到的是同一份参数
        pipeline.update_sim_config(cfg)
        self.log.append(f"[参数] {cfg}")

        def on_done(_rc):
            self._refresh_datasets()
            self.dataset_combo.setCurrentText(name)

        self._start_task(lambda **kw: pipeline.sim_export(cfg, steps, **kw),
                         on_done, "仿真导出（" + "+".join(steps) + "）")

    def _build_dataset_tab(self):
        self.dataset_run_label = QLabel("—")
        btn = QPushButton("运行：生成标定与真值")
        return self._tab([("数据集目录", self.dataset_run_label)], btn, self._run_build_dataset)

    def _build_reconstruct_tab(self):
        self.frames_spin = QSpinBox()
        self.frames_spin.setRange(1, 10000)
        self.frames_spin.setValue(32)
        rows = [("帧数", self.frames_spin)]
        for key in STEREO_KEYS:
            edit = QLineEdit()
            self._stereo_edits[key] = edit
            rows.append((key, edit))
        btn = QPushButton("运行：prepare + stereo")
        return self._tab(rows, btn, self._run_reconstruct)

    def _build_grid_tab(self):
        self.gcx = QDoubleSpinBox(); self.gcx.setRange(-500, 500); self.gcx.setValue(0.0)
        self.gcy = QDoubleSpinBox(); self.gcy.setRange(-500, 500); self.gcy.setValue(-20.0)
        self.gcs = QDoubleSpinBox(); self.gcs.setRange(1, 500); self.gcs.setValue(30.0)
        self.gcn = QSpinBox(); self.gcn.setRange(16, 4096); self.gcn.setValue(256)
        self.baseline_spin = QDoubleSpinBox(); self.baseline_spin.setRange(0.01, 50); self.baseline_spin.setValue(2.0)
        self.fps_spin = QDoubleSpinBox(); self.fps_spin.setRange(0.1, 60); self.fps_spin.setValue(2.0)
        self.iw_spin = QSpinBox(); self.iw_spin.setRange(64, 10000); self.iw_spin.setValue(2208)
        self.ih_spin = QSpinBox(); self.ih_spin.setRange(64, 10000); self.ih_spin.setValue(1242)
        rows = [
            ("区域中心 X", self.gcx), ("区域中心 Y（负=向前）", self.gcy),
            ("区域边长", self.gcs), ("网格点数 N", self.gcn),
            ("基线 (m)", self.baseline_spin), ("帧率 (Hz)", self.fps_spin),
            ("图像宽", self.iw_spin), ("图像高", self.ih_spin),
        ]
        btn = QPushButton("运行：setup + grid")
        return self._tab(rows, btn, self._run_grid)

    def _build_compare_tab(self):
        self.near_spin = QDoubleSpinBox(); self.near_spin.setRange(0, 500); self.near_spin.setValue(15.0)
        self.far_spin = QDoubleSpinBox(); self.far_spin.setRange(0, 1000); self.far_spin.setValue(35.0)
        note = QLabel("near/far 用于避开船体扰动区（前向 ≥15 m）")
        rows = [("前向下限", self.near_spin), ("前向上限", self.far_spin), ("", note)]
        btn = QPushButton("运行：对比并出图")
        return self._tab(rows, btn, self._run_compare)

    def _build_sweep_tab(self):
        self.sweep_frames = QSpinBox(); self.sweep_frames.setRange(1, 10000); self.sweep_frames.setValue(32)
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel("勾选要变的参数并填候选值（逗号分隔）"))
        form = QFormLayout()
        form.addRow("帧数", self.sweep_frames)
        for key in SWEEP_KEYS:
            edit = QLineEdit()
            self._sweep_edits[key] = edit
            form.addRow(key, edit)
        layout.addLayout(form)
        self.keep_intermediate = QCheckBox("保留每个配置的中间目录（约 190 MB/配置）")
        self.keep_intermediate.setChecked(False)
        layout.addWidget(self.keep_intermediate)
        btn = QPushButton("运行：参数扫描")
        btn.clicked.connect(self._run_sweep)
        layout.addWidget(btn)
        layout.addStretch(1)
        return w

    # ------------------------------------------------------------------ 动作

    def _run_build_dataset(self):
        d = self.dataset_dir()
        if d is None:
            QMessageBox.warning(self, "缺少数据集", "请先选择数据集。")
            return
        self._start_task(lambda **kw: pipeline.build_dataset(d, **kw), None, "数据集整理")

    def _run_reconstruct(self):
        d = self.dataset_dir()
        if d is None:
            QMessageBox.warning(self, "缺少数据集", "请先选择数据集。")
            return
        overrides = {k: e.text().strip() for k, e in self._stereo_edits.items() if e.text().strip()}
        frames = self.frames_spin.value()
        out = self.run_dir()
        self._start_task(
            lambda **kw: pipeline.reconstruct(d, out, frames, overrides, **kw),
            None, "立体重建",
        )

    def _run_grid(self):
        out = self.run_dir()
        cfg = pipeline.GridConfig(self.gcx.value(), self.gcy.value(), self.gcs.value(), self.gcn.value())
        self._start_task(
            lambda **kw: pipeline.grid(
                out, out / "grid", cfg, self.baseline_spin.value(), self.fps_spin.value(),
                self.iw_spin.value(), self.ih_spin.value(), **kw),
            lambda _r: self._preview_images(out), "网格化",
        )

    def _run_compare(self):
        d = self.dataset_dir()
        if d is None:
            QMessageBox.warning(self, "缺少数据集", "请先选择数据集。")
            return
        truth = d / "truth" / "gridded.nc"
        recon = self.run_dir() / "grid" / "gridded.nc"
        if not truth.exists() or not recon.exists():
            QMessageBox.warning(self, "缺少数据", "真值或重建的 gridded.nc 不存在。")
            return
        near, far = self.near_spin.value(), self.far_spin.value()

        def work(**kw):
            return pipeline.compare(truth, recon, near, far)

        def on_done(r: pipeline.CompareResult):
            self._show_summary(r)
            self._show_surface(truth, recon, near, far)
            self._show_spectrum(truth, recon)

        self._start_task(work, on_done, "对比")

    def _run_sweep(self):
        d = self.dataset_dir()
        if d is None:
            QMessageBox.warning(self, "缺少数据集", "请先选择数据集。")
            return
        grid = {
            k: [v.strip() for v in e.text().split(",") if v.strip()]
            for k, e in self._sweep_edits.items() if e.text().strip()
        }
        if not grid:
            QMessageBox.warning(self, "未选择参数", "至少勾选一个参数并填候选值。")
            return
        combos = pipeline.expand_param_grid(grid)
        frames = self.sweep_frames.value()
        gcfg = pipeline.GridConfig(self.gcx.value(), self.gcy.value(), self.gcs.value(), self.gcn.value())
        near, far = self.near_spin.value(), self.far_spin.value()
        rows_holder: list[pipeline.SweepRow] = []

        def work(**kw):
            return pipeline.sweep(d, frames, grid, gcfg, near, far,
                                  on_row=rows_holder.append, keep_intermediate=self.keep_intermediate.isChecked(), **kw)

        def on_done(_r):
            self._show_sweep(rows_holder)

        self._start_task(work, on_done, f"参数扫描（{len(combos)} 组）")

    # ------------------------------------------------------------------ 展示

    def _show_summary(self, r: pipeline.CompareResult):
        self._summary_label.setText(
            f"真值 Hs  = {r.truth_hs:.3f} m\n"
            f"重建 Hs  = {r.recon_hs:.3f} m\n"
            f"偏差     = {r.deviation_pct:.1f}%\n\n"
            f"对比区间：前向 {r.near:.1f}~{r.far:.1f} m，横向 {r.lat_lo:.1f}~{r.lat_hi:.1f} m"
        )

    def _show_surface(self, truth, recon, near, far):
        fig = self.surface_canvas.figure
        fig.clear()
        viz.surface_figure(truth, recon, near, far, fig=fig)
        self.surface_canvas.draw()

    def _show_spectrum(self, truth, recon):
        dt = self.manifest().get("dt_s", 0.5)
        fig = self.spectrum_canvas.figure
        fig.clear()
        viz.spectrum_figure(truth.parent / "stats.json", recon, float(dt), fig=fig)
        self.spectrum_canvas.draw()

    def _preview_images(self, run_dir: Path):
        area = run_dir / "grid" / "area_grid.png"
        if area.exists():
            self.image_label.setPixmap(QPixmap(str(area)).scaledToWidth(900, 1))
        else:
            self.image_label.setText("无 area_grid.png")

    def _show_sweep(self, rows):
        t = self.sweep_table
        keys = sorted({k for r in rows for k in r.params})
        t.clear()
        t.setColumnCount(len(keys) + 3)
        t.setHorizontalHeaderLabels(keys + ["匹配耗时(s)", "重建 Hs(m)", "偏差(%)"])
        t.setRowCount(len(rows))
        for i, r in enumerate(rows):
            for j, k in enumerate(keys):
                t.setItem(i, j, QTableWidgetItem(r.params.get(k, "")))
            t.setItem(i, len(keys), QTableWidgetItem(f"{r.match_time_median_s:.3f}" if r.match_time_median_s == r.match_time_median_s else "—"))
            t.setItem(i, len(keys) + 1, QTableWidgetItem(f"{r.recon_hs:.3f}" if r.recon_hs == r.recon_hs else "—"))
            t.setItem(i, len(keys) + 2, QTableWidgetItem(f"{r.deviation_pct:.1f}" if r.deviation_pct == r.deviation_pct else "—"))
        t.resizeColumnsToContents()


def main():
    import sys

    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
