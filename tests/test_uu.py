"""The service manager and home are always isolated in settings tests."""
import ctypes as ct
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from pulse import uu,uu_video
from pulse.uu_video import parse
from pulse.uu import ROOT


def args(display=':10.0'):
    return ('-hide_banner -loglevel error -nostdin -f x11grab -draw_mouse 0 -framerate 30 '
            '-video_size 1024x768 -i '+display+' -an -c:v libx264 -preset superfast -tune zerolatency '
            '-profile:v baseline -pix_fmt yuv420p -g 15 -threads 4 -maxrate 8000k -bufsize 8000k '
            '-x264-params aud=1:repeat-headers=1:scenecut=0:keyint=15:min-keyint=15 -b:v 6000k '
            '-fps_mode vfr -enc_time_base 1/30 -f h264 pipe:1').split()


class UuRecipe(unittest.TestCase):
    def test_motion_fallback_only_before_output(self):
        target,values=parse(args(),':10')
        for hevc in (False,True):
            with patch.dict(os.environ,{'PIPULSE_UU_MOTION':'1'}):
                for outcome in (-1,OSError('module missing'),AttributeError('no entry point')):
                    with patch.object(uu_video,'_stream',side_effect=[outcome,0]) as stream:
                        self.assertEqual(uu_video.run(target,values,'gpu',hevc),0)
                        self.assertEqual([c.args[-1] for c in stream.call_args_list],[True,False])
                with patch.object(uu_video,'_stream',return_value=1) as stream:
                    self.assertEqual(uu_video.run(target,values,'gpu',hevc),1)
                    stream.assert_called_once_with(target,values,'gpu',hevc,True)

    def test_motion_eligibility(self):
        target,values=parse(args(),':10')
        for mode,enable,w,h,rate in (('cpu','1',1024,768,6000),('gpu','0',1024,768,6000),
                                     ('gpu','1',356,210,6000),('gpu','1',1024,768,1200),
                                     ('gpu','1',1920,1080,0)):
            v=(w,h,*values[2:4],rate,*values[5:])
            with patch.dict(os.environ,{'PIPULSE_UU_MOTION':enable}),patch.object(uu_video,'_stream',return_value=0) as stream:
                self.assertEqual(uu_video.run(target,v,mode,True),0)
                stream.assert_called_once_with(target,v,mode,True,False)

    def test_hevc_match_and_fallback(self):
        from uu_check import recipe
        original=recipe(':10.0',(1024,768),60,hevc=True)
        a=original.copy()
        self.assertEqual(parse(a,':10'),(':10.0',(1024,768,60,30,6000,8000,8000,0)))
        self.assertEqual(a,original)
        self.assertIsNone(parse(a,':11'))
        for i,value in [(16,'libx264'),(22,'main444-8'),(24,'yuv444p'),(27,'-bframes'),
                        (28,'1'),(35,'-x264-params'),(36,a[36].replace('pools=4','pools=2')),
                        (36,a[36].replace('open-gop=0','open-gop=1')),(44,'h264'),(45,'out.hevc')]:
            b=a.copy()
            b[i]=value
            self.assertIsNone(parse(b,':10'),(i,value))
        self.assertIsNone(parse(a[:27]+a[29:],':10'))
        a[37:39]=['-crf','21']
        self.assertEqual(parse(a,':10')[1][4:],(0,8000,8000,21))
        a[38]='52'
        self.assertIsNone(parse(a,':10'))

    def test_hevc_fallback_only_before_output(self):
        from uu_check import recipe
        argv=recipe(':10',(1024,768),60,hevc=True)
        with patch.dict(os.environ,{'DISPLAY':':10','PIPULSE_UU_MODE':'gpu'}), \
             patch.object(uu_video.sys,'argv',['ffmpeg',*argv]), \
             patch.object(uu_video,'run',side_effect=[0,1,-1,OSError()]) as run, \
             patch.object(os,'execv') as fallback,redirect_stderr(io.StringIO()):
            self.assertEqual(uu_video.main(),0)
            self.assertEqual(uu_video.main(),1)
            self.assertEqual(run.call_args.kwargs,{'hevc':True})
            fallback.assert_not_called()
            for n in (1,2):
                uu_video.main()
                self.assertEqual(fallback.call_count,n)
                fallback.assert_called_with(uu_video.SYSTEM,[uu_video.SYSTEM,*argv])

    def test_matches_host(self):
        self.assertEqual(parse(args(),':10'),(':10.0',(1024,768,30,15,6000,8000,8000,0)))
        self.assertEqual(parse(args(':10'),':10.0')[0],':10')
        self.assertIsNone(parse(args(),':11.0'))
        self.assertIsNone(parse(args(),''))

    def test_unknown_options_use_system_tool(self):
        for i,arg in ((5,'rawvideo'),(7,'1'),(9,'0'),(11,'1023x767'),(11,'3840x2160'),
                      (13,':10+200,0'),(16,'libx265'),(24,'yuv444p'),(26,'60'),
                      (30,'invalid'),(32,'-1k'),(34,'not-approved'),(36,'9900k'),(43,'file.h264')):
            a=args()
            a[i]=arg
            self.assertIsNone(parse(a,':10.0'),(i,arg))
        for other in (['-version'],['-encoders'],args()+['-vf','scale=1280:720'],[],['-f','alsa']):
            self.assertIsNone(parse(other,':10'))

    def test_assets(self):
        self.assertEqual((ROOT/'uu/bin/ffmpeg').resolve(),ROOT/'pulse/uu_video.py')
        self.assertTrue(os.access(ROOT/'uu/bin/ffmpeg',os.X_OK))
        for k in ('gpu','cpu'):
            self.assertEqual(uu.environment(k),f'UU_FFMPEG_ROOT={ROOT}/uu\nPIPULSE_UU_MODE={k}\n'.encode())


