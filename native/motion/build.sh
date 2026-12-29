#!/bin/sh
# Rebuild the two private 8-bit libraries without installing or downloading anything.
set -eu
here=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
T=${1:?"expected a private build directory"}
mkdir -p "$T"
T=$(CDPATH= cd -- "$T" && pwd)
python3 "$here/prepare.py" "$T"
export CC=${CC:-gcc} CXX=${CXX:-g++}
export CFLAGS="-O3 -mcpu=cortex-a76 -fPIC -fstack-protector-strong -D_FORTIFY_SOURCE=2"
export CXXFLAGS="$CFLAGS"
mkdir -p "$T/264"
(
    cd "$T/264"
    if [ ! -f config.mak ]; then
        "$T/x264/configure" --enable-static --enable-pic --disable-cli --disable-opencl \
            --bit-depth=8 --chroma-format=420 --disable-avs --disable-swscale
    fi
    # Parent make flags (notably -B) must not force x264's in-tree
    # ./configure rule in this out-of-tree build.
    MAKEFLAGS= MFLAGS= make -j2 libx264.a
)
cmake -S "$T/x265/source" -B "$T/265" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DENABLE_CLI=OFF -DENABLE_SHARED=OFF -DENABLE_PIC=ON -DHIGH_BIT_DEPTH=OFF \
    -DENABLE_LIBNUMA=OFF -DENABLE_ASSEMBLY=ON -DENABLE_SVE=OFF -DENABLE_SVE2=OFF \
    -DENABLE_NEON_I8MM=OFF -DENABLE_NEON_DOTPROD=ON -DENABLE_HDR10_PLUS=OFF -DENABLE_LIBVMAF=OFF
ninja -C "$T/265" -j2 x265-static
