"""Time X11 patch submission to local delivery of the changed encoded picture.

Timestamp the last pipe read containing bytes of the changed access unit. Decode
afterwards to identify the matching picture. No network or remote display time.
"""
import argparse
import json
import os
from pathlib import Path
import select
from statistics import median
import subprocess
import tempfile
import time

import av
from uu_check import ROOT, Scene, isolated, check_temp, recipe, environment
from uu_hevc import MODES


def measure(scene,display,label,fps,events,version=None):
    check_temp()
    backend,hevc=MODES[label]
    aud=b'\0\0\0\1\x46\x01' if hevc else b'\0\0\0\1\x09'
    decoder=av.CodecContext.create('hevc' if hevc else 'h264','r')
    decoder.options={'err_detect':'explode'}
    decoder.thread_count=1
    scene.draw('scroll',0)
    rect=(317,203,227,35)
    scene.rect(0,*rect)
    with tempfile.TemporaryDirectory(prefix='uu-patch-') as d:
        env=environment(d,display,backend,fps,0,{'UU_VIDEO_CODEC':'h265' if hevc else 'h264'})
        if version:
            env.update(PIPULSE_UU_MOTION=str(int(version==3)),PIPULSE_MOTION_STATS='1')
            label=f'v{version}_'+label[-3:]
        exe='/usr/bin/ffmpeg' if backend=='stock' else str(ROOT/'uu/bin/ffmpeg')
        p=subprocess.Popen([exe,*recipe(display,scene.size,fps,hevc)],cwd=d,env=env,stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        try:
            cache=bytearray()
            goal=True
            send_at=None
            submitted=None
            seq=0
            elapsed=[]
            deadline=time.monotonic()+8+2.5*events
            prior=None
            while len(elapsed)<events:
                now=time.monotonic()
                if now>deadline:raise RuntimeError(f'patch timeout {label} at frame {seq}, events {len(elapsed)}')
                if send_at is not None and now>=send_at:
                    submitted=now
                    scene.rect(0xffffff if goal else 0,*rect)
                    send_at=None
                wait=.05 if send_at is None else max(0,min(.05,send_at-now))
                if not select.select([p.stdout],[],[],wait)[0]:continue
                data=os.read(p.stdout.fileno(),131072)
                received=time.monotonic()
                if not data:raise RuntimeError('encoder exited')
                old_size=len(cache)
                cache.extend(data)
                assert len(cache)<8000000
                if len(cache)<len(aud):
                    prior=received
                    continue
                assert cache.startswith(aud),bytes(cache[:14])
                while (i:=cache.find(aud,len(aud)))>=0:
                    # Delimiter can straddle two reads. A timestamp already
                    # stored for the previous chunk excludes the next frame.
                    delivered=prior if i<=old_size else received
                    images=decoder.decode(av.Packet(bytes(cache[:i])))
                    assert len(images)==1 and not images[0].is_corrupt
                    plane=images[0].planes[0]
                    brightness=memoryview(plane)[217*plane.line_size+390]
                    assert brightness<55 or brightness>190,brightness
                    del cache[:i]
                    old_size-=i
                    seq+=1
                    if seq==fps+4:
                        send_at=time.monotonic()+.071
                    if submitted and (brightness>128)==goal:
                        assert delivered>=submitted
                        elapsed.append(round((delivered-submitted)*1000,3))
                        goal=not goal
                        submitted=None
                        # Vary phase relative to the capture clock.
                        send_at=time.monotonic()+(.149,.193,.231,.277)[len(elapsed)%4]
                prior=received
        finally:
            if p.poll() is None:p.terminate()
            try:_,err=p.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                p.kill()
                _,err=p.communicate()
        if backend=='gpu':
            assert b'PiPulse UU: V3D ' in err and b'V3D stopped' not in err
            if version:
                assert (b'PiPulse DMA: export=' in err)==(version==3),err[-300:]
                assert (b'CPU x265' if hevc else b'CPU x264') in err
        result=dict(samples_ms=elapsed,median_ms=round(median(elapsed),2),max_ms=max(elapsed))
        print(f'{label} {fps} fps, {len(elapsed)} patches, median {result["median_ms"]} ms',flush=True)
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    parser.add_argument('--out',type=Path)
    parser.add_argument('--events',type=int,default=12)
    parser.add_argument('--motion',action='store_true',help='Compare private GPU v2 and v3 for both codecs')
    args=parser.parse_args()
    assert 4<=args.events<=32
    with isolated(args.xvfb.resolve(),(1024,768)) as display:
        scene=Scene(display,(1024,768))
        data={'size':'1024x768','patch':'227x35','tests':{}}
        if args.motion:
            data.update(events=args.events,metric='ms from generated X11 patch to local delivery of its complete access unit')
        try:
            for fps in (30,60):
                tests=data['tests'][str(fps)]={}
                pairs=[(mode,None) for mode in ('stock265','gpu265','gpu264')]
                if args.motion:
                    pairs=[(mode,v) for mode in ('gpu264','gpu265')
                           for v in ((2,3) if (fps==30)==(mode=='gpu264') else (3,2))]
                for mode,version in pairs:
                    name=f'v{version}_'+mode[-3:] if version else mode
                    tests[name]=measure(scene,display,mode,fps,args.events,version)
                    if args.out:args.out.write_text(json.dumps(data,indent=2)+'\n')
        finally:scene.close()
