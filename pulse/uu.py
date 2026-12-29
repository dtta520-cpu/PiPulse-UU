"""Opt-in integration with an installed per-user UU Remote Linux host.
No login, token, display access, network listeners or startup jobs of our own.
"""
from __future__ import annotations

import argparse
import ctypes as ct
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from . import __version__

ROOT=Path(__file__).resolve().parents[1]
UNIT='uuremote-native.service'
HOST=Path('/usr/bin/uuremote-server')
LABELS={'stock':'UU 原版','gpu':'GPU 辅助','cpu':'CPU 优化'}
CODECS={'h264':'H.264','h265':'H.265','auto':'自动'}
IDENTIFIER='# PiPulse UU video v1\n'


def config_home():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')


def unit_dir():
    return config_home()/'systemd/user'


def destination():
    return unit_dir()/(UNIT+'.d')/'85-pipulse-video.conf'


def environment(mode):
    if mode not in ('gpu','cpu'):
        raise ValueError('错误的 UU 模式')
    if not re.fullmatch(r'[/A-Za-z0-9_.-]+',str(ROOT)):
        raise ValueError('安装路径不适用于当前 UU 配置')
    return f'UU_FFMPEG_ROOT={ROOT}/uu\nPIPULSE_UU_MODE={mode}\n'.encode()


def prepare():
    """Create only local, untracked paths. Leave a different checkout alone."""
    base=ROOT/'uu'
    if base.is_symlink() or not base.is_dir() or (base/'bin').is_symlink():
        raise ValueError('请在完整的项目目录中构建。')
    wrapper=base/'bin/ffmpeg'
    if not wrapper.is_symlink() or wrapper.resolve()!=ROOT/'pulse/uu_video.py':
        raise ValueError('解压时丢失了 uu/bin/ffmpeg 符号链接。请用 git clone 或 tar 解压源码。')
    pairs=[(base/(mode+'.env'),environment(mode)) for mode in ('gpu','cpu')]
    for path,data in pairs:
        if path.is_symlink() or (path.exists() and
                (not path.is_file() or path.stat().st_size!=len(data) or path.read_bytes()!=data)):
            raise ValueError(f'{path.name} 来自其他目录或已手动修改，已保留原文件。')
    for path,data in pairs:
        if not path.exists():
            with tempfile.NamedTemporaryFile(dir=base,prefix='.env-') as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                # Link atomically without replacing a concurrent user's file.
                try:
                    os.link(f.name,path)
                except FileExistsError:
                    if path.is_symlink() or not path.is_file() or path.read_bytes()!=data:
                        raise ValueError('准备期间配置被修改，已保留原文件。')
    for entry in (ROOT/'uu-pi',ROOT/'pipulse',ROOT/'pulse/uu_video.py'):
        if entry.is_symlink() or not entry.is_file():
            raise ValueError('命令入口不完整，无法准备环境。')
        if not os.access(entry,os.X_OK):
            entry.chmod((entry.stat().st_mode & 0o777) | 0o100)


def config(mode):
    if mode=='stock':
        return None
    if mode not in ('gpu','cpu'):
        raise ValueError('错误的 UU 模式')
    # Missing optional environment files are ignored after PiPulse-UU removal.
    return (IDENTIFIER+'[Service]\nEnvironmentFile=-'+str(ROOT/'uu'/(mode+'.env'))+'\n').encode()


def current(path=None):
    p=path or destination()
    if p.is_symlink() or p.parent.is_symlink():
        raise ValueError('服务设置路径为符号链接，未写入')
    if not p.exists():
        return 'stock'
    if p.is_file() and p.stat().st_size<1024:
        data=p.read_bytes()
        for mode in ('gpu','cpu'):
            if data==config(mode):
                return mode
    raise ValueError('检测到同名自定义设置，已保留原文件')


def codec_preference():
    """The host's saved preference. Inspect the live process for the actual format."""
    config=os.environ.get('UU_CONFIG')
    base=Path(config).parent if config else config_home()/'uuremote'
    path=base/'host_settings.json'
    try:
        if not path.exists():return 'auto'
        if not path.is_file() or path.stat().st_size>65536:return ''
        data=json.loads(path.read_bytes())
        if isinstance(data,dict):
            saved=data.get('video_codec','auto')
            if isinstance(saved,str) and saved in CODECS:return saved
    except (OSError,ValueError):
        pass
    return ''


