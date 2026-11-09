# 环境搭建记录

本文档记录本机仿真环境的安装过程、版本选择依据，以及过程中遇到的坑。

## 1. 本机硬件与系统

| 项 | 值 |
| --- | --- |
| 系统 | Ubuntu 24.04.2 LTS (noble) |
| GPU | NVIDIA GeForce RTX 4080 SUPER, 16376 MiB |
| 内存 | 62 GB |
| CPU | 28 线程 |
| 磁盘 | / 剩余 128 GB |
| Python | miniconda 3.12.9（base）/ 已建 `sim2wass` 环境 |

## 2. 版本选择与依据

### Unity 编辑器

- Crest 官方仓库自带 Unity 工程，其 `ProjectSettings/ProjectVersion.txt` 声明 **2022.3.62f3**。
- Unity 2022.3 LTS 官方支持的 Linux 发行版是 Ubuntu 20.04 / 18.04，**24.04 不在官方支持列表内**（Unity 6 才官方支持 22.04/24.04）。这是本方案的已知风险点。
- 实测：Unity 中国镜像 `download.unitychina.cn` 上**没有 2022.3.62f3**，最新的 2022.3 是 `2022.3.61f1`。
- 因此采用 **2022.3.61f1**，并把 `sim/ProjectSettings/ProjectVersion.txt` 的版本标号改为 61f1。补丁级差异，对 Crest 无实质影响。

> 如果后续发现 2022.3 在 24.04 上运行异常，备选顺序是：
> 1. 用 distrobox 起一个 Ubuntu 22.04 容器跑 Unity 2022.3（GPU 可直通）
> 2. 改用 Unity 6 LTS（官方支持 24.04），但需要把 Crest 工程升级导入，有 BIRP API 弃用风险

### Crest

- 来源：`https://github.com/wave-harmonic/crest`（MIT，3904 stars，2026-06 仍有提交）
- 取的是 `master` 分支（Crest Water 4，Built-in Render Pipeline）
- 上游完整仓库放在 `thirdparty/crest/`，Unity 工程是其中的 `crest/` 子目录，已复制到 `sim/`

## 3. 安装过程与踩坑记录

### 3.1 Unity Hub

系统 `sudo` 需要密码，但有 apt 源可用，因此走官方 apt 方式（比 AppImage 干净）：

```bash
curl -fsSL https://hub.unity3d.com/linux/keys/public -o /tmp/unity_key.asc
sudo bash -c 'gpg --dearmor < /tmp/unity_key.asc > /usr/share/keyrings/Unity_Technologies_ApS.gpg'
sudo bash -c 'echo "deb [signed-by=/usr/share/keyrings/Unity_Technologies_ApS.gpg] \
  https://hub.unity3d.com/linux/repos/deb stable main" > /etc/apt/sources.list.d/unityhub.list'
sudo apt-get update && sudo apt-get install -y unityhub
```

安装得到 Unity Hub **3.21.3**，命令为 `/usr/bin/unityhub`。

### 3.2 坑一：Hub CLI 用 changeset 安装编辑器报 404

```bash
unityhub --headless install --version 2022.3.62f3 --changeset 96770f904ca7
# -> failed to download, Error given: Request failed with status code 404
```

原因不是 Hub 的 bug，而是下面的坑二。

### 3.3 坑二：下载被重定向到 Unity 中国镜像，而该镜像缺文件

`download.unity3d.com` 在本网络下会被 302 重定向到 `download.unitychina.cn`（阿里云上海 OSS）。该镜像上：

| 版本 | 镜像上是否存在 |
| --- | --- |
| 2022.3.62f3 | **不存在**（404，NoSuchKey） |
| 2022.3.61f1 | 存在 |
| 2022.3.60f1 | 存在 |

验证镜像可用性的方法：

```bash
# 列出版本与官方直链
curl -s "https://services.api.unity.com/unity/editor/release/v1/releases?limit=25&stream=LTS&platform=LINUX&version=2022.3"
# 测试某版本是否真的可下（用分段 GET，HEAD 不被支持）
curl -sL -r 0-99 "<url>" -o /tmp/t.bin -w "%{http_code}\n"   # 期望 206
```

### 3.4 坑三：git clone 大仓库在本网络下会卡死

`git clone --depth 1 https://github.com/wave-harmonic/crest.git` 卡在 4.6 MB 不再前进，
但 `codeload.github.com` 的 tarball 下载正常（179 MB / 28 s）。因此改用：

```bash
curl -sL "https://codeload.github.com/wave-harmonic/crest/tar.gz/refs/heads/master" -o crest-master.tar.gz
```

> 后续如需克隆 WASS，同样优先用 tarball。

## 4. 启动方式

```bash
# 1) 激活 Python 环境（工具链用）
conda activate sim2wass

# 2) 打开 Unity 工程
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity -projectPath /home/lyh/sim2wass/sim

# 或启动 Unity Hub 图形界面
unityhub
```

