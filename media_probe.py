# -*- coding: utf-8 -*-
"""素材体检：VFR 探测 + 场景边界检测。纯本地（PyAV/cv2 已装），不联网。

VFR（可变帧率）是音画漂移的元凶：手机录屏常见。检测到就在日志里提醒，
并给出转成 CFR 的命令；工具本身输出已强制 CFR，所以源 VFR 不会污染成片。

场景检测：自适应算法（当前帧差异 vs 滚动均值），比固定阈值更能抗手持/平移误判；
min_scene_len 挡掉 <1.5 秒的碎片镜头。结果作为"候选切点"给 EDL 用，不直接下刀。
"""
from pathlib import Path

import av
import numpy as np

MIN_SCENE_SEC = 1.5      # 短于此的镜头不单独成段（防切出 <1.5s 碎片）
FRAME_SAMPLE = 0.1       # 每 0.1 秒取一帧做检测，够用且快
ADAPT_FACTOR = 3.0       # 帧差 > 滚动均值*3 判为镜头切换
ABS_MIN = 25.0           # 帧差绝对下限（抗噪）


def probe_fps(path):
    """返回 dict：{fps, avg, r, vfr, note}。vfr=True 表示可疑可变帧率。"""
    p = str(path)
    out = {"fps": 0.0, "avg": 0.0, "r": 0.0, "vfr": False, "note": ""}
    try:
        with av.open(p) as c:
            vs = next((s for s in c.streams if s.type == "video"), None)
            if not vs:
                out["note"] = "无视频流"
                return out
            r = float(vs.rate) if vs.rate else 0
            avg = float(vs.average_rate) if vs.average_rate else r
            out.update(r=r, avg=avg, fps=avg or r)
            # 帧率列表法：PyAV 的 base_rate/average_rate 不等，或 r<1，都算可疑
            if r and avg and abs(r - avg) / max(r, avg) > 0.02:
                out["vfr"] = True
            elif r and r < 1:
                out["vfr"] = True
            if out["vfr"]:
                out["note"] = (f"疑似可变帧率(VFR, r={r:.2f} avg={avg:.2f})。"
                               "成片输出已强制 CFR 不受影响；若原声漂移，"
                               '先转恒定帧率: ffmpeg -i 源 -fps_mode cfr -c:v libx264 -c:a aac 输出.mp4')
    except Exception as e:
        out["note"] = f"帧率探测失败: {str(e)[:50]}"
    return out


def check_sources(folder):
    """批量体检素材文件夹，返回可疑 VFR 的 [(文件名, note)]。"""
    d = Path(folder)
    ext = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}
    bad = []
    if not d.is_dir():
        return bad
    for p in sorted(d.iterdir()):
        if p.suffix.lower() in ext:
            info = probe_fps(p)
            if info["vfr"]:
                bad.append((p.name, info["note"]))
    return bad


def detect_scenes(path, min_scene_sec=MIN_SCENE_SEC, sample=FRAME_SAMPLE):
    """检测镜头边界，返回 [(start_sec, end_sec), ...] 场景区间。

    用抽帧 + 相邻帧平均像素差；差异超过滚动均值的 ADAPT_FACTOR 倍且过绝对下限
    判为切换。min_scene_sec 过滤短碎片。
    """
    import cv2
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = total / fps if fps else 0
    step = max(1, int(fps * sample))
    small = (160, 90)
    prev = None
    diffs = []   # (t, diff)
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0:
            g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            g = cv2.resize(g, small)
            if prev is not None:
                diffs.append((i / fps, float(np.abs(g.astype(np.int16) - prev.astype(np.int16)).mean())))
            prev = g
        i += 1
    cap.release()
    if not diffs:
        return [(0.0, dur)] if dur > 0 else []

    # 自适应阈值：滚动均值（只看过去，避免未来帧影响判定）
    cuts = []
    roll = diffs[0][1]
    for t, d in diffs:
        if d > max(ABS_MIN, roll * ADAPT_FACTOR):
            cuts.append(t)
            roll = d           # 切换后重置基线，避免连续切换漏检
        else:
            roll = roll * 0.9 + d * 0.1

    # 切点 -> 场景区间；过短段并入相邻，不直接丢（丢了会漏掉画面内容）
    raw = []
    starts = [0.0] + cuts
    ends = cuts + [dur]
    for s, e in zip(starts, ends):
        raw.append([round(s, 2), round(e, 2)])
    scenes = []
    for s, e in raw:
        if not scenes:
            scenes.append([s, e])
        elif e - s < min_scene_sec:
            # 当前段太短：并入前一段（延长终点），不丢弃
            scenes[-1][1] = e
        elif scenes[-1][1] - scenes[-1][0] < min_scene_sec:
            # 前一段太短：当前段起点退回前段起点，两段合并
            scenes[-1][0] = min(scenes[-1][0], s)
            scenes[-1][1] = e
        else:
            scenes.append([s, e])
    return [(round(s, 2), round(e, 2)) for s, e in scenes] or [(0.0, dur)]


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    for arg in sys.argv[1:]:
        p = Path(arg)
        if p.is_dir():
            print(f"=== 素材体检: {p} ===")
            bad = check_sources(p)
            print(f"可疑 VFR: {len(bad)} 个")
            for name, note in bad:
                print(f"  - {name}: {note}")
        elif p.is_file():
            print(f"=== {p.name} ===")
            print("帧率:", probe_fps(p))
            print("场景边界:", detect_scenes(p))
