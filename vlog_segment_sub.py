# -*- coding: utf-8 -*-
"""给 VLOG 成片烧"分段字幕"：按文案行数把片长均分，每段一句。

和 vlog_subtitle.py 的区别：那个靠 Whisper 从原声转录（静音素材无效）；
这个直接用给定文案，按段均分时间显示——适合门店 b-roll 这种无原声素材。

用法: python vlog_segment_sub.py <成片.mp4> <文案.txt> [输出.mp4]
文案每行一句，可含【关键词】标记（关键词只变色+加粗，不变形）。
"""
import sys, os, subprocess, glob, re, json
from pathlib import Path

import ass_render as ar
import 字幕样式配置 as cfg

HERE = Path(__file__).parent
PY = str(HERE / ".venv/Scripts/python.exe")


def get_ffmpeg():
    full = HERE / "ffmpeg_libass.exe"
    if full.exists():
        return str(full)
    return glob.glob(str(HERE / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0]


def probe(video):
    """返回 (时长, 宽, 高)。"""
    r = subprocess.run([PY, str(HERE / "ffprobe_local.py"), str(video)],
                       capture_output=True, text=True)
    d = json.loads(r.stdout)
    vs = [s for s in d["streams"] if s["codec_type"] == "video"][0]
    return float(d["format"]["duration"]), int(vs["width"]), int(vs["height"])


def build_ass(lines, seg, w, h):
    """静态分段字幕：单行居中、底部安全区、关键词红色加粗。"""
    sc = cfg.get_scene("通用")
    font = sc["font"]; base = sc["base_color"]
    kw_color = cfg.KEYWORD_COLOR
    outline = sc["outline"]; shadow = sc["shadow"]; bold = sc.get("bold", -1)
    vertical = h > w
    # 字号系数对齐主路径 ass_render.build_ass（竖屏1.25/横屏1.45），
    # 以前这里竖屏用 1.6，同一条字幕在 VLOG 分段路径和文案成片路径大小不一样。
    fs = int(sc["size"] * (1.25 if vertical else 1.45))
    safe = cfg.get_safe(vertical)
    margin_v = int(h * safe["bottom"])
    margin_l = margin_r = int(w * safe["right"])
    usable_w = w - margin_l - margin_r
    # 每行最多字数：按实际字宽算，和主路径同口径（硬上限 MAX_CHARS_PER_LINE）
    from PIL import ImageFont
    fp = {"Microsoft YaHei": "msyhbd.ttc", "SimHei": "simhei.ttf",
          "KaiTi": "simkai.ttf", "SimSun": "simsunb.ttf"}.get(font, "msyhbd.ttc")
    try:
        cw = ImageFont.truetype("C:/Windows/Fonts/" + fp, fs).getlength("永")
    except Exception:
        cw = float(fs)
    cap = max(4, min(int(usable_w / cw), cfg.MAX_CHARS_PER_LINE))

    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{fs},{base},{sc['hl_color']},&H00000000,&H80000000,{bold},0,0,0,100,100,0,0,1,{outline},{shadow},2,{margin_l},{margin_r},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    for i, raw in enumerate(lines):
        plain, kw_idx = ar.parse_marked(raw)
        # 按 cap 断句：长句不能整行塞进去（会溢出被画面边缘裁掉）。
        # 切点避开【关键词】块（整块留同一行），和主路径"单行"硬规格一致。
        kw_blocks = ar._kw_blocks(kw_idx)
        chunks = []
        start = 0
        while start < len(plain):
            end = min(start + cap, len(plain))
            if end < len(plain):
                for kmin, kmax in kw_blocks:
                    if start < kmin < end <= kmax:
                        end = kmin
                        break
                    if kmin < end <= kmax and kmin >= start:
                        end = min(kmax + 1, len(plain))
                        break
            if end <= start:
                end = start + 1
            chunks.append((start, end))
            start = end
        # 该段总时间 seg 平分给切出来的每条字幕
        sub_seg = seg / len(chunks)
        for k, (cs, ce) in enumerate(chunks):
            chars = []
            for j in range(cs, ce):
                ch = plain[j].replace("{", "(").replace("}", ")")
                chars.append("{\\c" + kw_color + "\\b1}" + ch + "{\\c" + base + "\\b0}" if j in kw_idx else ch)
            text = "".join(chars)
            t0 = i * seg + k * sub_seg
            t1 = t0 + sub_seg
            ev.append(f"Dialogue: 0,{ar.time_to_ass(t0)},{ar.time_to_ass(t1)},"
                      f"Default,,0,0,0,,{{\\fad(150,150)}}{text}")
    return head + "\n".join(ev) + "\n"


def main():
    if len(sys.argv) < 3:
        print("用法: python vlog_segment_sub.py <成片.mp4> <文案.txt> [输出.mp4]")
        return 1
    video = Path(sys.argv[1])
    txt = Path(sys.argv[2])
    out = Path(sys.argv[3]) if len(sys.argv) > 3 else video.with_name(video.stem + "_带字幕.mp4")

    raw_lines = [l.strip() for l in txt.read_text(encoding="utf-8").splitlines() if l.strip()]
    lines = [l for l in raw_lines if not l.startswith("#")]
    if not lines:
        print("[X] 文案为空")
        return 1

    dur, w, h = probe(video)
    seg = dur / len(lines)
    print(f"字幕 {len(lines)} 段 / 片长 {dur:.1f}s / 每段 {seg:.2f}s / {w}x{h}")

    ass = build_ass(lines, seg, w, h)
    tmp = HERE / "_tmp"
    tmp.mkdir(exist_ok=True)
    ass_file = tmp / "vlog_segment.ass"
    ass_file.write_text(ass, encoding="utf-8")

    cmd = [get_ffmpeg(), "-y", "-i", os.path.abspath(video),
           "-vf", f"ass={ass_file.name}",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-r", "24",
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", os.path.abspath(out)]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, cwd=str(tmp))
    if out.exists() and out.stat().st_size > 100000:
        print("[OK] 输出:", out)
        return 0
    print("[X] 烧录失败:", r.stderr.decode("utf-8", "replace")[-400:])
    return 1


if __name__ == "__main__":
    sys.exit(main())
