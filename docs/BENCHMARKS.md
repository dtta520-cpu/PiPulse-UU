# PiPulse-UU 验证记录与 PiPulse 历史实测

[首页](../README.md) · [v0.2.0 发布说明](../RELEASE_NOTES.md) · [构建步骤](BUILD.md)

本页保留了前身项目的历史记录。下文中的 v2 和 v3 分别指是否使用滚屏位移提示，插件发行版本另以 v0.x 标识。

[中文首页](../README.md) · [设计与边界](DESIGN.md) · [原始数据](benchmarks/uu-motion.json)

## PiPulse-UU v0.2.0 · 2026-12-29

本版在 Debian 13 arm64 上编译和检查。安装包在独立的临时主目录解压，使用运行 UU 的普通用户权限模拟安装。测试没有切换真实被控服务或采集个人桌面。

| 检查 | 结果 |
|---|---|
| 包内容 | 预编译包包含完整的源码包内容，另有 8 个 ARM64 动态库和 5 个 SPIR-V 程序。所有运行模块的动态链接依赖均可解析 |
| 命令 | 新旧入口、重复准备、相对符号链接、错误的重启参数和源码包缺少编译产物时的提示均已核对。能识别本机 UU Linux 0.2.87 |
| 回归 | `make test` 共 44 项，通过 38 项，跳过 6 项真实 GPU 测试。软件 Vulkan 的两条计算路径各通过 8 组测试，两种格式的路径对比通过 |
| 合成编码 | 用解压出的运行模块执行 `make uu-test-cpu`，共 16 个场景，成功解码 512 帧。两套 H.265 静止帧模板校验通过 |
| 未覆盖 | 本次环境缺少 DRM 渲染节点，Xvfb 也未能创建监听套接字。硬件自检按预期拒绝软件设备，真实 UU 桌面连接、DMA-BUF 和 Pi 5 性能均需实机复测 |

## 独立 Vulkan 库的正确性验证 · 2026-12-28

在 Linux arm64、Mesa lavapipe 上对[独立库](../core/README.md)及 [UU 适配层](../native/uu_vulkan.c)做了以下验证。此次运行环境未开放 DRM 渲染节点。下方 12 月 27 日的 V3D 性能数据属于拆分前的 `v0.1.0`。

| 检查项 | 结果 |
|---|---|
| 独立性 | 源码包在临时目录独立重建，两份归档与原包逐字节一致。C、C++ 客户端能通过公开头文件链接。 |
| 着色器 | 两条路径共 10 个程序通过 Vulkan 1.1 SPIR-V 校验。5 个快速路径程序与 `v0.1.0` 逐字节一致。 |
| 图像 | 软件 Vulkan 上的工作组和 16 路子组路径各通过 8 组测试，覆盖非对齐行距、局部更新、固定侧栏、1920×1088 和双视频流。两种格式各对比 254 个非零位移和 100 次随机局部更新。 |
| 内存与失败 | 逐个模拟 7 处主机分配失败。处理 240 帧并模拟 12 次等待超时，测试结束时库自行申请的主机内存均已释放。此计数不包括驱动内部的内存。 |
| UU 编码 | 复用已有的 x264、x265 编码模块，临时测试进程用软件 Vulkan 运行同一套着色器。H.264、H.265 的 v2、v3 各验证滚屏、反向移动、边缘更新和中途切到 NEON 四种情形，合计解码 512 帧。 |
| 原有测试 | `make test` 通过 34 项，跳过 6 项硬件测试。两套 H.265 静止帧模板与原始数据一致。 |

完整构建后可在仓库根目录复现。16 路子组测试需要支持该向量宽度的 Mesa lavapipe。用软件 Vulkan 的测试会明确选择 CPU 设备，生产版 UU 仍只接受 V3D。

