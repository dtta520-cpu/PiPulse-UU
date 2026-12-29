#!/usr/bin/python3
"""Render the benchmark chart from the public, generated-screen measurements."""
import argparse
import json
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / 'docs/benchmarks/uu-motion.json'
OUTPUT = ROOT / 'docs/scroll.svg'


def draw(report):
    assert (report['size'],report['fps'],report['rounds'])==('1024x768',60,3)
    rows=report['measurements']
    cases=[('scroll','Full screen'), ('viewport','Fixed sidebar')]
    values=[rows[key][f'v{version}_{codec}']['cpu_ms'] for key,_ in cases
            for codec in (264,265) for version in (2,3)]
    assert all(0<x<1000 for x in values)
    tick=max(5,5*int((max(values)+19.9999)//20))
    step=116
    bg='#101c2c'
    gray='#a6b9cf'
    ink='#f1f6fb'
    accent='#6ce5c0'
    bits=['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="440" viewBox="0 0 1000 440" role="img" aria-labelledby="title desc">',
          '<title id="title">CPU time per video frame for PiPulse UU v2 and v3</title>',
          '<desc id="desc">Paired bars compare millisecond costs for H.264 and H.265. Shorter bars mean less CPU time. The exact readings are in the benchmark tables.</desc>',
          f'<rect width="1000" height="440" rx="18" fill="{bg}"/>',
          '<g font-family="DejaVu Sans, sans-serif">']
    def label(x,y,value,size=17,color=ink,weight=400,anchor='start'):
        bits.append(f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>')
    def rect(x,y,w,h,fill,rx=0):
        bits.append(f'<rect x="{x}" y="{y}" width="{w:.2f}" height="{h}" rx="{rx}" fill="{fill}"/>')

    label(34,46,'CPU time per frame',29,ink,700)
    label(34,77,'Raspberry Pi 5   /   1024 × 768   /   60 fps target   /   Median of 3 runs',16,gray)
    for i,(ver,c) in enumerate([('v2',gray),('v3',accent)]):
        rect(793+84*i,34,22,12,c,3)
        label(824+84*i,46,ver,18,c,700)
    rect(34,99,932,1,'#35445b')
    label(34,129,'Scroll area',15,gray,700)
    label(192,129,'Codec',15,gray,700)
    label(962,129,'CPU saved',15,gray,700,'end')
    for i in range(5):
        x=300+i*step
        rect(x,145,1,261,'#304059')
        label(x,129,str(i*tick)+(' ms' if i==4 else ''),15,gray,400,'middle')
    for j,(key,name) in enumerate(cases):
        for k,codec in enumerate((264,265)):
            y=171+(2*j+k)*68
            label(34,y+6,name,18,ink)
            label(192,y+6,'H.'+str(codec),18,ink,700)
            a,b=[rows[key][f'v{v}_{codec}']['cpu_ms'] for v in (2,3)]
            for dy,value,color in ((-19,a,gray),(5,b,accent)):
                width=step*value/tick
                rect(300,y+dy,width,15,color,3)
                label(311+width,y+dy+14,f'{value:.2f}',16,color,700)
            label(962,y+7,f'{100*(1-b/a):.1f}%',21,accent if a>b else ink,700,'end')
    rect(34,273,932,1,'#35445b')
    bits.extend(['</g>','</svg>'])
    return '\n'.join(bits)+'\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='fail if the checked-in chart is stale')
    args=parser.parse_args()
    svg=draw(json.loads(RESULTS.read_text()))
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text()!=svg:
            raise SystemExit('Chart has changed. Run python3 tools/chart.py')
    else:
        OUTPUT.write_text(svg)
