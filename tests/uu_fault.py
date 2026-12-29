"""Exercise DMA slots, tiny updates and device loss on a private Xvfb."""
import argparse
import os
from pathlib import Path
import select
import subprocess
import tempfile
import av
from uu_check import ROOT,isolated,check_temp
from virtual_x11 import Painter
from pulse.uu_video import motion_shader


def run(tmp,display,canvas,size,hevc,dma,fail_at):
    check_temp()
    w,h=size
    exe=tmp/'fault'
    lib='motion265.so' if hevc else 'motion264.so'
    subprocess.run(['cc','-Wall','-Wextra','-Werror','-O2','-rdynamic','-o',str(exe),
                    str(ROOT/'tests/uu_fault.c'),'-L'+str(ROOT/'bin'),'-l:'+lib,
                    '-Wl,-rpath,'+str(ROOT/'bin'),'-ldl'],check=True)
    shader=tmp/'shader'
    shader.write_bytes(motion_shader(hevc))
    clip=tmp/'raw'
    env=dict(HOME=str(tmp),XDG_RUNTIME_DIR=str(tmp),PATH='/usr/bin:/bin',
             XAUTHORITY=os.environ['XAUTHORITY'],PIPULSE_PRIVATE_XVFB=display,
             PIPULSE_MOTION_SHM=str(dma),PIPULSE_MOTION_MAP=str(dma),PIPULSE_MOTION_STATS='1')
    rfd,wfd=os.pipe()
    with clip.open('wb') as dst:
        proc=subprocess.Popen([exe,shader,str(wfd),str(fail_at),str(w),str(h)],env=env,stdin=subprocess.PIPE,
                              stdout=dst,stderr=subprocess.PIPE,pass_fds=[wfd])
        os.close(wfd)
        try:
            for i in range(19):
                if not select.select([rfd],[],[],8)[0] or os.read(rfd,1)!=b'X':
                    raise RuntimeError('missing capture acknowledgement')
                if i in (0,3,7,14,18):
                    canvas.rect(0x111111,0,0,w,h)
                    canvas.rect(0x2244ff,13,41,96,77)
                canvas.rect(0x18f821 if i%2 else 0xf81212,w-67,h-53,61,47)
                proc.stdin.write(b'.')
                proc.stdin.flush()
            _,err=proc.communicate(timeout=10)
        finally:
            os.close(rfd)
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    assert proc.returncode==0 and b'PiPulse UU: V3D ' in err,err
    assert (b'export=1 attach=1' in err)==bool(dma),err
    assert (b'V3D stopped' in err)==bool(fail_at),err
    with av.open(str(clip),format='hevc' if hevc else 'h264') as dec:
        dec.streams.video[0].codec_context.options={'err_detect':'explode'}
        frames=0
        for j,frame in enumerate(dec.decode(video=0)):
            assert not frame.is_corrupt
            image=frame.to_image()
            assert image.getpixel((32,60))[2]>165,('lost background',j,err)
            assert image.getpixel((w-31,h-24))[j%2]>165,('lost partial update',j,err)
            frames+=1
        assert frames==19,frames
    print(lib,size,'dma',dma,'fail frame',fail_at,'decoded',frames,flush=True)


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    opts=args.parse_args()
    for dims in [(1024,768),(852,482)]:
        with tempfile.TemporaryDirectory() as d, isolated(opts.xvfb,dims) as x:
            painter=Painter(x)
            try:
                for codec in (False,True):
                    for shared,loss in [(1,0),(1,5),(1,8),(0,5)]:
                        run(Path(d),x,painter,dims,codec,shared,loss)
            finally:
                painter.close()
