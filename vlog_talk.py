# -*- coding: utf-8 -*-
"""真人素材 + 解说文案 -> 竖屏专业逐字高亮字幕成片。
复用 mix_cut 的配音、ass_render 的逐字高亮字幕。
"""
import sys
import os
from pathlib import Path

import env_boot  # 统一配好 ffmpeg PATH（Whisper 内部要用）

from moviepy.editor import (
    VideoFileClip, AudioFileClip, concatenate_videoclips, concatenate_audioclips,
)
from PIL import Image
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.LANCZOS

import mix_cut
import ass_render as ar

ROOT = Path(__file__).parent
FPS = 30
SCENE = "通用"
OUT_W, OUT_H = 1080, 1920   # 运行时按素材方向自动定（见 main）

# 音色/语速统一从 settings.json 读（唯一真相源）
import config_store as _cfg
_V = _cfg.load().get("voice", {})
VOICE_MODE = _V.get("mode", "natural")       # natural=自然叙事 / multi=每句不同
VOICES = _V.get("multi", ["zh-CN-XiaoxiaoNeural"])  # multi 模式用
NARRATE_VOICE = _V.get("voice", "zh-CN-XiaoxiaoNeural")
NARRATE_RATE = _V.get("rate", "-8%")         # 稍慢，留出呼吸感
NARRATE_PITCH = _V.get("pitch", "-2Hz")      # 略低，更沉稳自然
SUB_STYLE = _cfg.load().get("subtitle", {}).get("style", "karaoke")  # 字幕玩法
SUB_TEMPLATE = _cfg.load().get("subtitle", {}).get("template", "")    # 成品字幕模板
LINES = [
    "当灯光亮起，每一次开口都值得被【认真】倾听。",
    "镜头前的从容，来自背后无数次的【练习】。",
    "低头凝视的瞬间，灵感正在悄悄【生长】。",
    "把平凡的片段记录下来，就是最好的【生活】。",
]


def fit_frame(v):
    """按输出方向等比铺满、居中裁剪，不变形不留黑边。横竖通用。"""
    vw, vh = v.size
    scale = max(OUT_W / vw, OUT_H / vh)
    nw, nh = int(vw * scale), int(vh * scale)
    v = v.resize((nw, nh))
    x, y = (nw - OUT_W) // 2, (nh - OUT_H) // 2
    return v.crop(x1=x, y1=y, x2=x + OUT_W, y2=y + OUT_H)


def load_script(path):
    """从文案文件读句子，分离首行 #场景= / #玩法=。返回 (句子列表, 场景名, 玩法)。"""
    lines = [l.strip() for l in Path(path).read_text(encoding="utf-8").splitlines() if l.strip()]
    scene = None
    style = None
    while lines and (lines[0].startswith("#场景=") or lines[0].startswith("#玩法=")):
        if lines[0].startswith("#场景="):
            scene = lines[0].split("=", 1)[1].strip()
        else:
            style = lines[0].split("=", 1)[1].strip()
        lines = lines[1:]
    return lines, scene, style


def detect_orientation(media):
    """看第一段素材方向：宽>宽=横屏 1920x1080，否则竖屏 1080x1920。
    返回 (w, h, 标签)。"""
    try:
        v = VideoFileClip(str(media[0]))
        vw, vh = v.size
        v.close()
        if vw > vh:
            return 1920, 1080, "横屏"
    except Exception:
        pass
    return 1080, 1920, "竖屏"


def main():
    global OUT_W, OUT_H
    # 参数可选：[素材目录] [文案文件] [输出文件名]
    # 不传 = 保持原来的真人测试行为（硬编码文案 + real_faces 素材）
    media_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlog/real_faces"
    script_file = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    out_name = sys.argv[3] if len(sys.argv) > 3 else None

    if script_file and script_file.exists():
        lines, scene, script_style = load_script(script_file)
        use_scene = scene or SCENE
        use_style = script_style or SUB_STYLE
    else:
        lines, use_scene, use_style = LINES, SCENE, SUB_STYLE
    if not lines:
        print("[X] 文案是空的")
        return 1

    media = sorted(p for p in media_dir.glob("*.mp4"))
    if not media:
        print("[X] 素材文件夹里没有视频:", media_dir)
        return 1
    OUT_W, OUT_H, orient = detect_orientation(media)
    print(f"文案 {len(lines)} 句 / 素材 {len(media)} 段 / 场景 {use_scene} / 玩法 {use_style} / 输出 {orient} {OUT_W}x{OUT_H}")
    tmp = ROOT / "_tmp"
    tmp.mkdir(exist_ok=True)
    import os as _os
    NO_SUB_VER = _os.environ.get("WB_NO_SUB_VERSION", "1").lower() in ("1", "true", "yes", "on")
    video_parts, audio_parts, clean_parts = [], [], []   # clean_parts=无字幕原画（额外出一条无字幕版）

    for i, line in enumerate(lines):
        src = media[i % len(media)]
        plain, _ = ar.parse_marked(line)
        print(f"[{i+1}/{len(lines)}] 配音: {plain}")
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
        v = fit_frame(v.subclip(0, dur))

        print("       专业逐字高亮字幕烧录中...")
        raw = tmp / f"talk_raw{i}.mp4"
        burned = tmp / f"talk_burned{i}.mp4"
        v.write_videofile(str(raw), fps=FPS, codec="libx264", audio=False, logger=None)
        if NO_SUB_VER:
            clean_parts.append(VideoFileClip(str(raw)))   # 无字幕原画
        try:
            ar.burn(str(raw), audio_path, line, 0, str(burned),
                    video_w=OUT_W, video_h=OUT_H, scene_name=use_scene, style=use_style,
                    template=SUB_TEMPLATE)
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
    if out_name:
        out = ROOT / "projects" / (out_name if out_name.endswith(".mp4") else out_name + ".mp4")
    else:
        suffix = "_自然叙事" if VOICE_MODE == "natural" else "_多音色"
        out = ROOT / f"projects/真人测试_竖屏_解说字幕{suffix}.mp4"
    out.parent.mkdir(exist_ok=True)
    final.write_videofile(str(out), fps=FPS, codec="libx264",
                          audio_codec="aac", preset="medium")
    print("[OK]", out, out.stat().st_size)

    # 额外出一条无字幕版（同切点、同配音，只是不带字幕）
    if NO_SUB_VER and clean_parts and len(clean_parts) == len(audio_parts):
        print("额外输出无字幕版...")
        clean_video = concatenate_videoclips(clean_parts, method="compose")
        clean_final = clean_video.set_audio(concatenate_audioclips(audio_parts))
        nosub = out.with_name(out.stem + "_无字幕.mp4")
        clean_final.write_videofile(str(nosub), fps=FPS, codec="libx264",
                                    audio_codec="aac", preset="medium")
        print("[OK] 无字幕版:", nosub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
