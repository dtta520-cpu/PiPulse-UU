"""A private procfs fixture so no real service, sessions or GUI are required."""
import os
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pulse import uu_live as live


class UUInspection(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        root=Path(d.name)
        self.proc=root/'proc'
        self.host=self.proc/'31'
        self.thread=self.host/'task/50'
        self.thread.mkdir(parents=True)
        (self.thread/'children').write_text('')
        (self.host/'comm').write_text('uuremote-server\n')
        (self.host/'exe').symlink_to(live.HOST)
        (self.host/'cgroup').write_text('0::/user.slice/app.slice/'+live.UNIT+'\n')
        (self.host/'environ').write_bytes(b'DISPLAY=:10.0\0X=never-print\0')
        self.pidfile=root/'uuremote/host.pid'
        self.pidfile.parent.mkdir()
        self.pidfile.write_text('31')
        for target in [patch.object(live,'PROC',self.proc),
                       patch.dict(os.environ,{'XDG_CONFIG_HOME':str(root),'DISPLAY':':11.0'})]:
            target.start()
            self.addCleanup(target.stop)

    def gpu_host(self):
        (self.host/'environ').write_bytes(
            f'DISPLAY=:10\0PIPULSE_UU_MODE=gpu\0UU_FFMPEG_ROOT={live.ROOT}/uu\0'.encode())

    def child(self,pid,comm='ffmpeg',parent='31',pixel='yuv420p',video=True):
        directory=self.proc/str(pid)
        directory.mkdir()
        (directory/'comm').write_text(comm+'\n')
        (directory/'stat').write_text(f'{pid} ({comm}) R {parent} 0 0')
        if comm=='ffmpeg':
            cmd=['/usr/bin/ffmpeg']
        else:
            cmd=['/usr/bin/python3.13','-I',live.WRAPPER]
        (directory/'exe').symlink_to(cmd[0])
        cmd+=['-loglevel','error','-f','x11grab','-video_size','1024x768',
              '-framerate','59','-i',':10.0','-an','-c:v','libx264','-pix_fmt',pixel,
              '-f','h264','pipe:1'] if video else ['-f','alsa','-i','default','-vn','-f','s16le','pipe:1']
        (directory/'cmdline').write_bytes(('\0'.join(cmd)+'\0').encode())
        with (self.thread/'children').open('a') as out:
            out.write(f'{pid} ')
        return directory

    def test_wait_and_staged_change(self):
        state=live.snapshot()
        self.assertEqual((state.pid,state.display,state.here,state.mode),(31,':10',':11','stock'))
        self.assertIn('不同桌面',state.relation)
        self.assertIn('未检测到',state.summary)
        msg=live.describe(dict(version='1',mode='gpu'),state)
        self.assertIn('下次启动   GPU 辅助',msg)
        self.assertIn('本次启动   UU 原版',msg)
        self.assertNotIn('never-print',msg)

    def test_stock_only_direct_x11_video(self):
        self.child(33,parent='7')
        self.child(34,video=False)
        self.child(35)
        with patch.dict(os.environ,{'DISPLAY':':10'}):
            state=live.snapshot()
        self.assertEqual([v.pid for v in state.streams],[35])
        self.assertIn('同一桌面',state.relation)
        self.assertEqual(state.summary,'UU 原版 · libx264')
        self.assertIn('目标 59',state.streams[0].details())

    def test_fallback_and_parallel_views(self):
        self.gpu_host()
        self.child(37,pixel='yuv444p')
        self.child(36,'PiPulse-UU-V3D')
        state=live.snapshot()
        self.assertEqual([v.backend for v in state.streams],['gpu','ffmpeg'])
        self.assertIn('V3D',state.summary)
        self.assertIn('系统 FFmpeg',state.summary)
        self.assertIn('4:4:4',state.streams[1].details())
        self.assertEqual(live.describe(dict(version='1',mode='gpu'),state).count('当前视频'),2)

    def test_mode_tracks_actual_backend(self):
        self.gpu_host()
        d=self.child(38,'python3')
        self.assertIn('等待',live.snapshot().summary)
        (d/'comm').write_text('PiPulse-UU-V3D')
        self.assertIn('V3D',live.snapshot().summary)
        self.assertNotIn('v2',live.snapshot().summary)
        (d/'comm').write_text('PiPulse-UU-V3D2')
        self.assertEqual(live.snapshot().summary,'GPU 辅助 · V3D + x264 · v2')
        (d/'comm').write_text('PiPulse-UU-MV3')
        self.assertTrue(live.snapshot().streams[0].motion)
        self.assertEqual(live.snapshot().summary,'GPU 辅助 · V3D + x264 · v3')
        (d/'comm').write_text('PiPulse-UU-NEON')
        self.assertIn('NEON',live.snapshot().summary)
        (d/'comm').unlink()
        self.assertFalse(live.snapshot().streams)

    def test_hevc_and_saved_preference_can_differ(self):
        self.gpu_host()
        d=self.child(39,'PiPulse-HEVC-G')
        self.assertFalse(live.snapshot().streams)
        cmd=d/'cmdline'
        cmd.write_bytes(cmd.read_bytes().replace(b'libx264',b'libx265').replace(b'h264',b'hevc'))
        state=live.snapshot()
        self.assertIn('V3D + x265',state.summary)
        self.assertFalse(state.streams[0].v2)
        self.assertEqual(state.streams[0].format,'H.265')
        msg=live.describe(dict(mode='gpu',version='1',codec='h264'),state)
        self.assertIn('重连偏好   H.264',msg)
        self.assertIn('H.265',msg)
        (d/'comm').write_text('PiPulse-HEVC-M')
        self.assertTrue(live.snapshot().streams[0].motion)
        self.assertEqual(live.snapshot().summary,'GPU 辅助 · V3D + x265 · v3')
        (d/'comm').write_text('PiPulse-HEVC-C')
        self.assertIn('NEON + x265',live.snapshot().summary)

    def test_motion_counter_integrity_and_delta(self):
        f=os.memfd_create('pipulse-motion-v3',os.MFD_CLOEXEC)
        self.addCleanup(os.close,f)
        process=Path('/proc/self')
        os.write(f,struct.pack('=7Q',10,100,99,84,51,30,10))
        before=live.motion_counts(process)
        self.assertEqual(before,(10,100,99,84,51,30))
        os.pwrite(f,struct.pack('=7Q',20,200,195,169,112,51,19),0)
        self.assertIsNone(live.motion_counts(process))
        os.pwrite(f,struct.pack('=Q',20),48)
        after=live.motion_counts(process)
        self.assertIn('85.0%',live.motion_line(before,after))
        self.assertIn('61.0%',live.motion_line(before,after))
        self.assertIn('85%',live.motion_line(before,after,compact=True))
        self.assertIn('没有',live.motion_line(before,before))
        self.assertEqual(live.motion_line(after,before),'')

    def test_stale_pid_and_wrong_service(self):
        self.pidfile.write_text('9999')
        self.assertEqual(live.snapshot().pid,31)
        (self.host/'cgroup').write_text('0::/user.slice/another.service\n')
        self.assertEqual(live.snapshot().pid,0)
        self.pidfile.write_text('31')
        self.assertEqual(live.snapshot().pid,0)
        (self.host/'exe').unlink()
        (self.host/'exe').symlink_to('/usr/bin/true')
        (self.host/'cgroup').write_text('0::/'+live.UNIT+'\n')
        self.assertFalse(live.snapshot().pid)

    def test_usage_counts_only_original_video(self):
        self.gpu_host()
        self.assertIsNone(live.usage(live.snapshot()))
        proc=self.child(42,'PiPulse-UU-V3D2')
        (proc/'fd').mkdir()
        (proc/'fdinfo').mkdir()
        for number in ('8','12'):
            (proc/'fd'/number).symlink_to('/dev/dri/renderD128')

        def read(t,cpu,gpu,started=999):
            fields=['S','31']+['0']*18
            fields[11]=str(cpu)
            fields[19]=str(started)
            (proc/'stat').write_text('42 (PiPulse-UU-V3D2) '+' '.join(fields))
            for number in ('8','12'):
                info=f'drm-client-id:\t20\ndrm-engine-csd:\t{gpu} ns\n'
                (proc/'fdinfo'/number).write_text(info)
            with patch.object(live.time,'monotonic',return_value=t):
                return live.usage(live.snapshot())
        hz=os.sysconf('SC_CLK_TCK')
        start=read(1,hz,80000)
        end=read(6,2*hz,50080000)
        self.assertIn('20.0%',live.usage_line(start,end))
        self.assertIn('10.00 毫秒/秒',live.usage_line(start,end))
        self.assertIn('重新测量',live.usage_line(start,read(7,hz,30,1000)))
        self.assertIn('无 V3D 计数',live.usage_line(start,read(7,hz,30)))
        self.child(43,'PiPulse-UU-V3D2')
        self.assertIsNone(live.usage(live.snapshot()))

    def application(self,pid,display=':10',exe='/usr/bin/opencode'):
        child=self.proc/str(pid)
        (child/'task'/str(pid)).mkdir(parents=True)
        (child/'task'/str(pid)/'comm').write_text('llvmpipe-0\n')
        (child/'comm').write_text('opencode\n')
        (child/'exe').symlink_to(exe)
        (child/'environ').write_bytes(f'DISPLAY={display}\0X=private\0'.encode())
        (child/'cmdline').write_bytes(b'opencode\0opencode://private\0')
        self.ticks(child,1)
        return child

    def ticks(self,child,seconds,started=87):
        fields=['R','31']+['0']*18
        fields[11]=str(int(seconds*os.sysconf('SC_CLK_TCK')))
        fields[19]=str(started)
        (child/'stat').write_text(f'{child.name} (process) '+' '.join(fields))

    def test_usage_counts_only_matching_opencode(self):
        self.gpu_host()
        video=self.child(42,'PiPulse-UU-V3D2')
        self.ticks(video,2)
        self.application(51,':11')
        self.application(52,exe='/home/test/.opencode/bin/opencode')
        self.assertIsNone(live.opencode_usage(':10.0'))
        app=self.application(53,':10.0')
        with patch.object(live.time,'monotonic',return_value=1):
            start=live.usage(live.snapshot())
        self.assertEqual(start.app.renderer,'llvmpipe')
        self.ticks(app,12)
        self.ticks(video,4)
        with patch.object(live.time,'monotonic',return_value=6):
            end=live.usage(live.snapshot())
        line=live.usage_line(start,end)
        self.assertIn('40.0%',line)
        self.assertIn('OpenCode (llvmpipe)   ·   CPU 单核 220.0%',line)
        self.assertIn('无 V3D 计数',line)
        self.assertNotIn('private',line)
        self.assertNotIn('private',repr(start.app))
        self.assertNotIn('\n',live.usage_line(start,end,compact=True))
        self.application(54,':10')
        self.assertIsNone(live.opencode_usage(':10'))

    def test_opencode_restart_does_not_poison_video_measurement(self):
        video=self.child(42)
        self.ticks(video,2)
        app=self.application(53)
        (app/'task/53/comm').write_text('opencode')
        self.assertEqual(live.opencode_usage(':10').renderer,'')
        (app/'cmdline').write_bytes(b'opencode\0--renderer=cpu\0')
        with patch.object(live.time,'monotonic',return_value=1):
            start=live.usage(live.snapshot())
        self.assertEqual(start.app.renderer,'原生 2D')
        self.ticks(app,12,started=88)
        self.ticks(video,4)
        with patch.object(live.time,'monotonic',return_value=6):
            end=live.usage(live.snapshot())
        line=live.usage_line(start,end)
        self.assertIn('40.0%',line)
        self.assertNotIn('OpenCode',line)

    def test_opencode_v3d_render_and_video_compute_are_separate(self):
        self.gpu_host()
        video=self.child(42,'PiPulse-UU-V3D2')
        app=self.application(53)
        (app/'task/53/comm').write_text('opencode')
        for child in (video,app):
            (child/'fd').mkdir()
            (child/'fdinfo').mkdir()
            for number in ('8','12'):
                (child/'fd'/number).symlink_to('/dev/dri/renderD128')

        def counters(child,compute,render,driver='v3d'):
            data=(f'drm-driver:\t{driver}\ndrm-client-id:\t{child.name}\n'
                  f'drm-engine-render: \t{render} ns\ndrm-engine-csd: \t{compute} ns\n')
            for number in ('8','12'):
                (child/'fdinfo'/number).write_text(data)

        counters(app,0,500,'other')
        self.assertIsNone(live.opencode_usage(':10').render_ns)
        counters(app,2000,0)
        self.assertEqual(live.opencode_usage(':10').renderer,'')
        self.ticks(video,1)
        counters(video,800,0)
        counters(app,2000,1000)
        with patch.object(live.time,'monotonic',return_value=1):
            start=live.usage(live.snapshot())
        self.ticks(video,3)
        self.ticks(app,3)
        counters(video,175000800,300000)
        counters(app,300000,2750001000)
        with patch.object(live.time,'monotonic',return_value=6):
            end=live.usage(live.snapshot())
        self.assertEqual(end.app.renderer,'V3D')
        self.assertIn('OpenCode (V3D)',live.usage_line(start,end))
        self.assertIn('V3D 绘制 550.00 毫秒/秒',live.usage_line(start,end))
        self.assertIn('V3D 计算 35.00 毫秒/秒',live.usage_line(start,end))
        self.assertIn('计算 35.0 / 绘制 550.0 ms/s',live.usage_line(start,end,compact=True))
        counters(app,0,1)
        restarted=live.usage(live.snapshot())
        self.assertNotIn('V3D 绘制',live.usage_line(end,restarted))
