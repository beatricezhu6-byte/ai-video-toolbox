# -*- coding: utf-8 -*-
"""公共环境引导：所有脚本 import 本模块即可自动配好 ffmpeg PATH。
解决换机后 Whisper 内部 subprocess 找不到 ffmpeg 的问题。
"""
import os
import sys
import glob
from pathlib import Path

ROOT = Path(__file__).parent


def ensure_ffmpeg_path():
    """把带 ffmpeg.exe 的目录加进 PATH（Whisper 内部要调它）。"""
    candidates = [
        ROOT / ".venv/Scripts",     # 项目虚拟环境
        ROOT,                        # 同目录（若放了 ffmpeg.exe）
    ]
    # 兼容旧版把 ffmpeg 放 imageio 包里的情况
    candidates += [Path(p).parent for p in
                   glob.glob(str(ROOT / ".venv/**/ffmpeg*.exe"))]
    current = os.environ.get("PATH", "")
    for d in candidates:
        d = Path(d)
        if (d / "ffmpeg.exe").exists() or (d / "ffmpeg_libass.exe").exists():
            ds = str(d.resolve())
            if ds not in current:
                os.environ["PATH"] = ds + os.pathsep + current
                current = os.environ["PATH"]
    return os.environ["PATH"]


ensure_ffmpeg_path()
