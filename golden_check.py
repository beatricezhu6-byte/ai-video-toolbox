# -*- coding: utf-8 -*-
"""黄金样本验收：把人工剪的标准片和工具成片逐项对比，出可读报告。
纯本地，不联网。用法:
  python golden_check.py <标准片> <待验片> [采样点数=10]

对比三项：
  1. 时长差（超过 5% 或 2 秒判异常）
  2. 规格（编码/分辨率/帧率是否一致）
  3. 画面（等间隔抽 N 帧，算平均像素差；差异大的时间点列出来）
"""
import sys
import io
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"

_NOWIN = subprocess.CREATE_NO_WINDOW if (hasattr(subprocess, "CREATE_NO_WINDOW") and __import__("os").name == "nt") else 0


def probe(path):
    """读视频参数：时长/编码/分辨率/帧率。"""
    r = subprocess.run([str(FF), "-i", str(path)], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                       errors="replace", creationflags=_NOWIN)
    info = r.stdout
    dur = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", info)
    secs = (int(dur.group(1)) * 3600 + int(dur.group(2)) * 60 + float(dur.group(3))) if dur else 0.0
    vm = re.search(r"Stream #.*Video:\s*(\w+)", info)
    rm = re.search(r"Stream #.*Video:.*?(\d{2,5})x(\d{2,5})", info)
    fm = re.search(r"(\d+(?:\.\d+)?)\s*fps", info)
    return {
        "secs": round(secs, 2),
        "codec": vm.group(1).lower() if vm else "?",
        "res": f"{rm.group(1)}x{rm.group(2)}" if rm else "?",
        "fps": round(float(fm.group(1)), 2) if fm else 0.0,
    }


def frame_at(path, t, size=(160, 90)):
    """在 t 秒抽一帧，缩到 size，返回 RGB 像素数组；失败返回 None。"""
    try:
        from PIL import Image
        import numpy as np
        cmd = [str(FF), "-y", "-ss", f"{t:.3f}", "-i", str(path),
               "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}",
               "-f", "image2pipe", "-vcodec", "png", "pipe:1"]
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           creationflags=_NOWIN, timeout=30)
        if not r.stdout:
            return None
        img = Image.open(io.BytesIO(r.stdout)).convert("RGB")
        return np.asarray(img, dtype=np.int16)
    except Exception:
        return None


def compare(golden, test, points=10):
    """返回 (是否通过, 报告文本)。"""
    g, t = Path(golden), Path(test)
    if not g.exists() or not t.exists():
        return False, f"文件不存在：标准={g.exists()} 待验={t.exists()}"
    ga, ta = probe(g), probe(t)
    lines = ["【黄金样本验收报告】", f"标准: {g.name}", f"待验: {t.name}", ""]

    # 1. 时长
    diff = abs(ga["secs"] - ta["secs"])
    limit = max(2.0, ga["secs"] * 0.05)
    dur_ok = diff <= limit
    lines.append(f"[时长] 标准 {ga['secs']}s / 待验 {ta['secs']}s / 差 {diff:.2f}s (容差 {limit:.1f}s) → {'OK' if dur_ok else '差异大'}")

    # 2. 规格
    spec_bad = []
    if ga["codec"] != ta["codec"]:
        spec_bad.append(f"编码 {ga['codec']}→{ta['codec']}")
    if ga["res"] != ta["res"]:
        spec_bad.append(f"分辨率 {ga['res']}→{ta['res']}")
    if ga["fps"] and ta["fps"] and abs(ga["fps"] - ta["fps"]) > 0.5:
        spec_bad.append(f"帧率 {ga['fps']}→{ta['fps']}")
    lines.append(f"[规格] {ga['codec']} {ga['res']} {ga['fps']}fps → {'OK' if not spec_bad else '; '.join(spec_bad)}")

    # 3. 画面（按标准片时长等间隔取点，两片同一时间点对抽）
    import numpy as np
    bad_frames = []
    sims = []
    span = ga["secs"] if ga["secs"] > 1 else 1
    for i in range(points):
        at = span * (i + 0.5) / points
        a = frame_at(g, at)
        b = frame_at(t, at)
        if a is None or b is None:
            bad_frames.append(f"{at:.1f}s(取帧失败)")
            continue
        if a.shape != b.shape:
            bad_frames.append(f"{at:.1f}s(尺寸不符)")
            continue
        mae = float(np.abs(a - b).mean())
        sim = max(0.0, 100 - mae * 2)
        sims.append(sim)
        if mae > 40:            # 0-255 尺度，平均差>40 算画面明显不同
            bad_frames.append(f"{at:.1f}s(差{mae:.0f})")
    avg = sum(sims) / len(sims) if sims else 0
    frame_ok = len(bad_frames) <= max(1, points // 5)   # 允许 1/5 采样点不同（如片头转场）
    lines.append(f"[画面] 抽 {points} 点，平均相似度 {avg:.1f}% → {'OK' if frame_ok else '差异大'}")
    if bad_frames:
        lines.append(f"        差异时间点: {', '.join(bad_frames)}")

    ok = dur_ok and not spec_bad and frame_ok
    lines.append("")
    lines.append(f"结论: {'通过' if ok else '需人工核对（画面不同不一定是错：换素材/改文案都会导致差异）'}")
    return ok, "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    pts = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    ok, report = compare(sys.argv[1], sys.argv[2], pts)
    print(report)
    sys.exit(0 if ok else 2)
