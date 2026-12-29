"""Inspect UU video and, on request, OpenCode on its display. No screen capture."""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import struct
import time

from .uu import CODECS as PREFERENCES, HOST, LABELS, ROOT, UNIT

PROC = Path('/proc')
WRAPPER = str(ROOT / 'uu/bin/ffmpeg')
V3D2 = 'PiPulse-UU-V3D2'
MOTION = ('PiPulse-UU-MV3', 'PiPulse-HEVC-M')
MARKS = {'PiPulse-UU-V3D': 'gpu', V3D2: 'gpu', 'PiPulse-UU-NEON': 'cpu',
         MOTION[0]: 'gpu', MOTION[1]: 'gpu',
         'PiPulse-HEVC-G': 'gpu', 'PiPulse-HEVC-C': 'cpu'}
MOTORS = {'gpu': 'GPU 辅助 · V3D + x264', 'cpu': 'CPU 优化 · NEON + x264',
          'ffmpeg': '系统 FFmpeg', 'pending': '等待编码器确认'}
CODECS = {'libx264':'libx264', 'libx265':'libx265', 'h264_vaapi':'VAAPI',
          'hevc_vaapi':'VAAPI', 'h264_nvenc':'NVENC', 'hevc_nvenc':'NVENC'}


def xdisplay(value):
    if re.fullmatch(r':[0-9]{1,5}(?:\.[0-9]{1,2})?', value):
        return value.removesuffix('.0')
    return ''


@dataclass(frozen=True)
class Video:
    pid: int
    backend: str
    display: str
    size: str
    fps: str
    codec: str
    format: str
    chroma: str
    v2: bool = False
    motion: bool = False

    def label(self, mode):
        if self.backend == 'ffmpeg':
            name = 'UU 原版' if mode == 'stock' else '系统 FFmpeg'
            return f'{name} · {self.codec}'
        if self.motion and self.backend=='gpu':
            codec='x265' if self.format=='H.265' else 'x264'
            return f'GPU 辅助 · V3D + {codec} · v3'
        if self.format=='H.265' and self.backend in ('gpu','cpu'):
            return 'GPU 辅助 · V3D + x265' if self.backend=='gpu' else 'CPU 优化 · NEON + x265'
        return MOTORS[self.backend] + (' · v2' if self.v2 else '')

    def details(self):
        parts = [self.display, self.size.replace('x','×'), self.format, self.chroma]
        if self.fps:
            parts.append(f'目标 {self.fps} 帧/秒')
        return '  ·  '.join(p for p in parts if p)


@dataclass(frozen=True)
class Live:
    machine: str
    here: str
    pid: int = 0
    display: str = ''
    mode: str = ''
    streams: tuple[Video, ...] = ()
    error: str = ''

    @property
    def running(self):
        return LABELS.get(self.mode, '自定义' if self.mode == 'custom' else '未确认')

    @property
    def desktop(self):
        screens = sorted({v.display for v in self.streams if v.display})
        return ' / '.join(screens) or self.display or '未确认'

    @property
    def relation(self):
        if not self.here or self.desktop == '未确认':
            return ''
        if self.here in self.desktop.split(' / '):
            return '与本窗口同一桌面'
        return '与本窗口不同桌面'

    @property
    def summary(self):
        if self.error:
            return self.error
        if not self.streams:
            return '未检测到 UU 桌面视频'
        names = list(dict.fromkeys(v.label(self.mode) for v in self.streams))
        return ' / '.join(names)


def _arg(args, option):
    try:
        return args[args.index(option) + 1]
    except (ValueError, IndexError):
        return ''