~~~sh
make core-test-cpu
make -C core check-lifetime
LP_NATIVE_VECTOR_WIDTH=512 python3 -I core/tests/test_frames.py --cpu --require-subgroups
LP_NATIVE_VECTOR_WIDTH=512 python3 -I core/tests/test_frames.py --cpu --compare-paths
make test
make uu-test-cpu
python3 tests/uu_hevc_templates.py
python3 tests/uu_hevc_templates.py --motion
~~~

真机还需执行 `core/build/inspect --v3d`、`python3 -I core/tests/test_frames.py --v3d`、`make gpu-test` 和下节的 `uu_fault.py`。这些检查分别涉及实际驱动、图像结果、UU 自检、DMA-BUF 共享与回退。需要重新测量性能时可沿用下节的虚拟桌面基准。

## PiPulse-UU-V3D v0.1.0 实测 · 2026-12-27

Raspberry Pi 5 Model B，Debian 13 arm64，V3D 7.1.10.2，UU Linux 0.2.87。基准脚本在带临时授权的 Xvfb 上生成代码画面，调用独立版的真实视频入口。没有收集用户屏幕，也不包含网络、远程客户端解码或 OpenCode 应用渲染的开销。

视频参数为 1024×768、目标 60 帧/秒、4:2:0、ABR 6000 kbit/s、峰值与缓冲参数均为 8000k、每组最多 30 帧、无 B 帧。每种场景和格式交替测试 v2 与 v3，先预热 65 帧，再计时约 2.35 秒。三轮共统计 4456 帧，表中每个指标都取中位数。百分比按未四舍五入的 CPU 中位数计算。

| 场景 | 格式 | CPU 毫秒/帧，v2 → v3 | CPU 降幅 | 帧/秒，v2 → v3 | V3D 毫秒/帧，v2 → v3 | v3 复用率 |
|---|---|---:|---:|---:|---:|---:|
| 整屏滚动 | H.264 | 11.01 → 7.27 | 34.0% | 56.1 → 58.4 | 1.039 → 2.454 | 96.1% |
| 整屏滚动 | H.265 | 40.75 → 19.48 | 52.2% | 37.4 → 48.8 | 1.023 → 2.319 | 94.2% |
| 固定侧栏 | H.264 | 10.26 → 7.36 | 28.2% | 57.8 → 58.1 | 0.831 → 2.208 | 84.9% |
| 固定侧栏 | H.265 | 38.48 → 23.49 | 38.9% | 40.3 → 46.7 | 0.839 → 2.030 | 85.9% |
| 连续打字 | H.264 | 3.17 → 2.83 | 10.9% | 60.0 → 59.4 | 0.004 → 0.012 | 94.9% |
| 连续打字 | H.265 | 13.54 → 10.31 | 23.9% | 52.7 → 56.5 | 0.006 → 0.013 | 98.7% |

- v2 已使用 GPU 转色和变化检测。v3 同时改变了共享内存、位移搜索和 CPU 编码策略。表格反映的是整组调整的效果。
- CPU 是视频进程所有线程的合计 CPU 时间除以实际输出帧数。原始报告中的 `x_ms` 单列 X 服务器。V3D 取进程 DRM CSD 引擎忙时。两个时间可能重叠，不能相加推导端到端延迟。
- 图块复用率只计有变化的 P 帧，排除独立关键帧、静止细化和缓存重放。它表示编码器采纳位移或静止提示的图块比例。打字场景每秒只更新约 10 次 227×35 的区域，其余图块大多静止。
- 固定侧栏场景保留左侧约六分之一和上下工具条，模拟编辑器。实际会话受画面内容、系统负载、驱动和温度影响。

### 复现

在项目根目录完成 `make` 并安装测试依赖后执行。测试产生的输出可以另存到其他目录。更改 `--size` 和 `--fps` 可测 720p 或 1080p。脚本可通过 `--xvfb` 指定 Xvfb 的绝对路径。

~~~bash
make test
make gpu-test
python3 tests/uu_motion.py --work scroll viewport type --rounds 3 --seconds 2.35 --out /tmp/uu-motion.json
python3 tests/uu_fault.py
python3 tests/uu_hevc_templates.py --motion
python3 tools/chart.py --check
~~~