日常用到的入口脚本（都在 `scripts/`）：

| 脚本 | 作用 |
| --- | --- |
| `run_sim.sh` | 仿真导出：读 `configs/sim.env`，构建场景 + 记录数据 |
| `run_gui.sh` | 打开流程工作台（PySide6 图形界面），从仿真到对比一个窗口做完 |
| `run_wass_sequence.sh` | 只跑 WASS 重建（prepare + stereo） |
| `open_unity.sh` | 手动打开 Unity 编辑器看画面 |

### 3.7 坑六：Qt 6.5+ 的 xcb 平台插件需要 libxcb-cursor0

Ubuntu 24.04 默认不带这个库，PySide6（Qt 6.5 以后）启动时会直接崩：

```
qt.qpa.plugin: From 6.5.0, xcb-cursor0 or libxcb-cursor0 is needed to load the Qt xcb platform plugin.
qt.qpa.plugin: Could not load the Qt platform plugin "xcb" in "" even though it was found.
已中止 (核心已转储)
```

装上即可（只影响界面，不影响计算）：

```bash
sudo apt-get install -y libxcb-cursor0
```

### 3.5 坑四：Unity 中国镜像上缺少 2022.3.62f3

Unity 中国镜像（`download.unitychina.cn`）上 2022.3 系列最新的可用版本是 **2022.3.61f1**。
62f3 在该镜像上返回 `NoSuchKey`。因此采用 61f1，并将 `sim/ProjectSettings/ProjectVersion.txt`
改为 61f1。补丁级差异，对 Crest 无实质影响。

### 3.6 坑五：长连接下载会被静默掐断

`curl` 下大文件（Unity 编辑器 4.11 GB）会在中途停滞，**curl 自身不报错也不重试**，
表现为文件大小长时间不变。解决办法是加低速检测参数，让 curl 主动断开并续传：

```bash
curl -L -C - --retry 30 --retry-delay 3 --retry-all-errors \
     --speed-limit 2048 --speed-time 25 -o <file> <url>
```

同样的现象也出现在 `git clone` 上（卡在 4.6 MB 不动），故统一改用 codeload tarball。

## 5. 安装结果（已验证）

| 项 | 状态 |
| --- | --- |
| Unity Hub | 3.21.3，`/usr/bin/unityhub` |
| Unity Editor | 2022.3.61f1，`~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity`，7.1 GB |
| 编辑器动态库依赖 | `ldd` 无缺失（Ubuntu 24.04 上核心依赖齐全） |
| 编辑器能否启动 | **能**。batchmode 启动正常，LicensingClient 正常连接 |
| Unity 授权 | **未激活** ← 唯一阻塞项 |
| Crest | `thirdparty/crest/`（上游），`sim/`（我们的 Unity 工程，基于其 `crest/` 子目录） |
| WASS | `thirdparty/wass/` |
| Python 环境 | conda `sim2wass`（numpy 2.4.6 / scipy 1.17.1 / netCDF4 1.7.4 / opencv 5.0.0 / pyyaml） |

### 关键验证：Ubuntu 24.04 兼容性

Unity 2022.3 官方只支持 Ubuntu 20.04 / 18.04，24.04 是超出支持范围的。
实测结论：**二进制能正常启动、依赖无缺失**，目前没有看到兼容性问题。
唯一报错是授权：

```
[Licensing::Client] Error: Code 500 ... No ULF license found., Token not found in cache
No valid Unity Editor license found. Please activate your license.
```

## 6. 待办

- [ ] **激活 Unity 授权**（见下节，需人工操作）
- [ ] 首次打开 `sim/` 工程，等待 Crest 资源导入与着色器编译
- [ ] 验证 Crest 的 FFT 海面、泡沫、`SampleHeightHelper` 在 Linux 上可用
- [ ] 确认是否需要 Linux Build Support 模块（做独立构建时）
- [ ] WASS 的 `ext/` 子模块在 tarball 中缺失，编译时需单独补

## 7. 激活 Unity 授权（需人工操作）

两种方式，任选其一。

### 方式 A：图形界面（推荐，最简单）

```bash
unityhub
```

在弹出的 Unity Hub 里：

1. 右上角头像 → **Sign in**，用 Unity 账号登录（没有就注册一个，免费）
2. `Preferences → Licenses → Add → Get a free personal license`

完成后即可直接用编辑器打开 `sim/` 工程。

### 方式 B：命令行 + 手动激活文件（无图形界面时）

```bash
# 1) 生成激活请求文件
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity -batchmode -nographics \
  -createManualActivationFile -logFile /dev/stdout
#    会在当前目录生成 Unity_v2022.3.61f1.alf

# 2) 浏览器打开 https://license.unity3d.com/manual ，上传该 .alf，下载 .ulf 授权文件

# 3) 导入授权
~/Unity/Hub/Editor/2022.3.61f1/Editor/Unity -batchmode -nographics \
  -manualLicenseFile <下载的 .ulf 路径> -logFile /dev/stdout
```
