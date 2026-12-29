# PiPulse-UU 的工作原理与排障

[回到首页](../README.md) · [测试方法](BENCHMARKS.md) · [上游代码](../THIRD_PARTY.md)

## 来自 PiPulse 的视频插件

PiPulse-UU 基于 PiPulse（光帧）中用于 UU 远程的抓屏与编码路径开发。插件只作用于树莓派上的 UU Linux 被控端，控制端无需修改。旧版 PiPulse 的进程标记、环境变量名和配置文件名保留用于检测和互斥。

## 数据流

~~~text
UU Linux 用户服务
  └─ UU_FFMPEG_ROOT → uu/bin/ffmpeg
       ├─ 未识别的 argv、音频、缩放、4:4:4 → /usr/bin/ffmpeg
       └─ 支持的 X11 4:2:0 视频
            ├─ XDamage / MIT-SHM → V3D NV12 + 位移 → x264
            ├─ XDamage / MIT-SHM → V3D I420 + 位移 → x265
            └─ Annex B 码流 → stdout → UU
~~~

[命令适配层](../pulse/uu_video.py)只接受与本进程 `DISPLAY` 相符的本地显示号。它会逐项核对录制参数、码率、帧间隔和编码器配置。v3 的适用范围见[首页](../README.md)。其余已知的 4:2:0 请求保留兼容路径。参数未知时用原始参数调用系统 FFmpeg。该路径需要 `/usr/bin/ffmpeg`。

[视频采集](../native/capture.c)仅保留读取本地 X11 根窗口的能力。XDamage 提供更新范围，局部变化只重算附近图块。支持 MIT-SHM 1.2 和本地文件描述符传递时，[共享缓冲实现](../native/motion_shm.h)将 V3D 的两个图像槽映射给 X 服务器。不可用时回到普通共享内存或复制路径。读写以 DMA-BUF 同步和 Vulkan 栅栏分隔。

## Vulkan 库与 UU 的边界

[core/](../core/README.md) 可脱离本仓库构建。公共 [C 接口](../core/include/pipulse_vk.h) 使用内置的 SPIR-V，管理每个视频流的图像槽和输出缓冲区。其他程序可以直接读取紧凑排列的 YUV 帧、未变标记和有符号的垂直位移。它们不需要了解编码器的私有标记或 UU 的启动命令。

[UU 适配层](../native/uu_vulkan.c) 从同一个静态库链接 [Vulkan 实现](../core/src/engine.c)，保留原来的 `v3d.so`、`v3d-mv.so` 和五个本地着色器文件。它要求真实 V3D，保留 DMA-BUF 输入、符合编码器对齐要求时直接读取映射的 YUV、以及内部的 `dy + 128` 编码。只有这个适配层会请求导出采集缓冲区。通用库的公开接口不导出文件描述符。

## v3 如何复用画面

1. [候选搜索](../core/shaders/motion.comp)对每个 256×256 区域采样，估计上下最多 127 像素的位移。
2. [颜色转换](../core/shaders/nv12.comp)将 BGRX 转成 NV12 或 I420，并核对每个 16×16 图块的实际 RGB 像素。越界或不一致的候选会被丢弃。遇到连续未命中，大更新改为每三次探测一次，颜色和变化检测仍继续。
3. [x264](../native/motion/x264.inc)使用 16×16 图块，[x265](../native/motion/x265.inc)要求四个相邻图块一致后才向 32×32 编码树单元提交位移。两者都检查重建预测误差。彩色文字经过奇数行滚动时仍可能有色度残差。画面静止后允许继续细化，旧位移不会留到下一帧。
4. [静止帧组](../native/uu_idle.h)只在获得一个完整、可独立解码且大小合适的帧组后启用。再次变化时立即生成独立关键帧。所有缓存随视频进程结束而释放。