class UuSettings(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,dict(XDG_CONFIG_HOME=tmp.name))
        env.start()
        self.addCleanup(env.stop)
        self.fake=patch.object(uu,'control',side_effect=self.call)
        self.calls=[]
        self.fake.start()
        self.addCleanup(self.fake.stop)
        available=patch.object(uu.os,'access',return_value=True)
        available.start()
        self.addCleanup(available.stop)
        for target in (patch.object(uu,'verify'),patch.object(uu.time,'sleep')):
            target.start()
            self.addCleanup(target.stop)
        self.fail=0

    def call(self,*args):
        self.calls.append(args)
        if args[0]=='show':
            return 'loaded' if '--property=LoadState' in args else 'active'
        if args[0]=='restart' and self.fail:
            self.fail-=1
            raise RuntimeError('restart failed')
        return ''

    def test_gpu_version_is_independent_of_codec_and_service(self):
        marker=Path(os.environ['XDG_CONFIG_HOME'])/'v2-only'
        with patch.object(uu_video,'LEGACY',marker),patch.dict(os.environ):
            os.environ.pop('PIPULSE_UU_MOTION',None)
            self.assertTrue(uu_video.motion_enabled())
            uu.set_gpu_version('v2')
            self.assertFalse(uu_video.motion_enabled())
            uu.set_gpu_version('v3')
            self.assertTrue(uu_video.motion_enabled())
            self.assertFalse(marker.exists())
            marker.write_text('foreign')
            with self.assertRaises(RuntimeError):uu.set_gpu_version('v3')
            self.assertEqual(marker.read_text(),'foreign')
            self.assertEqual(self.calls,[])

    def test_codec_is_independent_of_restart(self):
        with patch.dict(os.environ,{'UU_CONFIG':''}):
            path=uu.config_home()/'uuremote/host_settings.json'
            path.parent.mkdir()
            self.assertEqual(uu.codec_preference(),'auto')
            for value in ('{}','{"video_codec":null}','{"video_codec":"other"}','invalid','[]'):
                path.write_text(value)
                self.assertEqual(uu.codec_preference(),'auto' if value=='{}' else '')
            with patch.object(uu.subprocess,'run') as run:
                run.return_value.returncode=0
                for codec in ('h265','h264','auto'):
                    path.write_text(json.dumps({'video_codec':codec}))
                    self.assertIn(uu.CODECS[codec],uu.set_codec(codec))
                    self.assertEqual(run.call_args.args[0],[str(uu.HOST),'set-codec',codec])
                with self.assertRaises(ValueError):uu.set_codec('other')
                with self.assertRaises(RuntimeError):uu.set_codec('h265')
                with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):uu.main(['h265','--restart'])
                self.assertEqual(run.call_count,4)
            self.assertFalse(self.calls)

    @unittest.skipUnless(uu.HOST.is_file(),'UU host unavailable')
    def test_installed_uu_codec_command_in_private_home(self):
        d=os.environ['XDG_CONFIG_HOME']
        env=dict(HOME=d,PATH='/usr/bin:/bin',XDG_CONFIG_HOME=d,XDG_RUNTIME_DIR=d)
        with patch.dict(os.environ,env,clear=True):
            for codec in ('h265','h264','auto'):
                uu.set_codec(codec)
                self.assertEqual(uu.codec_preference(),codec)
            os.environ['UU_CONFIG']=d+'/other.json'
            uu.set_codec('h265')
            self.assertEqual(uu.codec_preference(),'h265')
            self.assertFalse(self.calls)

    def test_stage_switch_restore(self):
        path=uu.destination()
        self.assertEqual(uu.current(),'stock')
        uu.configure('gpu')
        self.assertEqual(uu.current(),'gpu')
        self.assertEqual(path.read_bytes(),uu.config('gpu'))
        self.assertIn('EnvironmentFile=-',path.read_text())
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        uu.configure('cpu')
        self.assertEqual(uu.current(),'cpu')
        uu.configure('stock')
        self.assertFalse(path.exists())
        self.assertFalse(any(c[0]=='restart' for c in self.calls))

    def test_explicit_restart_and_recovery(self):
        uu.configure('cpu')
        self.fail=1
        with self.assertRaisesRegex(RuntimeError,'还原'):
            uu.configure('gpu',True)
        self.assertEqual(uu.current(),'cpu')
        self.assertEqual(sum(c[0]=='restart' for c in self.calls),2)
        uu.configure('gpu',True)
        self.assertEqual(uu.current(),'gpu')
        uu.configure('stock',True)
        self.assertEqual(uu.current(),'stock')

    def test_preserve_foreign_files(self):
        path=uu.destination()
        path.parent.mkdir(parents=True)
        path.write_text('unrelated')
        with self.assertRaises(ValueError):uu.configure('stock')
        self.assertEqual(path.read_text(),'unrelated')
        other=path.with_suffix('.bak')
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaises(ValueError):uu.configure('gpu')
        self.assertEqual(other.read_text(),'unrelated')