def set_codec(codec):
    """Use UU's own settings command. No manual host edits or service restart."""
    if codec not in CODECS:raise ValueError('不支持的视频格式')
    try:
        result=subprocess.run([str(HOST),'set-codec',codec],capture_output=True,timeout=8)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise RuntimeError('无法调用 UU 的格式设置，请检查被控端') from exc
    if result.returncode or codec_preference()!=codec:
        raise RuntimeError('未能确认保存的视频格式，请检查 UU 设置')
    return '重连偏好已保存为'+CODECS[codec]+'。重新连接桌面后查看「当前视频」。'


def status():
    version='未安装'
    display='未指定'
    if HOST.is_file():
        version='已安装'
        try:
            ver=subprocess.run(['/usr/bin/dpkg-query','-W','-f=$'+'{Version}','uu-remote-linux'],
                capture_output=True,text=True,timeout=2)
            if ver.returncode==0 and re.fullmatch('[a-zA-Z0-9+.:~-]+',ver.stdout):
                version=ver.stdout
        except (OSError,subprocess.TimeoutExpired):
            pass
    try:
        unit=(unit_dir()/UNIT).read_text()
        match=re.search(r'^Environment="?DISPLAY=(:[0-9]{1,4})(?:\.0)?"?$',unit,re.M)
        if match:display=match[1]
    except OSError:
        pass
    return dict(version=version,display=display,mode=display_mode(),codec=codec_preference())


def display_mode():
    """Read-only status may coexist with a drop-in managed by a different installation."""
    try:
        return current()
    except ValueError:
        return 'custom'


def control(*args):
    try:
        res=subprocess.run(['/usr/bin/systemctl','--user',*args],capture_output=True,text=True,timeout=15)
    except (OSError,subprocess.TimeoutExpired) as exc:
        raise RuntimeError('无法联系用户服务管理器') from exc
    if res.returncode:
        raise RuntimeError('用户服务操作失败，运行 systemctl --user status '+UNIT+' 检查')
    return res.stdout.strip()


def verify(mode):
    if mode=='stock':return
    root=ROOT/'uu'
    env=root/(mode+'.env')
    if env.is_symlink() or not env.is_file() or env.read_bytes()!=environment(mode):
        raise RuntimeError('请在固定的 PiPulse-UU 安装目录运行 ./uu-pi prepare，核对本机路径后再试。')
    if (root/'bin/ffmpeg').resolve()!=ROOT/'pulse/uu_video.py' or not os.access(root/'bin/ffmpeg',os.X_OK):
        raise RuntimeError('PiPulse-UU 适配程序缺失，请用 tar 解压并保留符号链接。')
    if not (ROOT/'bin/uu.so').is_file():
        raise RuntimeError('缺少 bin/uu.so。请使用 pi5-arm64 预编译包，或在源码目录运行 make。')
    lib=ct.CDLL(str(ROOT/'bin/uu.so'))
    if not hasattr(lib,'pp_uu_stream'):
        raise RuntimeError('缺少 UU 视频接口')
    if mode=='gpu':return check_color(lib,'nv12')


def verify_hevc():
    lib=ct.CDLL(str(ROOT/'bin/hevc.so'))
    lib.pp_hevc_check.argtypes=[]
    lib.pp_hevc_check.restype=ct.c_int
    if lib.pp_hevc_check()!=1:
        raise RuntimeError('H.265 关键帧或帧间编码自检失败')
    return check_color(lib,'i420')


