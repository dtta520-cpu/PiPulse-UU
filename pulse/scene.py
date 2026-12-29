"""Deterministic full-screen scroll with a terminal, dense text and a colour field.
The same pictures feed every preset. No user's desktop data is read.
"""
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
BOLD = '/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'


def build(w, h):
    k = w / 1920
    rng = np.random.default_rng(200512)
    a = np.zeros((h, w, 4), dtype=np.uint8)
    a[:] = (12, 19, 33, 255)
    x = np.linspace(-1, 1, w, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    field = (np.sin(9*x + 4*np.cos(2*np.pi*y)) + np.cos(23*x + 8*np.pi*y)
             + .3*np.sin(77*x - 10*np.pi*y))
    for i, (c, dy) in enumerate([(45, 25), (120, -11), (155, 17)]):
        a[:, :, i] = np.clip(c + field * (16 + i*6) + dy * np.sin(3*x + 6*np.pi*y), 0, 255)
    im = Image.fromarray(a)
    d = ImageDraw.Draw(im)
    def rect(box, fill, radius=12):
        d.rounded_rectangle(tuple(round(k*b) for b in box), radius=round(k*radius), fill=fill)
    def label(x, y, msg, size=22, color='#e5f8fd', bold=False):
        d.text((x*k, y*k), msg, font=ImageFont.truetype(BOLD if bold else FONT, max(8, round(k*size))), fill=color)
    rect((42, 35, 1120, 1045), '#101b29', 25)
    label(80, 65, 'PI / PULSE', 33, '#77f8ce', True)
    label(848, 75, 'SCROLL  /  05', 21, '#a2bcd5')
    colors = ['#60e3cf', '#a8bddd', '#ffad72', '#f2f7ff', '#848fff']
    for row in range(28):
        y0 = 132 + row * 31
        label(79, y0, f'{row+1:02d}', 19, '#546f90')
        s = str(rng.choice(['capture', 'telemetry', 'video', 'signal', 'render', 'link']))
        txt = f"{s:10s}  delay {rng.uniform(4,25):5.2f} ms   /   {rng.integers(70,300):3d} kB     "
        label(148, y0, txt, 20, colors[row % 5])
        for j in range(22):
            rect((809+j*12, y0+5, 815+j*12, y0+18), colors[row%5] if rng.random() > .34 else '#203851', 2)
    rect((1160, 48, 1874, 426), '#142439', 26)
    label(1200, 83, 'ORBIT  /  TELEMETRY', 28, '#f2c287', True)
    for i in range(5):
        yy = 165 + i*46
        rect((1201, yy, 1827, yy+1), '#2c4058', 0)
    for phase in range(3):
        points = [(k*(1200+i*2), k*(254+71*np.sin(i/20 + phase) + 30*np.sin(i/12+phase*4))) for i in range(315)]
        d.line(points, fill=colors[phase], width=max(1,round(3*k)))
    for row in range(14):
        y0 = 502 + row * 38
        label(1200, y0, f'NODE {row+1:02d}    {rng.integers(100000,999999)}    {rng.uniform(8,99):05.2f} %', 25, '#f5ffff', True)
    # Little-endian X11 TrueColor is B,G,R,X.
    return np.ascontiguousarray(np.asarray(im)[:, :, [2,1,0,3]])


class Scroll:
    shm = damage = control = False
    cursor = (-1, -1)

    def __init__(self, w=1920, h=1080):
        self.w, self.h, self.stride = w, h, w*4
        self.image = np.tile(build(w,h), (2,1,1))
        self.seq = 0

    def array(self, seq):
        y = (seq * max(1, round(self.h / 90))) % self.h
        return self.image[y:y+self.h]

    def poll(self, force=False):
        self.ptr = self.array(self.seq).ctypes.data
        self.seq += 1
        return 1

    def input(self, *_):
        pass

    def close(self):
        pass