def video_process(child, host_pid):
    # A UU remote shell can also run ffmpeg. Only recognize direct video
    # children, never inspect a terminal's command line or unrelated ffmpeg.
    name = (child / 'comm').read_text().strip()
    if name not in (*MARKS, 'ffmpeg', 'python3'):
        return None
    if (child / 'stat').read_text().rsplit(')',1)[1].split()[1] != str(host_pid):
        return None
    exe = os.readlink(child / 'exe')
    if exe != '/usr/bin/ffmpeg' and not exe.startswith('/usr/bin/python3'):
        return None
    args = (child / 'cmdline').read_bytes().decode(errors='replace').rstrip('\0').split('\0')
    if len(args) < 12 or args[-3:] not in (['-f','h264','pipe:1'],['-f','hevc','pipe:1']):
        return None
    if _arg(args, '-f') != 'x11grab' or '-an' not in args:
        return None
    target = xdisplay(_arg(args, '-i').split('+')[0])
    if not target:
        return None
    if exe == '/usr/bin/ffmpeg':
        backend = 'ffmpeg'
    elif WRAPPER in args[:4]:
        backend = MARKS.get(name, 'pending')
        if name in MARKS:
            hevc=name in ('PiPulse-HEVC-G','PiPulse-HEVC-C',MOTION[1])
            if (args[-2]=='hevc')!=hevc or _arg(args,'-c:v')!=('libx265' if hevc else 'libx264'):
                return None
    else:
        return None
    size = _arg(args, '-video_size')
    fps = _arg(args, '-framerate')
    pixel = _arg(args, '-pix_fmt')
    return Video(int(child.name), backend, target,
                 size if re.fullmatch(r'[0-9]{1,5}x[0-9]{1,5}', size) else '',
                 fps if re.fullmatch('[0-9]{1,3}', fps) else '',
                 CODECS.get(_arg(args,'-c:v'), '其他编码器'),
                 'H.264' if args[-2] == 'h264' else 'H.265',
                 {'yuv444p':'4:4:4','yuv420p':'4:2:0','nv12':'4:2:0'}.get(pixel,''),
                 name == V3D2 and backend == 'gpu', name in MOTION and backend == 'gpu')


def videos(host):
    # Tokio can spawn the encoder from any thread.
    pids = set()
    for thread in (host / 'task').iterdir():
        try:
            pids.update((thread / 'children').read_text().split())
        except (FileNotFoundError, ProcessLookupError):
            continue
    streams = []
    for pid in sorted(pids, key=int):
        try:
            item = video_process(host.parent / pid, host.name)
        except (FileNotFoundError, ProcessLookupError, IndexError):
            continue
        if item:
            streams.append(item)
    return tuple(streams)


def _verified(host):
    if host.stat().st_uid != os.getuid():
        return False
    if os.readlink(host / 'exe').removesuffix(' (deleted)') != str(HOST):
        return False
    return any(row.endswith('/' + UNIT) for row in (host / 'cgroup').read_text().splitlines())


def _host():
    # Validate both the executable and the user service. A stale pidfile,
    # a manually started host or a desktop-video-probe must not count.
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')
    try:
        pid = (base / 'uuremote/host.pid').read_text().strip()
        if re.fullmatch('[1-9][0-9]{0,8}',pid) and _verified(PROC / pid):
            return PROC / pid
    except (FileNotFoundError, ProcessLookupError, UnicodeError):
        pass
    for item in PROC.iterdir():
        if not item.name.isdecimal():
            continue
        try:
            if (item/'comm').read_bytes().strip()==b'uuremote-server' and _verified(item):
                return item
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            pass
    return None


def _options(host):
    # Never store environment data or display arbitrary values.
    try:
        fields = (host / 'environ').read_bytes().split(b'\0')
    except PermissionError:
        return '', ''
    opts = {}
    for field in fields:
        key, _, value = field.partition(b'=')
        if key in (b'PIPULSE_UU_MODE', b'UU_FFMPEG_ROOT', b'DISPLAY'):
            opts[key] = value.decode(errors='replace')
    root = opts.get(b'UU_FFMPEG_ROOT')
    mode = opts.get(b'PIPULSE_UU_MODE')
    if root != str(ROOT / 'uu') or mode not in ('cpu','gpu'):
        mode = 'custom' if root else 'stock'
    return xdisplay(opts.get(b'DISPLAY','')), mode


def snapshot():
    machine = re.sub(r'[^a-zA-Z0-9_.-]', '', os.uname().nodename)[:64] or 'Linux'
    here = xdisplay(os.environ.get('DISPLAY',''))
    try:
        host = _host()
        if host is None:
            return Live(machine, here, error='未找到当前用户的 UU 服务进程')
        display, mode = _options(host)
        streams = videos(host)
        if _verified(host):
            return Live(machine, here, int(host.name), display, mode, streams)
    except (OSError, ValueError):
        pass
    return Live(machine, here, error='暂时无法读取服务进程')


