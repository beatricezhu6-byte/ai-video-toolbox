# -*- coding: utf-8 -*-
"""用 Whisper 字级时间戳 + ASS 卡拉OK 标签，烧录专业级逐字高亮字幕。
供 mix_cut.py 调用；也可单独测试。
"""
import os
import subprocess
import glob
from pathlib import Path

import env_boot  # 统一配好 ffmpeg PATH（Whisper 内部 subprocess 要用）
import whisper
import re
import 字幕样式配置 as cfg

# 带 libass 的 ffmpeg（优先用完整版）
_FFMPEG = None
def get_ffmpeg():
    global _FFMPEG
    if _FFMPEG and os.path.exists(_FFMPEG):
        return _FFMPEG
    here = Path(__file__).parent
    full = here / "ffmpeg_libass.exe"
    if full.exists():
        _FFMPEG = str(full)
    else:
        _FFMPEG = glob.glob(str(here / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0]
    return _FFMPEG

_model = None
def get_model():
    global _model
    if _model is None:
        _model = whisper.load_model("tiny", device="cpu")
    return _model

# 默认场景配置（实际由 字幕样式配置.py 按 #场景=xxx 决定）
FONT = "Microsoft YaHei"
FONT_SIZE = 56
MIN_FONT = 26
MAX_LINE_CHARS = 30
HL_COLOR = "&H0000FFFF"  # ASS 高亮色（BGR）
BASE_COLOR = "&H00FFFFFF"
OUTLINE = 4
SHADOW = 2
BOLD = -1


def time_to_ass(t):
    """秒 -> ASS 时间 H:MM:SS.cc"""
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def parse_marked(text):
    """解析文案里的【关键词】标记。
    返回 (纯文本, 关键词字符下标集合)。
    例：'欢迎来到【智灵泉】' -> ('欢迎来到智灵泉', {4,5,6,7})
    """
    plain, kw_idx, i = [], set(), 0
    for m in re.finditer(r"【(.+?)】", text):
        # 标记前的普通文字
        before = text[i:m.start()]
        for ch in before:
            plain.append(ch); i += 1
        # 关键词部分
        kw = m.group(1)
        for ch in kw:
            plain.append(ch)
            kw_idx.add(len(plain) - 1)
            i += 1
        i += 2  # 跳过【】
    for ch in text[i:]:
        plain.append(ch)
    return "".join(plain), kw_idx


def get_word_timestamps(audio_path, text):
    """用 Whisper 拿字级时间戳，返回 [(字, 开始秒, 结束秒)]。"""
    r = get_model().transcribe(audio_path, language="zh", word_timestamps=True,
                               fp16=False, initial_prompt=text)
    words = []
    for seg in r["segments"]:
        for w in seg.get("words", []):
            ch = w["word"].strip()
            if ch:
                words.append((ch, w["start"], w["end"]))
    return words


def align_text_to_time(plain, words):
    """把原文的每个字对齐到 Whisper 的时间轴上。
    Whisper 识别的字可能有错字/繁简/标点差异，不能直接用它显示。
    这里只用它的时间信息，显示的永远是原文 plain。
    返回 [(字, 开始, 结束, 是否关键词下标)]，标点跟前一个字走不单独计时。
    """
    # 发音字（去掉标点空白）——用来和 whisper 时间一一对齐
    punct = "，。！？、；：,.!?;: 　"
    speak_chars = [i for i, c in enumerate(plain) if c not in punct]
    # whisper 的每个 word 展开成单字时间 [(字,start,end)]
    wt = []
    for text, s, e in words:
        chars = [c for c in text if c not in punct]
        if not chars:
            continue
        # word 内多个字平分这个 word 的时间
        step = (e - s) / len(chars)
        for k, c in enumerate(chars):
            wt.append((s + k * step, s + (k + 1) * step))
    if not wt:
        return []

    # 原文发音字数 vs whisper 字数：按序号对应，多的按比例补
    n = len(speak_chars)
    m = len(wt)
    def time_of(j):                       # 第 j 个发音字的时间
        if m == 0:
            return (0, 0)
        idx = min(int(j * m / max(n, 1)), m - 1)
        return wt[idx]

    result = [(c, 0, 0, i) for i, c in enumerate(plain)]
    speak_i = -1
    for i, c in enumerate(plain):
        if c in punct:
            # 标点：并入前一个发音字的结束时间，不单独占时
            if speak_i >= 0:
                s, e = time_of(speak_i)
                result[i] = (c, s, e, i)
            continue
        speak_i += 1
        s, e = time_of(speak_i)
        result[i] = (c, s, e, i)
    return result


def build_ass(words, line_start, video_w=1280, video_h=720,
              scene=None, kw_idx=None, plain=None):
    """根据字级时间戳生成 ASS 字幕（逐字卡拉OK高亮 + 关键词强调）。
    scene  : 场景配置字典（来自 字幕样式配置.py）
    kw_idx : 关键词在整句里的字符下标集合
    """
    sc = scene or dict(font=FONT, size=FONT_SIZE, min_size=MIN_FONT,
                       max_chars=MAX_LINE_CHARS, hl_color=HL_COLOR,
                       base_color=BASE_COLOR, outline=OUTLINE, shadow=SHADOW, bold=BOLD)
    kw_idx = kw_idx or set()
    font = sc["font"]; font_size = sc["size"]; min_size = sc["min_size"]
    max_chars = sc["max_chars"]; base_color = sc["base_color"]
    hl_color = sc["hl_color"]      # 逐字高亮色（SecondaryColour）
    outline = sc["outline"]; shadow = sc["shadow"]; bold = sc.get("bold", -1)
    kw_color = cfg.KEYWORD_COLOR

    ass = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {video_w}
PlayResY: {video_h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{font_size},{base_color},{hl_color},&H00000000,&H80000000,{bold},0,0,0,100,100,0,0,1,{outline},{shadow},2,40,40,{int(video_h*0.10)},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    if not words:
        return ass

    # 用原文渲染（不是 Whisper 的识别结果），保证字和关键词位置都准确
    source = plain if plain else "".join(w[0] for w in words)
    aligned = align_text_to_time(source, words)
    if not aligned:
        return ass
    start = min(a[1] for a in aligned)
    end = max(a[2] for a in aligned)
    n = len(source)
    usable_w = video_w * 0.84          # 左右各留 8% 边距

    # 用 PIL 按实际字体测整句宽度，反推能单行放下的字号（ASS字宽估算不准会折行）
    def measure_size():
        from PIL import ImageFont
        fp = {"Microsoft YaHei": "msyhbd.ttc", "SimHei": "simhei.ttf",
              "KaiTi": "simkai.ttf", "SimSun": "simsunb.ttf",
              "FangSong": "simfang.ttf"}.get(font, "msyhbd.ttc")
        try:
            f = ImageFont.truetype("C:/Windows/Fonts/" + fp, 100)  # 基准100px测宽
            w100 = f.getlength(source)
            if w100 <= 0:
                return font_size
            return int(100 * usable_w / w100)
        except Exception:
            return int(usable_w / max(n, 1))

    def render_char(ch, s, e, idx):
        """渲染单个字（含关键词红）；返回 ASS 片段。"""
        dur_cs = max(1, int(round((e - s) * 100)))
        safe = ch.replace("{", "(").replace("}", ")")
        if idx in kw_idx:
            pre = "{\\2c" + kw_color + "\\kf" + str(dur_cs) + "}"
            mid = "{\\c" + kw_color + "\\b1\\fscx112\\fscy112}"
            post = "{\\c" + base_color + "\\2c" + hl_color + "\\b" + str(bold) + "\\fscx100\\fscy100}"
            return pre + mid + safe + post
        return "{\\kf" + str(dur_cs) + "}" + safe

    # 永远单行：字号由实测宽度决定，保证不折行；关键词在行内照常红
    fs = max(min(min_size, 18), min(font_size, measure_size()))
    kara = "".join(render_char(*a) for a in aligned)
    dialogue = (f"Dialogue: 0,{time_to_ass(line_start+start)},{time_to_ass(line_start+end)}"
                f",Default,,0,0,0,,{{\\fs{fs}\\fad(120,120)"
                f"\\t(0,200,\\fscx108\\fscy108)\\t(200,400,\\fscx100\\fscy100)}}{kara}")
    return ass + dialogue + "\n"


def burn(video_path, audio_path, text, line_start, out_path, video_w=1280,
         video_h=720, scene_name=None):
    """把一句配音+逐字高亮字幕烧到一段视频上（返回输出路径）。
    text 可含【关键词】标记；scene_name 指定场景预设。"""
    plain, kw_idx = parse_marked(text)       # 去掉【】，拿纯文本 + 关键词下标
    scene = cfg.get_scene(scene_name) if scene_name else None
    words = get_word_timestamps(audio_path, plain)
    ass = build_ass(words, line_start, video_w, video_h,
                    scene=scene, kw_idx=kw_idx, plain=plain)
    ass_file = Path(out_path).with_suffix(".ass")
    ass_file.write_text(ass, encoding="utf-8")
    # Windows 下 ffmpeg ass 滤镜对绝对路径的冒号敏感：用相对文件名 + cwd 规避
    in_abs = os.path.abspath(video_path)
    out_abs = os.path.abspath(out_path)
    cmd = [get_ffmpeg(), "-y", "-i", in_abs,
           "-vf", f"ass={ass_file.name}",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
           "-an", out_abs]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       cwd=str(ass_file.parent))
    if not os.path.exists(out_path):
        print("  [ffmpeg烧录失败]", r.stderr.decode("utf-8", "replace")[-300:])
    return out_path


if __name__ == "__main__":
    # 单测：给现有素材烧一句测试字幕
    import sys
    base = Path(__file__).parent
    clip = str(base / "mixcut/clips/01_花朵.mp4")
    audio = str(base / "line0.mp3")
    out = str(base / "ass_test.mp4")
    burn(clip, audio, "第一幕，让我们一起看看大自然中盛开的花朵，感受春天的气息。", 0, out)
    print("输出:", out, os.path.getsize(out) if os.path.exists(out) else "失败")
