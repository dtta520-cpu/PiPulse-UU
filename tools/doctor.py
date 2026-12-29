#!/usr/bin/python3 -I
"""Local preflight. No installation, X session, or service access."""
import ctypes
import hashlib
import os
from pathlib import Path
import platform
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from native.motion.prepare import ARCHIVES
from pulse import uu


def found(library):
    try:
        ctypes.CDLL(library)
    except OSError:
        return False
    return True


def main():
    failed = []

    def report(label, missing, optional=False):
        missing = list(missing)
        if missing:
            print(('INFO  ' if optional else 'MISS  ') + label + '  ' + ', '.join(missing))
            if not optional:
                failed.append(label)
        else:
            print('OK    ' + label)

    sdk = Path(os.environ.get('SDK', '/usr'))
    tools = ('cc','g++','make','cmake','ninja','ar','ranlib','bash','pkg-config')
    shader_tools = ('glslangValidator','spirv-val')
    headers = ('vulkan/vulkan.h','x264.h','x265.h')
    x11 = ('X11/Xlib.h','X11/extensions/damagewire.h','X11/extensions/XShm.h','xcb/xcb.h','linux/dma-buf.h')
    libs = ('libX11.so','libXext.so','libXdamage.so.1','libXfixes.so.3','libX11-xcb.so.1',
            'libxcb.so','libxcb-shm.so.0','libvulkan.so.1','libyuv.so.0',
            'libx264.so.164','libx265.so.215')
    report('Linux arm64', [] if sys.platform.startswith('linux') and platform.machine() in ('aarch64','arm64')
           else ['Raspberry Pi 5, 64-bit Raspberry Pi OS Trixie'])
    report('Python', [] if sys.version_info >= (3,12) else ['Python >= 3.12'])
    report('Build tools', (t for t in tools if not shutil.which(t)))
    report('SPIR-V tools', (t for t in shader_tools if not os.access(sdk/'bin'/t,os.X_OK)))
    report('SDK headers', (h for h in headers if not (sdk/'include'/h).is_file()
                           and not (Path('/usr/include')/h).is_file()))
    report('System headers', (h for h in x11 if not (Path('/usr/include')/h).is_file()))
    report('Libraries', (lib for lib in libs if not found(lib)))
    try:
        uu.environment('gpu')
        report('Checkout path', [])
    except ValueError:
        report('Checkout path', ['use a path with ASCII letters, digits, dots, hyphens and underscores'])
    report('FFmpeg for passthrough', [] if os.access('/usr/bin/ffmpeg',os.X_OK) else ['ffmpeg'])
    report('UU host (needed for activation)', [] if os.access(uu.HOST,os.X_OK) else ['uuremote-server'], True)
    report('Xvfb (isolated integration tests)', [] if shutil.which('Xvfb') else ['xvfb'], True)
    report('Render node (verify with ./uu-pi check)',
           [] if any(os.access(p, os.R_OK|os.W_OK) for p in Path('/dev/dri').glob('renderD*'))
           else ['no accessible DRM render node'], True)
    bad = []
    for name,_,expected in ARCHIVES.values():
        src=ROOT/'native/motion/vendor'/name
        if not src.is_file() or hashlib.sha256(src.read_bytes()).hexdigest()!=expected:
            bad.append(name)
    report('Pinned source checksums',bad)
    if failed:
        print('See README.md for the dependency list.')
    return int(bool(failed))


if __name__=='__main__':
    sys.exit(main())
