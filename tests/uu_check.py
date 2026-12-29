"""Use the actual UU host's local encoder diagnostic on a private test X server.
This test does not need a UU account, a running host session or a real screen.
"""
import argparse
import ctypes as ct
import json
import os
import re
import select
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import av
import numpy as np
from virtual_x11 import Painter,isolated
from pulse.scene import Scroll
from pulse.uu_live import videos, xdisplay
from pulse.bench import atomic_write,check_temp,temperature

HOST='/usr/bin/uuremote-server'


def environment(directory,display,mode,fps,frames,extra=None):
    # This directory is a freshly-created, empty home and runtime directory.
    e=dict(HOME=directory,PATH='/usr/bin:/bin',UU_CONFIG=directory+'/config.json',
           XDG_RUNTIME_DIR=directory,XDG_CONFIG_HOME=directory,XDG_SESSION_TYPE='x11',
           XAUTHORITY=os.environ['XAUTHORITY'],DISPLAY=display,UU_DESKTOP_BACKEND='x11',
           UU_VIDEO_ENCODER='cpu',UU_VIDEO_CODEC='h264',UU_PROBE_FPS=str(fps),
           UU_PROBE_FRAMES=str(frames),RUST_LOG='warn')
    if mode!='stock':
        e.update(UU_FFMPEG_ROOT=str(ROOT/'uu'),PIPULSE_UU_MODE=mode)
    if extra:e.update(extra)
    return e


class Scene(Painter):
    def __init__(self,display,size):
        super().__init__(display)
        w,h=self.size=size
        x=self.x
        p,l,i,u=ct.c_void_p,ct.c_ulong,ct.c_int,ct.c_uint
        for func,ret,args in [(x.XCreatePixmap,l,[p,l,u,u,u]),(x.XDefaultVisual,p,[p,i]),
            (x.XCreateImage,p,[p,p,u,i,i,p,u,u,i,i]),(x.XPutImage,i,[p,l,p,p,i,i,i,i,u,u]),
            (x.XDestroyImage,i,[p]),(x.XFreePixmap,i,[p,l])]:
            func.restype,func.argtypes=ret,args
        self.pm=x.XCreatePixmap(self.d,self.root,w,2*h,24)
        pic=Scroll(w,h).image
        libc=ct.CDLL(None)
        libc.malloc.restype=p
        libc.malloc.argtypes=[ct.c_size_t]
        buf=libc.malloc(pic.nbytes)
        assert buf
        ct.memmove(buf,pic.ctypes.data,pic.nbytes)
        image=x.XCreateImage(self.d,x.XDefaultVisual(self.d,0),24,2,0,buf,w,h*2,32,w*4)
        assert image
        x.XPutImage(self.d,self.pm,self.gc,image,0,0,0,0,w,2*h)
        x.XSync(self.d,0)
        x.XDestroyImage(image)
        self.draw('scroll',0)

    def close(self):
        self.x.XFreePixmap(self.d,self.pm)
        super().close()

    def draw(self,kind,number):
        w,h=self.size
        delta=number*max(1,round(h/90))%h
        x0,y0,rw,rh=(317,203,227,35) if kind=='edit' else (0,0,w,h)
        if kind=='viewport':x0,y0,rw,rh=w//6,40,5*w//6-8,h-84
        if kind=='jump':delta=(number*181)%h
        self.x.XCopyArea(self.d,self.pm,self.root,self.gc,x0,y0+delta,rw,rh,x0,y0)
        self.x.XSync(self.d,0)


