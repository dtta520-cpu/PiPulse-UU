"""Exercise the installed C interface against an independent NumPy reference."""
import argparse
import ctypes as ct
from pathlib import Path
import subprocess
import sys
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GPU, V3D, CPU = range(3)
NV12, I420 = range(2)
MOTION, PORTABLE = 1, 2
DEVICE, FLAGS, REQUIRE_SUBGROUPS = GPU, 0, False
U32, PTR, SIZE = ct.c_uint32, ct.c_void_p, ct.c_size_t


class Config(ct.Structure):
    _fields_ = [(name, U32) for name in ("width", "height", "format", "device", "flags")]


class Rect(ct.Structure):
    _fields_ = [(name, U32) for name in ("x", "y", "width", "height")]


class Frame(ct.Structure):
    _fields_ = [("yuv", PTR), ("size", SIZE), ("cols", U32), ("rows", U32),
                ("unchanged", PTR), ("dy", PTR)]


lib = ct.CDLL(str(ROOT / "build/libpipulse_vk.so"))
lib.ppvk_create.argtypes = [ct.POINTER(Config), PTR, SIZE]
lib.ppvk_create.restype = PTR
lib.ppvk_device_name.argtypes = [PTR]
lib.ppvk_device_name.restype = ct.c_char_p
lib.ppvk_uses_subgroups.argtypes = [PTR]
lib.ppvk_uses_subgroups.restype = ct.c_int
lib.ppvk_process.argtypes = [PTR, PTR, SIZE, SIZE, ct.POINTER(Rect), ct.POINTER(Frame)]
lib.ppvk_process.restype = ct.c_int
for func in (lib.ppvk_reset, lib.ppvk_destroy):
    func.argtypes = [PTR]
    func.restype = None


def reference(bgrx, layout):
    """Compute 4:2:0 on scalar channels, rounding once per 2x2 chroma cell."""
    rgb = bgrx[:, :, :3].astype(np.int32)
    b, g, r = rgb.transpose(2, 0, 1)
    y = ((25*b + 129*g + 66*r + 4224) >> 8).astype(np.uint8)
    cells = rgb[0::2, 0::2] + rgb[0::2, 1::2] + rgb[1::2, 0::2] + rgb[1::2, 1::2]
    b, g, r = cells.transpose(2, 0, 1)
    u = ((112*b - 74*g - 38*r + 131584) >> 10).astype(np.uint8)
    v = ((112*r - 94*g - 18*b + 131584) >> 10).astype(np.uint8)
    chroma = np.stack((u, v), axis=2 if layout == NV12 else 0)
    return y.tobytes() + chroma.tobytes(), (y, u, v)


def unchanged_tiles(prev, planes):
    h, w = planes[0].shape
    rows, cols = (h + 15) // 16, (w + 15) // 16
    if prev is None:
        return np.zeros((rows, cols), dtype=bool)
    out = np.ones((rows, cols), dtype=bool)
    for before, after, side in zip(prev, planes, (16, 8, 8)):
        delta = np.zeros((rows*side, cols*side), dtype=bool)
        delta[:after.shape[0], :after.shape[1]] = before != after
        out &= ~delta.reshape(rows, side, cols, side).any(axis=(1, 3))
    return out


