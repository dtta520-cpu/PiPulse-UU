# Third-party code and provenance

## Project origin

PiPulse-UU is a community video plug-in for UU Remote, developed from **PiPulse (光帧)**. The immediate predecessor was PiPulse-UU-V3D v0.1.0 (local source revision `c4d6153b491c7973609eb757424d8e5ab7b10587`). The PiPulse code contributes X11 capture, Vulkan conversion and verified scroll detection, encoder hints, FFmpeg command matching and per-user service integration.

The Vulkan engine was separated into [core/](core/README.md) on 2026-12-28. On 2026-12-29 the UU-specific integration became a separate distribution with the `uu-pi` command and Pi installation instructions. The legacy process names, service drop-in name and `pipulse uu` entry point are retained for compatibility. The full PiPulse application, UU client and UU server are not bundled.

## Encoder sources

PiPulse-UU uses separate, pinned x264 and x265 builds for v3. The source archives below are the unmodified `.orig` archives supplied with the indicated Debian source packages. Architecture-specific machine code is built locally. The original notices are preserved inside both archives.

| Project | Upstream source archive | Notices |
|---|---|---|
| [VideoLAN x264](https://www.videolan.org/developers/x264.html) | [x264 0.164.3108+git31e19f9](native/motion/vendor/x264_0.164.3108+git31e19f9.orig.tar.gz) · [Debian source](https://sources.debian.org/src/x264/2%3A0.164.3108%2Bgit31e19f9-2/) | [COPYING](licenses/x264-COPYING) · [Debian copyright](licenses/libx264-164-copyright) |
| [MulticoreWare x265](https://www.videolan.org/developers/x265.html) | [x265 4.1](native/motion/vendor/x265_4.1.orig.tar.xz) · [Debian source](https://sources.debian.org/src/x265/4.1-2/) | [COPYING](licenses/x265-COPYING) · [Debian copyright](licenses/libx265-215-copyright) |

The files patched in these upstream projects carry GPL version 2 or later notices. The bundled sources also contain individual notices and exceptions. See the full terms above. This repository includes the build recipes, inputs and patches for the private library builds. No changes are made to the system x264, x265, Vulkan or FFmpeg installation.

## Local modifications

On 2026-12-26 PiPulse added the motion hint integration in the following source files. The patches are applied to a private build directory by [prepare.py](native/motion/prepare.py). The checksums below and the original source checksums used by the patcher refer to the inputs before patching.

| Files | Modification |
|---|---|
| x264 `encoder/analyse.c` and `encoder/slicetype.c` | Per-picture displacement hints, predictor validation and reduced low-resolution search |
| x265 `source/encoder/analysis.cpp`, `source/common/lowres.h` and `source/encoder/slicetype.cpp` | Per-CTU hints, reuse in pre-analysis, residual and reconstruction checks |

~~~text
41606cb8e788a7f8c4514290646d4ba5c7bc68d9e1ccd1a73f446a90546913eb  x264_0.164.3108+git31e19f9.orig.tar.gz
85abb8a850000bf693947459c42a666a3ecd6de10a2ac6b3c6647554b14d3270  x265_4.1.orig.tar.xz
~~~

On 2026-12-27 the UU-specific capture, conversion and command-line components were separated from the full PiPulse desktop application. [The Makefile](Makefile), [codec build script](native/motion/build.sh) and all `.inc` files under `native/motion/` are supplied with the source. Repeat-picture data in `native/hevc_*_data.h` comes from encoding synthetic frames with the local x265 builds. The [generator and verification code](tests/uu_hevc_templates.py) reproduces these data.

## External programs and system libraries

The system supplies Xlib, Xext, XDamage, XFixes, X11-XCB, XCB, xcb-shm, libyuv, the Vulkan loader, the V3D driver, the C and C++ runtimes and the shared codec libraries for compatibility mode. System FFmpeg is invoked for unrecognized commands. The optional tests use NumPy, Pillow, DejaVu Sans Mono, PyAV and Xvfb. Those packages and the UU Remote host are installed separately.

UU Remote, Raspberry Pi and OpenCode names identify interoperability targets. This project is independent of their maintainers.
