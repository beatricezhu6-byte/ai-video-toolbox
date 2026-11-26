# -*- coding: utf-8 -*-
"""环境自检：双击运行或 python check_env.py，逐项检查缺什么、给出解决办法。"""
import os
import sys
import shutil
import subprocess
from pathlib import Path

import env_boot  # 先配好 PATH

ROOT = Path(__file__).parent
ok, fail = "OK  ", "FAIL"


def line(status, name, detail=""):
    print(f"[{status}] {name}" + (f"  - {detail}" if detail else ""))


def main():
    print("=" * 56)
    print(" AI 视频工具箱 - 环境自检")
    print("=" * 56)

    # 1. Python 版本
    v = sys.version_info
    if (v.major, v.minor) == (3, 11):
        line(ok, "Python 3.11", sys.version.split()[0])
    else:
        line(fail, "Python 版本", f"当前 {v.major}.{v.minor}，需要 3.11")

    # 2. 是否在 venv 里
    in_venv = sys.prefix != sys.base_prefix
    line(ok if in_venv else fail, "虚拟环境 venv",
         sys.prefix if in_venv else "当前不是 venv，请用 .venv\\Scripts\\python.exe 运行")

    # 3. 核心依赖
    pkgs = {
        "moviepy": "1.0.3", "edge-tts": None, "openai-whisper": None,
        "opencv-python-headless": "4.10.0.84", "numpy": "1.26.4",
        "Pillow": None, "pyttsx3": None, "Send2Trash": None, "torch": None,
        # 实际用到但以前没查，导致自检全绿、功能一点就废
        "melotts": None, "jieba": None, "transformers": None,
        "auto-editor": None, "autocut-sub": None,
    }
    import importlib.metadata as md
    for p, want in pkgs.items():
        try:
            got = md.version(p)
            if want and got != want:
                line(fail, p, f"装了 {got}，要求 {want}")
            else:
                line(ok, p, got)
        except Exception:
            line(fail, p, "未安装 -> pip install -r requirements.txt")

    # 4. ffmpeg（普通 + libass）
    ff_plain = shutil.which("ffmpeg")
    line(ok if ff_plain else fail, "ffmpeg(PATH)", ff_plain or "未找到 -> 运行 fetch_ffmpeg.bat")
    libass = ROOT / "ffmpeg_libass.exe"
    if libass.exists():
        line(ok, "ffmpeg_libass.exe", f"{libass.stat().st_size/1e6:.0f}MB")
        try:
            r = subprocess.run([str(libass), "-filters"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, timeout=20)
            has_ass = " ass " in r.stdout
            line(ok if has_ass else fail, "libass 字幕滤镜",
                 "可用" if has_ass else "缺失 -> 重新运行 fetch_ffmpeg.bat")
        except Exception as e:
            line(fail, "libass 检查", str(e)[:50])
    else:
        line(fail, "ffmpeg_libass.exe", "未找到 -> 运行 fetch_ffmpeg.bat")

    # 5. 中文字体
    fonts = ["msyhbd.ttc", "simhei.ttf", "simkai.ttf", "simsunb.ttf"]
    missing = [f for f in fonts if not (Path("C:/Windows/Fonts") / f).exists()]
    line(ok if not missing else fail, "中文字体",
         "齐全" if not missing else f"缺 {','.join(missing)}")

    # 6. 工作台端口
    import socket
    s = socket.socket()
    s.settimeout(0.5)
    busy = s.connect_ex(("127.0.0.1", 8765)) == 0
    s.close()
    # 端口被占用要报 FAIL：可能是别的程序占了，工作台起不来；以前两侧都判 OK 永不报警。
    if busy:
        # 确认占用者是不是工作台自己
        is_wb = False
        try:
            import urllib.request
            r = urllib.request.urlopen("http://127.0.0.1:8765/api/status", timeout=2)
            is_wb = r.status == 200
        except Exception:
            pass
        line(ok if is_wb else fail, "工作台端口 8765",
             "已占用(工作台运行中)" if is_wb else "被其它程序占用，工作台无法启动")
    else:
        line(ok, "工作台端口 8765", "空闲(可启动)")

    print("=" * 56)
    print("说明：FAIL 项按右侧提示处理；装完依赖后重新自检。")
    print("一键安装：双击 一键安装.bat")


if __name__ == "__main__":
    main()