@unittest.skipUnless(os.environ.get('PIPULSE_V3D_TEST')=='1','requires actual V3D')
class V3DVideoTests(unittest.TestCase):
    def test_uu_preflight(self):
        self.assertTrue(uu.verify('gpu').startswith('V3D '))
        self.assertTrue(uu.verify_hevc().startswith('V3D '))
        uu.verify('cpu')
        self.assertEqual(uu.verify_motion(),'NV12')
        self.assertEqual(uu.verify_motion(True),'I420')

    def test_nv12_matches_reference_after_damage(self):
        for w,h in [(64,64),(356,210),(1024,768),(1920,1080)]:
            with self.subTest(width=w,height=h):
                self.check_damage(w,h)

    def test_i420_matches_reference_after_damage(self):
        for w,h in [(64,64),(68,66),(356,210),(516,258),(1024,768),(1920,1080)]:
            with self.subTest(width=w,height=h):
                self.check_damage(w,h,'i420')

    def check_damage(self,w,h,layout='nv12'):
        lib=ct.CDLL(str(ROOT/'bin/v3d.so'))
        u,p=ct.c_uint,ct.c_void_p
        create=getattr(lib,'pp_'+layout+'_new')
        convert=getattr(lib,'pp_'+layout+'_run')
        create.argtypes=[u,u,p,ct.c_size_t,p]
        create.restype=p
        convert.argtypes=[p,p,u,u,u,u,u,p,p]
        convert.restype=ct.c_int
        lib.pp_vk_free.argtypes=[p]
        lib.pp_vk_free.restype=None
        shader=(ROOT/'bin'/(layout+'.spv')).read_bytes()
        err=ct.create_string_buffer(256)
        g=create(w,h,shader,len(shader),err)
        self.assertTrue(g,err.value)
        self.addCleanup(lib.pp_vk_free,g)
        rng=np.random.default_rng(8712)
        raw=rng.integers(256,size=(h,w+2,4),dtype=np.uint8)
        result=np.zeros((h*3//2,w),np.uint8)
        flags=np.zeros(((h+15)//16,(w+15)//16),np.uint8)
        old=None
        for region in [(0,0,w,h),(w-1,h-1,1,1),(9,17,min(103,w-9),min(89,h-17)),
                       (35,21,w-39,h-23),(0,0,1,1),(0,0,w,h)]:
            x,y,rw,rh=region
            if old is not None and rw!=w:
                raw[y:y+rh,x:x+rw,:3]^=255
            elif old is not None:
                raw[:,:w,3]^=255
            rc=convert(g,raw.ctypes.data,raw.strides[0],*region,result.ctypes.data,flags.ctypes.data)
            self.assertEqual(rc,0)
            b,gc,r=raw[:,:w,:3].astype(np.int32).transpose(2,0,1)
            expected=np.zeros_like(result)
            expected[:h]=(25*b+129*gc+66*r+4224)>>8
            b,gc,r=[ch.reshape(h//2,2,w//2,2).sum(axis=(1,3)) for ch in (b,gc,r)]
            expected[h:,0::2]=(112*b-74*gc-38*r+131584)>>10
            expected[h:,1::2]=(-18*b-94*gc+112*r+131584)>>10
            comparable=result
            if layout=='i420':
                comparable=result.copy()
                u,v=result[h:].reshape(2,h//2,w//2)
                comparable[h:,0::2]=u
                comparable[h:,1::2]=v
            self.assertTrue(np.array_equal(expected,comparable),region)
            if old is not None:
                for row,col in np.ndindex(flags.shape):
                    ys=slice(row*16,min(h,row*16+16))
                    us=slice(h+row*8,h+row*8+8)
                    xs=slice(col*16,col*16+16)
                    same=all(np.array_equal(comparable[s,xs],old[s,xs]) for s in [ys,us])
                    self.assertEqual(flags[row,col],int(same),(region,row,col))
            old=comparable.copy()
