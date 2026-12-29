"""UU HEVC end-to-end checks and paired benchmarks on a private X11 desktop."""
import argparse
import json
from pathlib import Path
from statistics import median
from uu_check import ROOT, Scene, isolated, probe, check_temp, temperature
from uu_compare import cpu, xserver, test

MODES={'stock265':('stock',True),'gpu265':('gpu',True),'cpu265':('cpu',True),'gpu264':('gpu',False)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--xvfb',type=Path,default=Path('/usr/bin/Xvfb'))
    parser.add_argument('--out',type=Path)
    parser.add_argument('--resume',action='store_true',help='Finish missing samples of an interrupted run')
    parser.add_argument('--fps',choices=[30,60],default=60,type=int)
    parser.add_argument('--size',choices=['1024x768','1280x720','1920x1080'],default='1024x768')
    parser.add_argument('--rounds',type=int,default=3)
    parser.add_argument('--seconds',type=float,default=2)
    parser.add_argument('--modes',choices=list(MODES),nargs='+',default=['stock265','gpu265','gpu264'])
    parser.add_argument('--work',nargs='+',choices=['idle','redraw','blink','type','edit','scroll','burst'],
                        default=['idle','type','scroll'])
    parser.add_argument('--probe',action='store_true',help='Use the installed UU diagnostic and decode every frame')
    opts=parser.parse_args()
    assert 0<=opts.rounds<=8 and .5<=opts.seconds<=12 and (opts.probe or opts.rounds)
    size=tuple(map(int,opts.size.split('x')))
    report=dict(size=opts.size,fps=opts.fps,rounds=opts.rounds,seconds=opts.seconds,
                temperature_start=temperature(),measurements={},probes=[])
    if opts.resume:
        if not opts.out or opts.probe:parser.error('--resume requires --out and no --probe')
        saved=json.loads(opts.out.read_text())
        if any(saved.get(k)!=report[k] for k in ('size','fps','rounds','seconds')):
            parser.error('previous benchmark settings differ')
        report=saved
        report['resumed']=True
    def save():
        report['temperature_end']=temperature()
        if opts.out:opts.out.write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n')
    if opts.probe:
        for dims in (size,(356,210)):
            with isolated(opts.xvfb.resolve(),dims) as display:
                scene=Scene(display,dims)
                try:
                    for mode,color,resume,fps,hevc in [('gpu',False,True,60,True),('cpu',False,True,30,True),
                              ('gpu',True,False,30,True),('gpu',False,False,30,False),
                              ('gpu',False,True,30,True)]:
                        if dims!=size and (color or not hevc):continue
                        check_temp()
                        saved=mode=='gpu' and not color and fps==30
                        report['probes'].append(probe(scene,display,mode,fps,fps+26,color,resume,hevc,saved))
                        save()
                finally:scene.close()
    if not opts.rounds:return
    modes=opts.modes
    with isolated(opts.xvfb.resolve(),size) as display:
        scene=Scene(display,size)
        server=cpu(xserver())
        try:
            for i in range(opts.rounds):
                for j,work in enumerate(opts.work):
                    k=(i+j)%len(modes)
                    for label in modes[k:]+modes[:k]:
                        backend,hevc=MODES[label]
                        item=report['measurements'].setdefault(work,{}).setdefault(label,{'samples':[]})
                        if len(item['samples'])>i:continue
                        sample=test(scene,display,ROOT,work,opts.seconds,server,opts.fps,hevc=hevc,backend=backend)
                        item['samples'].append(sample)
                        for name in sample:item[name]=round(median(x[name] for x in item['samples']),4)
                        save()
        finally:scene.close()


if __name__=='__main__':main()