`make test` 跳过需要 V3D 的 6 项。在 12 月 27 日已安装 UU 的测试机上，前身版本执行 `make gpu-test` 的 40 项测试全部通过。`uu_fault.py` 在 1024×768 和 852×482 下验证 16 个场景，共解码 304 帧，覆盖 DMA 直接共享、普通复制、模拟 V3D 转换中断和局部更新。`uu_hevc_templates.py` 校验三种尺寸在 30 和 60 帧下的静止帧模板。温度达到 78°C 时基准会停止开始新一轮。

安装了兼容 UU 被控端的机器，可以在临时用户目录和虚拟显示中调用其本地诊断。

~~~bash
python3 tests/uu_hevc.py --probe --rounds 0 --out /tmp/uu-probe.json
~~~

[本机诊断](benchmarks/uu-motion-probe.json)覆盖 H.264、H.265、CPU、GPU、4:4:4 回退、小尺寸和静止后恢复，8 组共解码 508 帧。

## 早期集成版参考 · 2026-12-26

以下文件来自同一设备的 PiPulse 桌面集成版 v3，保留用于检验实现边界。独立版已移除无关的输入控制和其他串流功能。首页图表采用 12 月 27 日的独立版历史数据。

| 数据 | 主要观察 |
|---|---|
| [1080p 滚动](benchmarks/uu-motion-1080p.json) | 目标 30 帧，v3 的 H.264 为 29.7 帧/秒，H.265 为 24.6 帧/秒。 |
| [翻页、重复重绘和静止](benchmarks/uu-motion-scenes.json) | 每次跳动 181 行时超出搜索范围，H.264 每帧 CPU 仅节省约 6%。该组只跑一轮。 |
| [局部更新交付延迟](benchmarks/uu-motion-latency.json) | 从绘制提交到本地管道交付完整帧。每组 16 次，60 帧目标下 v3 的两种格式中位数均约 20 毫秒。 |
| [H.264 滚动](benchmarks/uu-motion-quality-264.json) · [H.265 滚动](benchmarks/uu-motion-quality-265.json) | 使用相同输入对比亮度与色度。快速翻页的 H.265 亮度 PSNR 从 25.18 降至 24.99 dB。 |
| [H.264 停顿](benchmarks/uu-motion-steady-264.json) · [H.265 停顿](benchmarks/uu-motion-steady-265.json) | 混合片段暂停时平均亮度 PSNR 分别降低 0.39 和 0.35 dB。 |
| [1080p H.264](benchmarks/uu-motion-1080p-quality-264.json) · [1080p H.265](benchmarks/uu-motion-1080p-quality-265.json) | 核对停顿后的画面和右下角小区域变化，合计 768 帧。 |

相同画面精确匹配也会经历有损压缩。快速翻页、视频播放和其他运动模式的收益可能较小。固定输入的画质检查与实时帧率基准各自独立。

~~~bash
python3 tests/uu_latency.py --motion --events 16
python3 tests/uu_motion.py --size 1920x1080 --fps 30 --rounds 3 --work scroll --seconds 2.35 --out /tmp/uu-hd.json
python3 tests/uu_motion.py --rounds 1 --work jump redraw idle --seconds 1.85 --out /tmp/uu-extra.json
python3 tests/uu_quality.py --motion --frames 96 --uv --work scroll,viewport,reverse,jump
python3 tests/uu_quality.py --motion --hevc --frames 96 --uv --work scroll,viewport,reverse,jump
python3 tests/uu_quality.py --motion --frames 126 --work type,mix,edge,idle
python3 tests/uu_quality.py --motion --hevc --frames 126 --work type,mix,edge,idle
python3 tests/uu_quality.py --motion --size 1920x1080 --fps 30 --frames 96 --uv --work mix,edge
python3 tests/uu_quality.py --motion --hevc --size 1920x1080 --fps 30 --frames 96 --uv --work mix,edge
~~~
