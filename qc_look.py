# -*- coding: utf-8 -*-
"""观感体检：判断成片「好不好看」，客户说不行时能指出差在哪、在几秒。

和 qc_check.py 的区别：
  qc_check 查技术规格（能不能播）——编码/响度/黑场/字幕
  qc_look  查观感质量（好不好看）——画面重复、节奏拖沓、运镜晃、曝光

全部本地 OpenCV 算，不联网、不训练模型、不依赖大模型。输出可解释的分项分数
+ 具体时间点定位，客户能看懂「差在哪」，不是一句笼统的「质量差」。

五项指标（0-100 分，加权总分）：
  1. 画面重复 repeat   : 全片感知哈希，时间相隔远却高度相似的画面占比 -> 翻来覆去那几个镜头
  2. 镜头节奏 rhythm   : 帧差突变检测切点，统计镜头时长 -> 太长拖沓 / 太碎
  3. 运镜平稳 motion   : 相邻帧差均值 -> 太低像幻灯片 / 太高晃得头晕
  4. 曝光稳定 exposure : 帧亮度均值与波动 -> 过暗过曝 / 忽明忽暗
  5. 画面丰富 detail   : 帧边缘密度均值 -> 画面空、糊、没内容

用法：
  python qc_look.py <视频> [--json 输出.json] [--raw]   # --raw 只打印原始指标，用于定阈值
"""
import sys
import json
from pathlib import Path

SAMPLE_SEC = 0.2          # 每 0.2s 抽一帧
SMALL = (160, 90)         # 分析用缩放尺寸


def _dhash(gray):
    """差异哈希：缩到 9x8，逐行比较相邻像素，得 64bit 指纹。"""
    import cv2
    g = cv2.resize(gray, (9, 8))
    return (g[:, 1:] > g[:, :-1]).flatten()


def _edges(gray):
    import cv2
    return cv2.Canny(gray, 100, 200)


def analyze(path, sample=SAMPLE_SEC):
    """抽帧算原始指标，返回 dict。"""
    import cv2
    import numpy as np
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = total / fps if fps else 0.0
    if dur <= 0:
        cap.release()
        return None

    step = max(1, int(round(fps * sample)))
    hashes, motions, brights, details, times = [], [], [], [], []
    prev_small = None
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, SMALL)
            t = idx / fps
            times.append(t)
            hashes.append(_dhash(gray))
            brights.append(float(small.mean()))
            details.append(float(_edges(small).mean() / 255.0))
            if prev_small is not None:
                motions.append(float(np.abs(small.astype(np.int16) - prev_small.astype(np.int16)).mean()))
            prev_small = small
        idx += 1
    cap.release()
    if len(times) < 3:
        return None

    H = np.array(hashes, dtype=bool)
    n = len(H)
    # 画面重复：时间相隔 >=2s 的两帧，汉明距离 <=5(约8%) 视为近似重复。
    # 用 numpy 批量算两两汉明距离，替代 Python O(n²) 双重循环——长片(几百帧)时后者耗时陡增。
    times_a = np.array(times)
    time_ok = (times_a[None, :] - times_a[:, None] >= 2.0)   # j 比 i 晚 2s 以上
    iu = np.triu_indices(n, 1)                              # 只看上三角，避免重复对
    valid = time_ok[iu]
    ii, jj = iu[0][valid], iu[1][valid]
    checked = len(ii)
    if checked:
        dvec = np.count_nonzero(H[ii] != H[jj], axis=1)
        dup_mask = dvec <= 5
        dup_pairs = int(dup_mask.sum())
        spots_i, spots_j = ii[dup_mask], jj[dup_mask]
        dup_time_spots = [(round(float(times[k]), 1), round(float(times[m]), 1))
                          for k, m in zip(spots_i[:8], spots_j[:8])]
    else:
        dup_pairs = 0
        dup_time_spots = []
    dup_ratio = dup_pairs / checked if checked else 0.0

    # 镜头节奏：运动量突变(>均值*2.2 且 >6)视为切点
    M = np.array(motions)
    m_mean = float(M.mean()) if len(M) else 0.0
    cut_flags = (M > max(6.0, m_mean * 2.2)) if len(M) else np.array([], dtype=bool)
    cuts = [times[i + 1] for i, f in enumerate(cut_flags) if f]  # motions[i] 对应 times[i+1]
    boundaries = [0.0] + cuts + [dur]
    shot_lens = [boundaries[k + 1] - boundaries[k] for k in range(len(boundaries) - 1)]
    shot_lens = [s for s in shot_lens if s > 0.3]
    avg_shot = sum(shot_lens) / len(shot_lens) if shot_lens else dur
    max_shot = max(shot_lens) if shot_lens else dur
    n_cuts = len(cuts)

    B = np.array(brights)
    E = np.array(details)
    return {
        "dur": round(dur, 2),
        "frames": n,
        "dup_ratio": round(dup_ratio, 4),
        "dup_pairs": dup_pairs,
        "dup_time_spots": dup_time_spots,
        "motion_mean": round(m_mean, 3),
        "motion_max": round(float(M.max()) if len(M) else 0, 3),
        "cut_count": n_cuts,
        "avg_shot": round(avg_shot, 2),
        "max_shot": round(max_shot, 2),
        "bright_mean": round(float(B.mean()), 1),
        "bright_std": round(float(B.std()), 1),
        "detail_mean": round(float(E.mean()), 4),
    }


