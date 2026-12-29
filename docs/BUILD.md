# 在树莓派 5 上构建 PiPulse-UU

[返回安装说明](../README.md) · [依赖与第三方源码](../THIRD_PARTY.md) · [验证方法](BENCHMARKS.md)

使用预编译包时请直接按首页操作。需要修改插件、查看编译过程或从源码安装时，按下面的步骤在 64 位 Debian 13 / Raspberry Pi OS Trixie 上构建。

## 1. 安装构建依赖

~~~bash
sudo apt update
sudo apt install build-essential pkg-config cmake ninja-build python3 git \
  libx11-dev libxext-dev x11proto-dev libxdamage1 libxfixes3 libx11-xcb1 \
  libxcb1-dev libxcb-shm0 libvulkan-dev mesa-vulkan-drivers \
  glslang-tools spirv-tools libx264-dev libx265-dev libyuv0 ffmpeg
~~~

本项目使用 ARM64 Cortex-A76 编译参数和 Python 3.12 以上版本。兼容模块链接系统的 `libx264.so.164` 和 `libx265.so.215`。需要与此版本对应的头文件和运行库。

## 2. 选择一种方式获取源码

**Git 仓库。** 使用运行 UU 的普通用户，选择一个日后会保留的目录。

~~~bash
cd "$HOME" &&
  git clone --depth 1 https://github.com/dtta520-cpu/PiPulse-UU.git &&
  cd PiPulse-UU
~~~

**离线源码包。** 将 [v0.2.0 下载目录](https://github.com/dtta520-cpu/PiPulse-UU/tree/packages/v0.2.0) 下的 `PiPulse-UU-v0.2.0-source.tar.gz` 和 `SHA256SUMS` 保存到同一目录，在该目录执行以下命令。源码包与预编译包解压后的目录名相同，请勿混用。

~~~bash
pkg=PiPulse-UU-v0.2.0-source.tar.gz
grep -F "  $pkg" SHA256SUMS | sha256sum --check - &&
  tar --keep-old-files -xzf "$pkg" -C "$HOME" &&
  cd "$HOME/PiPulse-UU-v0.2.0"
~~~

安装路径仅使用英文字母、数字、点、下划线和短横线。`uu/bin/ffmpeg` 必须是指向 `../../pulse/uu_video.py` 的相对符号链接。部分 ZIP 解压工具会丢失符号链接或可执行权限，建议用 Git 或 tar 重新获取源码。

## 3. 编译并自检

在项目根目录中执行。`make doctor` 会检查工具、库、路径和源码校验和，`MISS` 表示需要补齐的依赖。没有安装 UU 时仍可构建，实际启用前需准备好被控端。

~~~bash
make doctor &&
  nice -n 15 make &&
  ./uu-pi check
~~~

首次编译需要几分钟。`make` 自动运行 `prepare`，生成本机路径配置。项目附带固定版本的 x264、x265 原始源码以及 PiPulse 的修改脚本，构建时会核对 SHA-256。编译产物位于本目录，无需 `make install`，也无需修改系统 FFmpeg 或 PATH。

自检成功后，在同一目录按[首页的启用与验证步骤](../README.md#2-启用-gpu-辅助)继续。不要从另一个副本操作。插件更新时先从原目录撤销旧配置，详见[旧版迁移](../README.md#旧版迁移)。

## 可选测试

~~~bash
sudo apt install python3-numpy python3-pil python3-av fonts-dejavu-core xvfb
make test
make gpu-test
~~~

`make test` 不要求 V3D 硬件。`make gpu-test` 要求具备真实 V3D 的完整构建。用于模拟编解码的 `make uu-test-cpu` 另需支持 16 路子组的 Mesa lavapipe。详见[工作原理](DESIGN.md)及[测量方法](BENCHMARKS.md)。

## 维护者打包

在干净的 Git 工作树中完成与当前提交对应的 ARM64 构建和测试，再运行 `make dist`。脚本从 Git 提交中读取源码，预编译包另加 `bin/` 中明确列出的 8 个模块与 5 个着色器。生成的归档、发布说明和 `SHA256SUMS` 位于 `dist/v0.2.0/`。本机的环境文件、用户服务配置和 SDK 不随包发布。打包过程不会上传文件或启动 UU。