def check_color(lib,layout):
    # A synthetic 64x64 solid red image. Check actual shader invocation, the
    # selected device, and the unchanged-block mask before touching a unit.
    p,u=ct.c_void_p,ct.c_uint
    create=getattr(lib,'pp_'+layout+'_new')
    convert=getattr(lib,'pp_'+layout+'_run')
    create.argtypes=[u,u,p,ct.c_size_t,p]
    create.restype=p
    convert.argtypes=[p,p,u,u,u,u,u,p,p]
    convert.restype=ct.c_int
    lib.pp_vk_free.argtypes=[p]
    lib.pp_vk_free.restype=None
    lib.pp_vk_device.argtypes=[p]
    lib.pp_vk_device.restype=ct.c_char_p
    shader=(ROOT/'bin'/(layout+'.spv')).read_bytes()
    error=ct.create_string_buffer(256)
    g=create(64,64,shader,len(shader),error)
    if not g:
        raise RuntimeError('V3D 自检失败，可选 CPU 优化。'+error.value.decode(errors='replace'))
    try:
        mask=ct.create_string_buffer(16)
        image=ct.create_string_buffer(64*64*3//2)
        src=b'\x00\x00\xff\xff'*(64*64)
        chroma=b'\x5a'*1024+b'\xf0'*1024 if layout=='i420' else b'\x5a\xf0'*1024
        for flag in (0,1):
            code=convert(g,src,256,0,0,64,64,image,mask)
            if code or image.raw!=b'\x52'*4096+chroma or mask.raw!=bytes([flag])*16:
                raise RuntimeError('V3D 色彩或图块校验失败，未更改 UU')
        return lib.pp_vk_device(g).decode()
    finally:
        lib.pp_vk_free(g)


def verify_motion(hevc=False):
    """Check the GPU displacement and color buffers using synthetic rows."""
    from .uu_video import motion_shader
    lib=ct.CDLL(str(ROOT/'bin'/('motion265.so' if hevc else 'motion264.so')))
    if not hasattr(lib,'pp_uu_stream'):raise RuntimeError('缺少 v3 视频接口')
    if hevc:
        lib.pp_hevc_check.argtypes=[]
        lib.pp_hevc_check.restype=ct.c_int
        if lib.pp_hevc_check()!=1:raise RuntimeError('v3 H.265 帧间编码自检失败')
    layout='I420' if hevc else 'NV12'
    code=motion_shader(hevc,ROOT/'bin')
    p,u=ct.c_void_p,ct.c_uint
    lib.pp_motion_new.argtypes=[u,u,ct.c_int,p,ct.c_size_t,p]
    lib.pp_motion_new.restype=p
    lib.pp_motion_run.argtypes=[p,p,u,u,u,u,u,p,p,p]
    lib.pp_motion_run.restype=ct.c_int
    lib.pp_vk_free.argtypes=[p]
    lib.pp_vk_free.restype=None
    err=ct.create_string_buffer(256)
    g=lib.pp_motion_new(256,256,int(hevc),code,len(code),err)
    if not g:raise RuntimeError('V3D 位移检测初始化失败。'+err.value.decode(errors='replace'))
    try:
        raw=b''.join(bytes((v,v,v,255))*256 for v in range(256))
        pixels=ct.create_string_buffer(256*384)
        mask=ct.create_string_buffer(256)
        moves=(ct.c_uint16*256)()
        for frame,shift in enumerate((0,9,0)):
            src=raw[shift*1024:]+raw[:shift*1024]
            rc=lib.pp_motion_run(g,src,1024,0,0,256,256,pixels,mask,moves)
            expected=b''.join(bytes([(220*((y+shift)%256)+4224)>>8])*256 for y in range(256))
            if rc or pixels.raw!=expected+b'\x80'*32768 or any(mask.raw):
                raise RuntimeError(layout+' 位移后像素核对失败')
            wanted=([0]*256 if not frame else
                    [137]*240+[0]*16 if shift else [0]*16+[119]*240)
            if list(moves)!=wanted:raise RuntimeError(layout+' 垂直位移核对失败')
    finally:
        lib.pp_vk_free(g)
    return layout


def write_mode(path,mode):
    data=config(mode)
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.video-',delete=False) as f:
        tmp=Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)


def configure(mode,restart=False):
    """Write one managed drop-in only when explicitly requested."""
    if mode not in LABELS:raise ValueError('错误的 UU 模式')
    if mode!='stock' and (not os.access(HOST,os.X_OK) or not os.access('/usr/bin/ffmpeg',os.X_OK)):
        raise RuntimeError('未安装 UU Linux 被控端或 FFmpeg')
    verify(mode)
    path=destination()
    with Path(__file__).open('rb') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        before=current(path)
        loaded=control('show',UNIT,'--property=LoadState','--value')
        if loaded!='loaded':raise RuntimeError('未发现可用的 UU 用户服务')
        active=control('show',UNIT,'--property=ActiveState','--value')=='active'
        changed=before!=mode
        restarted=False
        if changed:
            write_mode(path,mode)
        try:
            if changed:control('daemon-reload')
            if restart and active:
                restarted=True
                control('restart',UNIT)
                time.sleep(.9)
                if control('show',UNIT,'--property=ActiveState','--value')!='active':
                    raise RuntimeError('UU 启动检查失败')
        except (OSError,RuntimeError) as exc:
            if changed and current(path)==mode:
                write_mode(path,before)
                try:
                    control('daemon-reload')
                    if restarted:control('restart',UNIT)
                except RuntimeError as problem:
                    raise RuntimeError('已还原设置，UU 服务状态待检查') from problem
                raise RuntimeError('操作失败，已还原之前的配置') from exc
            raise
    return ('UU 已重启，启动配置为' if restarted else 'UU 下次启动将使用')+LABELS[mode]


