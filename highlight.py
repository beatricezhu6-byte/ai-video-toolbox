# -*- coding: utf-8 -*-
"""高光选段：给一段带词级时间戳的转写，挑出「最值得剪」的片段。

两个关键设计（来自调研）：
  1. 返回「词索引」而非时间戳——大模型不擅算术、擅抄数字；让 AI 选第几个词，
     时间由本地代码查表得出，避免 AI 算错时间码。
  2. 多维度打分：钩子强度(开头反常识/数字) + 信息密度 + 情绪词 + 句边界完整，
     不只看单一音量。

纯本地，无 AI 也能用（规则打分）；若给了本地 LLM 的选词结果，按词索引精确取段。

词级时间戳来源：Whisper word_timestamps / autocut -s 的紧凑字幕。
输入格式：JSON [{w,start,end},...] 或 SRT（句级退化）。
用法：
  python highlight.py <词级.json|SRT> [--topk 3] [--pick 0,5,12] [--selftest]
    --pick  直接给词索引（AI 选好的），按索引聚类成片段返回时间
    --topk  无 AI 时按规则打分自动选 K 段
"""
import sys
import re
import json
from pathlib import Path

# 钩子/情绪/价值信号词（中文短视频常见）
HOOK_WORDS = ["最", "第一", "竟然", "居然", "没想到", "真的", "绝了", "震惊", "原来", "其实", "别再", "千万", "注意", "秘密", "真相", "免费", "省", "赚"]
EMO_WORDS = ["太", "超", "爆", "美", "好吃", "惊艳", "推荐", "踩雷", "坑", "值", "爱", "绝"]
NUM_RE = re.compile(r"\d")
SENT_END = "。！？!?；;"


def load_words(path):
    """读词级时间戳。返回 [{w,start,end},...]。"""
    p = Path(path)
    if p.suffix.lower() == ".json":
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = data.get("words", data.get("segments", []))
        out = []
        for x in data:
            w = x.get("w") or x.get("word") or x.get("text") or ""
            a = x.get("start", 0); b = x.get("end", 0)
            out.append({"w": str(w).strip(), "start": float(a), "end": float(b)})
        return out
    # SRT 退化：按句当词
    try:
        import srt
        subs = list(srt.parse(p.read_text(encoding="utf-8", errors="replace")))
        return [{"w": s.content.strip(), "start": s.start.total_seconds(),
                 "end": s.end.total_seconds()} for s in subs]
    except Exception:
        return []


def score_words(words):
    """给每个词打 0~1 的重要性分（规则版，无需 AI）。"""
    n = len(words)
    out = []
    for i, it in enumerate(words):
        w = it["w"]
        s = 0.0
        if any(k in w for k in HOOK_WORDS): s += 0.4
        if any(k in w for k in EMO_WORDS): s += 0.3
        if NUM_RE.search(w): s += 0.25
        if w.rstrip().endswith(tuple(SENT_END)): s += 0.2   # 句末=完整语义
        if 3 <= len(w) <= 12: s += 0.1                       # 适中的信息块
        # 开头 15% 权重略高（钩子前置）
        if i < max(1, n * 0.15): s += 0.1
        out.append(min(1.0, s))
    return out


def clusters_from_picks(words, picks, radius=8):
    """AI 给了词索引 → 聚类成片段，返回 [(start,end,[词索引]),...]。
    这就是「返回词索引不返回时间戳」的落地：时间由这里查表算。"""
    picks = sorted(set(int(i) for i in picks if 0 <= int(i) < len(words)))
    if not picks:
        return []
    groups = []
    cur = [picks[0]]
    for p in picks[1:]:
        if p - cur[-1] <= radius:
            cur.append(p)
        else:
            groups.append(cur); cur = [p]
    groups.append(cur)
    out = []
    for g in groups:
        s = min(words[i]["start"] for i in g)
        e = max(words[i]["end"] for i in g)
        text = "".join(words[i]["w"] for i in g)
        out.append((round(s, 2), round(e, 2), g, text[:40]))
    return out


def topk_clips(words, k=3, clip_words=25, pad=0.15):
    """无 AI 时：按分数滑窗找 Top-K 高光片段（每窗约 clip_words 个词）。"""
    if not words:
        return []
    scores = score_words(words)
    n = len(words)
    win = min(clip_words, n)
    candidates = []
    for start in range(0, max(1, n - win + 1), max(1, win // 2)):
        end = min(n, start + win)
        avg = sum(scores[start:end]) / (end - start)
        candidates.append((avg, start, end))
    candidates.sort(reverse=True)
    # 取 Top-K 且不重叠
    picked = []
    for avg, s, e in candidates:
        if any(not (e <= ps or s >= pe) for _, ps, pe in picked):
            continue
        picked.append((avg, s, e))
        if len(picked) >= k:
            break
    picked.sort(key=lambda x: x[1])
    out = []
    for avg, s, e in picked:
        st = max(0.0, words[s]["start"] - pad)
        en = words[e - 1]["end"] + pad
        text = "".join(w["w"] for w in words[s:e])
        out.append((round(st, 2), round(en, 2), round(avg, 2), text[:40]))
    return out


def selftest():
    words = [
        {"w": "大家好", "start": 0.0, "end": 0.5},
        {"w": "这家店", "start": 0.5, "end": 1.0},
        {"w": "竟然", "start": 1.0, "end": 1.3},
        {"w": "只要", "start": 1.3, "end": 1.6},
        {"w": "9块9", "start": 1.6, "end": 2.1},
        {"w": "真的绝了", "start": 2.1, "end": 2.7},
        {"w": "。", "start": 2.7, "end": 2.8},
    ]
    sc = score_words(words)
    assert sc[2] > 0.3 and sc[4] > 0.2, ("钩子/数字没加分", sc)
    # 词索引 -> 时间（核心：不让 AI 算时间）
    cl = clusters_from_picks(words, [2, 4, 5])
    assert len(cl) == 1 and abs(cl[0][0] - 1.0) < 0.01 and abs(cl[0][1] - 2.7) < 0.01, cl
    # 跨远索引应分成两段
    cl2 = clusters_from_picks(words, [1, 20] if len(words) > 20 else [0, 6], radius=2)
    assert len(cl2) == 2, cl2
    tk = topk_clips(words, k=2, clip_words=4)
    assert tk and all(x[1] > x[0] for x in tk), tk
    print("[selftest] 高光词索引/打分逻辑通过")
    for c in cl: print(f"  词索引段 {c[0]}-{c[1]}s: {c[3]}")
    for c in tk: print(f"  Top段 {c[0]}-{c[1]}s 分{c[2]}: {c[3]}")
    return True


def main():
    if "--selftest" in sys.argv:
        return 0 if selftest() else 1
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    words = load_words(args[0])
    if not words:
        print("[X] 没有词级数据")
        return 1
    print(f"载入 {len(words)} 个词")
    if "--pick" in args:
        i = args.index("--pick")
        picks = [int(x) for x in args[i + 1].split(",") if x.strip().isdigit()]
        clips = clusters_from_picks(words, picks)
        for s, e, idxs, text in clips:
            print(f"[高光] {s}-{e}s  词索引{idxs[0]}..{idxs[-1]}: {text}")
    else:
        k = 3
        if "--topk" in args:
            k = int(args[args.index("--topk") + 1])
        clips = topk_clips(words, k=k)
        for s, e, score, text in clips:
            print(f"[高光] {s}-{e}s 分{score}: {text}")
    print(f"[OK] 共 {len(clips)} 段")
    return 0


if __name__ == "__main__":
    sys.exit(main())
