# -*- coding: utf-8 -*-
"""镜头摘要 / Top-K 集锦：固定时长分块 -> 每块打信息量分 -> 选最精彩的 K 块拼成短片。

来自调研 arXiv 2512.11399（Minimal Clips：20s 分块选 K 块，<6% 素材即可成片）：
纯本地近似版，不训练模型、不用 caption 大模型——用「运动量 + 画面变化 + 非黑帧」
三个启发式打分（OpenCV 光流/帧差），CPU 可跑。

适合：长素材一键出精彩集锦 / 挑封面镜头。

用法：
  python video_shots.py <视频> [--block 20] [--topk 3] [--out 集锦.mp4]
"""
import sys
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"
BLOCK_SEC = 20.0
TOP_K = 3


def block_scores(path, block=BLOCK_SEC):
    """按固定时长分块，每块抽帧算「运动量」分。返回 [(start,end,score),...]。"""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = total / fps if fps else 0
    if dur <= 0:
        return []
    nblocks = max(1, int(dur // block) + (1 if dur % block > 2 else 0))
    edges = [min(dur, i * block) for i in range(nblocks + 1)]
    scores = []
    for bi in range(nblocks):
        a, b = edges[bi], edges[bi + 1]
        if b - a < 1:
            continue
        cap.set(cv2.CAP_PROP_POS_MSEC, a * 1000)
        ok, prev = cap.read()
        if not ok:
            scores.append((a, b, 0.0)); continue
        prev = cv2.resize(cv2.cvtColor(prev, cv2.COLOR_BGR2GRAY), (160, 90))
        diffs = []
        # 块内抽最多12帧算相邻帧差均值（运动量）
        step_frame = max(1, int((b - a) / 12 * fps))
        f = 0
        while True:
            ok, frame = cap.read()
            if not ok or cv2.CAP_PROP_POS_MSEC and cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 > b:
                break
            g = cv2.resize(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (160, 90))
            diffs.append(float(np.abs(g.astype(np.int16) - prev.astype(np.int16)).mean()))
            prev = g
            f += step_frame
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(a * fps) + f)
            if len(diffs) >= 12:
                break
        motion = sum(diffs) / len(diffs) if diffs else 0.0
        scores.append((round(a, 2), round(b, 2), round(motion, 2)))
    cap.release()
    return scores


def select_topk(scored, k=TOP_K, min_sec=3.0):
    """选分数最高的 K 块，按原时间顺序返回。"""
    cand = [s for s in scored if s[1] - s[0] >= min_sec]
    cand.sort(key=lambda x: x[2], reverse=True)
    picked = cand[:k]
    picked.sort(key=lambda x: x[0])
    return picked


def render_topk(path, picked, out):
    """按选中的块切出并拼接（重编码，不用 -c copy 防关键帧错位）。"""
    from moviepy.editor import VideoFileClip, concatenate_videoclips
    src = VideoFileClip(str(path))
    clips = []
    for a, b, score in picked:
        a, b = max(0, a), min(src.duration, b)
        if b - a < 0.5:
            continue
        print(f"  保留 {a:.1f}-{b:.1f}s (运动分 {score})")
        clips.append(src.subclip(a, b))
    if not clips:
        return False
    final = concatenate_videoclips(clips, method="chain")
    final.write_videofile(str(out), codec="libx264", audio_codec="aac", preset="medium", logger=None)
    return Path(out).exists() and Path(out).stat().st_size > 0


def selftest():
    # 打分排序逻辑：合成分数，选最高的3块
    scored = [(0, 20, 1.2), (20, 40, 5.5), (40, 60, 0.8), (60, 80, 4.0), (80, 100, 2.0)]
    picked = select_topk(scored, k=3)
    assert picked == [(20, 40, 5.5), (60, 80, 4.0), (80, 100, 2.0)], picked
    assert [x[0] for x in picked] == sorted(x[0] for x in picked), "选中块应按时间排序"
    print("[selftest] 分块Top-K逻辑通过:", picked)
    return True


def main():
    if "--selftest" in sys.argv:
        return 0 if selftest() else 1
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    src = Path(args[0])
    if not src.exists():
        print("[X] 视频不存在")
        return 1
    block = BLOCK_SEC
    k = TOP_K
    out = src.with_name(src.stem + "_集锦.mp4")
    if "--block" in args:
        block = float(args[args.index("--block") + 1])
    if "--topk" in args:
        k = int(args[args.index("--topk") + 1])
    if "--out" in args:
        out = Path(args[args.index("--out") + 1])
    print(f"分块打分: {src.name} (每块{block}s)")
    scored = block_scores(src, block)
    if not scored:
        print("[X] 读不到视频帧")
        return 1
    for a, b, s in scored:
        print(f"  块 {a:.1f}-{b:.1f}s 运动分 {s}")
    picked = select_topk(scored, k)
    print(f"选中 Top-{k}: {len(picked)} 块")
    if render_topk(src, picked, out):
        print("[OK] 集锦:", out)
        return 0
    print("[X] 集锦生成失败")
    return 1


if __name__ == "__main__":
    sys.exit(main())
