# -*- coding: utf-8 -*-
"""自己控制的切点逻辑（替代 autocut 包内部切点）。

autocut 按 Whisper 字幕块切，块边界常落在句子中间 → 会在动词前下刀、切出 <3s 碎段。
这里改成按"语义完整句"切：
  1. 只认句末标点（。！？.!?）当安全切点——绝不在动词/半句前切
  2. 相邻句间隔 <1.2s 合并（换气不算切点）
  3. 片段 <3s 并入相邻句（不切出没上下文的废片）
  4. 切点吸附到场景边界附近（用 media_probe 检测，避免切在镜头中间）
  5. libx264 重编码输出（不用 -c copy，避免在关键帧外下刀黑屏）

输入沿用 autocut 的 srt + 勾选后的 md（转录仍交给 autocut，只替换"切"这一步）。
用法: python smart_cut.py <视频> <字幕.srt> <勾选.md> [输出.mp4]
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
MIN_SEG = 3.0          # 片段最短秒数
MERGE_GAP = 1.2        # 相邻句间隔小于此值就合并
SENT_END = "。！？!?；;"  # 安全切点：句末标点
CUT_PAD = 0.15         # 切点两侧留白：防切掉字词起始音（FFmpeg Cookbook 建议100-300ms）


def parse_srt(path):
    """返回 [{index,start,end,text}, ...]。"""
    try:
        import srt
    except ImportError:
        print("[X] 缺 srt 库: pip install srt")
        return []
    subs = list(srt.parse(Path(path).read_text(encoding="utf-8", errors="replace")))
    return [{"index": s.index, "start": s.start.total_seconds(),
             "end": s.end.total_seconds(), "text": s.content.strip()}
            for s in subs]


def selected_indices(md_path):
    """从 autocut 的 md 里读勾选的句子的 srt 下标（- [x] [12,...]）。"""
    idx = set()
    p = Path(md_path)
    if not p.exists():
        return idx
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"\s*- \[x\]\s*\[(\d+)", line)
        if m:
            idx.add(int(m.group(1)))
    return idx


def plan_cuts(subs, picked, video_path=None):
    """核心：把勾选的句子排成语义完整、≥3s 的片段列表 [(start,end,why),...]。"""
    chosen = sorted([s for s in subs if s["index"] in picked], key=lambda x: x["start"])
    if not chosen:
        return []
    # 1) 相邻句合并（间隔<MERGE_GAP 且 srt 下标连续——绝不跨越被跳过的句子）
    merged = []
    for s in chosen:
        if merged and s["start"] - merged[-1]["end"] < MERGE_GAP \
                and s["index"] == merged[-1].get("_last_idx", -1) + 1:
            merged[-1]["end"] = s["end"]
            merged[-1]["text"] += s["text"]
            merged[-1]["_last_idx"] = s["index"]
        else:
            d = dict(s)
            d["_last_idx"] = s["index"]
            merged.append(d)
    # 2) 句末不完整（不以标点结束）→ 只和"原本紧邻的下一句"合并，绝不在半句/动词前切。
    #    关键：必须下标连续，否则会把用户明确跳过的区间也吞进来（曾导致全选变1段、跳过无效）。
    fixed = []
    for s in merged:
        if (fixed and not fixed[-1]["text"].rstrip().endswith(tuple(SENT_END))
                and s["index"] == fixed[-1].get("_last_idx", -1) + 1):
            fixed[-1]["end"] = s["end"]
            fixed[-1]["text"] += s["text"]
            fixed[-1]["_last_idx"] = s["index"]
        else:
            fixed.append(dict(s))
    # 3) <3s 碎段并入相邻（只在下标连续时并，不跨越被跳过的区间）
    out = []
    for s in fixed:
        if (out and s["end"] - s["start"] < MIN_SEG
                and s["index"] == out[-1].get("_last_idx", -1) + 1):
            out[-1]["end"] = s["end"]
            out[-1]["_last_idx"] = s["index"]
        else:
            out.append(dict(s))
    if len(out) >= 2 and out[-1]["end"] - out[-1]["start"] < MIN_SEG \
            and out[-1]["index"] == out[-2].get("_last_idx", -1) + 1:
        last = out.pop()
        out[-1]["end"] = last["end"]
        out[-1]["_last_idx"] = last["index"]

    # 4) 切点吸附到最近场景边界（±1.5s 内），避免切在镜头中间
    if video_path:
        try:
            import media_probe
            scenes = media_probe.detect_scenes(str(video_path))
            bounds = sorted({round(e, 2) for _, e in scenes[:-1]})  # 场景结束点
            if bounds:
                for seg in out:
                    for key in ("start", "end"):
                        v = seg[key]
                        near = min(bounds, key=lambda b: abs(b - v))
                        if abs(near - v) <= 1.5 and near > 0.2:
                            seg[key] = near
        except Exception as e:
            print(f"  [场景吸附跳过] {str(e)[:50]}")
    # 吸附后可能变短，再过滤一次
    out = [s for s in out if s["end"] - s["start"] >= MIN_SEG * 0.8]
    # 切点两侧留白 0.15s：直接贴着字切会吞掉起始音/尾音，留一点 room tone 更自然
    result = []
    for s in out:
        a = max(0.0, s["start"] - CUT_PAD)
        b = s["end"] + CUT_PAD   # 上界在 render 里按视频时长 clamp
        result.append((a, b, s["text"][:20]))
    return result


def render(video, segments, output):
    """按切点重编码输出（libx264，不用 -c copy）。"""
    from moviepy.editor import VideoFileClip, concatenate_videoclips
    src = VideoFileClip(str(video))
    clips = []
    for a, b, why in segments:
        a, b = max(0, a), min(src.duration, b)
        if b - a < 0.3:
            continue
        print(f"  保留 {a:.1f}-{b:.1f}s  {why}")
        clips.append(src.subclip(a, b))
    if not clips:
        print("[X] 没有可保留片段")
        return 1
    final = concatenate_videoclips(clips, method="chain")
    final.write_videofile(str(output), codec="libx264", audio_codec="aac", preset="medium")
    print("[OK]", output)
    return 0


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 1
    video, srtf, mdf = sys.argv[1], sys.argv[2], sys.argv[3]
    out = sys.argv[4] if len(sys.argv) > 4 else str(Path(video).with_name(Path(video).stem + "_smartcut.mp4"))
    subs = parse_srt(srtf)
    picked = selected_indices(mdf)
    if not subs:
        print("[X] 字幕为空")
        return 1
    if not picked:
        print("[X] md 里没勾选任何句子（把 - [ ] 改成 - [x]）")
        return 1
    print(f"字幕 {len(subs)} 句 / 勾选 {len(picked)} 句")
    segs = plan_cuts(subs, picked, video)
    print(f"合并后 {len(segs)} 段:")
    return render(video, segs, out)


if __name__ == "__main__":
    sys.exit(main())