def score(raw):
    """把原始指标打成 0-100 分，返回 [(名称, 分数, 权重, 判定, 原因, 定位)]。"""
    items = []

    # 1 画面重复（像素级；基于真实成片基线：正常片 dup_ratio < 0.03）
    r = raw["dup_ratio"]
    if r < 0.01:
        s, v = 100, "画面不重复"
    elif r < 0.05:
        s, v = 85, "少量相似镜头"
    elif r < 0.15:
        s, v = 60, "相似画面偏多，客户可能觉得翻来覆去"
    else:
        s, v = 30, "大量重复画面，像循环播放"
    spot = ""
    if s < 100 and raw.get("dup_time_spots"):
        a, b = raw["dup_time_spots"][0]
        spot = f"例：{a}s 与 {b}s 画面高度相似"
    items.append(("画面重复", s, 0.25, v, spot))

    # 2 镜头节奏（基线：正常片 avg_shot 2.5~5.6，max 可到 13.8；单镜头码牌片 avg=10.3 属拖沓）
    avg, mx = raw["avg_shot"], raw["max_shot"]
    if mx > 15:
        s, v = 40, f"有镜头长达 {mx:.1f}s，明显拖沓"
    elif avg > 8:
        s, v = 60, f"平均镜头 {avg:.1f}s，节奏偏慢"
    elif avg < 1.2:
        s, v = 60, f"平均镜头 {avg:.1f}s，切得太碎"
    else:
        s, v = 95, f"镜头时长合适（平均 {avg:.1f}s，最长 {mx:.1f}s）"
    items.append(("镜头节奏", s, 0.20, v, ""))

    # 3 运镜平稳（基线：0.2s 采样下正常片 motion 10~24；晃动片更高）
    m = raw["motion_mean"]
    if m < 2.0:
        s, v = 55, f"运动量 {m:.1f}，画面几乎不动，像幻灯片"
    elif m > 30:
        s, v = 50, f"运动量 {m:.1f} 偏高，镜头晃，客户可能头晕"
    else:
        s, v = 95, f"运动量 {m:.1f}，运镜平稳"
    items.append(("运镜平稳", s, 0.20, v, ""))

    # 4 曝光稳定（基线：正常片 bright 93~147，波动 std 1~36）
    b, bs = raw["bright_mean"], raw["bright_std"]
    if b < 45:
        s, v = 50, f"画面偏暗（亮度 {b:.0f}）"
    elif b > 215:
        s, v = 50, f"画面过曝（亮度 {b:.0f}）"
    elif bs > 55:
        s, v = 60, f"亮度忽明忽暗（波动 {bs:.0f}）"
    else:
        s, v = 95, f"曝光正常（亮度 {b:.0f}）"
    items.append(("曝光稳定", s, 0.15, v, ""))

    # 5 画面丰富（基线：正常片 detail 0.11~0.24）
    d = raw["detail_mean"]
    if d < 0.05:
        s, v = 50, f"画面内容少/糊（细节 {d:.3f}）"
    elif d < 0.09:
        s, v = 75, f"画面略空（细节 {d:.3f}）"
    else:
        s, v = 95, f"画面有内容（细节 {d:.3f}）"
    items.append(("画面丰富", s, 0.20, v, ""))

    total = sum(s * w for _, s, w, _, _ in items)
    return items, int(round(total))


def run(path, json_out=None, raw_only=False):
    raw = analyze(path)
    if raw is None:
        print("[FAIL] 读不到视频帧")
        return False, [], None
    if raw_only:
        print(json.dumps(raw, ensure_ascii=False, indent=2))
        return True, [], raw
    items, total = score(raw)
    print(f"观感体检: {Path(path).name}  ({raw['dur']}s, {raw['frames']} 帧样本)")
    print(f"{'指标':<10}{'分数':<8}{'判定'}")
    for name, s, w, v, spot in items:
        tag = "[OK]" if s >= 85 else ("[警告]" if s >= 60 else "[FAIL]")
        print(f"{tag} {name:<8}{s:>3}/100  {v}")
        if spot:
            print(f"           └ {spot}")
    grade = "可交付" if total >= 85 else ("需小改" if total >= 70 else "不建议交付")
    print(f"[观感分] {total}/100 —— {grade}")
    if json_out:
        out = {
            "video": str(path), "total": total, "grade": grade,
            "raw": raw,
            "items": [{"name": n, "score": s, "weight": w, "verdict": v, "spot": sp}
                      for n, s, w, v, sp in items],
        }
        Path(json_out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[报告] {json_out}")
    return total >= 70, items, total


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    path = args[0]
    raw_only = "--raw" in args
    json_out = None
    if "--json" in args:
        i = args.index("--json")
        json_out = args[i + 1] if i + 1 < len(args) else str(Path(path).with_suffix(".观感.json"))
    ok, _, _ = run(path, json_out, raw_only)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
