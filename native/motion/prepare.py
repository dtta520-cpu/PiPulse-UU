"""Apply PiPulse's two isolated search shortcuts to private codec sources."""
from hashlib import sha256
from pathlib import Path
import re
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ARCHIVES = {
    'x264': ('x264_0.164.3108+git31e19f9.orig.tar.gz', 'x264-0.164.3108+git31e19f9',
             '41606cb8e788a7f8c4514290646d4ba5c7bc68d9e1ccd1a73f446a90546913eb'),
    'x265': ('x265_4.1.orig.tar.xz', 'x265_4.1',
             '85abb8a850000bf693947459c42a666a3ecd6de10a2ac6b3c6647554b14d3270'),
}


def unpack(root):
    root.mkdir(parents=True, exist_ok=True)
    for name, (filename, folder, digest) in ARCHIVES.items():
        archive = HERE / 'vendor' / filename
        if sha256(archive.read_bytes()).hexdigest() != digest:
            raise ValueError(f"unexpected archive: {archive}")
        target = root / name
        if target.exists():
            if target.is_symlink() or not target.is_dir():
                raise ValueError(f"expected a private source directory: {target}")
            continue
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            with tarfile.open(archive) as package:
                package.extractall(scratch, filter='data')
            (Path(scratch) / folder).rename(target)


def insert(dst, digest, marker=None, name=None, *, after=False, edits=None):
    data = dst.read_bytes()
    # Only replace an existing, delimited insertion in a private build tree.
    start = b"/* Begin PiPulse private extension */\n"
    end = b"/* End PiPulse private extension */\n"
    raw = re.sub(re.escape(start) + b'.*?' + re.escape(end), b'', data, flags=re.S)
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"unexpected source version: {dst}")
    edited = raw
    for marker, payload, after in edits or [(marker, (HERE / name).read_bytes(), after)]:
        if edited.count(marker) != 1:
            raise ValueError(f"unexpected anchor in {dst}: {marker!r}")
        i = edited.index(marker) + (len(marker) if after else 0)
        edited = edited[:i] + start + payload + end + edited[i:]
    if data != edited:
        dst.write_bytes(edited)


def prepare(root):
    unpack(root)
    insert(root / "x264/encoder/analyse.c",
           "4f001999b9ba9fda55b6b2818ceba151ea65ab67e8da0dc26b082ef1b579da96",
           edits=[
               (b"            /* Special fast-skip logic using information from mb_info. */",
                (HERE / "x264.inc").read_bytes(), False),
               (b"                    goto skip_analysis;\n                }\n                /* Reset the information accordingly */",
                b"                    if (h->fenc->opaque)\n"
                b"                        ((uint16_t*)h->fenc->opaque)[h->mb.i_mb_xy] = b_skip ? 0xc080 : 0x8080;\n",
                False),
           ])
    insert(root / "x264/encoder/slicetype.c",
           "15cea2a5022ff01b4a92f5061c5131cc84ab98c9408ac578068cd7fc10f84d09",
           b"            int16_t (*fenc_mv)[2] = fenc_mvs[l];", "avc_lowres.inc")
    insert(root / "x265/source/encoder/analysis.cpp",
           "c7ca102c4253ad7e003c20864eddbd244476783b42785676b68ffa42f7718048",
           b"    m_modeDepth[0].fencYuv.copyFromPicYuv(*m_frame->m_fencPic, ctu.m_cuAddr, 0);\n",
           "x265.inc", after=True)
    insert(root / "x265/source/common/lowres.h",
           "feeb4d1b5c8f59db876b7ba7f5a23092d1b78ced17c5ae9eb03e43f3db7acb53",
           b"    int    frameNum;         // Presentation frame number", "lowres.inc")
    insert(root / "x265/source/encoder/slicetype.cpp",
           "72439b08da28af0a38bc1d0ddd3ef4f26d7a19f28da486166d8d37c78e09b26d",
           edits=[
               (b"        preFrame->m_lowres.init(preFrame->m_fencPic, preFrame->m_poc);\n",
                b"        preFrame->m_lowres.ppVectors = (const uint16_t *)preFrame->m_userData;\n", True),
               (b"            primitives.cu[sizeIdx].intra_pred[PLANAR_IDX](prediction, cuSize, neighbours[planar]",
                b"            if (!fenc.ppCode(cuX, cuY, widthInCU))\n            {\n", False),
               (b"            icost += intraPenalty + lowresPenalty;", b"            }\n", False),
               (b"        ReferencePlanes* fref = i ? fref1 : wfref0;\n",
                (HERE / "lowres_me.inc").read_bytes(), True),
           ])


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve())
