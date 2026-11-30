# -*- coding: utf-8 -*-
"""客户 logo 叠加：把客户自己的 logo 图片贴到成片角落（纯本地 ffmpeg）。

logo 路径/位置/大小从 settings.json 的 brand 段读（工作台「品牌设置」填）。
不走这个模块时成片完全不变（品牌化默认关闭）。

用法:
  python brand_logo.py <视频> [输出.mp4] [--preview]
不传输出则原地覆盖：先写临时文件再替换，避免中途失败毁原片。
"""
import sys
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"


def brand_cfg():
    import config_store
    b = config_store.load().get("brand", {})
    return b


def ffmpeg_bin():
    if FF.exists():
        return str(FF)
    return "ffmpeg"


def probe_size(path, ff):
    r = subprocess.run([ff, "-i", str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, errors="ignore")
    m = re.search(r"(\d{3,4})x(\d{3,4})", r.stdout)
    if m:
        return int(m.group(1)), int(m.group(2))
    return 1080, 1920


def logo_filter(logo, vw, vh, pos, size_ratio):
    """按位置生成 overlay 滤镜。logo 宽度 = 画面宽 * size_ratio，等比缩放。"""
    # 先探测 logo 宽高比
    ff = ffmpeg_bin()
    lw, lh = probe_size(logo, ff)
    tw = max(32, int(vw * size_ratio))
    th = max(32, int(tw * lh / lw))
    margin = int(vw * 0.03)
    pos_map = {
        "topright":   (f"W-w-{margin}", f"{margin}"),
        "topleft":    (f"{margin}", f"{margin}"),
        "bottomright":(f"W-w-{margin}", f"H-h-{margin}"),
        "bottomleft": (f"{margin}", f"H-h-{margin}"),
    }
    x, y = pos_map.get(pos, pos_map["topright"])
    return f"[1:v]scale={tw}:{th}[lg];[0:v][lg]overlay=x={x}:y={y}[vout]"


def run(video, out=None, preview=False):
    b = brand_cfg()
    logo_rel = b.get("logo", "")
    if not logo_rel:
        print("[跳过] 没设置 logo，成片不变")
        return None
    logo = Path(logo_rel)
    if not logo.is_absolute():
        logo = ROOT / logo
    if not logo.is_file():
        print(f"[跳过] logo 文件不存在: {logo}")
        return None
    src = Path(video)
    if not src.is_file():
        print(f"[ERR] 视频不存在: {src}")
        return None

    ff = ffmpeg_bin()
    vw, vh = probe_size(src, ff)
    filt = logo_filter(logo, vw, vh, b.get("logo_pos", "topright"),
                       float(b.get("logo_size", 0.16)))

    if preview:
        out = out or str(ROOT / "_tmp" / "brand_logo_preview.png")
        cmd = [ff, "-y", "-ss", "1", "-i", str(src), "-i", str(logo),
               "-filter_complex", filt, "-map", "[vout]", "-frames:v", "1",
               str(out), "-loglevel", "error"]
    else:
        final = Path(out) if out else src
        tmp = final.with_name(final.stem + "._brandtmp.mp4")
        cmd = [ff, "-y", "-i", str(src), "-i", str(logo),
               "-filter_complex", filt,
               "-map", "[vout]", "-map", "0:a?",   # 显式带出音频，否则 filter_complex 会丢音轨
               "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
               str(tmp), "-loglevel", "error"]
    target = Path(out) if preview else tmp
    target.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True, errors="ignore")
    if r.returncode != 0:
        print("[ERR]", r.stderr[-600:])
        return None
    if not preview:
        import shutil
        shutil.move(str(tmp), str(final))
        out = str(final)
    print("[OK]", out)
    return out


def main():
    args = sys.argv[1:]
    if len(args) < 1:
        print(__doc__)
        return 1
    video = args[0]
    out = args[1] if len(args) > 1 and not args[1].startswith("--") else None
    preview = "--preview" in args
    return 0 if run(video, out, preview) else 1


if __name__ == "__main__":
    sys.exit(main())
