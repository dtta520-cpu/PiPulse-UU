"""Small benchmark helpers. No desktop dependencies."""
from pathlib import Path
import os
import tempfile


def temperature():
    try:
        return round(int(Path('/sys/class/thermal/thermal_zone0/temp').read_text()) / 1000, 1)
    except (OSError, ValueError):
        return None


def check_temp():
    if (temperature() or 0) >= 78:
        raise RuntimeError('温度已达 78°C，本轮测试停止，保留上次报告。')


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as f:
        f.write(text)
        tmp = f.name
    os.replace(tmp, path)