def set_gpu_version(version):
    """Switch only the next compatible capture. No service or codec writes."""
    from .uu_video import LEGACY
    if version not in ('v2','v3'):raise ValueError('未知的 GPU 辅助版本')
    marker=b'PiPulse UU v2\n'
    if LEGACY.is_symlink() or (LEGACY.exists() and
           (not LEGACY.is_file() or LEGACY.stat().st_size!=len(marker) or LEGACY.read_bytes()!=marker)):
        raise RuntimeError('检测到非 PiPulse 标记文件，已保留原文件。')
    if version=='v3':
        LEGACY.unlink(missing_ok=True)
    elif not LEGACY.exists():
        with LEGACY.open('xb') as f:f.write(marker)
    return f'GPU 辅助偏好已设为 {version}。下次兼容的桌面连接生效，未重启 UU。'


def main(args=None):
    parser=argparse.ArgumentParser(
        prog='uu-pi', allow_abbrev=False,
        description='PiPulse-UU · 光帧 · UU 远程加速插件（非官方）\n基于 PiPulse，适用于树莓派 5 的 V3D GPU。',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""首次使用（用运行 UU 的普通用户，在插件目录执行）
  ./uu-pi prepare       生成本目录的环境文件
  ./uu-pi check         用合成像素检查 V3D 和编码模块
  ./uu-pi status        核对当前视频、重连偏好和下次启动模式
  ./uu-pi gpu           下次启动 UU 时启用 GPU 辅助
  ./uu-pi stock         下次启动 UU 时恢复原版

仅重连桌面不会重启被控端。--restart 会中断当前远程连接，请先保留 SSH 或本地入口。""")
    parser.add_argument('--version',action='version',version='PiPulse-UU '+__version__+' · 基于 PiPulse')
    parser.add_argument('mode',choices=['status','watch','perf','prepare','check','v2','v3',*LABELS,*CODECS],
                        help='status 查看当前视频，watch 跟随变化，perf 测 5 秒，prepare 生成本地环境文件，check 硬件自检，gpu/cpu/stock 切换模式，v2/v3 选择 GPU 辅助版本，h264/h265/auto 保存重连偏好')
    parser.add_argument('--restart',action='store_true',help='配置后重启正在运行的 UU，会断开现有连接')
    opts=parser.parse_args(args)
    if opts.mode not in LABELS and opts.restart:
        parser.error('只有切换 gpu、cpu 或 stock 模式时可重启')
    if opts.mode=='prepare':
        prepare()
        print('PiPulse-UU 本地环境已准备好，未更改 UU 服务。接下来运行 ./uu-pi check。')
    elif opts.mode in CODECS:
        print(set_codec(opts.mode))
    elif opts.mode in ('v2','v3'):
        print(set_gpu_version(opts.mode))
    elif opts.mode=='perf':
        from .uu_live import describe,snapshot,usage,usage_line
        live=snapshot()
        print(describe(status(),live),flush=True)
        start=usage(live)
        if start is None:
            print('请在有且仅有一路 UU 桌面视频时测量。')
            return
        print('正在测量 5 秒，请按平时的方式操作桌面。',flush=True)
        time.sleep(5)
        print(usage_line(start,usage(snapshot())))
    elif opts.mode in ('status','watch'):
        from .uu_live import describe,snapshot
        st=status()
        last=''
        watching=opts.mode=='watch'
        if watching:print('每秒核对一次，状态改变时更新。按 Ctrl+C 退出。',flush=True)
        while True:
            st['mode']=display_mode()
            st['codec']=codec_preference()
            message=describe(st,snapshot())
            if message!=last:
                if watching:print(time.strftime('\n%H:%M:%S'))
                print(message,flush=True)
                last=message
            if not watching:break
            time.sleep(1)
    elif opts.mode=='check':
        print('H.264 自检通过   ·  ',verify('gpu'),'  ·   NV12 + 16×16 变化检测   ·   CPU x264')
        try:
            print('H.265 自检通过   ·  ',verify_hevc(),'  ·   I420 + 16×16 变化检测   ·   CPU x265')
        except (OSError,AttributeError,RuntimeError) as exc:
            raise RuntimeError('H.265 加速自检失败，H.264 仍可用。请检查 hevc.so、x265 和 I420。') from exc
        try:
            layouts=' / '.join(verify_motion(h) for h in (False,True))
            print('v3 位移核对通过   ·  ',layouts,'  ·   双向 9 像素   ·   16×16 图块')
        except (OSError,AttributeError,RuntimeError) as exc:
            raise RuntimeError('v3 自检失败，兼容版仍可用。'+str(exc)) from exc
    else:
        print(configure(opts.mode,opts.restart))