class Stream:
    def __init__(self, width, height, layout=NV12, search=True, *, portable=False):
        self.layout, self.search = layout, search
        self.w, self.h = width, height
        self.old = self.planes = None
        err = ct.create_string_buffer(256)
        device = GPU if portable and DEVICE == V3D else DEVICE
        flags = FLAGS | (MOTION if search else 0) | (PORTABLE if portable else 0)
        cfg = Config(width, height, layout, device, flags)
        self.ptr = lib.ppvk_create(cfg, err, len(err))
        if not self.ptr:
            raise RuntimeError(err.value.decode())

    def __enter__(self):
        return self

    def __exit__(self, *args):
        lib.ppvk_destroy(self.ptr)

    def reset(self):
        lib.ppvk_reset(self.ptr)
        self.old = self.planes = None

    def check(self, case, image, rect=None):
        case.assertEqual(image.shape, (self.h, self.w, 4))
        case.assertEqual(image.strides[1:], (4, 1))
        stride = image.strides[0]
        # Padding after the final row is deliberately excluded.
        length = (self.h - 1) * stride + 4*self.w
        damage = Rect(*rect) if rect else None
        frame = Frame()
        rc = lib.ppvk_process(self.ptr, image.ctypes.data, length, stride, damage, frame)
        case.assertEqual(rc, 0)
        case.assertEqual(frame.size, self.w*self.h*3//2)
        shape = (frame.rows, frame.cols)
        case.assertEqual(shape, ((self.h + 15)//16, (self.w + 15)//16))
        expected, planes = reference(image, self.layout)
        observed = ct.string_at(frame.yuv, frame.size)
        if observed != expected:
            i = next(i for i, (a, b) in enumerate(zip(observed, expected)) if a != b)
            case.fail(f"YUV byte {i} was {observed[i]}, expected {expected[i]}")
        size = frame.rows * frame.cols
        actual = np.frombuffer(ct.string_at(frame.unchanged, size), np.uint8).reshape(shape)
        np.testing.assert_array_equal(actual, unchanged_tiles(self.planes, planes))
        case.assertEqual(bool(frame.dy), self.search)
        moves = np.zeros(shape, dtype=np.int8)
        if self.search:
            moves = np.frombuffer(ct.string_at(frame.dy, size), np.int8).reshape(shape)
            for row, col in zip(*np.nonzero(moves)):
                case.assertIsNotNone(self.old)
                dy = int(moves[row, col])
                y, x = 16*row, 16*col
                case.assertTrue(-127 <= dy <= 127 and 0 <= y+dy <= self.h-16)
                case.assertTrue(y+16 <= self.h and x+16 <= self.w)
                case.assertTrue(np.array_equal(image[y:y+16, x:x+16, :3],
                                               self.old[y+dy:y+dy+16, x:x+16, :3]),
                                f"false match at ({x}, {y}), dy={dy}")
        self.old, self.planes = image.copy(), planes
        return actual, moves


class Frames(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(354)

    def image(self, w, h, padding=0):
        size = (h-1)*(4*w+padding) + 4*w
        data = self.rng.integers(256, size=size, dtype=np.uint8)
        return np.ndarray((h, w, 4), np.uint8, data, strides=(4*w+padding, 4, 1))

    def test_config_and_device(self):
        for bad in (None, Config(63, 64), Config(66, 64), Config(64, 65),
                    Config(1924, 1080), Config(1920, 1090), Config(64, 64, 2),
                    Config(64, 64, 0, 3), Config(64, 64, 0, 0, 4),
                    Config(64, 64, 0, V3D, PORTABLE)):
            msg = ct.create_string_buffer(b"1234567")
            self.assertFalse(lib.ppvk_create(bad, msg, 3))
            self.assertTrue(msg.value)
            self.assertEqual(msg.raw[2:], b"\x004567\x00")
        self.assertFalse(lib.ppvk_create(None, None, 0))
        self.assertEqual(lib.ppvk_device_name(None), b"")
        self.assertEqual(lib.ppvk_uses_subgroups(None), 0)
        lib.ppvk_reset(None)
        lib.ppvk_destroy(None)
        with Stream(64, 64) as s:
            self.assertTrue(lib.ppvk_device_name(s.ptr))
            if FLAGS & PORTABLE:
                self.assertEqual(lib.ppvk_uses_subgroups(s.ptr), 0)
            if REQUIRE_SUBGROUPS or DEVICE == V3D:
                self.assertEqual(lib.ppvk_uses_subgroups(s.ptr), 1)
            if DEVICE == V3D:
                self.assertTrue(lib.ppvk_device_name(s.ptr).startswith(b"V3D "))

    def test_invalid_input_keeps_history(self):
        raw = self.image(256, 256, 7)
        data, pitch = raw.ctypes.data, raw.strides[0]
        n = 255*pitch + 1024
        huge = SIZE(-1).value
        with Stream(256, 256) as stream:
            stream.check(self, raw)
            bad = [(None, n, pitch, None), (data, n-1, pitch, None),
                   (data, n, 1023, None), (data, huge, huge, None)]
            for r in [(0, 0, 0, 1), (0, 0, 1, 0), (255, 255, 1, 2),
                      (-1, 0, 1, 1), (1, 1, -1, -1), (256, 1, 1, 1)]:
                bad.append((data, n, pitch, Rect(*r)))
            for args in bad:
                out = Frame(1, 2, 3, 4, 5, 6)
                self.assertEqual(lib.ppvk_process(stream.ptr, *args, out), -1)
                self.assertEqual(bytes(out), bytes(Frame()))
            self.assertEqual(lib.ppvk_process(None, data, n, pitch, None, Frame()), -1)
            self.assertEqual(lib.ppvk_process(stream.ptr, data, n, pitch, None, None), -1)
            flags, moves = stream.check(self, raw)
            self.assertTrue(flags.all())
            self.assertFalse(moves.any())

    def test_formats_strides_edges_and_reset(self):
        for w, h in ((64, 64), (68, 66), (356, 210), (516, 258), (852, 482)):
            for layout in (NV12, I420):
                for search in (False, True):
                    with self.subTest(w=w, h=h, layout=layout, search=search), \
                            Stream(w, h, layout, search) as stream:
                        raw = self.image(w, h, 3)
                        stream.check(self, raw, (w-1, h-1, 1, 1))
                        raw[:, :, 3] ^= 255
                        flags, _ = stream.check(self, raw)
                        self.assertTrue(flags.all())
                        for rect in [(15, 15, 4, 4), (w-7, h-3, 7, 3), (0, 8, w, 2)]:
                            x, y, rw, rh = rect
                            raw[y:y+rh, x:x+rw, :3] ^= 255
                            _, dy = stream.check(self, raw, rect)
                            self.assertFalse(dy.any())
                        stream.reset()
                        stream.check(self, self.image(w, h), (0, 0, 1, 1))

    def test_chroma_only_and_subquantum_changes(self):
        for layout in (NV12, I420):
            with Stream(132, 130, layout) as s:
                raw = np.zeros((130, 132, 4), np.uint8)
                raw[:, :, 2] = 255
                s.check(self, raw)
                # Red and this green have the same rounded Y (=82).
                raw[16:18, 16:18, :3] = [0, 131, 0]
                flags, _ = s.check(self, raw, (16, 16, 2, 2))
                self.assertEqual(np.count_nonzero(flags == 0), 1)
                self.assertEqual(s.planes[0][16, 16], 82)
                raw[:] = 0
                s.check(self, raw)
                raw[0, 0, 0] = 1
                flags, dy = s.check(self, raw, (0, 0, 1, 1))
                self.assertTrue(flags.all())
                self.assertFalse(dy.any())

    def test_signed_scroll_pixel_verification_and_cooldown(self):
        w, h = 512, 384
        for layout in (NV12, I420):
            with Stream(w, h, layout) as stream:
                raw = self.image(w, h)
                stream.check(self, raw)
                for shift in (9, -9, 1, -1, 127, -127, 150):
                    raw = np.roll(raw, -shift, axis=0)
                    raw[17, 34, :3] ^= 255
                    raw[:, :, 3] ^= 255
                    _, dy = stream.check(self, raw)
                    self.assertEqual(dy[1, 2], 0)
                    if abs(shift) <= 127:
                        self.assertGreater(np.count_nonzero(dy == shift),
                                           w*(h-abs(shift))//256 * 0.70)
                    else:
                        self.assertFalse(dy.any())
                for _ in range(8):
                    raw = self.image(w, h)
                    self.assertFalse(stream.check(self, raw)[1].any())
                for n in range(4):
                    raw = np.roll(raw, -13, axis=0)
                    _, dy = stream.check(self, raw)
                    if n >= 2:
                        self.assertGreater(np.count_nonzero(dy == 13), 500)
                stream.reset()
                stream.check(self, raw)
                self.assertGreater(np.count_nonzero(stream.check(self, np.roll(raw, 9, 0))[1] == -9), 500)

    def test_full_hd_and_independent_streams(self):
        for w, h in ((1920, 1080), (1920, 1088)):
            with Stream(w, h, NV12) as a, Stream(w, h, I420, False) as b:
                raw = self.image(w, h)
                a.check(self, raw)
                b.check(self, raw)
                patch = raw.copy()
                patch[-2:, -2:, :3] ^= 255
                a.check(self, patch, (w-2, h-2, 2, 2))
                self.assertTrue(b.check(self, raw)[0].all())

    def test_scrolling_viewport_and_partial_edits(self):
        w, h = 852, 482
        for layout in (NV12, I420):
            with Stream(w, h, layout) as s:
                raw = self.image(w, h, 5)
                s.check(self, raw)
                for shift in (7, -11, 33, -65):
                    rect = (149, 25, 691, 421)
                    x, y, rw, rh = rect
                    view = raw[y:y+rh, x:x+rw]
                    view[:] = np.roll(view, -shift, axis=0)
                    same, dy = s.check(self, raw, rect)
                    self.assertTrue(same[:, :9].all())
                    self.assertGreater(np.count_nonzero(dy == shift), 500)
                    # Edit the current input slot in place. The following scroll
                    # must refer to the edited frame and not a stale full upload.
                    raw[169:181, 472:489, :3] ^= 255
                    _, dy = s.check(self, raw, (472, 169, 17, 12))
                    self.assertFalse(dy.any())

    def test_raw_video_pipe(self):
        exe = ROOT / "build/ppvk-pipe"
        images = [self.image(132, 98) for _ in range(3)]
        src = b"".join(img.tobytes() for img in images)
        for layout, name in ((NV12, "nv12"), (I420, "i420")):
            cmd = [exe, "132", "98", name]
            if DEVICE == CPU:
                cmd.append("--cpu")
            expected = b"".join(reference(img, layout)[0] for img in images)
            proc = subprocess.run(cmd, input=src, capture_output=True, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(proc.stdout == expected, "unexpected YUV output")
            bad = subprocess.run(cmd, input=src[:-1], capture_output=True, timeout=60)
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stdout, expected[:2*132*98*3//2])
            self.assertIn(b"incomplete BGRX frame", bad.stderr)


class PathComparison(unittest.TestCase):
    """Optional exhaustive check on a device that supports the fast path."""

    def snapshot(self, stream, image, damage=None):
        result = Frame()
        rc = lib.ppvk_process(stream.ptr, image.ctypes.data, image.nbytes, image.strides[0],
                              damage, result)
        self.assertEqual(rc, 0)
        n = result.cols * result.rows
        return (ct.string_at(result.yuv, result.size), ct.string_at(result.unchanged, n),
                ct.string_at(result.dy, n))

    def compare(self, layout):
        w, h = 516, 386  # partial tiles on both edges, padded I420 chroma
        rng = np.random.default_rng(51821 + layout)
        y = np.arange((h+15)//16)[:, None] * 16
        x = np.arange((w+15)//16)[None, :] * 16
        with Stream(w, h, layout) as fast, Stream(w, h, layout, portable=True) as portable:
            self.assertEqual(lib.ppvk_uses_subgroups(fast.ptr), 1, "16-lane subgroups required")
            self.assertEqual(lib.ppvk_uses_subgroups(portable.ptr), 0)
            image = rng.integers(256, size=(h, w, 4), dtype=np.uint8)
            self.assertTrue(self.snapshot(fast, image) == self.snapshot(portable, image))
            for magnitude in range(1, 128):
                for dy in (magnitude, -magnitude):
                    image = np.roll(image, -dy, axis=0)
                    image[:, :, 3] ^= 255
                    result = self.snapshot(fast, image)
                    self.assertTrue(result == self.snapshot(portable, image), dy)
                    hints = np.frombuffer(result[2], np.int8).reshape(y.size, x.size)
                    valid = (y+dy >= 0) & (y+16+dy <= h) & (y+16 <= h) & (x+16 <= w)
                    np.testing.assert_array_equal(hints, np.where(valid, dy, 0))
            for i in range(100):
                x0, y0 = int(rng.integers(w)), int(rng.integers(h))
                rw, rh = int(rng.integers(1, w-x0+1)), int(rng.integers(1, h-y0+1))
                image[y0:y0+rh, x0:x0+rw, :3] ^= int(rng.integers(1, 256))
                rect = Rect(x0, y0, rw, rh)
                result = self.snapshot(fast, image, rect)
                self.assertTrue(result == self.snapshot(portable, image, rect), i)
                self.assertTrue(result[0] == reference(image, layout)[0], i)

    def test_nv12(self):
        self.compare(NV12)

    def test_i420(self):
        self.compare(I420)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--cpu", action="store_true")
    group.add_argument("--v3d", action="store_true")
    parser.add_argument("--portable", action="store_true")
    parser.add_argument("--require-subgroups", action="store_true")
    parser.add_argument("--compare-paths", action="store_true")
    args, remaining = parser.parse_known_args()
    if args.portable and (args.require_subgroups or args.v3d or args.compare_paths):
        parser.error("--portable conflicts with the requested subgroup path")
    DEVICE = CPU if args.cpu else V3D if args.v3d else GPU
    FLAGS = PORTABLE if args.portable else 0
    REQUIRE_SUBGROUPS = args.require_subgroups
    suite = "PathComparison" if args.compare_paths else "Frames"
    unittest.main(argv=[sys.argv[0], *remaining], defaultTest=suite, verbosity=2)