def probe(source,display,mode,fps=30,frames=33,truecolor=False,resume=False,hevc=False,preference=False):
    gop=round(fps/2)
    resume_after=2*gop+8
    aud=b'\0\0\1\x46\x01' if hevc else b'\0\0\1\x09'
    with tempfile.TemporaryDirectory(prefix='pipulse-uu-probe-') as d:
        output=d+('/capture.h265' if hevc else '/capture.h264')
        extra={'PIPULSE_UU_MOTION':'1'}
        if truecolor:extra['UU_PROBE_CHROMA']='444'
        if hevc:extra['UU_VIDEO_CODEC']='h265'
        env=environment(d,display,mode,fps,frames,extra)
        if preference:
            env.pop('UU_VIDEO_CODEC',None)
            codec='h265' if hevc else 'h264'
            subprocess.run([str(ROOT/'pipulse'),'uu',codec],cwd=d,env=env,capture_output=True,timeout=6,check=True)
            assert json.loads((Path(d)/'host_settings.json').read_text())['video_codec']==codec
        source.rect(0xf61910,0,0,*source.size)
        source.rect(0x2618f4,90,40,120,60)
        command=[HOST,'desktop-video-probe',output]
        p=subprocess.Popen(command,cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            end=time.monotonic()+14
            while p.poll() is None and time.monotonic()<end:
                if Path(output).exists() and Path(output).stat().st_size:
                    if not resume or Path(output).read_bytes().count(aud)>=resume_after:
                        break
                threading.Event().wait(.02)
            observed=videos(Path('/proc')/str(p.pid))
            assert len(observed)==1,observed
            video=observed[0]
            expected='ffmpeg' if (mode=='stock' or truecolor) else mode
            assert video.backend==expected and video.display==xdisplay(display),video
            if expected=='gpu':
                eligible=source.size[0]>=640 and source.size[1]>=360
                assert video.motion==eligible and video.v2==(not eligible and not hevc),video
                if eligible:
                    from pulse.uu_live import motion_counts
                    assert motion_counts(Path('/proc')/str(video.pid)) is not None,video
            else:
                assert not video.v2 and not video.motion,video
            assert video.format==('H.265' if hevc else 'H.264'),video
            assert ('x265' if hevc else 'x264') in video.label(mode),video
            assert video.size=='%dx%d'%source.size and video.fps==str(fps),video
            assert video.chroma==('4:4:4' if truecolor else '4:2:0'),video
            source.rect(0x14f111,96,45,57,48)
            stdout,stderr=p.communicate(timeout=16)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        if p.returncode!=0 or 'first_frame_idr=true' not in stdout:
            raise RuntimeError('UU probe failed: '+stderr[-400:])
        receipt=next((s for s in stderr.splitlines() if s.startswith('PiPulse UU: ')),None)
        if mode=='gpu' and not truecolor:assert receipt and 'V3D ' in receipt,stderr[-320:]
        elif mode=='cpu' and not truecolor:assert receipt and 'NEON' in receipt
        else:assert not receipt
        keys=[]
        with av.open(output,format='hevc' if hevc else 'h264') as c:
            stream=c.streams.video[0]
            assert stream.codec_context.name==('hevc' if hevc else 'h264')
            if hevc and not truecolor:assert stream.profile=='Main',stream.profile
            seq=0
            first=last=None
            for frame in c.decode(video=0):
                assert not frame.is_corrupt
                assert frame.pict_type!=av.video.frame.PictureType.B
                assert frame.format.name==('yuv444p' if truecolor else 'yuv420p')
                assert (frame.width,frame.height)==source.size
                if frame.key_frame:keys.append(seq)
                if seq==0:first=frame.to_image()
                if resume and seq in (gop+1,2*gop+1,2*gop+4):
                    assert frame.to_image().getpixel((102,55))[2]>160
                if seq==frames-1:last=frame.to_image()
                seq+=1
        assert seq==frames and keys[0]==0,(seq,keys)
        assert max(b-a for a,b in zip(keys,keys[1:]+[seq]))<=gop,keys
        assert first.getpixel((102,55))[2]>160
        assert last.getpixel((102,55))[1]>160
        assert last.getpixel((200,95))[2]>160 and last.getpixel((52,75))[0]>160
        if resume:
            # A full static GOP must repeat, and movement must force a new IDR.
            packets=Path(output).read_bytes().split(aud)[1:]
            assert len(packets)==frames and packets[1:gop-1]==packets[gop+1:2*gop-1]
            assert any(resume_after<=v<=resume_after+6 for v in keys),keys
        result=dict(mode=mode,codec=video.format,preference=preference,frames=seq,keys=keys,dimensions=source.size,observed=video.backend,fps=fps,
                    motion=video.motion,bytes=os.stat(output).st_size,receipt=receipt,chroma=444 if truecolor else 420)
        print('UU local probe',result,flush=True)
        return result


def recipe(display,size,fps=30,hevc=False):
    key=round(fps/2)
    # Arguments observed from the installed v0.2.87 desktop-video-probe, Auto 8M.
    if hevc:
        return (f'-hide_banner -loglevel error -nostdin -f x11grab -draw_mouse 0 -framerate {fps} '
                f'-video_size {size[0]}x{size[1]} -i {display} -an -c:v libx265 -preset superfast '
                f'-tune zerolatency -profile:v main -pix_fmt yuv420p -g {key} -bf 0 -threads 4 '
                f'-maxrate 8000k -bufsize 8000k -x265-params aud=1:repeat-headers=1:scenecut=0:'
                f'keyint={key}:min-keyint={key}:open-gop=0:bframes=0:rc-lookahead=0:frame-threads=1:'
                f'pools=4 -b:v 6000k -fps_mode vfr -enc_time_base 1/{fps} -f hevc pipe:1').split()
    return (f'-hide_banner -loglevel error -nostdin -f x11grab -draw_mouse 0 -framerate {fps} '
            f'-video_size {size[0]}x{size[1]} -i {display} -an -c:v libx264 -preset superfast '
            f'-tune zerolatency -profile:v baseline -pix_fmt yuv420p -g {key} -threads 4 '
            f'-maxrate 8000k -bufsize 8000k -x264-params aud=1:repeat-headers=1:scenecut=0:'
            f'keyint={key}:min-keyint={key} -b:v 6000k -fps_mode vfr -enc_time_base 1/{fps} '
            f'-f h264 pipe:1').split()


def measure(source,display,mode,workload,seconds=2,extra=None,fps=30):
    check_temp()
    source.draw('scroll',0)
    with tempfile.TemporaryDirectory(prefix='uu-encode-test-') as d:
        env=environment(d,display,mode,fps,fps+3,extra)
        binary=str(ROOT/'uu/bin/ffmpeg') if mode!='stock' else '/usr/bin/ffmpeg'
        p=subprocess.Popen([binary,*recipe(display,source.size,fps)],stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=d,env=env)
        try:
            cid=ct.c_int()
            if ct.CDLL(None).clock_getcpuclockid(p.pid,ct.byref(cid)):
                raise RuntimeError('Could not open the test encoder CPU clock')
            clock=cid.value
            tail=b''
            frames=bytes_out=seq=0
            epoch=begin=None
            next_update=time.monotonic()
            deadline=next_update+seconds+10
            while True:
                now=time.monotonic()
                if now>deadline:raise TimeoutError(mode)
                if now>=next_update:
                    seq+=1
                    if workload!='idle':source.draw(workload,seq)
                    next_update=max(next_update+1/fps,now)
                if begin and now-begin>=seconds:break
                if not select.select([p.stdout],[],[],max(0,min(.02,next_update-time.monotonic())))[0]:
                    continue
                b=os.read(p.stdout.fileno(),131072)
                if not b:
                    raise RuntimeError('encoder exited: '+p.stderr.read().decode()[-250:])
                data=tail+b
                n=data.count(b'\0\0\1\x09')
                tail=data[-3:]
                frames+=n
                bytes_out+=len(b)
                if frames>=10 and not begin:
                    begin=time.monotonic()
                    epoch=time.clock_gettime(clock)
                    frames=bytes_out=0
            cpu_elapsed=time.clock_gettime(clock)-epoch
            elapsed=time.monotonic()-begin
        finally:
            if p.poll() is None:p.terminate()
            try:_,stderr=p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                _,stderr=p.communicate()
        if mode=='gpu' and b'PiPulse UU: V3D ' not in stderr:
            raise RuntimeError(stderr.decode()[-240:])
        if mode=='cpu' and b'PiPulse UU: NEON' not in stderr:
            raise RuntimeError(stderr.decode()[-240:])
        assert frames>0
        result=dict(frames=frames,elapsed=round(elapsed,4),fps=round(frames/elapsed,3),
                    cores=round(cpu_elapsed/elapsed,4),cpu_ms=round(cpu_elapsed*1000/frames,3),
                    mbps=round(bytes_out*8/1e6/elapsed,3))
        print(f'{source.size} {workload:6} {mode:6}  {result["fps"]:5.1f} FPS  CPU {result["cpu_ms"]:5.2f} ms/f  {result["cores"]:.2f} cores',flush=True)
        return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    ap.add_argument('--out',type=Path)
    ap.add_argument('--bench',action='store_true')
    ap.add_argument('--fps',type=int,choices=[30,60],default=30)
    ap.add_argument('--rounds',type=int,choices=range(1,6),default=3)
    ap.add_argument('--seconds',type=int,choices=range(1,11),default=2)
    ap.add_argument('--size',choices=['1024x768','1280x720','1920x1080'],action='append')
    opts=ap.parse_args()
    report=dict(target_fps=opts.fps,tests=[],bench={},temperature_start=temperature(),
                uu_version=subprocess.check_output(['dpkg-query','-W','-f=$'+'{Version}','uu-remote-linux'],text=True))
    for label in opts.size or ['1024x768','1920x1080']:
        size=tuple(map(int,label.split('x')))
        with isolated(opts.xvfb,size) as display:
            scene=Scene(display,size)
            try:
                for mode in ('gpu','cpu','stock'):
                    report['tests'].append(probe(scene,display,mode,opts.fps,opts.fps+3))
                report['tests'].append(probe(scene,display,'gpu',opts.fps,opts.fps+3,truecolor=True))
                report['tests'].append(probe(scene,display,'gpu',opts.fps,opts.fps+41,resume=True))
                if not opts.bench:continue
                results=report['bench'][label]={}
                for i in range(opts.rounds):
                    modes=['gpu','cpu','stock']
                    modes=modes[i%3:]+modes[:i%3]
                    for kind in ['idle','edit','scroll']:
                        for mode in modes:
                            item=results.setdefault(kind,{}).setdefault(mode,{'samples':[]})
                            data=measure(scene,display,mode,kind,opts.seconds,fps=opts.fps)
                            item['samples'].append(data)
                            for k in ('cores','cpu_ms','mbps','fps'):
                                item[k]=round(statistics.median(row[k] for row in item['samples']),4)
            finally:scene.close()
    report['temperature_end']=temperature()
    if opts.out:atomic_write(opts.out,json.dumps(report,indent=2)+'\n')


if __name__=='__main__':
    main()
