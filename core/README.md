# PiPulse Vulkan · 独立图像处理库

把桌面采集到的 BGRX 像素交给 Vulkan，一次调用得到 NV12 或 I420、16×16 图块的变化标记，以及可选的滚屏位移。调用方负责采集和编码。可以直接复制这个目录，独立构建和运行，无需 UU、X11、FFmpeg、x264 或 x265。

[C / C++ 接口](include/pipulse_vk.h) · [滚屏示例](examples/inspect.c) · [视频管道示例](examples/pipe.c) · [像素测试](tests/test_frames.py)

## 快速验证

**预编译包**含 `bin/`、`include/`、`lib/` 和全部源码。选择与系统架构匹配的版本，安装 Vulkan 加载器和相应驱动。解压后保留原目录结构。

~~~sh
./bin/inspect
./bin/inspect --i420
~~~

**源码包**可在小端 Linux 上使用 C11 编译器、GNU Make、Python 3、Vulkan 开发头文件、glslangValidator 和 spirv-val 构建。Debian 上对应开发包为 `build-essential python3 libvulkan-dev glslang-tools spirv-tools`，运行时需要 `libvulkan1` 和提供计算队列的 Vulkan 1.1 驱动。使用自备 SDK 时可传入 `make SDK=/path/to/usr`。

~~~sh
make -j2
./build/inspect
~~~

示例生成三帧灰阶图。第一帧建立参考，第二帧向上滚动 9 行，第三帧保持不动。预期结果依次为 0 个未变图块、240 个位移匹配、256 个未变图块。默认只选择硬件 GPU。没有可用硬件时可显式运行 `./build/inspect --cpu`，预编译包使用 `./bin/inspect --cpu`。此选项需要软件 Vulkan 驱动，例如 Mesa lavapipe。输出首行会显示实际设备和着色器路径。

## 在程序中使用

每个视频流创建一个上下文，在同一线程上顺序处理，或由调用方同步访问。下面的函数接收一帧带行距的 1280×720 图像。完整生命周期见 [inspect.c](examples/inspect.c)。

~~~c
#include <stdio.h>
#include "pipulse_vk.h"

int write_frame(ppvk_context *ctx, const void *bgrx, size_t bytes, size_t pitch,
                FILE *dst) {
    ppvk_frame frame;
    int rc = ppvk_process(ctx, bgrx, bytes, pitch, NULL, &frame);
    if (rc != PPVK_OK) return rc;
    return fwrite(frame.yuv, 1, frame.yuv_size, dst) == frame.yuv_size ? 0 : -3;
}

ppvk_context *open_stream(void) {
    ppvk_config cfg = {1280, 720, PPVK_NV12, PPVK_GPU, PPVK_MOTION};
    char error[256];
    ppvk_context *ctx = ppvk_create(&cfg, error, sizeof error);
    if (!ctx) fprintf(stderr, "%s\n", error);
    return ctx;
}
~~~

结束时调用 `ppvk_destroy(ctx)`。公共头文件只使用标准 C 类型。着色器已嵌入库，运行时无需查找 `.spv` 文件。

| 数据 | 约定 |
|---|---|
| 输入 | 完整帧首地址，内存中每像素依次为 B、G、R、X，忽略 X。宽 64–1920 且为 4 的倍数，高 64–1088 且为偶数。行距至少为宽度的 4 倍，字节数须覆盖最后一行的有效像素。 |
| 局部更新 | 第五个参数传 `NULL` 表示整帧，或给出包含所有变化的非空 `ppvk_rect`。起点相对于整帧左上角。首次调用或重置后的首帧必读全图，大区域也可能提升为全图处理。漏报变化会留下旧像素。 |
| `frame.yuv` | 紧凑的 BT.601 限幅 4:2:0，共 `width * height * 3 / 2` 字节。NV12 是 Y 后接交错 UV，I420 是 Y、U、V 三个平面。Y 步长为宽度，NV12 的 UV 步长为宽度，I420 的 U、V 步长各为宽度的一半。 |
| `frame.unchanged[i]` | 按行排列的 16×16 图块，索引为 `tile_y * frame.cols + tile_x`。1 表示输出的亮度和色度均与上帧相同。首帧全部为 0。 |
| `frame.dy[i]` | 开启 `PPVK_MOTION` 时提供。非零值表示当前图块的 RGB 与上一帧 `y + dy` 处逐像素相同。例如 `+9` 表示画面向上滚动 9 行。范围为 −127 到 +127。0 表示没有可信位移，边缘残块也为 0。关闭搜索时指针为 `NULL`。 |

