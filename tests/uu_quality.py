"""Feed identical generated frames to local UU encoders, decode and verify them.

Each mode has uu.so and nv12.spv, or hevc.so and i420.spv with --hevc. The helper
provides only an in-memory, synthetic source. No desktop, network or UU login.
"""
import argparse
import json
from math import log10
import os
from pathlib import Path
import statistics
import struct
import subprocess
import sys
import tempfile

import av
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pulse.bench import check_temp
from pulse.scene import Scroll


def source(w,h,kind,n):
    scene=Scroll(w,h)
    raw=scene.array(0).copy()
    p=0
    for i in range(n):
        rect=(0,0,0,0)
        if not i:
            rect=(0,0,w,h)
        elif kind=='scroll' or (kind=='mix' and 45<=i%96<70):
            p=i
            raw[:]=scene.array(p)
            rect=(0,0,w,h)
        elif kind in ('reverse','viewport','jump'):
            if kind=='reverse':
                steps=(1,9,11,16,31,60,127,149,-1,-11,-19,-32,-75,-127,-163,0)
                p=(p+steps[(i-1)%len(steps)])%h
            elif kind=='jump':
                p=i*181%h
            else:
                p=i*max(1,round(h/90))%h
            x,y=(w//6,40) if kind=='viewport' else (0,0)
            right,bottom=(w-8,h-44) if kind=='viewport' else (w,h)
            rect=x,y,right-x,bottom-y
            raw[y:bottom,x:right]=scene.image[y+p:bottom+p,x:right]
            if kind=='reverse':
                # Force fresh, small colored features even inside a moving tile.
                j,k=13+i*7%(h-34),11+i*5%(w-42)
                raw[j:j+7,k:k+19,:3]=[0,255,20] if i%2 else [240,0,170]
        elif kind=='redraw':
            rect=(0,0,w,h)
        elif kind=='edge' and i in (18,23,27,48,49,67,68,69,87,115,121):
            rect=(w-37,h-27,37,27)
            raw[-27:,-37:,:3]=255 if raw[-1,-1,0]<180 else 0
        elif ((kind=='type' and i%6==0) or (kind=='blink' and i%26==0)
              or kind=='edit' or (kind=='mix' and i%96<41 and i%5==0)):
            p+=7
            rw,rh=min(w//3,227),min(h//4,35)
            x,y=w//3+1,h//4+1
            rect=(x,y,rw,rh)
            raw[y:y+rh,x:x+rw]=scene.array(p)[y:y+rh,x:x+rw]
        yield rect,raw


def inputs(f,kind,w,h,fps,n,hevc=False):
    f.write(struct.pack('11i',w,h,fps,round(fps/2),6000,8000,8000,0,1,4 if hevc else 2,1))
    refs=[]
    for rect,raw in source(w,h,kind,n):
        x,y,rw,rh=rect
        f.write(struct.pack('4i',*rect))
        if rw:
            f.write(raw[y:y+rh,x:x+rw].tobytes())
            yplane=np.empty((h,w),dtype=np.uint8) if rw==w else yplane.copy()
            b,g,r=raw[y:y+rh,x:x+rw,:3].astype(np.uint16).transpose(2,0,1)
            yplane[y:y+rh,x:x+rw]=(b*25+g*129+r*66+4224)>>8
        refs.append(yplane)
    f.write(struct.pack('4i',-1,0,0,0))
    return refs


def repeats(blocks):
    # Independently spell out a CAVLC P-skip slice to recognize only our
    # generated all-skip packets, not other short P frames from x264.
    code=f'{blocks+1:b}'
    found={}
    for num in range(16):
        bits='1'+'00110'+'1'+f'{num:04b}'+'000'+'1'+'010'+'0'*(len(code)-1)+code+'1'
        bits+='0'*(-len(bits)%8)
        packet=bytearray(b'\x30\x00\x00\x01\x41')
        for i in range(0,len(bits),8):
            b=int(bits[i:i+8],2)
            if packet[-2:]==b'\0\0' and b<=3:
                packet.append(3)
            packet.append(b)
        found[bytes(packet)]=num
    return found


def chroma_reference(w,h,kind,n):
    # Independent integer 2x2 box filter, same limited range as the shader.
    previous=None
    for rect,raw in source(w,h,kind,n):
        if rect[2]:
            rgb=raw[:,:,:3].astype(np.int32)
            b,g,r=(rgb[0::2,0::2]+rgb[0::2,1::2]+rgb[1::2,0::2]+rgb[1::2,1::2]).transpose(2,0,1)
            previous=np.vstack(((112*b-74*g-38*r+131584)>>10,(-18*b-94*g+112*r+131584)>>10))
        yield previous


def verify(path,refs,kind,w,h,fps,hevc=False,unit=None,check_uv=False):
    raw=path.read_bytes()
    if hevc:
        from uu_hevc_templates import packets as hevc_packets,set_poc
        packets=hevc_packets(raw)
        copies={set_poc(unit,k):k for k in range(2,fps//2)} if unit else {}
    else:
        packets=raw.split(b'\0\0\0\1\x09')[1:]
        copies=repeats(((w+15)//16)*((h+15)//16))
    assert len(packets)==len(refs),(len(packets),len(refs))
    numbers=[]
    keys=[]
    scores=[]
    uv=[]
    if check_uv:color=chroma_reference(w,h,kind,len(refs))
    previous=None
    with av.open(str(path),format='hevc' if hevc else 'h264') as dec:
        decoder=dec.streams.video[0].codec_context
        decoder.options={'err_detect':'explode'}
        decoder.thread_count=2
        for i,pic in enumerate(dec.decode(video=0)):
            assert not pic.is_corrupt and (pic.width,pic.height)==(w,h),i
            assert pic.pict_type!=av.video.frame.PictureType.B
            if pic.key_frame:
                keys.append(i)
            elif hevc and unit:
                packet=packets[i]
                pos=i-keys[-1]
                assert packet[12]==0xd0 and packet[13]>>3==pos,(i,keys,packet[:16])
            got=pic.to_ndarray(format='yuv420p')
            if packets[i] in copies:
                num=copies[packets[i]]
                numbers.append(num)
                assert num==(i-keys[-1])%(256 if hevc else 16),(i,keys,num)
                assert i and np.array_equal(refs[i],refs[i-1]),('skip on change',i)
                assert np.array_equal(previous,got),('reference drift',i)
            if kind=='edge' and i>=18:
                assert abs(int(got[h-6,w-6])-int(refs[i][h-6,w-6]))<14,('stale corner',i)
            previous=got
            mse=np.mean((got[:h].astype(np.float32)-refs[i])**2)
            scores.append(10*log10(65025/max(1e-6,mse)))
            if check_uv:
                rec=got[h:].reshape(h,w//2).astype(np.float32)
                chroma_mse=np.mean((rec-next(color))**2)
                uv.append(10*log10(65025/max(1e-6,chroma_mse)))
    n=len(refs)
    assert len(scores)==n and keys[0]==0,(len(scores),n,keys)
    assert all(b-a<=round(fps/2) for a,b in zip(keys,keys[1:]+[n])),keys
    return dict(frames=n,keys=keys,repeats=len(numbers),numbers=sorted(set(numbers)),
                uv_psnr_db=round(statistics.mean(uv),3) if uv else None,
                last_y_db=round(scores[-1],3),
                pause_y_db=round(statistics.mean([s for i,s in enumerate(scores) if 78<=i%96<90]),3)
                    if kind=='mix' and n>=90 else None,
                y_psnr_db=round(statistics.mean(scores),3),min_db=round(min(scores),3),
                mbps=round(len(raw)*8/1e6*fps/n,3))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--modes',nargs='+',type=Path,default=[ROOT])
    parser.add_argument('--work',default='blink,type,mix,idle,scroll,edge')
    parser.add_argument('--size',choices=['356x210','1024x768','1280x720','1920x1080'],default='1024x768')
    parser.add_argument('--fps',type=int,choices=(30,60),default=60)
    parser.add_argument('--frames',type=int,choices=range(90,301),default=126,metavar='90..300')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--hevc',action='store_true')
    parser.add_argument('--motion',action='store_true',help='Compare installed GPU v2 and v3 on the same input')
    parser.add_argument('--uv',action='store_true',help='Check both decoded chroma planes')
    args=parser.parse_args()
    w,h=map(int,args.size.split('x'))
    cases=args.work.split(',')
    assert set(cases)<=set('blink type mix idle scroll edit redraw edge viewport reverse jump'.split())
    modes=[p.resolve() for p in args.modes]
    assert len(set(d.name for d in modes))==len(modes)
    results=dict(size=args.size,fps=args.fps,codec='hevc' if args.hevc else 'h264',tests={})
    if args.motion and modes!=[ROOT]:parser.error('--motion uses both local modules and cannot use --modes')
    with tempfile.TemporaryDirectory(prefix='pipulse-uu-quality-') as tmp:
        tmp=Path(tmp)
        unit=None
        motion_unit=None
        if args.hevc and args.size!='356x210':
            from uu_hevc_templates import template,build_feed
            _,unit=template(build_feed(tmp),w,h,args.fps)
            if args.motion:_,motion_unit=template(build_feed(tmp,motion=True),w,h,args.fps)
        entries=[(d,d.name,False) for d in modes]
        if args.motion:
            from pulse.uu_video import motion_shader
            entries=[(ROOT,'v2',False),(ROOT,'v3',True)]
            (tmp/'motion.spv').write_bytes(motion_shader(args.hevc))
        for d,label,motion in entries:
            so=('motion265.so' if args.hevc else 'motion264.so') if motion else ('hevc.so' if args.hevc else 'uu.so')
            subprocess.run(['cc','-O2','-Wall','-Wextra','-Werror','-rdynamic',
                '-o',str(tmp/label),str(Path(__file__).with_name('uu_feed.c')),
                '-L'+str(d/'bin'),'-l:'+so,'-Wl,-rpath,'+str(d/'bin')],check=True)
        for kind in cases:
            result=results['tests'][kind]={}
            with tempfile.TemporaryFile() as f:
                refs=inputs(f,kind,w,h,args.fps,args.frames,args.hevc)
                for d,label,motion in entries:
                    check_temp()
                    dest=tmp/('clip.265' if args.hevc else 'clip.264')
                    f.seek(0)
                    with dest.open('wb') as output:
                        shader=d/'bin'/('i420.spv' if args.hevc else 'nv12.spv')
                        if motion:shader=tmp/'motion.spv'
                        run=subprocess.run([str(tmp/label),str(shader)],env=dict(os.environ,PIPULSE_MOTION_STATS='1'),
                            stdin=f,stdout=output,stderr=subprocess.PIPE,timeout=args.frames/args.fps*5+20)
                    assert not run.returncode and b'V3D ' in run.stderr and b'V3D stopped' not in run.stderr,run.stderr
                    row=result[label]=verify(dest,refs,kind,w,h,args.fps,args.hevc,motion_unit if motion else unit,args.uv)
                    if motion and kind in ('scroll','viewport') and w>=640 and h>=360:
                        lines=[line for line in run.stderr.decode().splitlines() if line.startswith('PiPulse motion:')]
                        stats=dict(token.split('=') for token in lines[-1].split()[2:])
                        assert int(stats['moved'])>0,stats
                        row['motion']={k:int(v) for k,v in stats.items()}
                    print(f'{kind:7} {label:10} {row["frames"]} frames  {row["y_psnr_db"]:.2f} dB  '
                          f'{row["mbps"]:.2f} Mbit/s  copies {row["repeats"]}  IDR {row["keys"]}',flush=True)
                    if args.out:
                        args.out.write_text(json.dumps(results,indent=2)+'\n')


if __name__=='__main__':
    main()
