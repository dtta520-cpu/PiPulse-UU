#!/usr/bin/python3 -I
"""Package the committed plug-in and its matching Raspberry Pi binaries."""
from hashlib import sha256
from pathlib import Path
import gzip
import io
import os
import struct
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pulse import __version__
from native.motion.prepare import ARCHIVES

VERSION = "v" + __version__
NAME = "PiPulse-UU-" + VERSION
LIBS = ("capture", "capture-mv", "v3d", "v3d-mv", "uu", "hevc", "motion264", "motion265")
SHADERS = ("nv12", "i420", "mv-nv12", "mv-i420", "motion")
ASSETS = tuple(f"bin/{lib}.so" for lib in LIBS) + tuple(f"bin/{s}.spv" for s in SHADERS)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def files():
    git("diff", "--quiet", "HEAD", "--")
    raw = git("archive", "--format=tar", "HEAD")
    items = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as src:
        for member in src:
            if member.isdir():
                continue
            path = member.name
            if path == "uu/bin/ffmpeg":
                if not member.issym() or member.linkname != "../../pulse/uu_video.py":
                    raise ValueError("uu/bin/ffmpeg must be the relative link in the source tree")
                items[path] = (member.linkname, 0o777)
            elif (not member.isfile() or path.startswith(("uu/", "bin/", "build/", "dist/"))
                  or path.endswith((".env", ".key", ".pem", ".log", ".pyc", ".so", ".spv"))):
                raise ValueError("unexpected source file " + path)
            else:
                items[path] = (src.extractfile(member).read(), 0o755 if member.mode & 0o111 else 0o644)
    for path in ["uu-pi", "pipulse", "pulse/uu_video.py"]:
        if items[path][1] != 0o755:
            raise ValueError("missing executable bit for " + path)
    for required in ("uu/bin/ffmpeg", "RELEASE_NOTES.md", "README.md", "THIRD_PARTY.md",
                     "licenses/x264-COPYING", "licenses/x265-COPYING", "core/src/engine.c"):
        if required not in items:
            raise ValueError("missing " + required)
    for archive, _, expected in ARCHIVES.values():
        if sha256(items["native/motion/vendor/" + archive][0]).hexdigest() != expected:
            raise ValueError("unexpected encoder source " + archive)
    return items


def binaries():
    for name in ASSETS:
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"build the plug-in first, missing {name}")
        data = path.read_bytes()
        if name.endswith(".so"):
            # ELF64 little-endian ET_DYN, EM_AARCH64.
            if data[:6] != b"\x7fELF\x02\x01" or struct.unpack_from("<HH", data, 16) != (3, 183):
                raise ValueError("expected an arm64 shared library " + name)
        elif len(data) < 20 or len(data) % 4 or data[:4] != b"\x03\x02\x23\x07":
            raise ValueError("invalid SPIR-V header " + name)
        if os.fsencode(ROOT) in data:
            raise ValueError("private build path in " + name)
        yield name, (data, 0o755 if name.endswith(".so") else 0o644)


def archive(path, items, epoch):
    with path.open("wb") as out, gzip.GzipFile(filename="", mode="wb", fileobj=out, mtime=0) as gz:
        with tarfile.open(mode="w", fileobj=gz, format=tarfile.GNU_FORMAT) as tar:
            for name, (content, mode) in sorted(items.items()):
                header = tarfile.TarInfo(NAME + "/" + name)
                header.mtime, header.mode = epoch, mode
                if isinstance(content, str):
                    header.type, header.linkname = tarfile.SYMTYPE, content
                    tar.addfile(header)
                else:
                    header.size = len(content)
                    tar.addfile(header, io.BytesIO(content))


def main():
    source = files()
    full = dict(source)
    full.update(binaries())
    epoch = int(git("show", "-s", "--format=%ct", "HEAD"))
    destination = ROOT / "dist" / VERSION
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination) as scratch:
        work = Path(scratch)
        archive(work / f"{NAME}-source.tar.gz", source, epoch)
        archive(work / f"{NAME}-pi5-arm64.tar.gz", full, epoch)
        (work / "RELEASE_NOTES.md").write_bytes(source["RELEASE_NOTES.md"][0])
        outputs = sorted(work.iterdir())
        manifest = work / "SHA256SUMS"
        manifest.write_text("".join(f"{sha256(f.read_bytes()).hexdigest()}  {f.name}\n" for f in outputs))
        for item in [*outputs, manifest]:
            item.replace(destination / item.name)
    print(destination)


if __name__ == "__main__":
    main()
