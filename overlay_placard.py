# -*- coding: utf-8 -*-
"""把合成的聚合收款码立牌叠加到收银台实拍画面上（纯本地 ffmpeg）。

用法:
  python overlay_placard.py <视频> [输出.mp4] [--x=0.58] [--y=0.24] [--h=0.62]
                            [--start=0] [--end=999] [--preview]

坐标 x/y/h 为相对比例(0~1)，自动适配任意分辨率：
  x,y = 码牌左上角相对位置；h = 码牌高度占画面高度的比例。
--preview 只输出一张 PNG 预览帧。
"""
import sys
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
FF_WIN = r"C:\sadtalker_work\ffmpeg-9.0.1-essentials_build\bin\ffmpeg.exe"
FF_BASH = "/c/sadtalker_work/ffmpeg-9.0.1-essentials_build/bin/ffmpeg.exe"
PLACARD = HERE / "_tmp" / "code_placard.png"


def ffmpeg_bin():
    return FF_WIN if Path(FF_WIN).exists() else (FF_BASH if Path(FF_BASH).exists() else "ffmpeg")


def main():
    args = sys.argv[1:]
    cfg = dict(video=None, out=None, x=0.58, y=0.24, h=0.62,
               start=0.0, end=999.0, preview=False)
    pos = []
    for a in args:
        if a == "--preview":
            cfg["preview"] = True
        elif a.startswith("--") and "=" in a:
            k, v = a[2:].split("=", 1)
            cfg[k] = v
        else:
            pos.append(a)
    if pos:
        cfg["video"] = pos[0]
    if len(pos) > 1:
        cfg["out"] = pos[1]

    video = cfg["video"]
    if not video or not Path(video).exists():
        print("[ERR] 找不到视频:", video)
        sys.exit(1)
    if not PLACARD.exists():
        print("[ERR] 找不到码牌图，请先运行 make_code_placard.py")
        sys.exit(1)

    ff = ffmpeg_bin()
    src = Path(video)
    x, y, h = float(cfg["x"]), float(cfg["y"]), float(cfg["h"])
    start, end = float(cfg["start"]), float(cfg["end"])

    # 读主视频高度，按比例算码牌缩放尺寸（跨输入没法用表达式，只能先探测）
    probe = subprocess.run([ff, "-i", str(src)],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="ignore")
    vh = 1080
    m = re.search(r"(\d{3,4})x(\d{3,4})", probe.stdout)
    if m:
        vh = int(m.group(2))
    target_h = int(vh * h)
    target_w = int(target_h * 900 / 1520)

    filt = (f"[1:v]scale={target_w}:{target_h}[pl];"
            f"[0:v][pl]overlay=x={x}*(W-w):y={y}*(H-h)")

    if cfg["preview"]:
        out = cfg["out"] or str(HERE / "_tmp" / "placard_preview.png")
        ss = start if start < 900 else 1.0
        cmd = [ff, "-y", "-ss", str(ss), "-i", str(src), "-i", str(PLACARD),
               "-filter_complex", filt, "-frames:v", "1",
               str(out), "-loglevel", "error"]
    else:
        out = cfg["out"] or str(HERE / "projects" / (src.stem + "_码牌叠加.mp4"))
        en = f"between(t,{start},{end})" if end < 900 else "1"
        filt2 = filt.replace("overlay=", f"overlay=enable='{en}':")
        cmd = [ff, "-y", "-i", str(src), "-i", str(PLACARD),
               "-filter_complex", filt2,
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
               str(out), "-loglevel", "error"]

    Path(out).parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, errors="ignore")
    if r.returncode != 0:
        print("[ERR]", r.stderr[-600:])
        sys.exit(1)
    print("[OK]", out)


if __name__ == "__main__":
    main()
