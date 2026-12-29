"""Compare private X11 encoders using only a generated scene and a disposable Xvfb."""
import argparse
import ctypes as ct
import json
import os
from pathlib import Path
import re
import select
import statistics
import subprocess
import tempfile
import time
from uu_check import Scene,isolated,check_temp,recipe,environment,temperature

def cpu(pid):
    cid=ct.c_int()
    if ct.CDLL(None).clock_getcpuclockid(pid,ct.byref(cid)):
        raise RuntimeError('CPU clock unavailable')
    return lambda:time.clock_gettime(cid.value)

def counter(pid):
    proc=Path('/proc')/str(pid)
    for f in (proc/'fd').iterdir():
        try:
            if not os.readlink(f).startswith('/dev/dri/renderD'): continue
            info=(proc/'fdinfo'/f.name).read_text()
            n=re.search(r'\bdrm-engine-csd:\s*(\d+) ns',info)
            if n:return int(n[1])
        except FileNotFoundError:continue
    raise RuntimeError('no live V3D compute counter')

def xserver():
    children=Path(f'/proc/self/task/{os.getpid()}/children').read_text().split()
    pids=[int(p) for p in children if Path('/proc',p,'comm').read_text().strip()=='Xvfb']
    assert len(pids)==1,pids
    return pids[0]

