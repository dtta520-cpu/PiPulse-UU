"""Release-specific tests. All generated paths live under a temporary checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from native.motion import prepare as codec_sources
from pulse import uu, uu_live

ROOT = uu.ROOT


class Checkout(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='pipulse-fixture-')
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name) / 'a-new-checkout'
        self.base = self.root / 'uu'
        self.config = self.root / 'config'
        self.entry = self.root / 'pulse/uu_video.py'
        (self.base / 'bin').mkdir(parents=True)
        self.entry.parent.mkdir()
        self.entry.write_text('')
        (self.base/'bin/ffmpeg').symlink_to('../../pulse/uu_video.py')
        (self.root/'uu-pi').write_text('')
        (self.root/'pipulse').write_text('')
        for obj in [patch.object(uu,'ROOT',self.root),
                    patch.dict(os.environ, XDG_CONFIG_HOME=str(self.config))]:
            obj.start()
            self.addCleanup(obj.stop)

    def test_relocatable_and_idempotent(self):
        self.entry.chmod(0o644)
        with patch.object(uu,'control') as service:
            uu.prepare()
            self.assertTrue(os.access(self.entry, os.X_OK))
            self.assertTrue(os.access(self.root/'uu-pi', os.X_OK))
            first=(self.base/'gpu.env').stat().st_ino
            uu.prepare()
            self.assertEqual(first,(self.base/'gpu.env').stat().st_ino)
            service.assert_not_called()
        for mode in ('gpu','cpu'):
            f=self.base/(mode+'.env')
            self.assertEqual(f.read_text(),f'UU_FFMPEG_ROOT={self.base}\nPIPULSE_UU_MODE={mode}\n')
            self.assertEqual(f.stat().st_mode & 0o077,0)
        self.assertFalse(self.config.exists())

    def test_non_project_env_preserved(self):
        dest=self.base/'cpu.env'
        dest.write_text('user-customized')
        with self.assertRaises(ValueError):
            uu.prepare()
        self.assertEqual(dest.read_text(),'user-customized')
        self.assertFalse((self.base/'gpu.env').exists())

    def test_no_environment_symlinks(self):
        dest=self.base/'gpu.env'
        dest.symlink_to(self.root/'unrelated')
        with self.assertRaises(ValueError):
            uu.prepare()
        self.assertTrue(dest.is_symlink())
        self.assertFalse((self.root/'unrelated').exists())

    def test_invalid_environment_path(self):
        for path in ('/tmp/a b', '/tmp/dir\nX=value', '/tmp/%i', '/tmp/$HOME','/tmp/用户'):
            with patch.object(uu,'ROOT',Path(path)), self.assertRaises(ValueError):
                uu.environment('gpu')

    def test_other_installation_is_read_only(self):
        d=uu.destination()
        d.parent.mkdir(parents=True)
        contents=uu.IDENTIFIER+'[Service]\nEnvironmentFile=-/opt/other/uu/gpu.env\n'
        d.write_text(contents)
        self.assertEqual(uu.display_mode(),'custom')
        info=dict(version='test',mode=uu.display_mode())
        self.assertIn('自定义',uu_live.describe(info,uu_live.Live('host','')))
        with patch.object(uu,'control') as service, self.assertRaises(ValueError):
            uu.configure('stock',restart=True)
        service.assert_not_called()
        self.assertEqual(d.read_text(),contents)

    def test_activation_needs_host(self):
        with patch.object(uu, 'HOST', self.root/'missing-host'), patch.object(uu,'control') as service:
            with self.assertRaisesRegex(RuntimeError,'FFmpeg'):
                uu.configure('gpu')
        service.assert_not_called()
        self.assertFalse(uu.destination().exists())


class Distribution(unittest.TestCase):
    def test_bundled_source_integrity(self):
        for name,_,digest in codec_sources.ARCHIVES.values():
            f=codec_sources.HERE/'vendor'/name
            self.assertEqual(hashlib.sha256(f.read_bytes()).hexdigest(), digest)

    def test_patch_is_idempotent_and_guards_local_edits(self):
        with tempfile.TemporaryDirectory(prefix='pipulse-src-') as tmp:
            root = Path(tmp)
            codec_sources.prepare(root)
            target=root/'x264/encoder/analyse.c'
            edited=target.read_bytes()
            self.assertIn(b'Begin PiPulse private extension',edited)
            codec_sources.prepare(root)
            self.assertEqual(target.read_bytes(),edited)
            target.write_bytes(b'/* custom */\n'+edited)
            with self.assertRaises(ValueError):
                codec_sources.prepare(root)
            self.assertTrue(target.read_bytes().startswith(b'/* custom */'))

    @unittest.skipUnless(os.access('/usr/bin/ffmpeg',os.X_OK),'requires FFmpeg')
    def test_non_video_requests_reach_real_ffmpeg(self):
        env={'HOME': '/nonexistent','PATH':'/usr/bin:/bin','PIPULSE_UU_MODE':'gpu'}
        def version(exe):
            return subprocess.check_output([str(exe),'-version'],env=env,timeout=10)
        self.assertEqual(version(ROOT/'uu/bin/ffmpeg'),version('/usr/bin/ffmpeg'))

    def test_synthetic_benchmark_shape(self):
        data=json.loads((ROOT/'docs/benchmarks/uu-motion.json').read_bytes())
        self.assertEqual(data['rounds'],3)
        for rows in data['measurements'].values():
            for key in ('v2_264','v2_265','v3_264','v3_265'):
                self.assertEqual(len(rows[key]['samples']),3)
                self.assertGreater(rows[key]['cpu_ms'],0)
