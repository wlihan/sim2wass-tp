# WASS 流程桌面工具

PySide6 桌面界面，覆盖从仿真导出到结果对比的六步：

| 页 | 做什么 | 参数来源 |
| --- | --- | --- |
| ⓪ 仿真导出 | 构建 Unity 场景 + 导出数据 | `configs/sim.env`（界面表单就是它） |
| ① 数据集整理 | 生成标定与波面真值 | 数据集里的 `manifest.json` |
| ② 立体重建 | `wass_prepare` + `wass_stereo` | 数据集里的 `config/stereo_config.txt` |
| ③ 网格化 | `wassgridsurface` setup + grid | 界面表单 |
| ④ 对比 | 真值 vs 重建的 Hs 与三维波面 | 界面表单 |
| ⑤ 参数扫描 | 笛卡尔积批量跑「重建→网格化→对比」 | 界面表单 |

第 ⓪ 页会真去启动 Unity（构建走 batchmode、导出走图形界面并自动退出），
所以跑之前**先关掉手动打开的 Unity 编辑器**，否则工程被占用、批处理会拒绝启动。
Unity 的批处理无法中途取消，点了就等它跑完。

## 启动

```bash
~/sim2wass/scripts/run_gui.sh
```

或：

```bash
~/miniconda3/envs/sim2wass/bin/python -m gui.main
```

## 无显示环境（冒烟测试）

```bash
QT_QPA_PLATFORM=offscreen ~/miniconda3/envs/sim2wass/bin/python -m gui.main
```

## 分层

- `pipeline.py`：与 Qt 无关的流程封装（含 Unity 仿真导出），可 headless 调用与测试
- `viz.py`：matplotlib 可视化（三维波面 / 一维谱），中文字体已配置
- `widgets.py`：日志面板与后台任务线程（含取消）
- `main.py`：主界面

## 约定

- 所有运行产物写到 `runs/<运行目录>/`，**不修改 `datasets/` 里的任何东西**
- 立体重建的参数覆盖通过 `scripts/run_wass_sequence.sh` 的可选第 4 个参数实现
- 网格化前请在界面预览 `area_grid.png`，确认网格覆盖了重建点云
- 唯一会写 `datasets/` 的情况是第 ⓪ 页导出数据，以及把生效参数写进
  `datasets/<运行名>/params.json`（供事后复现）

## 一个已修的坑：读子进程输出不能用带缓冲的 `read()`

`_run()` 用 `select` + `os.read(fd)` 读子进程输出。不能改成
`proc.stdout.read(n)`：那是带缓冲的文件对象，`read(n)` 会一直等到读满 n 字节
或遇到 EOF 才返回。Unity 会派生一个长期存活的后台进程
（`UnityPackageManager`）继承 stdout 管道，于是 Unity 自己退出了管道也不会 EOF，
结果就是界面卡死、一行日志都看不到（实测卡了 2 分钟以上）。
现在的写法改为：以「直接子进程是否退出」为终止条件，退出后给 2 秒宽限期排空残留输出。
