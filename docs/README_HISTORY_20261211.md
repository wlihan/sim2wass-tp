# sim2wass

船载海洋数字孪生 —— 用于复现并推进论文 B（Unity + Crest 数字孪生 + 姿态补偿的时空有效波高估计）。

## 目录结构

| 路径 | 用途 |
| --- | --- |
| `sim/` | Unity 工程（基于 Crest 官方示例工程，我们在此开发） |
| `sim/Assets/Sim2Wass/` | 我们自己的 C# 代码（生成的场景/资产不进版本控制） |
| `thirdparty/crest/` | Crest 上游仓库（冻结参考，用于比对与更新） |
| `thirdparty/wass/` | WASS 上游仓库（立体重建，待接入） |
| `tools/` | Python 工具链（标定 XML / 真值网格 / 统计 / 数据校验） |
| `datasets/` | 每次运行导出的数据集（不进版本控制） |
| `docs/` | 环境与设计文档 |
| `scripts/` | 环境安装与流程脚本 |

## 环境现状

详见 [docs/environment.md](docs/environment.md)。要点：

- 本机 Ubuntu 24.04.2，RTX 4080 SUPER 16 GB
- Unity **2022.3.61f1**（Crest 官方工程声明的是 2022.3.62f3，但该版本在 Unity 中国镜像上缺失，故降一个补丁号）
- Crest Water 4 BIRP（MIT），取自 GitHub `wave-harmonic/crest`

## 当前状态

| 项 | 状态 |
| --- | --- |
| Unity Hub 3.21.3 | ✅ 已装 |
| Unity Editor 2022.3.61f1 | ✅ 已装（7.1 GB），已验证可启动 |
| 编辑器依赖（Ubuntu 24.04） | ✅ `ldd` 无缺失 |
| Unity 授权 | ✅ 已激活（Personal） |
| Crest（上游 + 工程副本） | ✅ |
| WASS（上游） | ✅ |
| Python 环境 `sim2wass` | ✅ |
| Crest 资源导入 | ✅ 0 编译错误，着色器无报错 |
| 端到端功能验证 | ✅ 见 [docs/verification.md](docs/verification.md) |

## 已验证的能力

- FFT 海面正常渲染，画面中可见波浪细节与**太阳镜面闪烁（sun glitter）**
- 相机离屏渲染到 RenderTexture 并读回 PNG
- `SampleHeightHelper` 高度采样可用，波面随时间演化（5/5 采样点通过）

## 已知限制

**`-batchmode` 下海面不渲染**（高度采样仍正常）。记录模式需走图形界面模式，
或用 Xvfb 虚拟显示。详见 [docs/verification.md](docs/verification.md) 第 4 节。

已决策：**记录模式走图形界面模式**，本机有真实 X 会话，全程可自动化。

## 用 VS Code 打开

多根工作区文件：`sim2wass.code-workspace`（已包含 `sim2wass` 与 `gz_ws` 两个工程，
并排除了 Unity 的 `Library` 等大目录）。

```bash
code /home/lyh/sim2wass/sim2wass.code-workspace
```

## 打开工程

```bash
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity -projectPath /home/lyh/sim2wass/sim
```

## 环境搭建踩过的坑

1. **Unity 中国镜像缺少 2022.3.62f3**（Crest 声明的版本）→ 改用 2022.3.61f1
2. **`git clone` 大仓库会静默卡死** → 改用 codeload tarball
3. **`curl` 下大文件会静默停滞** → 加 `--speed-limit/--speed-time` 强制断线续传

细节见 [docs/environment.md](docs/environment.md)。