位移是预测提示。更新矩形的宽、高均至少为 128 像素且面积达到整帧的约五分之一时，才会尝试位移搜索。连续换景会暂时降低搜索频率。奇数行位移时 4:2:0 的色度采样位置可能变化，编码器仍应检查重建误差。

函数同步返回，输入缓冲区可立即复用。返回的指针只读，归上下文所有，有效期截至下一次处理、重置或释放。异步编码器若继续持有数据，应自行复制或等待消费完成。切换同尺寸视频源时调用 `ppvk_reset`，尺寸或格式变化时重新创建。参数错误 `PPVK_INVALID` 保留历史，驱动错误 `PPVK_VULKAN_ERROR` 后应销毁并重建上下文。

## 链接与分发

在源码目录中，可把头文件、动态库、静态库和 pkg-config 文件安装到自选目录。预编译包可直接将下方 `prefix` 设为解压目录，并略过安装步骤。

~~~sh
prefix="$PWD/build/sdk"
make install PREFIX="$prefix"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}"
mkdir -p build
cc examples/inspect.c -o build/client $(pkg-config --cflags --libs pipulse-vk) \
    -Wl,-rpath,"$prefix/lib"
./build/client
~~~

静态链接时使用 `lib/libpipulse_vk.a` 并链接 Vulkan 加载器。运行 `make dist` 在 `dist/` 生成独立源码包、当前编译目标的 SDK 包和 `SHA256SUMS`。SDK 包带相同源码和两个演示程序。

## 通过管道处理视频

[ppvk-pipe](examples/pipe.c) 从标准输入逐帧读取紧凑的 BGRX，向标准输出写原始 YUV，诊断信息走标准错误。它不写容器头。下面用 FFmpeg 生成一秒合成画面并用 x264 编码，预编译包把 `./build/` 换成 `./bin/`。硬件不可用时，可在 `nv12` 后加 `--cpu` 进行软件验证。

~~~sh
ffmpeg -loglevel error -f lavfi -i 'testsrc2=duration=1:size=852x482:rate=12' \
    -vf format=bgr0 -threads 1 -f rawvideo pipe:1 | \
  ./build/ppvk-pipe 852 482 nv12 | \
  ffmpeg -n -loglevel error -f rawvideo -video_size 852x482 -pix_fmt nv12 \
    -framerate 12 -i pipe:0 -threads 2 -c:v libx264 -preset ultrafast demo.mkv
~~~

## 设备与回归测试

- `PPVK_GPU` 选择集成或独立 GPU，优先选择满足条件的 V3D。设备需提供计算队列和可映射、主机一致的存储缓冲区内存。支持 16 路子组、所需的分组运算和线程数时使用快速路径，其他兼容设备用工作组共享内存。设置 `PPVK_PORTABLE` 可强制工作组路径。
- `PPVK_V3D` 仅接受支持快速路径的 V3D，不能与 `PPVK_PORTABLE` 同用。`PPVK_CPU` 只接受软件 Vulkan 设备。可通过 `ppvk_device_name` 和 `ppvk_uses_subgroups` 核实选择结果。
- 测试另需 NumPy。使用 `make check` 验证硬件，或用 `make check-cpu` 验证软件路径。下列命令可以单独验证特定路径。最后两条适用于支持相应向量宽度的 Mesa lavapipe。

~~~sh
./build/inspect --v3d
python3 -I tests/test_frames.py --v3d
python3 -I tests/test_frames.py --cpu --portable
LP_NATIVE_VECTOR_WIDTH=512 python3 -I tests/test_frames.py --cpu --require-subgroups
LP_NATIVE_VECTOR_WIDTH=512 python3 -I tests/test_frames.py --cpu --compare-paths
~~~

常规测试逐字节比对两种 YUV 布局、图块标记和每个非零位移对应的原始 RGB。还覆盖非对齐行距、边缘、固定侧栏、上下滚屏、状态重置、多视频流及截断输入。`--compare-paths` 单独比较两条计算路径，为每种格式遍历 254 个非零位移并生成 100 次随机局部更新。软件 Vulkan 可以验证计算结果，不能据此推算真实 GPU 的性能。其他品牌的硬件兼容性仍需实机验证。

另可运行 `make check-lifetime`。这个测试通过 GNU 链接器的 `--wrap` 在独立进程内模拟分配失败和 Vulkan 等待超时，核对出错后的清理与重建。只统计静态库自身的主机内存申请，不统计驱动内部的分配。
