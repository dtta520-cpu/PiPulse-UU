"""Run synthetic BGRX through the real video plug-in ABI, then decode the stream.

Requires the four built UU codec modules, PyAV, NumPy, Pillow and Mesa lavapipe
with 16-wide subgroup support. There is no screen capture, DMA or user service.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from uu_quality import ROOT, inputs, verify
from pulse.uu_video import motion_shader


def exercise(directory, hevc, motion):
    codec = "265" if hevc else "264"
    lib = ("motion" + codec if motion else "hevc" if hevc else "uu") + ".so"
    exe = directory / ("feed-" + lib)
    program = directory / "shaders"
    if motion:
        program.write_bytes(motion_shader(hevc))
    else:
        program = ROOT / "bin" / ("i420.spv" if hevc else "nv12.spv")
    subprocess.run([
        "cc", "-O2", "-Wall", "-Wextra", "-Werror", "-rdynamic",
        "-Icore/include", "-Icore/src", *(["-DPP_MOTION"] if motion else []),
        "tests/uu_feed.c", "tests/uu_core_cpu.c", "native/uu_vulkan.c",
        "-Wl,--wrap=ppvk_engine_open,--wrap=ppvk_engine_run", "core/build/libpipulse_vk.a",
        "-l:libvulkan.so.1", "-Lbin", "-l:" + lib, "-Wl,-rpath," + str(ROOT / "bin"),
        "-o", str(exe)
    ], check=True, cwd=ROOT)
    env = dict(os.environ, LP_NATIVE_VECTOR_WIDTH="512", PIPULSE_MOTION_STATS="1")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    fps, count = 60, 32
    for w, h, kind, fault in [(640, 360, "scroll", False), (852, 482, "reverse", False),
                              (640, 360, "edge", False), (640, 360, "scroll", True)]:
        env.pop("PPVK_TEST_FAILURE", None)
        if fault:
            env["PPVK_TEST_FAILURE"] = "1"
        clip = directory / ("clip." + codec)
        with tempfile.TemporaryFile() as src, clip.open("wb") as dst:
            refs = inputs(src, kind, w, h, fps, count, hevc)
            src.seek(0)
            result = subprocess.run([exe, program], env=env, stdin=src, stdout=dst,
                                    stderr=subprocess.PIPE, timeout=90)
        log = result.stderr.decode(errors="replace")
        if result.returncode or "Test Vulkan CPU:" not in log or log.count("V3D stopped") != int(fault):
            raise RuntimeError(log)
        if motion and kind == "scroll" and not fault:
            stats = next(line for line in log.splitlines() if line.startswith("PiPulse motion:"))
            if int(dict(s.split("=") for s in stats.split()[2:])["moved"]) <= 0:
                raise AssertionError(stats)
        info = verify(clip, refs, kind, w, h, fps, hevc, check_uv=True)
        label = "fallback" if fault else kind
        print(f'{lib:12} {w}x{h} {label:8} {info["frames"]} decoded frames (software Vulkan)',
              flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pipulse-uu-core-") as work:
        for hevc in (False, True):
            for motion in (False, True):
                exercise(Path(work), hevc, motion)
