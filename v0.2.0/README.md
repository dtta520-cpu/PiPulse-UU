# PiPulse-UU v0.2.0

**光帧 · UU 远程加速插件** 基于 PiPulse（光帧）开发，使用树莓派 5 的 V3D GPU 辅助 UU 远程 Linux 被控端编码桌面视频。这是本插件以新项目名称发布的第一版，版本号沿用前身 PiPulse-UU-V3D v0.1.0 的顺序。插件由社区独立维护，无需安装完整版 PiPulse。请自行安装 UU 并先确认可以正常远程连接。

**[下载树莓派 5 预编译包](https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0/PiPulse-UU-v0.2.0-pi5-arm64.tar.gz)** · [下载 SHA256SUMS](https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0/SHA256SUMS) · [下载源码包](https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0/PiPulse-UU-v0.2.0-source.tar.gz)

预编译包 SHA-256 为 `9f9d874bd3b54f1db8b9ff8bc74202dfa16976d5d71ce5a95c5024d82a18d62d`。

## 下载哪个文件

| 文件 | 用途 |
|---|---|
| `PiPulse-UU-v0.2.0-pi5-arm64.tar.gz` | 推荐给树莓派 5、Debian 13 arm64 用户。内含 8 个动态库、5 个着色器和全部对应源码 |
| `PiPulse-UU-v0.2.0-source.tar.gz` | 从源码构建，附带 x264、x265 的固定版本源码及修改脚本 |
| `SHA256SUMS` | 核对安装包与源码包 |

## 树莓派上怎么用

在运行 UU 的普通用户下操作。下载预编译包和校验文件到同一目录，打开终端。目标目录已存在时，请先阅读包内首页的旧版迁移说明，避免覆盖运行中的插件。

也可以在树莓派终端直接下载。已经手动下载的用户请跳过这段。在新建的临时目录里下载，校验和解压都在同一终端继续执行。缺少 `curl` 时，先用 `sudo apt install curl` 安装。

~~~bash
base=https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0
download_dir=$(mktemp -d) &&
  cd "$download_dir" &&
  curl -fLO "$base/PiPulse-UU-v0.2.0-pi5-arm64.tar.gz" &&
  curl -fLO "$base/SHA256SUMS"
~~~

~~~bash
sudo apt update
sudo apt install python3 ffmpeg mesa-vulkan-drivers libvulkan1 libyuv0 \
  libx11-6 libxext6 libxdamage1 libxfixes3 libx11-xcb1 libxcb1 libxcb-shm0 \
  libx264-164 libx265-215
pkg=PiPulse-UU-v0.2.0-pi5-arm64.tar.gz
grep -F "  $pkg" SHA256SUMS | sha256sum --check - &&
  tar --keep-old-files -xzf "$pkg" -C "$HOME" &&
  cd "$HOME/PiPulse-UU-v0.2.0" &&
  ./uu-pi prepare &&
  ./uu-pi check
~~~

1. 确认 H.264、H.265 和 v3 位移三项自检都通过。运行 `./uu-pi status` 核对 UU 用户服务，若已有其他安装，请先从原目录撤销。
2. 执行 `./uu-pi gpu`，下次启动被控服务时生效。**重启会断开远程连接**，需要马上启用时，先保留本地或 SSH 入口，再在该入口执行 `./uu-pi gpu --restart`。
3. 从 UU 客户端重连，选择原始分辨率并关闭真彩。用 `./uu-pi status` 确认「当前视频」出现 `V3D + x264 · v3` 或 `V3D + x265 · v3`。用 `./uu-pi perf` 测量 5 秒滚动。
4. 要恢复原版，在安装目录执行 `./uu-pi stock` 并等被控服务重启。核对已恢复后再删除目录。编码偏好需另行恢复。

完整安装、迁移和排障步骤见[项目首页](https://github.com/dtta520-cpu/PiPulse-UU)或包内 `README.md`。插件只改变当前用户的 UU 视频接入，保留系统 FFmpeg。已验证的前身运行环境为 UU Linux 0.2.87、本地 X11、4:2:0。真彩或不匹配的采集命令会交回系统 FFmpeg。

## 变化和验证范围

- 保留 PiPulse 的 X11 采集、V3D 图块搜索、x264/x265 运动提示、CPU 优化和系统 FFmpeg 回退。Vulkan 核心已拆到 `core/`，安装插件时无需另装该库。
- 新增 `./uu-pi` 命令及安装测试，兼容 `./pipulse uu`。服务接入沿用 PiPulse 的配置文件名，检测到其他安装会保留已有配置。
- arm64 Linux 上的 `make test` 通过 38 项，跳过 6 项真实 V3D 测试。软件 Vulkan 下，两条计算路径各通过 8 组图像测试，H.264 和 H.265 编解码共验证 16 组场景、512 帧。两套 H.265 静止帧模板均通过校验。
- 预编译包的 8 个动态库和 5 个着色器已在 ARM64 上从源码重建。由于构建环境缺少 CMake，本次按随附 x265 项目的 ARM64 构建参数，用 Ninja 和 GCC 离线编译。生成的 `motion265.so` 与前身 v0.1.0 中同源码的模块逐字节一致。常规源码构建仍使用 CMake。
- 本次验证环境未开放 V3D 渲染节点，无法启动隔离 X11 测试桌面，未重新测试实际 UU 会话、DMA-BUF 或硬件性能。项目首页的 Pi 5 性能数据来自前身 v0.1.0。