def describe(info, live):
    local = f'当前窗口 {live.here}' if live.here else '当前终端无本地 X11 显示号'
    lines = [f"{live.machine}  ·  UU Linux {info['version']}  ·  {local}"]
    if live.pid:
        lines += [f'{UNIT}  ·  运行中  ·  PID {live.pid}',
                  f'UU 桌面    {live.desktop}  {live.relation}',
                  f'本次启动   {live.running}']
    else:
        lines.append(f'{UNIT}  ·  {live.error}')
    lines.append(f"下次启动   {LABELS.get(info['mode'],'其他安装或自定义配置，已保留')}")
    if info['mode']=='gpu' or live.mode=='gpu':
        from .uu_video import motion_enabled
        lines.append('加速偏好   '+('v3 位移检测' if motion_enabled() else 'v2 兼容版')+'  ·  兼容的 GPU 连接生效')
    if 'codec' in info:
        lines.append('重连偏好   '+PREFERENCES.get(info['codec'],'未确认')+'  ·  实际格式以当前视频为准')
    if live.pid and not live.streams:
        lines.append('当前视频   ' + live.summary)
    for v in live.streams:
        lines += [f'当前视频   {v.label(live.mode)}  ·  PID {v.pid}', '           ' + v.details()]
    return '\n'.join(lines)


@dataclass(frozen=True)
class OpenCode:
    pid: int
    started: int
    instant: float
    cpu: float
    renderer: str
    render_ns: int | None = None


def _process_times(child):
    # stat fields 14/15 count CPU across threads. Field 22 guards PID reuse.
    fields = (child/'stat').read_bytes().rsplit(b')',1)[1].split()
    seconds = (int(fields[11])+int(fields[12]))/os.sysconf('SC_CLK_TCK')
    return int(fields[1]), int(fields[19]), seconds


def opencode_usage(display):
    """Only match one local GUI on the captured display, never a CLI or server."""
    target = xdisplay(display)
    if not target:
        return None
    found = None
    try:
        for child in PROC.iterdir():
            if not child.name.isdecimal():
                continue
            try:
                if os.readlink(child/'exe').removesuffix(' (deleted)') != '/usr/bin/opencode':
                    continue
                if child.stat().st_uid!=os.getuid() or (child/'comm').read_bytes().strip()!=b'opencode':
                    continue
                env = (child/'environ').read_bytes().split(b'\0')
                screen = next((e[8:] for e in env if e.startswith(b'DISPLAY=')),b'')
                if xdisplay(screen.decode('ascii')) != target:
                    continue
                if found:
                    return None
                # Keep only a fixed label. Never display arguments, URIs or environment values.
                args = (child/'cmdline').read_bytes().split(b'\0')
                renderer = ''
                render_ns = _drm_ns(child,'render')
                if b'--renderer=cpu' in args or b'RUNE_CPU_FIRST=only' in env:
                    renderer = '原生 2D'
                elif any(path.read_bytes().startswith(b'llvmpipe-') for path in (child/'task').glob('*/comm')):
                    renderer = 'llvmpipe'
                elif render_ns:
                    renderer = 'V3D'
                _,started,cpu = _process_times(child)
                found = OpenCode(int(child.name),started,time.monotonic(),cpu,renderer,render_ns)
            except (OSError,IndexError,ValueError):
                continue
    except OSError:
        return None
    return found


@dataclass(frozen=True)
class Usage:
    video: Video
    started: int
    instant: float
    cpu: float
    gpu_ns: int | None
    app: OpenCode | None = None
    motion: tuple[int, ...] | None = None


def motion_counts(child):
    """Read two matching copies of only our anonymous, fixed-size counters."""
    name='/memfd:pipulse-motion-v3 (deleted)'
    try:
        for item in (child/'fd').iterdir():
            try:
                if os.readlink(item)!=name:continue
                fd=os.open(item,os.O_RDONLY|os.O_NONBLOCK|os.O_CLOEXEC)
                try:
                    if os.readlink(f'/proc/self/fd/{fd}')!=name or os.fstat(fd).st_size!=56:
                        continue
                    for _ in range(3):
                        data=os.pread(fd,56,0)
                        if len(data)!=56 or data!=os.pread(fd,56,0):continue
                        frames,total,found,used,moved,skip,end=struct.unpack('=7Q',data)
                        if frames==end and skip<=used<=found<=total and moved<=used:
                            return frames,total,found,used,moved,skip
                finally:
                    os.close(fd)
            except OSError:
                continue
    except OSError:
        pass
    return None


def motion_line(before,after,compact=False):
    if not before or not after:return ''
    frames,total,_,used,moved,skip=(b-a for a,b in zip(before,after))
    if frames==total==0:return '无更新的 P 帧' if compact else '采样期间没有画面发生变化的 P 帧'
    if not (0<frames<=total and 0<=moved<=used<=total and 0<=skip<=used):return ''
    if compact:return f'图块复用 {100*used/total:.0f}%'
    return (f'画面变化的 P 帧 {frames} 帧   ·   复用提示采纳 {100*used/total:.1f}%'
            f'   ·   其中位移图块占全部 {100*moved/total:.1f}%   ·   免残差计算 {100*skip/total:.1f}%')


