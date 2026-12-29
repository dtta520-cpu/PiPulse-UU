"""Package only the standalone source and its explicit build outputs."""
import gzip
import hashlib
from pathlib import Path
import re
import sys
import tarfile

SOURCE = (
    ".gitignore", "Makefile", "README.md", "pipulse-vk.pc",
    "include/pipulse_vk.h", "examples/inspect.c", "examples/pipe.c",
    "shaders/motion.comp", "shaders/nv12.comp",
    "src/api.c", "src/engine.c", "src/engine.h", "src/convert.inc",
    "tools/embed.py", "tools/dist.py", "tests/test_frames.py", "tests/test_lifetime.c",
)
SDK = {
    "bin/inspect": "build/inspect",
    "bin/ppvk-pipe": "build/ppvk-pipe",
    "lib/libpipulse_vk.so.1": "build/libpipulse_vk.so.1",
    "lib/libpipulse_vk.a": "build/libpipulse_vk.a",
    "lib/pkgconfig/pipulse-vk.pc": "pipulse-vk.pc",
}


def archive(target, binary):
    name = f"PiPulse-VK-api1-{target}"
    path = Path("dist", name + ".tar.gz")
    files = {f: f for f in SOURCE}
    if binary:
        files.update(SDK)
    tmp = path.with_suffix(".new")
    with tmp.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz, \
            tarfile.open(mode="w", fileobj=gz, format=tarfile.USTAR_FORMAT) as tar:
        for dest, src in sorted(files.items()):
            info = tar.gettarinfo(src, arcname=f"{name}/{dest}")
            if not info.isfile():
                raise ValueError(f"expected a regular file: {src}")
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if dest.startswith("bin/") or dest.endswith(".so.1") else 0o644
            with open(src, "rb") as handle:
                tar.addfile(info, handle)
        if binary:
            link = tarfile.TarInfo(f"{name}/lib/libpipulse_vk.so")
            link.type = tarfile.SYMTYPE
            link.linkname = "libpipulse_vk.so.1"
            link.mode = 0o777
            tar.addfile(link)
    tmp.replace(path)
    return f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"


if __name__ == "__main__":
    triplet = sys.argv[1]
    if not re.fullmatch(r"[A-Za-z0-9_.+-]+", triplet) or triplet == "source":
        raise ValueError("expected a compiler target triplet")
    Path("dist").mkdir(exist_ok=True)
    sums = archive("source", False) + archive(triplet, True)
    Path("dist/SHA256SUMS").write_text(sums, encoding="ascii")
    print(sums, end="")
