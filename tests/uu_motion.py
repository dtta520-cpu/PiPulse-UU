"""Measure the two installed GPU implementations, using a private Xvfb only.

Each pair uses the same wrapper, negotiated UU options and synthetic source.
Clocked X11 measurements are separate from uu_quality's fixed-frame decode.
P-frame percentages exclude IDRs, refinement frames and replayed packets.
"""
import argparse
import json
from pathlib import Path
import statistics

from uu_check import ROOT,Scene,check_temp,isolated,temperature
from uu_compare import cpu,xserver,test

WORK=('scroll','viewport','jump','type','edit','redraw','burst','idle')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--work',nargs='+',choices=WORK,default=list(WORK))
    parser.add_argument('--fps',type=int,choices=(30,60),default=60)
    parser.add_argument('--size',choices=('1024x768','1280x720','1920x1080'),default='1024x768')
    parser.add_argument('--rounds',type=int,default=3)
    parser.add_argument('--seconds',type=float,default=2)
    args=parser.parse_args()
    if not 1<=args.rounds<=8 or not 0.5<=args.seconds<=10:parser.error('duration out of range')
    info=dict(size=args.size,fps=args.fps,seconds=args.seconds,rounds=args.rounds,work=args.work,
              profile='UU 4:2:0 ABR 6000k, cap 8000k, GOP 0.5 s, no B pictures',
              source='Xvfb, generated code, 1/90 screen per update, fixed sidebar in viewport',
              metrics='Median. CPU time summed across video threads per emitted frame. X separate. '
                      'V3D CSD engine per frame. Hints/used/moved count 16x16 AVC or 32x32 HEVC '
                      'blocks in changed P pictures only. Zero denominator is recorded as 0%.')
    if args.resume and args.out.exists():
        report=json.loads(args.out.read_text())
        if any(report.get(k)!=v for k,v in info.items()):parser.error('incompatible report')
    else:
        report={**info,'temperature_start':temperature(),'measurements':{}}
    size=tuple(map(int,args.size.split('x')))
    with isolated(args.xvfb.resolve(),size) as display:
        scene=Scene(display,size)
        server=cpu(xserver())
        try:
            for index in range(args.rounds):
                for j,scene_name in enumerate(args.work):
                    results=report['measurements'].setdefault(scene_name,{})
                    # Alternate order so one version does not always go first.
                    codecs=(264,265) if (index+j)%2==0 else (265,264)
                    for codec in codecs:
                        for version in ((2,3) if (index+j+codec)%2 else (3,2)):
                            key=f'v{version}_{codec}'
                            item=results.setdefault(key,{'samples':[]})
                            if len(item['samples'])>index:continue
                            check_temp()
                            print(index+1,key,end=' ',flush=True)
                            v3=version==3
                            env={'PIPULSE_UU_MOTION':'1' if v3 else '0',
                                 'PIPULSE_MOTION_STATS':'1' if v3 else '0'}
                            sample=test(scene,display,ROOT,scene_name,args.seconds,server,args.fps,
                                        env,hevc=codec==265,motion=v3)
                            if v3 and scene_name in ('scroll','viewport'):
                                assert sample['moved']>0,sample
                            sample['temperature']=temperature()
                            item['samples'].append(sample)
                            for k in sample:
                                item[k]=round(statistics.median(s[k] for s in item['samples']),4)
                            report['temperature_end']=temperature()
                            tmp=args.out.with_suffix('.tmp')
                            tmp.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
                            tmp.replace(args.out)
        finally:
            scene.close()


if __name__=='__main__':
    main()
