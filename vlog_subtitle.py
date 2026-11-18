# -*- coding: utf-8 -*-
"""给成片自动加字幕：从原声用 Whisper 转录，按句生成逐字高亮 ASS，烧录。
用法: python vlog_subtitle.py 成片.mp4 [输出名] [场景]
默认: 给 vlog/realface_vertical.mp4 加字幕 -> projects/..._字幕.mp4
"""
import sys
import os
import re
import subprocess
from pathlib import Path

import whisper
import 字幕样式配置 as cfg
import ass_render as ar

ROOT = Path(__file__).parent

# Whisper 内部用 subprocess 调 "ffmpeg"，需把带 ffmpeg.exe 的目录放进 PATH
for _d in (str(ROOT / ".venv/Scripts"),):
    if Path(_d).exists() and _d not in os.environ.get("PATH", ""):
        os.environ["PATH"] = _d + os.pathsep + os.environ.get("PATH", "")


def extract_audio(video, wav):
    r = subprocess.run(
        [ar.get_ffmpeg(), "-y", "-i", str(video), "-vn",
         "-ac", "1", "-ar", "16000", str(wav)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    if not wav.exists():
        print("[X] 提音频失败", r.stderr.decode("utf-8", "replace")[-300:])
    return wav.exists()


def transcribe(wav):
    """自动检测语言，返回 segments（句子级）与识别语言。"""
    model = whisper.load_model("tiny", device="cpu")
    r = model.transcribe(str(wav), word_timestamps=True, fp16=False,
                         verbose=False)
    return r.get("segments", []), r.get("language", "?")


def make_ass(segments, video_w, video_h, scene_name=None):
    """复用 ass_render 的单句渲染，组装成多句完整 ASS。"""
    sc = cfg.get_scene(scene_name) if scene_name else None
    header = ar.build_ass([], 0, video_w, video_h, scene=sc)
    lines = []
    for seg in segments:
        words = [(w["word"].strip(), w["start"], w["end"])
                 for w in seg.get("words", []) if w.get("word", "").strip()]
        if not words:
            continue
        plain = seg.get("text", "").strip()
        one = ar.build_ass(words, 0, video_w, video_h,
                           scene=sc, plain=plain)
        for ln in one.splitlines():
            if ln.startswith("Dialogue:"):
                lines.append(ln)
    return header + "\n".join(lines) + "\n"


def burn(video, ass_path, out):
    # 只用相对文件名，cwd 设为 ass 所在目录，规避 Windows 绝对路径冒号问题
    cmd = [ar.get_ffmpeg(), "-y", "-i", os.path.abspath(video),
           "-vf", f"ass={ass_path.name}",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20",
           "-c:a", "aac", "-b:a", "192k", str(out)]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, cwd=str(ass_path.parent))
    if not out.exists() or out.stat().st_size < 100000:
        print("[X] 烧录失败", r.stderr.decode("utf-8", "replace")[-400:])
        return False
    return True


def main():
    video = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "vlog/realface_vertical.mp4"
    out_name = sys.argv[2] if len(sys.argv) > 2 else (video.stem + "_字幕.mp4")
    scene = sys.argv[3] if len(sys.argv) > 3 else "通用"
    out = (ROOT / "projects" / out_name) if not Path(out_name).is_absolute() else Path(out_name)
    out.parent.mkdir(parents=True, exist_ok=True)

    # 读视频尺寸
    r = subprocess.run([ar.get_ffmpeg(), "-i", str(video)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    info = r.stderr.decode("utf-8", "replace")
    m = re.search(r"Video:.*?(\d{3,4})x(\d{3,4})", info)
    vw, vh = (int(m.group(1)), int(m.group(2))) if m else (1080, 1920)
    print(f"成片: {video.name} / {vw}x{vh}")

    wav = ROOT / "vlog/_tmp" / "sub_audio.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    if not extract_audio(video, wav):
        return 1
    print("转录中（ tiny 模型，自动识别语言）...")
    segments, lang = transcribe(wav)
    print(f"识别语言={lang} / 句子={len(segments)}")
    for s in segments:
        print(f"  {s['start']:.1f}s  {s['text'].strip()}")
    if not segments:
        print("[X] 原声没识别到语音，无法加字幕")
        return 1

    ass = make_ass(segments, vw, vh, scene)
    ass_path = out.with_suffix(".ass")
    ass_path.write_text(ass, encoding="utf-8")
    print(f"ASS 生成: {ass_path.name} / 字幕条 {len(ass.splitlines())} 行")

    print("烧录中...")
    if burn(video, ass_path, out):
        print("[OK]", out, out.stat().st_size)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