CPU 仍负责码率控制、必要的运动补偿、变换、量化、重建和最终压缩。v3 保留 v2 的兼容入口和系统 FFmpeg。只有在尚未输出码流时才能换用另一个编码器。输出后 V3D 中途失败会让当前编码器改用 ARM NEON 转色。

## 集成和排障

| 现象 | 检查方法 |
|---|---|
| `make doctor` 找不到开发工具 | 在仓库根目录核对[构建依赖](BUILD.md)。自备 SDK 可设置 `SDK=/路径/usr` 并将其 `bin` 加入 PATH。默认从 `/usr` 读取 Vulkan 和编解码器头文件。 |
| `V3D not available` | 在运行 UU 的用户下用 `./uu-pi check`。检查 Mesa V3D、Vulkan ICD 和 `/dev/dri/renderD*` 访问权限。程序会拒绝用软件 Vulkan 冒充硬件。 |
| `status` 没有服务 | 用 `systemctl --user status uuremote-native.service` 核对 Linux 被控端版本和运行用户。单独执行本机诊断不会显示为真实的客户端会话。 |
| 下次启动是 GPU，当前仍为原版 | 先确认服务是否已载入配置。只有切换启动模式才需要重新启动服务。请从本地或 SSH 操作，避免远程连接中断后无法恢复。 |
| 视频走 FFmpeg 或 v2 | 核对 `status` 中的实际分辨率、格式、真彩和显示号。重连时使用原分辨率，关闭 4:4:4，选择足够码率。新版 UU 若改变了启动参数会按兼容路径处理。 |
| 仍有明显 CPU 占用 | `perf` 分开显示编码和同显示会话下单个 OpenCode 图形进程的开销。快速翻页、横向滚动、全屏视频、频繁关键帧会降低收益。 |
| 报告其他安装或自定义配置 | 不要覆盖原文件。回到原项目目录撤销旧配置，再启用该目录。`stock` 只移除当前目录创建的配置。 |
| 运行时遇到花屏或兼容问题 | 先用 `./uu-pi v2` 并重连。需要彻底恢复时用 `./uu-pi stock`，随后重启被控服务。 |

`make` 在当前仓库生成 `uu/gpu.env` 和 `uu/cpu.env`，其中写入本目录的绝对路径。它会保留已有的不同配置。用户明确执行 `gpu` 或 `cpu` 后才创建 systemd 配置片段。`--restart` 只在目标服务已运行时尝试重启，失败时尝试还原原有模式。格式选择由 UU 的 `set-codec` 保存，独立于 GPU 模式。

`perf` 从同一视频 PID 的进程 CPU 时间和 DRM CSD 计数器计算五秒差值。v3 还通过 56 字节的匿名内存公开汇总计数，不包含像素、坐标、位移内容或远端标识。计数器缺失、进程切换或同时存在多路视频时，部分指标会省略。

## 编译目标

- `make core` 仅构建独立库和示例。`make core-test` 使用硬件 Vulkan，`make core-test-cpu` 显式选择软件 Vulkan，两者都使用合成像素。详见[独立测试](../core/README.md)。
- 已有全套 UU 模块时，`make uu-test-cpu` 将测试专用的设备选择器链接进临时进程，使用支持 16 路子组的 Mesa lavapipe。测试通过内存送入合成画面，核对四个编码模块和中途转换失败时的 NEON 回退。它不接触显示服务和 UU 配置，也不验证真机 DMA-BUF 或驱动性能。
- `make` 构建两个版本。`make compat` 只构建兼容模块，`make motion` 只构建 v3。完整安装建议两者都保留。
- `make prepare` 仅重新核对本地入口与环境文件。`make check` 要求完整构建和真实 V3D。
- 默认私有编码器源码在 `build/motion/`。若上游解包内容被改动，使用全新的目录重新构建，如 `make MV_BUILD="$PWD/build/clean"`。不要把私有构建目录指向系统库或手工维护的源码。
- 不需要 `make install`，也无需把 `uu/bin` 加入 PATH。保留当前目录即可。
