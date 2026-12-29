#!/usr/bin/python3 -I
"""Optional UU_FFMPEG_ROOT. Match only UU Linux X11 AVC/HEVC 4:2:0.
All other functionality stays in the system ffmpeg process, with argv intact.
"""
import os
import re
import sys
from pathlib import Path

SYSTEM='/usr/bin/ffmpeg'
BIN=Path(__file__).resolve().parents[1]/'bin'
LEGACY=BIN.parent/'uu'/'v2-only'


def motion_enabled():
    override=os.environ.get('PIPULSE_UU_MOTION')
    return override=='1' if override is not None else not LEGACY.exists()


def parse(args,display):
    """Return capture and codec options or None when anything is unfamiliar."""
    if len(args) not in (44,46) or args[:8]!=['-hide_banner','-loglevel','error','-nostdin','-f','x11grab','-draw_mouse','0']:
        return None
    hevc=len(args)==46
    if hevc:
        if args[27:29]!=['-bf','0']:return None
        args=args[:27]+args[29:]  # normalize a copy, keep argv for fallback
    encoder,profile,params,output=(('libx265','main','-x265-params','hevc') if hevc else
                                   ('libx264','baseline','-x264-params','h264'))
    if args[8:15:2]!=['-framerate','-video_size','-i','-an']:
        return None
    target=args[13]
    if not re.fullmatch(r':[0-9]{1,4}(?:\.0)?',target) or target.removesuffix('.0')!=display.removesuffix('.0'):
        return None
    match=re.fullmatch(r'([1-9][0-9]{1,3})x([1-9][0-9]{1,3})',args[11])
    if not match:
        return None
    w,h=map(int,match.groups())
    if not (64<=w<=1920 and 64<=h<=1088 and w%4==h%2==0):
        return None
    if args[15:25]!=['-c:v',encoder,'-preset','superfast','-tune','zerolatency',
                     '-profile:v',profile,'-pix_fmt','yuv420p']:
        return None
    if args[25:35:2]!=['-g','-threads','-maxrate','-bufsize',params] or args[28]!='4':
        return None
    if not (re.fullmatch('[1-9][0-9]{0,2}',args[9]) and re.fullmatch('[1-9][0-9]{0,3}',args[26])):
        return None
    fps,gop=int(args[9]),int(args[26])
    expected=f'aud=1:repeat-headers=1:scenecut=0:keyint={gop}:min-keyint={gop}'
    if hevc:expected+=':open-gop=0:bframes=0:rc-lookahead=0:frame-threads=1:pools=4'
    if fps>144 or gop>10*fps or args[34]!=expected:
        return None
    if args[37:]!=['-fps_mode','vfr','-enc_time_base','1/'+str(fps),'-f',output,'pipe:1']:
        return None
    if not all(re.fullmatch('[1-9][0-9]{0,5}k',k) for k in (args[30],args[32])):
        return None
    cap,buf=int(args[30][:-1]),int(args[32][:-1])
    if args[35]=='-b:v' and re.fullmatch('[1-9][0-9]{0,5}k',args[36]):
        rate,crf=int(args[36][:-1]),0
        if rate>cap:return None
    elif args[35]=='-crf' and re.fullmatch('(?:[0-9]|[1-4][0-9]|5[01])',args[36]):
        rate,crf=0,int(args[36])
    else:
        return None
    return target,(w,h,fps,gop,rate,cap,buf,crf)


def motion_shader(hevc,folder=BIN):
    import struct
    source=(folder/('mv-i420.spv' if hevc else 'mv-nv12.spv')).read_bytes()
    return struct.pack('=I',len(source)//4)+source+(folder/'motion.spv').read_bytes()


def _stream(target,values,mode,hevc,motion):
    import ctypes as ct
    if motion:
        name='motion265.so' if hevc else 'motion264.so'
        shader=motion_shader(hevc,BIN)
    else:
        name='hevc.so' if hevc else 'uu.so'
        shader=(BIN/('i420.spv' if hevc else 'nv12.spv')).read_bytes() if mode=='gpu' else b''
    lib=ct.CDLL(str(BIN/name))
    lib.pp_uu_stream.argtypes=(ct.c_char_p,ct.POINTER(ct.c_int),ct.c_void_p,ct.c_size_t)
    lib.pp_uu_stream.restype=ct.c_int
    # A measured speed/quality tradeoff on Pi 5; keep the original rates,
    # profile, no-B-frame rule, access unit delimiters and IDR interval.
    settings=(ct.c_int*11)(*values,int(mode=='gpu'),4 if hevc else 2,1)
    return lib.pp_uu_stream(target.encode('ascii'),settings,shader,len(shader))


def run(target,values,mode,hevc=False):
    w,h,_,_,rate=values[:5]
    if mode=='gpu' and w>=640 and h>=360 and rate>=3000 and motion_enabled():
        try:
            rc=_stream(target,values,mode,hevc,True)
            # Negative means no byte was published. Once a stream starts we
            # must never append bytes from a second encoder on the same pipe.
            if rc>=0:return rc
        except (OSError,AttributeError,ImportError):
            pass
    return _stream(target,values,mode,hevc,False)


def main():
    args=sys.argv[1:]
    mode=os.environ.get('PIPULSE_UU_MODE','gpu')
    launch=parse(args,os.environ.get('DISPLAY',''))
    if launch and mode in ('gpu','cpu'):
        try:
            rc=run(*launch,mode,hevc=args[-2]=='hevc')
            if rc>=0:return rc
        except (OSError,AttributeError,ImportError):
            pass
        print('PiPulse-UU: using system FFmpeg for this capture',file=sys.stderr,flush=True)
    os.execv(SYSTEM,[SYSTEM,*args])


if __name__=='__main__':
    sys.exit(main())
