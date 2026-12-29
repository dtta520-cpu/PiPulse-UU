# PiPulse-UU

**光帧 · UU 远程加速插件**　适用于树莓派 5 的 V3D GPU

PiPulse-UU 基于 **PiPulse（光帧）** 开发，专门为 UU 远程的 Linux 被控端加速桌面视频编码。滚动代码、终端或网页时，V3D GPU 找出画面中没变的区域和上下移动的文字，让 CPU 上的 x264 或 x265 少做重复计算。

[树莓派 5 安装包和校验文件](https://github.com/dtta520-cpu/PiPulse-UU/tree/packages/v0.2.0) · [更新说明](RELEASE_NOTES.md) · [源码构建](docs/BUILD.md) · [排障](docs/DESIGN.md) · [English](docs/README.en.md)

这是独立发布的社区插件，与 UU 官方无隶属关系。**只在被控端树莓派上安装**，控制端继续使用原来的 UU 客户端。请先单独安装 UU 远程 Linux 被控端并确认能正常连接。插件不包含 UU 程序，不需要安装完整版 PiPulse。

## 先确认能不能用

| 项目 | 对照条件 |
|---|---|
| 树莓派 | Raspberry Pi 5，64 位 Debian 13 / Raspberry Pi OS Trixie，Mesa V3D |
| UU 被控端 | 已验证的版本为 UU Linux 0.2.87，使用当前用户的 `uuremote-native.service` |
| 桌面 | UU 捕获本机 X11 桌面，24 位色深。原生 Wayland 抓屏尚未验证 |
| 控制端设置 | 先试 H.264、原始分辨率、关闭真彩（4:4:4）。例如桌面本身为 1280×720，远程也选 1280×720 |

在**运行 UU 的普通用户**的终端里执行下面三条命令。预期依次看到 `arm64`、UU 版本号和 `loaded`。看到 `not-found` 时先检查被控端和登录用户。不同 UU 版本的启动参数可能有变化。

~~~bash
dpkg --print-architecture
dpkg-query -W uu-remote-linux
systemctl --user show uuremote-native.service --property=LoadState --value
~~~

已用 PiPulse 或 PiPulse-UU-V3D 加速 UU 的用户，请先看[旧版迁移](#旧版迁移)。同一用户一次只能启用一份视频配置。

## 1. 下载并自检

从[下载目录](https://github.com/dtta520-cpu/PiPulse-UU/tree/packages/v0.2.0)保存 [**`PiPulse-UU-v0.2.0-pi5-arm64.tar.gz`**](https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0/PiPulse-UU-v0.2.0-pi5-arm64.tar.gz) 和 [**`SHA256SUMS`**](https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0/SHA256SUMS) 到同一个空目录。在该目录打开终端。GitHub 的 **Code → Download ZIP** 只含源码，使用源码请按[构建步骤](docs/BUILD.md)操作。

也可以在树莓派终端直接下载。已经手动下载的用户请跳过这段。在新建的临时目录里下载，校验和解压都在同一终端继续执行。缺少 `curl` 时，先用 `sudo apt install curl` 安装。

~~~bash
base=https://raw.githubusercontent.com/dtta520-cpu/PiPulse-UU/packages/v0.2.0
download_dir=$(mktemp -d) &&
  cd "$download_dir" &&
  curl -fLO "$base/PiPulse-UU-v0.2.0-pi5-arm64.tar.gz" &&
  curl -fLO "$base/SHA256SUMS"
~~~

先安装运行库。只有安装系统软件包需要 `sudo`，不要用 `sudo` 运行插件。

~~~bash
sudo apt update
sudo apt install python3 ffmpeg mesa-vulkan-drivers libvulkan1 libyuv0 \
  libx11-6 libxext6 libxdamage1 libxfixes3 libx11-xcb1 libxcb1 libxcb-shm0 \
  libx264-164 libx265-215
~~~

校验成功后解压到主目录。该目录就是安装位置，请保留。若已有同名目录，请先检查旧安装。

~~~bash
pkg=PiPulse-UU-v0.2.0-pi5-arm64.tar.gz
grep -F "  $pkg" SHA256SUMS | sha256sum --check - &&
  tar --keep-old-files -xzf "$pkg" -C "$HOME" &&
  cd "$HOME/PiPulse-UU-v0.2.0" &&
  ./uu-pi prepare &&
  ./uu-pi check
~~~

看到 **H.264 自检通过、H.265 自检通过、v3 位移核对通过** 后再启用。`prepare` 只在安装目录生成路径配置，`check` 用合成像素检测 V3D，不抓取桌面。这一步不会修改或重启 UU 服务。失败时请先看[常见问题](#常见问题)。

## 2. 启用 GPU 辅助

接下来的命令都在插件目录执行。重新打开终端时，预编译版用户先运行 `cd ~/PiPulse-UU-v0.2.0`。

~~~bash
./uu-pi status
./uu-pi gpu
~~~

`gpu` 保存下次启动的配置，当前远程连接保持不变。等 UU 被控服务下次启动时，配置才会载入。仅断开再重连客户端无法载入新配置。插件保留已有编码偏好。需要指定 H.264 时，用 `./uu-pi h264`，先记下原来的「重连偏好」。

> **重启 UU 会断开当前远程连接。** 需要马上生效时，先保存工作并确认能从树莓派本地或另一路 SSH 操作，再从该入口执行 `./uu-pi gpu --restart`。若服务原本未运行，请按平常方式启动 UU。

## 3. 确认实际加速

控制端用原始分辨率、关闭真彩后重新连接。在树莓派运行 `./uu-pi status`。以**当前视频**这一行为准，例如下面的 H.264 会话。

~~~text
本次启动   GPU 辅助
下次启动   GPU 辅助
加速偏好   v3 位移检测  ·  兼容的 GPU 连接生效
当前视频   GPU 辅助 · V3D + x264 · v3
~~~

H.265 会显示 `V3D + x265 · v3`。只有「下次启动」显示 GPU 辅助，说明设置已保存，仍需核对服务是否已重启。还没有客户端在看桌面时，无法判断实际视频路径。

只保留一路桌面视频，运行 `./uu-pi perf` 并持续滚动代码 5 秒。CPU 以单核为 100%，V3D 显示每秒计算忙时，图块复用率表示编码器采纳的静止和位移提示比例。静止不动时可能没有可统计的变化帧。

| 需要的操作 | 命令 | 何时生效 |
|---|---|---|
| 观察连接变化 | `./uu-pi watch` | 立即，Ctrl+C 退出 |
| H.264、H.265 或自动协商 | `./uu-pi h264`、`./uu-pi h265`、`./uu-pi auto` | 客户端重连 |
| 暂停滚屏搜索、恢复搜索 | `./uu-pi v2`、`./uu-pi v3` | 下一路兼容视频 |
| 改用 ARM NEON 转色 | `./uu-pi cpu` | 被控服务下次启动 |
| 恢复 UU 原版视频程序 | `./uu-pi stock` | 被控服务下次启动 |

## 4. 停用和卸载

在**当前启用的安装目录**中执行 `./uu-pi stock`。如果曾手动改过编码偏好，再按原记录执行 `./uu-pi auto`、`./uu-pi h264` 或 `./uu-pi h265`。`stock` 只撤销视频接入，编码偏好由 UU 单独保存。

等被控服务重启后重新连接，运行 `./uu-pi status`，确认「本次启动」和「下次启动」都是「UU 原版」，再移走插件目录。需要立即恢复且已备好本地或 SSH 入口时，可执行 `./uu-pi stock --restart`，**这会断开当前连接**。

### 旧版迁移

完整版 PiPulse 和早期 PiPulse-UU-V3D 用户，请先在**旧目录**执行 `./pipulse uu stock`。如果旧版也是这个插件，使用旧目录的 `./uu-pi stock`。重启被控服务并确认恢复原版后，再到新目录准备并启用。不要直接复制旧的 `uu/*.env` 或覆盖已有配置。

## 常见问题

| 现象 | 处理方式 |
|---|---|
| `V3D not available` | 检查 `ls -l /dev/dri/renderD*`、当前用户的设备权限和 Mesa Vulkan 驱动。生产路径要求真实 V3D，可暂用 `cpu` 或 `stock` |
| 找不到 `bin/uu.so` | 确认下载了文件名中带 `pi5-arm64` 的包。源码需先构建 |
| 提示路径、符号链接或自定义配置冲突 | 使用 `tar` 或 Git，路径只用英文字母、数字、点、下划线和短横线。旧配置由原安装撤销 |
| 仍显示系统 FFmpeg | 确认客户端关闭真彩、未缩放、被控端使用 X11。未识别的启动参数会交回系统 FFmpeg |
| 使用了 GPU 但没有 `v3` | v3 要求兼容的 4:2:0、无 B 帧、ABR 至少 3000 kbit/s，宽 640–1920 且为 4 的倍数，高 360–1088 且为偶数。低码率或小画面可走 v2 |
| 画面异常 | 先运行 `./uu-pi v2` 后重连。仍有问题请按上面的步骤恢复原版 |

## 与 PiPulse 的关系

PiPulse（光帧）是面向树莓派的远程桌面与视频串流项目。本插件从其中的 UU 视频适配部分独立发展，沿用 Vulkan 转色、图块变化检测、滚屏位移核对和 x264/x265 编码优化。完整版的图形控制台、RDP 配置、浏览器串流和游戏不随插件发布。

插件通过 UU 的 `UU_FFMPEG_ROOT` 指向本地视频入口。GPU 负责预处理，CPU 上的 x264 或 x265 完成 H.264 或 H.265 压缩。登录、音频、键鼠与网络仍由 UU 处理。插件不会替换 `/usr/bin/ffmpeg`，也不另开网络服务。为兼容 PiPulse，保留 `./pipulse uu` 旧命令和用户级 `uuremote-native.service.d/85-pipulse-video.conf` 配置名。

### 性能参考

下图来自拆分 Vulkan 库前的 **PiPulse-UU-V3D v0.1.0**。在 Pi 5 的 1024×768 合成整屏滚动中，相对已启用 GPU 转色的 v2，v3 视频进程每帧 CPU 时间中位数降低了 34.0%（H.264）和 52.2%（H.265）。这些数值只覆盖该场景。本版的验证情况见[更新说明](RELEASE_NOTES.md)。

![前身版本在树莓派 5 上整屏滚动和固定侧栏滚动时的每帧 CPU 时间](docs/scroll.svg)

[工作原理与排障](docs/DESIGN.md) · [验证记录与原始数据](docs/BENCHMARKS.md) · [PiPulse 来源及第三方许可](THIRD_PARTY.md)

请只在有权使用的桌面会话中启用。反馈问题时请遮盖主机名、PID 和显示号，保留版本、分辨率与「当前视频」即可。不要上传账号配置、环境文件或桌面录像。