def _drm_ns(child,engine):
    # Read render and compute counters separately. A render node alone
    # is insufficient evidence that the GUI submitted any GPU work.
    # Never count a duplicated descriptor twice or assume a missing value is 0.
    counters = {}
    try:
        for f in (child/'fd').iterdir():
            try:
                if not re.fullmatch(r'/dev/dri/renderD\d+',os.readlink(f)):
                    continue
                info = (child/'fdinfo'/f.name).read_text()
            except OSError:
                continue
            if engine=='render' and not re.search(r'(?m)^drm-driver:\s*v3d\s*$',info):
                continue
            value = re.search(rf'(?m)^drm-engine-{engine}:\s*(\d+) ns',info)
            client = re.search(r'(?m)^drm-client-id:\s*(\d+)',info)
            if value:
                counters[client[1] if client else 'device'] = int(value[1])
    except OSError:
        return None
    return sum(counters.values()) if counters else None


def usage(live):
    if not live.pid or len(live.streams)!=1:
        return None
    video = live.streams[0]
    if video.backend=='pending':
        return None
    child = PROC/str(video.pid)
    try:
        parent,started,cpu = _process_times(child)
        if parent!=live.pid:
            return None
        gpu = _drm_ns(child,'csd') if video.backend=='gpu' else None
        counters=motion_counts(child) if video.motion else None
        return Usage(video,started,time.monotonic(),cpu,gpu,opencode_usage(video.display),counters)
    except (OSError,IndexError,ValueError):
        return None


def usage_line(before,after,compact=False):
    if (before is None or after is None or before.video!=after.video or
            before.started!=after.started or after.cpu<before.cpu or
            after.instant-before.instant<.5):
        return '视频进程已变化或暂时无法读取，请重新测量。'
    elapsed = after.instant-before.instant
    core = 100*(after.cpu-before.cpu)/elapsed
    compute = None
    gpu = small_gpu = ''
    if after.video.backend=='gpu':
        if (before.gpu_ns is None or after.gpu_ns is None or after.gpu_ns<before.gpu_ns):
            gpu = small_gpu = '   ·   无 V3D 计数'
        else:
            compute = (after.gpu_ns-before.gpu_ns)/elapsed/1e6
            gpu = f'   ·   V3D 计算 {compute:.2f} 毫秒/秒'
            small_gpu = f'  ·  V3D {compute:.2f} ms/s'
    line = f'视频进程 {elapsed:.1f} 秒平均   ·   CPU 单核 {core:.1f}%'+gpu
    mv=motion_line(before.motion,after.motion,compact)
    if mv and not compact:line+='\n'+mv
    a,b = before.app,after.app
    if (a and b and (a.pid,a.started)==(b.pid,b.started) and
            b.cpu>=a.cpu and b.instant-a.instant>=.5):
        app = 100*(b.cpu-a.cpu)/(b.instant-a.instant)
        mode = f' ({b.renderer})' if b.renderer else ''
        render = None
        if (a.render_ns is not None and b.render_ns is not None and
                b.render_ns>=a.render_ns and b.renderer=='V3D'):
            render = (b.render_ns-a.render_ns)/(b.instant-a.instant)/1e6
        if compact:
            if mv:
                if render is not None and compute is not None:
                    csd=f'  ·  计算 {compute:.0f} / 绘制 {render:.0f} ms/s'
                else:
                    csd=f'  ·  V3D {compute:.1f} ms/s' if compute is not None else ''
                return f'视频 CPU {core:.1f}%  ·  OpenCode {app:.1f}%{csd}  ·  {mv}'
            if render is not None:
                if compute is not None:
                    small_gpu = f'  ·  计算 {compute:.1f} / 绘制 {render:.1f} ms/s'
                elif after.video.backend=='gpu':
                    small_gpu = f'  ·  计算 — / 绘制 {render:.1f} ms/s'
                else:
                    small_gpu = f'  ·  绘制 {render:.1f} ms/s'
            return (f'{elapsed:.1f}s 单核 CPU  ·  视频 {core:.1f}%  ·  '
                    f'OpenCode{mode} {app:.1f}%{small_gpu}')
        line += f'\nOpenCode{mode}   ·   CPU 单核 {app:.1f}%'
        if render is not None:
            line += f'   ·   V3D 绘制 {render:.2f} 毫秒/秒'
    if compact and mv:
        return f'视频 CPU 单核 {core:.1f}%{small_gpu}  ·  {mv}'
    return line
