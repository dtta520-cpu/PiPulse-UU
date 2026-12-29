"""Embed validated SPIR-V words in a C translation unit."""
from pathlib import Path
import struct
import sys


def embed(path):
    data = path.read_bytes()
    if len(data) < 20 or len(data) % 4 or data[:4] != b"\x03\x02\x23\x07":
        raise ValueError(f"invalid SPIR-V file {path}")
    name = path.stem.replace("-", "_")
    print(f"static const uint32_t {name}[] = {{")
    for pos in range(0, len(data), 32):
        words = struct.iter_unpack("<I", data[pos:pos + 32])
        print("    " + ", ".join(f"0x{word:08x}u" for (word,) in words) + ",")
    print("};")


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        embed(Path(argument))