def test(scene,display,mode,workload,seconds,server,fps=60,extra=None,*,hevc=False,backend='gpu',motion=False):
    if motion:
        from pulse.uu_live import motion_counts
    check_temp()
    scene.draw('scroll',0)
    aud=b'\0\0\1\x46\x01' if hevc else b'\0\0\1\x09'
    with tempfile.TemporaryDirectory(prefix='pp-private-video-') as d:
        env=environment(d,display,backend,fps,0,extra)
        if backend!='stock':env['UU_FFMPEG_ROOT']=str(mode/'uu')
        if hevc:env['UU_VIDEO_CODEC']='h265'
        exe='/usr/bin/ffmpeg' if backend=='stock' else str(mode/'uu/bin/ffmpeg')
        args=[exe,*recipe(display,scene.size,fps,hevc)]
        launch=time.monotonic()
        p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,cwd=d,env=env)
        try:
            timer=cpu(p.pid)
            tail=b''
            frames=size=seq=0
            begin=None
            next_update=time.monotonic()
            last=None
            first=None
            gaps=[]
            deadline=next_update+seconds+15
            while True:
                now=time.monotonic()
                if now>deadline:raise TimeoutError(mode)
                if now>=next_update:
                    seq+=1
                    if workload=='redraw':scene.draw('scroll',0)
                    if workload=='type' and seq%6==1:scene.draw('edit',seq//6)
                    if workload=='blink' and seq%26==1:scene.draw('edit',seq//26)
                    if workload in ('edit','scroll','viewport','jump'):scene.draw(workload,seq)
                    if workload=='burst' and seq%60<8:scene.draw('scroll',seq)
                    next_update=max(next_update+1/fps,now)
                if begin and now-begin>=seconds:break
                if not select.select([p.stdout],[],[],max(0,min(.01,next_update-time.monotonic())))[0]:
                    continue
                b=os.read(p.stdout.fileno(),131072)
                if not b:raise RuntimeError('child exited: '+p.stderr.read().decode()[-280:])
                data=tail+b
                n=data.count(aud)
                tail=data[1-len(aud):]
                frames+=n
                size+=len(b)
                if n:
                    now=time.monotonic()
                    if first is None:first=now-launch
                    if begin and last:gaps.append((now-last)*1000)
                    last=now
                if not begin and frames>=fps+5:
                    begin=time.monotonic()
                    c0=timer();x0=server();g0=counter(p.pid) if backend=='gpu' else 0
                    if motion:
                        start_counts=motion_counts(Path('/proc')/str(p.pid))
                        assert start_counts is not None,'V3D motion did not start'
                    frames=size=0
            enc=timer()-c0
            x=server()-x0
            gpu=(counter(p.pid)-g0)/1e9 if backend=='gpu' else 0
            elapsed=time.monotonic()-begin
            if motion:
                end_counts=motion_counts(Path('/proc')/str(p.pid))
                assert end_counts is not None,'motion counters disappeared'
        finally:
            if p.poll() is None:p.terminate()
            try:_,stderr=p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                _,stderr=p.communicate()
        if backend=='gpu':assert b'PiPulse UU: V3D ' in stderr and b'V3D stopped' not in stderr,stderr[-360:]
        if backend=='cpu':assert b'PiPulse UU: NEON' in stderr,stderr[-360:]
        if backend=='stock':assert b'PiPulse UU:' not in stderr,stderr[-360:]
        else:assert (b'CPU x265' if hevc else b'CPU x264') in stderr,stderr[-360:]
        assert frames>0
        out=dict(frames=frames,elapsed=round(elapsed,4),fps=round(frames/elapsed,3),
            cpu_ms=round(enc*1000/frames,4),x_ms=round(x*1000/frames,4),
            total_ms=round((x+enc)*1000/frames,4),gpu_ms=round(gpu*1000/frames,4),
            cores=round(enc/elapsed,4),gap95=round(sorted(gaps)[int(.95*(len(gaps)-1))],2),
            mbps=round(size*8/1e6/elapsed,3),first_aud_ms=round(first*1000,2))
        if motion:
            changed,total,found,used,moved,skipped=[b-a for a,b in zip(start_counts,end_counts)]
            assert 0<=skipped<=used<=found<=total and 0<=moved<=used
            out.update(changed_p=changed,blocks=total,hints=found,used=used,moved=moved,
                       no_residual=skipped,adopt_pct=round(100*used/total,3) if total else 0,
                       moved_pct=round(100*moved/total,3) if total else 0,
                       dma=int(b'PiPulse DMA: export=1 attach=1' in stderr))
        label=backend+'265' if hevc else mode.name
        print(f'{label:9} {workload:7} {out["fps"]:5.1f} fps  CPU {out["cpu_ms"]:6.3f} + X {out["x_ms"]:6.3f} = {out["total_ms"]:6.3f} ms   GPU {out["gpu_ms"]:6.3f} ms    {out["mbps"]:6.2f} Mb/s',flush=True)
        return out

def main():
    a=argparse.ArgumentParser()
    a.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    a.add_argument('--out',type=Path)
    a.add_argument('--modes',type=Path,nargs='+',required=True)
    a.add_argument('--fps',choices=(30,60),type=int,default=60)
    a.add_argument('--size',default='1024x768',choices=('1024x768','1280x720','1920x1080'))
    a.add_argument('--work',default='idle,redraw,blink,type,edit,scroll')
    a.add_argument('--seconds',type=float,default=2)
    a.add_argument('--rounds',type=int,default=3)
    opt=a.parse_args()
    modes=[p.resolve() for p in opt.modes]
    workloads=opt.work.split(',')
    assert len(set(p.name for p in modes))==len(modes)
    assert set(workloads)<=set('idle redraw blink type edit scroll burst'.split())
    assert 0.3<=opt.seconds<=12 and 1<=opt.rounds<=10
    size=tuple(map(int,opt.size.split('x')))
    report=dict(size=opt.size,fps=opt.fps,rounds=opt.rounds,seconds=opt.seconds,
                temperature_start=temperature(),measurements={})
    with isolated(opt.xvfb.resolve(),size) as display:
        scene=Scene(display,size)
        server=cpu(xserver())
        try:
            for i in range(opt.rounds):
                for index,work in enumerate(workloads):
                    j=(i+index)%len(modes)
                    for mode in modes[j:]+modes[:j]:
                        item=report['measurements'].setdefault(work,{}).setdefault(mode.name,{'samples':[]})
                        sample=test(scene,display,mode,work,opt.seconds,server,opt.fps)
                        item['samples'].append(sample)
                        for k in sample:
                            item[k]=round(statistics.median(x[k] for x in item['samples']),4)
                        report['temperature_end']=temperature()
                        if opt.out:opt.out.write_text(json.dumps(report,indent=2)+'\n')
        finally:
            scene.close()

if __name__=='__main__':main()
