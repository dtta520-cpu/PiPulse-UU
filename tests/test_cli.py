"""Check the public UU plug-in commands without access to a user session."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from pulse import __version__
from pulse.uu import ROOT


class Cli(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="uu-pi-cli-")
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.tree = self.home / "PiPulse-UU"
        (self.tree / "uu/bin").mkdir(parents=True)
        for name in ("uu-pi", "pipulse"):
            shutil.copy2(ROOT / name, self.tree / name)
        shutil.copytree(ROOT / "pulse", self.tree / "pulse",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (self.tree / "uu/bin/ffmpeg").symlink_to("../../pulse/uu_video.py")

    def invoke(self, *args, name="uu-pi", code=0):
        env = {"PATH": "/usr/bin:/bin", "HOME": str(self.home),
               "XDG_CONFIG_HOME": str(self.home / "config")}
        result = subprocess.run([self.tree / name, *args], env=env, cwd=self.home,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertFalse((self.home / "config").exists())
        return result.stdout + result.stderr

    def test_brand_help_and_read_only_default(self):
        self.assertIn("PiPulse-UU " + __version__, self.invoke("--version"))
        self.assertIn("PiPulse", self.invoke())
        self.assertIn("./uu-pi stock", self.invoke("--help"))
        self.assertIn("PiPulse-UU", self.invoke("uu", "--help", name="pipulse"))
        self.assertFalse((self.tree / "uu/gpu.env").exists())

    def test_prepare_is_local_and_relocatable(self):
        self.assertIn("prepare", self.invoke("check", code=1))
        self.invoke("prepare")
        env = self.tree / "uu/gpu.env"
        self.assertEqual(env.read_text(),
                         f"UU_FFMPEG_ROOT={self.tree}/uu\nPIPULSE_UU_MODE=gpu\n")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        inode = env.stat().st_ino
        self.invoke("uu", "prepare", name="pipulse")
        self.assertEqual(env.stat().st_ino, inode)
        self.assertIn("pi5-arm64", self.invoke("check", code=1))

    def test_invalid_restart_arguments_do_not_write(self):
        for args in [("prepare", "--restart"), ("h264", "--restart"),
                     ("gpu", "--res"), ("v3", "--restart")]:
            self.invoke(*args, code=2)
        self.assertFalse((self.tree / "uu/gpu.env").exists())

    def test_refuse_broken_symlink_on_extract(self):
        script = self.tree / "uu/bin/ffmpeg"
        script.unlink()
        script.write_text("../../pulse/uu_video.py")
        self.assertIn("符号链接", self.invoke("prepare", code=1))
        self.assertFalse((self.tree / "uu/gpu.env").exists())
