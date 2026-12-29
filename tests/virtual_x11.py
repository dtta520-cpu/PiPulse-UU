"""Drive an isolated in-memory Xvfb root, never the logged-in desktop."""
from contextlib import contextmanager
import ctypes as ct
import os
from pathlib import Path
import select
import struct
import subprocess
import tempfile
from unittest.mock import patch


@contextmanager
def isolated(xvfb,size=(1920,1080)):
    with tempfile.TemporaryDirectory(prefix='pipulse-x-') as d:
        # Wildcard display number because Xvfb allocates a fresh free display.
        auth=Path(d)/'auth'
        auth.write_bytes(b'\xff\xff'+b''.join(struct.pack('!H',len(v))+v for v in
                           [b'',b'',b'MIT-MAGIC-COOKIE-1',os.urandom(16)]))
        auth.chmod(0o600)
        rd,wr=os.pipe()
        try:
            proc=subprocess.Popen([str(xvfb),'-displayfd',str(wr),'-auth',str(auth),'-nolisten','tcp',
                                   '-noreset','-screen','0',f'{size[0]}x{size[1]}x24'],pass_fds=[wr])
        finally:
            os.close(wr)
        try:
            if not select.select([rd],[],[],8)[0]:
                raise TimeoutError('Xvfb startup')
            number=os.read(rd,64).strip()
            if not number.isdigit() or proc.poll() is not None:
                raise RuntimeError('Xvfb unavailable')
            name=':'+number.decode()
            with patch.dict(os.environ,{'XAUTHORITY':str(auth)}):
                yield name
        finally:
            os.close(rd)
            proc.terminate()
            proc.wait(timeout=6)


class Painter:
    def __init__(self,display):
        x=self.x=ct.CDLL('libX11.so.6')
        P,I,L=ct.c_void_p,ct.c_int,ct.c_ulong
        for f,ret,args in [(x.XOpenDisplay,P,[ct.c_char_p]),(x.XDefaultRootWindow,L,[P]),
                (x.XCreateGC,P,[P,L,L,P]),(x.XSetForeground,I,[P,P,L]),
                (x.XFillRectangle,I,[P,L,P,I,I,I,I]),(x.XSync,I,[P,I]),
                (x.XCopyArea,I,[P,L,L,P,I,I,I,I,I,I]),
                (x.XFreeGC,I,[P,P]),(x.XCloseDisplay,I,[P])]:
            f.restype,f.argtypes=ret,args
        self.d=x.XOpenDisplay(display.encode())
        if not self.d:
            raise RuntimeError('unable to connect to private test Xvfb')
        self.root=x.XDefaultRootWindow(self.d)
        self.gc=x.XCreateGC(self.d,self.root,0,None)

    def rect(self,color,x,y,w,h):
        self.x.XSetForeground(self.d,self.gc,color)
        self.x.XFillRectangle(self.d,self.root,self.gc,x,y,w,h)
        self.x.XSync(self.d,0)

    def close(self):
        self.x.XFreeGC(self.d,self.gc)
        self.x.XCloseDisplay(self.d)
