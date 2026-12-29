"""Build and validate optional x265 repeat pictures on generated frames.

The repeat is the *second* P picture after an IDR on a uniform grey screen.
Require exact parameter sets and check bit-exact decoding after arbitrary changes.
Nothing is taken from a desktop or recording. Run with --out to rebuild the
small C data file, or without it to check the one that ships with PiPulse.
"""
import argparse
from pathlib import Path
import subprocess
import struct
import sys
import tempfile
import io
import av
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pulse.bench import check_temp
from pulse.scene import Scroll

AUD=bytes.fromhex('000000014601')
SLICE=bytes.fromhex('0000010201d0')
HEADER=ROOT/'native/hevc_repeat_data.h'


def build_feed(temp,mode=ROOT,motion=False):
    target=Path(temp)/'feed'
    subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-rdynamic','-o',str(target),
                    str(ROOT/'tests/uu_feed.c'),'-L'+str(mode/'bin'),'-l:motion265.so' if motion else '-l:hevc.so',
                    '-Wl,-rpath,'+str(mode/'bin')],check=True)
    return target


def decode(data):
    with av.open(io.BytesIO(data),format='hevc') as container:
        decoder=container.streams.video[0].codec_context
        decoder.options={'err_detect':'explode'}
        decoder.thread_count=2
        for frame in container.decode(video=0):
            assert not frame.is_corrupt and frame.format.name=='yuv420p'
            yield frame.to_ndarray(format='yuv420p')


def packets(data):
    assert data.startswith(AUD)
    return [AUD+segment for segment in data.split(AUD)[1:]]


def set_poc(unit,poc):
    assert 1<poc<32 and unit.startswith(AUD+b'\x30'+SLICE)
    assert unit[13]&7==1 and unit[14]==0xfc and unit[15]&240==0x50
    return unit[:13]+bytes([poc*8+1])+unit[14:]


def template(feed,w,h,fps):
    check_temp()
    # 130,130,130 becomes 128,128,128 in limited-range YUV.
    grey=np.full((h,w,4),130,np.uint8)
    scene=Scroll(w,h)
    rng=np.random.default_rng(206)
    random=rng.integers(256,size=grey.shape,dtype=np.uint8)
    frames=[grey,None,None,scene.array(0),random,scene.array(1),scene.array(2),grey]
    # The CPU path never uses repeat pictures, so this is always raw x265.
    buf=io.BytesIO()
    buf.write(struct.pack('11i',w,h,fps,fps//2,6000,8000,8000,0,0,4,1))
    for raw in frames:
        if raw is None:
            buf.write(bytes(16))
        else:
            buf.write(struct.pack('4i',0,0,w,h))
            buf.write(raw)
    buf.write(struct.pack('4i',-1,0,0,0))
    result=subprocess.run([str(feed),str(ROOT/'bin/i420.spv')],input=buf.getvalue(),
                          capture_output=True,check=True,timeout=10)
    canonical=packets(result.stdout)
    assert len(canonical)==len(frames)
    intro=canonical[0].split(b'\0\0\1\x28\x01',1)[0]
    assert len(intro)<160 and len(intro)<len(canonical[0])
    unit=canonical[2]
    assert unit==set_poc(unit,2) and len(unit)<256
    source=list(decode(result.stdout))
    assert len(source)==len(frames) and np.array_equal(source[1],source[2])
    # Carry each texture through a repeat. Then verify every original P is
    # still identical after the change in POC and reference history.
    modified=canonical[:2]
    order=[0,1]
    for i in range(2,len(canonical)):
        modified.append(set_poc(canonical[i],len(modified)))
        order.append(i)
        for _ in range(1+(fps==60)):
            modified.append(set_poc(unit,len(modified)))
            order.append(i)
    while len(modified)<fps//2:
        modified.append(set_poc(unit,len(modified)))
        order.append(len(canonical)-1)
    assert len(modified)==fps//2
    count=0
    for i,picture in enumerate(decode(b''.join(modified))):
        assert np.array_equal(picture,source[order[i]]),(w,h,fps,i,'reference drift')
        count+=1
    assert count==len(order)
    print(f'{w}x{h} {fps} fps, {len(intro)} header bytes, {len(unit)} repeat bytes, '
          f'{count} verified pictures',flush=True)
    return intro,unit


def render(entries):
    def literal(data):
        return '\n        '.join('"'+''.join(f'\\x{v:02x}' for v in data[i:i+16])+'"'
                                  for i in range(0,len(data),16))
    lines=['/* Generated on the Pi by tests/uu_hevc_templates.py using local libx265.',
           ' * Only exact VPS/SPS/PPS matches are accepted. See hevc_repeat.h. */',
           'static const struct repeat_sample samples[]={']
    for w,h,fps,head,unit in entries:
        lines.extend([f'    {{ {w},{h},{fps},{len(head)},{len(unit)},',
                      '        '+literal(head)+',','        '+literal(unit)+' },'])
    return '\n'.join([*lines,'};',''])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path)
    p.add_argument('--motion',action='store_true',help='Check the private 16x16 transform version')
    opts=p.parse_args()
    with tempfile.TemporaryDirectory() as work:
        feed=build_feed(work,motion=opts.motion)
        entries=[(w,h,fps,*template(feed,w,h,fps)) for w,h in [(1024,768),(1280,720),(1920,1080)]
                 for fps in (30,60)]
    data=render(entries)
    if opts.out:opts.out.write_text(data)
    else:
        expect=HEADER.with_name('hevc_motion_data.h') if opts.motion else HEADER
        assert data==expect.read_text(),'generated samples changed'


if __name__=='__main__':main()
