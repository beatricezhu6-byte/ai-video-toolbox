# -*- coding: utf-8 -*-
"""真人素材 + 解说文案 -> 竖屏专业逐字高亮字幕成片。
复用 mix_cut 的配音、ass_render 的逐字高亮字幕。
"""
import sys
import os
from pathlib import Path

# Whisper 内部 subprocess 调 "ffmpeg"，把 venv 的 ffmpeg.exe 目录放进 PATH
_D = Path(__file__).parent / ".venv/Scripts"
if _D.exists() and str(_D) not in os.environ.get("PATH", ""):
    os.environ["PATH"] = str(_D) + os.pathsep + os.environ.get("PATH", "")

from moviepy.editor import (
    VideoFileClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips,
)
from PIL import Image
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.LANCZOS

import mix_cut
import ass_render as ar

ROOT = Path(__file__).parent
OUT_W, OUT_H = 1080, 1920
FPS = 30
SCENE = "通用"

# 音色方案：
#   "multi"    = 每句不同音色（4 种）
#   "natural"  = 统一晓晓 + 稍慢语速，最接近真人叙事（推荐）
VOICE_MODE = "natural"

# 每句单独指定音色（VOICE_MODE="multi" 时用）
VOICES = [
    "zh-CN-XiaoxiaoNeural",   # 晓晓 女·温柔
    "zh-CN-YunxiNeural",      # 云希 男·阳光
    "zh-CN-XiaoyiNeural",     # 晓伊 女·甜美
    "zh-CN-YunjianNeural",    # 云健 男·磁性
]
# 自然叙事参数（VOICE_MODE="natural" 时用）
NARRATE_VOICE = "zh-CN-XiaoxiaoNeural"
NARRATE_RATE = "-8%"      # 稍慢，留出呼吸感
NARRATE_PITCH = "-2Hz"    # 略低，更沉稳自然
LINES = [
    "当灯光亮起，每一次开口都值得被【认真】倾听。",
    "镜头前的从容，来自背后无数次的【练习】。",
    "低头凝视的瞬间，灵感正在悄悄【生长】。",
    "把平凡的片段记录下来，就是最好的【生活】。",
]


def fit_vertical(v):
    """等比铺满 1080x1920，居中裁剪，不变形不留黑边。"""
    vw, vh = v.size
    scale = max(OUT_W / vw, OUT_H / vh)
    nw, nh = int(vw * scale), int(vh * scale)
    v = v.resize((nw, nh))
    x, y = (nw - OUT_W) // 2, (nh - OUT_H) // 2
    return v.crop(x1=x, y1=y, x2=x + OUT_W, y2=y + OUT_H)


def main():
    media = sorted((ROOT / "vlog/real_faces").glob("*.mp4"))
    if not media:
        print("[X] 没有真人素材")
        return 1
    tmp = ROOT / "_tmp"
    tmp.mkdir(exist_ok=True)
    video_parts, audio_parts = [], []

    for i, line in enumerate(LINES):
        src = media[i % len(media)]
        plain, _ = ar.parse_marked(line)
        print(f"[{i+1}/{len(LINES)}] 配音: {plain}")
        if VOICE_MODE == "natural":
            audio_path = mix_cut.tts_line(
                plain, str(tmp / f"talk_a{i}.mp3"),
                voice=NARRATE_VOICE, rate=NARRATE_RATE, pitch=NARRATE_PITCH)
        else:
            audio_path = mix_cut.tts_line(
                plain, str(tmp / f"talk_a{i}.mp3"),
                voice=VOICES[i % len(VOICES)] if VOICES else None)
        if not audio_path:
            print("  [配音失败，跳过]")
            continue
        audio = AudioFileClip(audio_path)
        dur = audio.duration
        try:
            v = VideoFileClip(str(src)).without_audio()
        except Exception as e:
            print(f"  [素材打不开] {e}")
            continue
        if v.duration < dur:
            from moviepy.editor import concatenate_videoclips as cat
            v = cat([v] * (int(dur / v.duration) + 1))
        v = fit_vertical(v.subclip(0, dur))

        print("       专业逐字高亮字幕烧录中...")
        raw = tmp / f"talk_raw{i}.mp4"
        burned = tmp / f"talk_burned{i}.mp4"
        v.write_videofile(str(raw), fps=FPS, codec="libx264", audio=False, logger=None)
        try:
            ar.burn(str(raw), audio_path, line, 0, str(burned),
                    video_w=OUT_W, video_h=OUT_H, scene_name=SCENE)
            video_parts.append(VideoFileClip(str(burned)))
        except Exception as e:
            print(f"  [ASS失败] {str(e)[:80]}")
            video_parts.append(v)
        audio_parts.append(audio)

    if not video_parts:
        print("[X] 没有可拼接片段")
        return 1

    print("拼接中...")
    final_video = concatenate_videoclips(video_parts, method="compose")
    final_audio = concatenate_audioclips(audio_parts)
    final = final_video.set_audio(final_audio)
    suffix = "_自然叙事" if VOICE_MODE == "natural" else "_多音色"
    out = ROOT / f"projects/真人测试_竖屏_解说字幕{suffix}.mp4"
    out.parent.mkdir(exist_ok=True)
    final.write_videofile(str(out), fps=FPS, codec="libx264",
                          audio_codec="aac", preset="medium")
    print("[OK]", out, out.stat().st_size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
