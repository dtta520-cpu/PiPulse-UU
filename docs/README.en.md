# PiPulse-UU

**A community video acceleration plug-in for the UU Remote Linux host on Raspberry Pi 5, based on PiPulse (光帧).** It brings PiPulse’s desktop capture, Vulkan processing and x264/x265 optimizations to the existing UU desktop window. Install it on the Pi being controlled. The viewer needs no changes.

[中文安装指南](../README.md) · [Downloads](https://github.com/dtta520-cpu/PiPulse-UU/tree/packages/v0.2.0) · [Benchmarks](BENCHMARKS.md) · [Third-party notices](../THIRD_PARTY.md)

This project is independent of UU. Install and test the UU host separately. You do not need the PiPulse desktop application. UU continues to handle login, transport, audio and input. The plug-in sets a per-user `UU_FFMPEG_ROOT` and leaves `/usr/bin/ffmpeg` intact. It does not add a network listener.

## Prerequisites

The reference system runs Debian 13 Trixie arm64, Mesa V3D and UU Linux 0.2.87 on a Raspberry Pi 5. The desktop must be captured through local X11. Native Wayland capture and other host versions are unverified.

Use the same non-root desktop account that runs UU. Verify that `dpkg --print-architecture` prints `arm64` and `systemctl --user show uuremote-native.service --property=LoadState --value` prints `loaded`. For an existing PiPulse integration, first run `./pipulse uu stock` in the old checkout, restart the host when safe and confirm that the stock path is active.

## Install the Pi 5 package

Download `PiPulse-UU-v0.2.0-pi5-arm64.tar.gz` and `SHA256SUMS` from the [same directory](https://github.com/dtta520-cpu/PiPulse-UU/tree/packages/v0.2.0). Run the following in the download directory. Keep the extracted folder in place. Only package installation needs sudo.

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

These steps only write local files and run self-tests on synthetic pixels. Confirm H.264, H.265 and v3 motion checks all succeed before enabling the plug-in. A real V3D device is required. The [source build instructions](BUILD.md) include dependencies and commands. Use Git or tar to preserve the `uu/bin/ffmpeg` symlink.

## Enable and verify

Run the remaining commands in the plug-in directory.

~~~bash
./uu-pi status
./uu-pi gpu
~~~

This stages GPU assistance for the next host start. Reconnecting the viewer alone cannot load the new service configuration. **Restarting the UU host will disconnect clients.** To apply immediately, save your work, arrange local or SSH access, then run `./uu-pi gpu --restart` from that session. If the host was stopped, start it normally.

Reconnect at native resolution with 4:4:4 true color disabled. Use `./uu-pi status` and check the live stream under `当前视频` for `V3D + x264 · v3` or `V3D + x265 · v3`. `下次启动` shows the staged mode. With a single video stream open, run `./uu-pi perf` and scroll for five seconds to measure video CPU time, GPU activity and block reuse.

- `./uu-pi h264`, `./uu-pi h265` and `./uu-pi auto` change the saved codec preference for subsequent connections. Note the original preference before changing it.
- v3 expects a supported 4:2:0 stream with no B frames, ABR of at least 3000 kbit/s, a width of 640–1920 divisible by four and an even height of 360–1088. Smaller or lower-rate streams can use v2. Unknown commands pass through to the system FFmpeg.
- `./uu-pi v2` disables motion hints for subsequent streams. `./uu-pi v3` restores them. `./uu-pi cpu` stages the NEON path for the next host start.

## Restore and remove

Run `./uu-pi stock` from the active installation and restart the host when safe. Restore the original codec preference separately if needed. Verify that both `本次启动` and `下次启动` show `UU 原版` before moving or removing the directory. The plug-in only manages its own `85-pipulse-video.conf` drop-in. It preserves configurations from other directories.

## What the GPU does

V3D handles color conversion, changed blocks and verified vertical scroll offsets. The CPU still compresses the video with x264 or x265. The published Pi 5 performance numbers are historical measurements from PiPulse-UU-V3D v0.1.0, before the Vulkan library split. See the [release notes](../RELEASE_NOTES.md) for current validation and limitations. Use only sessions you have permission to capture, and redact host names, PIDs and display numbers from public reports.
