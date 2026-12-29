"""Compare the new V3D motion proposals to raw pixel evidence and the
installed v2 color conversion. No X11 or user desktop."""
import ctypes as ct
import os
import struct
import time
import unittest
import numpy as np

from pulse.uu import ROOT
from pulse.scene import Scroll


class Convert:
    def __init__(self,w,h,hevc=False,vectors=True):
        name='i420' if hevc else 'nv12'
        self.vectors=vectors
        root=ROOT/'bin'
        lib=self.lib=ct.CDLL(str(root/('v3d-mv.so' if vectors else 'v3d.so')))
        u,p=ct.c_uint,ct.c_void_p
        new=getattr(lib,'pp_motion_new' if vectors else 'pp_'+name+'_new')
        run=self.run=getattr(lib,'pp_motion_run' if vectors else 'pp_'+name+'_run')
        new.argtypes=[u,u]+([u] if vectors else [])+[p,ct.c_size_t,p]
        new.restype=p
        run.argtypes=[p,p,u,u,u,u,u,p,p]+([p] if vectors else [])
        run.restype=ct.c_int
        lib.pp_vk_free.argtypes=[p]
        lib.pp_vk_free.restype=None
        code=(root/(('mv-' if vectors else '')+name+'.spv')).read_bytes()
        if vectors:code=struct.pack('I',len(code)//4)+code+(root/'motion.spv').read_bytes()
        error=ct.create_string_buffer(256)
        self.g=new(w,h,*([int(hevc)] if vectors else []),code,len(code),error)
        if not self.g:raise RuntimeError(error.value)
        self.size=w,h
        self.pixels=np.zeros((h*3//2,w),np.uint8)
        self.flags=np.zeros(((h+15)//16,(w+15)//16),np.uint8)
        self.moves=np.zeros(self.flags.shape,np.uint16)
    def close(self):
        if self.g:self.lib.pp_vk_free(self.g)
        self.g=None
    def convert(self,src,rect=None):
        ROI=rect or (0,0,*self.size)
        rc=self.run(self.g,src.ctypes.data,src.strides[0],*ROI,self.pixels.ctypes.data,
                    self.flags.ctypes.data,*([self.moves.ctypes.data] if self.vectors else []))
        if rc:raise RuntimeError(rc)


@unittest.skipUnless(os.getenv('PIPULSE_V3D_TEST')=='1' and (ROOT/'bin/v3d-mv.so').exists(),'requires V3D motion module')
class MotionTests(unittest.TestCase):
    def verify(self,g,ref,old,raw,rect=None):
        g.convert(raw,rect)
        ref.convert(raw,rect)
        self.assertTrue(np.array_equal(g.pixels,ref.pixels),'color mismatch')
        self.assertTrue(np.array_equal(g.flags,ref.flags),'constant mask mismatch')
        for y,x in zip(*np.nonzero(g.moves)):
            d=int(g.moves[y,x])-128
            i,j=16*y,16*x
            self.assertTrue(-127<=d<=127 and d and 0<=i+d<=len(raw)-16)
            self.assertTrue(np.array_equal(raw[i:i+16,j:j+16,:3],old[i+d:i+d+16,j:j+16,:3]),
                            (i,j,d,'false motion'))
    def test_random_and_damage(self):
        rng=np.random.default_rng(154)
        for w,h in ((64,64),(356,210),(516,258),(1024,768),(1920,1080)):
            for hevc in (False,True):
                g=Convert(w,h,hevc)
                ref=Convert(w,h,hevc,False)
                try:
                    old=None
                    raw=rng.integers(256,size=(h,w+3,4),dtype=np.uint8)
                    self.verify(g,ref,old,raw)
                    for d in (9,-32,1,-1,126,-127,0,150):
                        old=raw
                        raw=np.roll(raw,-d,axis=0)
                        if abs(d)>127:
                            # Avoid a shorter, valid shift at the wrapped edge.
                            raw[-d:]=rng.integers(256,size=raw[-d:].shape,dtype=np.uint8)
                        raw[:,:,3]^=255
                        raw[17,34,:3]^=255
                        self.verify(g,ref,old,raw)
                        self.assertFalse(g.moves[1,2])
                        if w>=512 and h>=256 and 0<abs(d)<128:
                            self.assertGreater(np.count_nonzero(g.moves),w*(h-abs(d))/256*.70)
                        if abs(d)>127:self.assertFalse(np.any(g.moves))
                        old=raw
                        raw=raw.copy()
                        raw[h-3:,w-7:w,:3]^=255
                        self.verify(g,ref,old,raw,(w-7,h-3,7,3))
                        self.assertFalse(np.any(g.moves))
                finally:
                    g.close();ref.close()

    def test_scene_cuts_then_scroll(self):
        rng=np.random.default_rng(5512)
        w,h=512,384
        for hevc in (False,True):
            g=Convert(w,h,hevc,True)
            ref=Convert(w,h,hevc,False)
            try:
                old=None
                for _ in range(8):
                    raw=rng.integers(256,size=(h,w,4),dtype=np.uint8)
                    self.verify(g,ref,old,raw)
                    self.assertFalse(np.any(g.moves))
                    old=raw
                matches=[]
                for _ in range(4):
                    raw=np.roll(old,-13,axis=0)
                    self.verify(g,ref,old,raw)
                    matches.append(np.count_nonzero(g.moves))
                    old=raw
                self.assertGreater(matches[2],500)
                self.assertGreater(matches[3],500)
            finally:
                g.close();ref.close()

    def test_viewport_with_fixed_sidebar(self):
        w,h=1024,768
        for hevc in (False,True):
            g=Convert(w,h,hevc)
            ref=Convert(w,h,hevc,False)
            try:
                scene=Scroll(w,h)
                raw=scene.array(0).copy()
                self.verify(g,ref,None,raw)
                for i in range(1,12):
                    old=raw
                    raw=raw.copy()
                    raw[47:709,219:953]=scene.array(i)[47:709,219:953]
                    self.verify(g,ref,old,raw,(219,47,734,662))
                    self.assertGreater(np.count_nonzero(g.moves),350)
            finally:g.close();ref.close()


def timing():
    w,h=1024,768
    scene=Scroll(w,h)
    for hevc in (False,True):
        for vectors in (False,True):
            c=Convert(w,h,hevc,vectors)
            try:
                for i in range(5):c.convert(scene.array(i))
                t=time.perf_counter()
                cpu=time.process_time()
                coverage=[]
                for i in range(5,105):
                    c.convert(scene.array(i))
                    coverage.append(np.count_nonzero(c.moves)/c.moves.size)
                print('I420' if hevc else 'NV12', 'search',vectors,
                      'ms',round((time.perf_counter()-t)*10,3),'CPU',round((time.process_time()-cpu)*10,3),
                      'motion',round(np.mean(coverage),3),flush=True)
            finally:c.close()


if __name__=='__main__':
    timing()
    unittest.main(verbosity=2)
