# -*- coding: utf-8 -*-
"""智能混剪 v2：文案 + 多段素材 -> 统一分辨率 + 高级字幕 + 配音成片。
用法: python mix_cut.py <文案.txt> <素材文件夹> [顺序|智能]
每条文案：一行一段 -> 一句配音 + 一段画面 + 一条字幕。
"""
import sys
import os
import re
import asyncio
import subprocess
import tempfile
from pathlib import Path

import edge_tts
from moviepy.editor import (
    VideoFileClip, AudioFileClip, ImageClip,
    concatenate_videoclips, concatenate_audioclips, CompositeVideoClip,
)
from PIL import Image, ImageDraw, ImageFont

# 兼容补丁：Pillow 10 移除了 ANTIALIAS，moviepy 1.0.3 的 resize 仍在使用
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.LANCZOS

# ===== 可调参数 =====
# 音色统一从 settings.json 读（唯一真相源）；环境/调用方传参可覆盖
import config_store as _cfg
_V = _cfg.load().get("voice", {})
VOICE = _V.get("voice", "zh-CN-XiaoxiaoNeural")
VOICE_RATE = _V.get("rate") if _V.get("mode") == "natural" else None
VOICE_PITCH = _V.get("pitch") if _V.get("mode") == "natural" else None
VOICE_ENGINE = _V.get("engine", "edge")   # edge=在线edge-tts / melo=本地MeloTTS（CPU离线更自然）
MELO_SPEED = float(_V.get("melo_speed", 1.10))
# 韵律参数：控制语调起伏/语气丰富度，用户试听选定 D 档（抑扬最强）
MELO_SDP = float(_V.get("melo_sdp_ratio", 0.9))
MELO_NOISE = float(_V.get("melo_noise_scale", 0.9))
MELO_NOISE_W = float(_V.get("melo_noise_scale_w", 1.1))
SUB_STYLE = _cfg.load().get("subtitle", {}).get("style", "karaoke")  # 字幕玩法
SUB_TEMPLATE = _cfg.load().get("subtitle", {}).get("template", "")    # 成品字幕模板
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}
# 横竖屏：默认横屏16:9；WB_ORIENT=vertical 切竖屏9:16（竖屏素材出竖屏片，不变形）
_ORIENT = os.environ.get("WB_ORIENT", "horizontal").lower()
VERTICAL = _ORIENT in ("vertical", "v", "竖屏", "竖")
OUT_W, OUT_H = (720, 1280) if VERTICAL else (1280, 720)
FPS = 24
FONT_PATH = r"C:\Windows\Fonts\msyhbd.ttc"   # 微软雅黑粗体
FONT_SIZE = 54 if VERTICAL else 62           # 字号（竖屏窄，略缩）
SUB_BOTTOM = 90 if VERTICAL else 68           # 字幕距底部像素
STROKE = 6                        # 描边粗细（抖音风粗描边）
SUB_FADE = 0.35                   # 字幕淡入淡出秒数
SUB_COLOR = (255, 235, 60, 255)   # 主色：抖音黄
HL_COLOR = (255, 255, 255, 255)   # 强调色：念到后半句变白（黄字里跳白更醒目）
HL_AT = 0.55                      # 从第 55% 时间开始变色
USE_ASS = True                    # 专业逐字高亮字幕（ASS+libass），需 ffmpeg_libass.exe
# ====================


def strip_silence(audio_path, threshold="-45dB", min_sil=0.08):
    """裁掉配音首尾静音，让声音贴着画面起点——保证音画同频。
    TTS 生成的文件开头有前导静音（起音延迟），画面按文件时长切会导致
    画面先切、声音后响。这里原地重写成去掉首尾静音的版本。
    返回实际使用的文件路径。"""
    p = Path(audio_path)
    if not p.exists():
        return audio_path
    # 批量复用模式：配音已是第一版裁过静音的成品，重复裁剪会改变时长，直接跳过
    if os.environ.get("WB_VOICE_REUSE") == "1":
        return audio_path
    try:
        ff = str(Path(__file__).parent / ".venv" / "Scripts" / "ffmpeg.exe")
        if not Path(ff).exists():
            ff = "ffmpeg"
        tmp_out = str(p.with_name(p.stem + "_ns" + p.suffix))
        # areverse 两次：把结尾静音也当成开头静音一起裁掉
        filt = (f"silenceremove=start_periods=1:start_duration={min_sil}:"
                f"start_threshold={threshold}:detection=peak,"
                f"areverse,silenceremove=start_periods=1:start_duration={min_sil}:"
                f"start_threshold={threshold}:detection=peak,areverse")
        r = subprocess.run([ff, "-y", "-i", str(p), "-af", filt,
                            "-c:a", "libmp3lame" if p.suffix.lower() == ".mp3" else "pcm_s16le",
                            tmp_out, "-loglevel", "error"],
                           capture_output=True, timeout=30)
        if r.returncode == 0 and os.path.exists(tmp_out) and os.path.getsize(tmp_out) > 1000:
            os.replace(tmp_out, p)   # 原地覆盖，避免中间文件残留（也不算硬删除）
        elif os.path.exists(tmp_out):
            os.remove(tmp_out)
    except Exception as e:
        print("       [静音裁剪跳过]", str(e)[:50])
    return audio_path


def tts_line(text, out_audio, voice=None, rate=None, pitch=None, volume=None):
    """配音：优先 edge-tts（在线自然音色），失败自动切系统本地 Huihui（离线）。
    voice 指定音色；rate/pitch/volume 调自然度（如 rate='-8%'、pitch='-2Hz'）。
    不传则用默认值，保持原调用不变。返回实际音频路径，失败返回 None。"""
    import time
    # 批量出多版：后续版本复用第一版的配音，保证只有字幕不同、画面配音完全一致。
    # MeloTTS 每次合成有随机性（noise），同一句两次合成时长不同，会导致各版时长/画面切点都漂移。
    if os.environ.get("WB_VOICE_REUSE") == "1":
        cached = str(Path(out_audio).with_suffix(".wav"))
        if Path(cached).is_file() and Path(cached).stat().st_size > 1000:
            return cached
    # 本地 MeloTTS 引擎：更自然、离线；输出 wav（改后缀）。
    # 失败不能 return None——否则这一句没配音、成片缺句却照常归档。回落下面的 edge/pyttsx3。
    if VOICE_ENGINE == "melo":
        try:
            import melo_tts
            wav_path = str(Path(out_audio).with_suffix(".wav"))
            got = melo_tts.synth(text, wav_path, speed=MELO_SPEED,
                                 sdp_ratio=MELO_SDP, noise_scale=MELO_NOISE,
                                 noise_scale_w=MELO_NOISE_W)
            if got and Path(got).is_file() and Path(got).stat().st_size > 1000:
                return got
            print(f"  [配音] MeloTTS 没产出音频，回落在线音色：{text[:20]}", flush=True)
        except Exception as e:
            print(f"  [配音] MeloTTS 失败({str(e)[:60]})，回落在线音色：{text[:20]}", flush=True)
    use_voice = voice or VOICE
    kw = {}
    if rate: kw["rate"] = rate
    if pitch: kw["pitch"] = pitch
    if volume: kw["volume"] = volume
    async def _run():
        await edge_tts.Communicate(text, use_voice, **kw).save(out_audio)
    for attempt in range(2):
        try:
            asyncio.run(_run())
            if os.path.exists(out_audio) and os.path.getsize(out_audio) > 0:
                return out_audio
        except Exception:
            pass
        time.sleep(1)
    try:                                             # 兜底：系统本地中文语音
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("voice", r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices\Tokens\TTS_MS_ZH-CN_HUIHUI_11.0")
        engine.setProperty("rate", 170)
        wav = str(Path(out_audio).with_suffix(".wav"))
        engine.save_to_file(text, wav)
        engine.runAndWait()
        if os.path.exists(wav) and os.path.getsize(wav) > 0:
            print("       [在线配音不可用，已切本地语音]")
            return wav
    except Exception as e:
        print(f"  [本地TTS也失败] {str(e)[:60]}")
    return None


def keyword_match(text, names):
    tokens = set(re.findall(r"[\u4e00-\u9fa5]{2,}|[a-zA-Z]{2,}", text.lower()))
    best_i, best_score = 0, -1
    for i, name in enumerate(names):
        score = sum(1 for t in tokens if t in name.lower())
        if score > best_score:
            best_score, best_i = score, i
    return best_i


def fit_clip(v, w=OUT_W, h=OUT_H):
    """统一分辨率：等比放大到覆盖画面，再居中裁剪到 w×h。不变形、不留黑边。"""
    vw, vh = v.size
    if vw / vh > w / h:            # 素材更宽 -> 按高缩放，裁左右
        nw, nh = int(vw * h / vh), h
    else:                           # 素材更高 -> 按宽缩放，裁上下
        nw, nh = w, int(vh * w / vw)
    v = v.resize((nw, nh))
    x, y = (nw - w) // 2, (nh - h) // 2
    return v.crop(x1=x, y1=y, x2=x + w, y2=y + h)


def wrap_text(text, font, draw, max_width):
    """按像素宽度自动换行，避免标点落在行首。"""
    no_start = "，。！？、；：）》」』】,.!?;:)]}"   # 不能出现在行首
    lines, cur = [], ""
    for ch in text:
        if draw.textlength(cur + ch, font=font) > max_width and cur:
            if ch in no_start:                     # 标点要跟着上一行走
                lines.append(cur + ch)
                cur = ""
            else:
                lines.append(cur)
                cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    return lines


def make_subtitle(text, out_png, color=(255, 255, 255, 255)):
    """高级字幕：字 + 粗黑描边 + 投影，自动换行，返回字幕图高度。"""
    font = ImageFont.truetype(FONT_PATH, FONT_SIZE)
    probe = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    lines = wrap_text(text, font, probe, OUT_W - 160)
    line_h = FONT_SIZE + 16
    pad_y = 26
    img_h = line_h * len(lines) + pad_y * 2
    img = Image.new("RGBA", (OUT_W, img_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        x = (OUT_W - d.textlength(ln, font=font)) / 2
        y = pad_y + i * line_h
        d.text((x + 3, y + 5), ln, font=font, fill=(0, 0, 0, 170))       # 投影
        d.text((x, y), ln, font=font, fill=color,
               stroke_width=STROKE, stroke_fill=(0, 0, 0, 255))          # 描边字
    img.save(out_png)
    return img_h


def _plain_sub(v, line, tmp, i, dur):
    """回退字幕：白/黄两段变色（不依赖 ASS）。"""
    import ass_render
    line, _ = ass_render.parse_marked(line)     # 去掉【】
    png_white = tmp / f"s{i}_w.png"
    png_hl = tmp / f"s{i}_h.png"
    sub_h = make_subtitle(line, str(png_white), color=(255, 255, 255, 255))
    make_subtitle(line, str(png_hl), color=HL_COLOR)
    t_hl = dur * HL_AT
    seg_white = ImageClip(str(png_white), duration=t_hl).fadein(SUB_FADE)
    seg_hl = ImageClip(str(png_hl), duration=dur - t_hl).fadeout(SUB_FADE)
    from moviepy.editor import concatenate_videoclips as cat_img
    sub = cat_img([seg_white, seg_hl])
    return CompositeVideoClip(
        [v, sub.set_position(("center", OUT_H - sub_h - SUB_BOTTOM))],
        size=(OUT_W, OUT_H))


def _merge_ass(segments, out_path):
    """把分段 ASS（各从 0 起）按各段起点平移时间戳，合并成一份全片 ASS。
    供 QC 字幕门禁读取：查相邻 cue 是否重叠、是否有多行（用户硬规格单行）。"""
    from ass_render import time_to_ass
    header, events = None, []
    for seg_path, start in segments:
        txt = Path(seg_path).read_text(encoding="utf-8", errors="replace")
        lines = txt.splitlines()
        if header is None:
            # 头部取第一段到 [Events] 的 Format 行为止（字体/样式/安全区全套）
            cut = next((i for i, l in enumerate(lines) if l.startswith("Dialogue:")), len(lines))
            header = "\n".join(lines[:cut])
        for l in lines:
            if not l.startswith("Dialogue:"):
                continue
            parts = l.split(",", 9)
            if len(parts) < 10:
                continue
            for idx in (1, 2):  # Start / End
                t = parts[idx].strip()
                try:
                    h, m, s = t.split(":")
                    parts[idx] = time_to_ass(int(h) * 3600 + int(m) * 60 + float(s) + start)
                except Exception:
                    pass
            events.append(",".join(parts))
    Path(out_path).write_text((header or "") + "\n" + "\n".join(events) + "\n",
                              encoding="utf-8")


def main():
    if len(sys.argv) < 3:
        print("Usage: python mix_cut.py <script.txt> <clips_dir> [shunxu|zhineng]")
        return 1

    script_path = Path(sys.argv[1])
    media_dir = Path(sys.argv[2])
    mode = sys.argv[3] if len(sys.argv) > 3 else "shunxu"
    # 视觉索引：文件名匹配不上时按画面内容选。
    # 命令行带 vision，或工作台传了 WB_VISION_INDEX 时加载。
    # 客户文案零配置（不带 #画面=）时靠它自动配画面，所以要主动加载。
    use_vision = "vision" in [a.lower() for a in sys.argv[3:]]
    import os as _os
    vpath = _os.environ.get("WB_VISION_INDEX") or None
    vindex = None
    has_desc = False
    if use_vision or vpath:
        try:
            import vision_match
            vindex = vision_match.load_index(vpath)
            if not vindex:
                print("[提示] 没有视觉索引，按画面自动配镜头跳过。请先跑「画面识别建索引」")
            else:
                # 索引里有 VL 画面描述 -> 用确定性要素匹配（看得懂具体场景）
                has_desc = any(it.get("desc") for it in vindex.get("items", []))
                tag = "画面描述语义匹配" if has_desc else "CLIP大类匹配"
                print(f"[视觉兜底] 已加载索引（{vindex.get('count')} 段），{tag}")
        except Exception as e:
            print("[提示] 视觉兜底不可用:", e)

    if not script_path.exists():
        print("[X] 找不到文案文件:", script_path)
        return 1
    if not media_dir.is_dir():
        print("[X] 找不到素材文件夹:", media_dir)
        return 1

    raw_lines = [l.strip() for l in script_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 首行 #场景= / #玩法= / #用途= 是配置，不参与配音和字幕（vlog_talk 也这么处理）
    # #用途=资料解读 只给 qc_script 跳过招商体检用，绝不能被当成一句正文配画面。
    scene_name = None
    style_name = None
    _CONFIG_PREFIX = ("#场景=", "#玩法=", "#用途=")
    while raw_lines and raw_lines[0].startswith(_CONFIG_PREFIX):
        head = raw_lines[0]
        if head.startswith("#场景="):
            scene_name = head.split("=", 1)[1].strip()
            import 字幕样式配置 as _subcfg
            if scene_name and scene_name not in _subcfg.SCENES:
                print(f"  [警告] #场景={scene_name} 不是合法场景，合法值：{','.join(_subcfg.SCENES)}；按模板默认处理")
                scene_name = None
            elif scene_name:
                print(f"字幕场景(单条覆盖): {scene_name}")
        elif head.startswith("#玩法="):
            style_name = head.split("=", 1)[1].strip()
            # 白名单校验：非法玩法值不静默落到默认（那样关键词高亮会失效却没人知道）
            import 字幕样式配置 as _subcfg
            if style_name and style_name not in _subcfg.STYLES:
                print(f"  [警告] #玩法={style_name} 不是合法玩法，合法值：{','.join(_subcfg.STYLES)}；按模板默认处理")
                style_name = None
            elif style_name:
                print(f"字幕玩法(单条覆盖): {style_name}")
        elif head.startswith("#用途="):
            print(f"用途标记: {head.split('=', 1)[1].strip()}（跳过招商体检）")
        raw_lines = raw_lines[1:]
    # 画面映射：文案里每段可用 #画面=关键词 指定该段素材（按文件名匹配）。
    # 让字幕和画面按语义一一对应，不靠顺序轮播，也不靠关键词瞎匹配。
    lines, shot_hints = [], []
    pending_shot = ""
    # 关键词自动标红：客户文案没写【】时自动挑该强调的名词/品牌/数字
    auto_kw_on = True
    try:
        import config_store
        auto_kw_on = config_store.load().get("subtitle", {}).get("auto_keyword", True)
    except Exception:
        pass
    for ln in raw_lines:
        if ln.startswith("#画面="):
            pending_shot = ln.split("=", 1)[1].strip()
            continue
        # 保险：任何漏在正文里的 #xxx= 配置行都不是台词，跳过。
        # 否则它会被当成一句正文配音+配画面，导致后面所有句子和画面整体错位一位。
        if ln.startswith("#") and "=" in ln:
            print(f"[跳过配置行] {ln[:40]}")
            continue
        if auto_kw_on and "【" not in ln:
            try:
                import auto_keyword
                marked, added = auto_keyword.mark(ln)
                if added:
                    print(f"[自动标红] {marked}")
                    ln = marked
            except Exception:
                pass
        lines.append(ln)
        shot_hints.append(pending_shot)
        pending_shot = ""
    has_shot_map = any(shot_hints)
    if has_shot_map:
        print(f"画面映射: 启用（{sum(1 for h in shot_hints if h)}/{len(shot_hints)} 段指定）")
    # 自动画面意图：没写 #画面= 的句子，从文案本身推断该配什么画面（客户零配置）
    auto_hints = {}
    if not has_shot_map or not all(shot_hints):
        try:
            import auto_hint
            for i, ln in enumerate(lines):
                if i < len(shot_hints) and shot_hints[i]:
                    continue   # 手写了 #画面= 的不用推断
                r = auto_hint.infer(ln)
                auto_hints[i] = r["hint"]
            if auto_hints:
                print(f"自动画面意图: {len(auto_hints)} 段没写 #画面=，已从文案推断")
                for i, h in list(auto_hints.items())[:3]:
                    print(f"   [{i+1}] {lines[i][:18]}... -> {h}")
        except Exception as e:
            print("[自动画面意图不可用]", e)
    rule_pairs = None   # 预计算在 clips 定义之后做
    if not lines:
        print("[X] 文案是空的")
        return 1
    clips = sorted([p for p in media_dir.iterdir() if p.suffix.lower() in VIDEO_EXT])
    if not clips:
        print("[X] 素材文件夹里没有视频")
        return 1

    # 有画面描述时，预计算确定性要素配对表（文案原句 vs 画面描述，规则算，不让 LLM 发挥）
    if has_desc and vindex:
        try:
            import re as _re, vl_match
            plain_sents = [_re.sub(r"[【】]", "", ln) for ln in lines]
            all_names = [c.name for c in clips]
            rule_pairs = vl_match.match(plain_sents, vindex,
                                        hints=[auto_hints.get(i, "") for i in range(len(lines))],
                                        candidate_files=all_names)
            print(f"[画面描述语义配对] {len(rule_pairs)} 句已配")
        except Exception as e:
            print("[画面描述语义配对不可用]", e)
            rule_pairs = None

    print(f"文案 {len(lines)} 段 / 素材 {len(clips)} 段 / 模式 {mode} / 输出 {OUT_W}x{OUT_H}")
    # 临时文件放工具箱内的短英文路径（AppData 临时目录含特殊字符，ffmpeg ass 滤镜会失败）
    tmp = Path(__file__).parent / "_tmp"
    tmp.mkdir(exist_ok=True)
    # 不主动删旧临时文件（避免触发系统批量删除保护）；各文件用固定名覆盖写即可
    import os as _os
    NO_SUB_VER = _os.environ.get("WB_NO_SUB_VERSION", "1").lower() in ("1", "true", "yes", "on")
    used, video_parts, audio_parts, clean_parts = [], [], [], []
    clip_use_count = {}   # 每段素材用了几次（错开取段用，避免总放开头）
    shot_plan = []   # 镜头决策表：每句的意图/素材/时间，供成片自检画面配对
    timeline = 0.0
    tts_failed = []   # 配音失败的句号——有缺句就不能出片归档（否则成片缺内容还报成功）
    ass_segments = []  # (分段ass路径, 该段在成片里的起点秒)——合并成全片ASS供QC验收字幕

    for i, line in enumerate(lines):
        import ass_render
        plain, _ = ass_render.parse_marked(line)   # 配音用纯文本，不念出【】
        print(f"[{i+1}/{len(lines)}] 配音: {plain[:30]}...")
        audio_path = tts_line(plain, str(tmp / f"a{i}.mp3"),
                              voice=VOICE, rate=VOICE_RATE, pitch=VOICE_PITCH)
        if not audio_path:
            tts_failed.append(i + 1)
            print(f"  [缺句] 第 {i+1} 句配音失败，本片不会归档", flush=True)
            continue
        # 音画同频：裁掉配音首尾静音，声音贴着画面起点，不再"画面先切声音后响"
        audio_path = strip_silence(audio_path)

        # 配画面：只看素材画面，不看文件名。
        # 意图词（#画面= 手写 或 自动推断）只用来选"画面类别"，不拿来匹配文件名——
        # 素材叫 a.mp4 也要照样配。有视觉索引走纯视觉匹配，没索引才顺序轮播兜底。
        hint = shot_hints[i] if i < len(shot_hints) else ""
        if not hint and i in auto_hints:
            hint = auto_hints[i]
        idx = None
        # 客户手写了 #画面= 的优先：显式指令 > 自动推断。按文件名子串锁定指定素材，
        # 不走语义配对（否则会把客户明确指定的画面覆盖掉）。
        explicit = shot_hints[i] if i < len(shot_hints) else ""
        if explicit:
            # 显式 #画面= 是客户的画面意图。先用视觉索引按"画面类别"匹配（认画面不认文件名）；
            # 没有索引时才用词要素匹配文件名兜底（整句子串 in 文件名会因写长句全落空，
            # 所以拆成 |/,/空格/顿号 分词、任一词命中即可）。都不中则明确告警。
            idx = None
            if vindex:
                try:
                    import vision_match
                    picked = vision_match.match(explicit, vindex,
                                                [clips[k].name for k in used],
                                                [c.name for c in clips])
                    if picked:
                        idx = next((k for k, c in enumerate(clips) if c.name == picked), None)
                except Exception:
                    pass
            if idx is None:
                import re as _re
                words = [w for w in _re.split(r"[|/,，、\s]+", explicit) if len(w) >= 2]
                idx = next((k for k, c in enumerate(clips)
                            if any(w in c.name for w in words)), None)
            if idx is not None:
                print(f"       [画面·客户指定] {explicit} -> {clips[idx].name}")
            else:
                print(f"       [警告] #画面={explicit} 没匹配到任何素材，本句退回自动配对（请检查素材或改写 #画面=）")
        # 没手写画面时，用画面描述语义配对（确定性规则，看得懂具体场景）
        if idx is None and rule_pairs and i < len(rule_pairs) and rule_pairs[i][0]:
            picked, ps = rule_pairs[i]
            idx = next((k for k, c in enumerate(clips) if c.name == picked), None)
            if idx is not None:
                reason = next((it.get("desc", "")[:30] for it in vindex.get("items", [])
                               if it["file"] == picked), "")
                print(f"       [画面匹配·语义] {plain} -> {picked}（{reason}，{ps}分）")
        if idx is None and hint and vindex:
            try:
                import vision_match
                used_names = [clips[k].name for k in used]
                picked = vision_match.match(hint, vindex, used_names,
                                            [c.name for c in clips])
                if picked:
                    idx = next((k for k, c in enumerate(clips) if c.name == picked), None)
                    if idx is not None:
                        cn = next((it.get("category_cn", "") for it in vindex.get("items", [])
                                   if it["file"] == picked), "")
                        print(f"       [画面匹配·CLIP] {hint} -> {picked}（识别为: {cn}）")
            except Exception as e:
                print("       [画面匹配失败]", e)
        # 只有上面所有「认画面」的路径都没命中（idx 仍 None）时才走兜底。
        # 以前先无条件 idx=i%len，再 `if hint: ... elif mode in 智能`——autohint 每句都给
        # 非空 hint，智能分支永远不执行，选「智能匹配」实际等同顺序轮播。
        # 注意：有视觉索引时上面已按画面配对，这里不会覆盖——只在没索引时按文件名兜底。
        if idx is None:
            if mode in ("智能", "zhineng"):
                idx = keyword_match(line, [c.name for c in clips])
                toks = re.findall(r"[\u4e00-\u9fa5]{2,}|[a-zA-Z]{2,}", line.lower())
                if idx in used or not any(t in clips[idx].name.lower() for t in toks):
                    idx = next((k for k in range(len(clips)) if k not in used), idx % len(clips))
                print(f"       [智能匹配·文件名兜底] {line[:12]} -> {clips[idx].name}")
            else:
                idx = i % len(clips)
        if hint:
            print(f"       [画面意图] {hint}")
        src = clips[idx]
        used.append(idx)
        print(f"       画面: {src.name}")

        audio = AudioFileClip(audio_path)
        dur = audio.duration
        # 记下这一句的意图/画面/时间，供出片后自检"字幕和画面对不对"
        shot_plan.append({
            "index": i + 1,
            "start": round(timeline, 2),
            "end": round(timeline + dur, 2),
            "text": plain,
            "intent": hint,
            "clip": src.name,
        })
        timeline += dur
        try:
            v = VideoFileClip(str(src)).without_audio()
        except Exception as e:
            print(f"  [画面读取失败] {src.name}: {e}")
            audio.close()
            continue

        # 节奏自动：同一素材被多次使用时错开取段，避免总看到开头同一帧（画面重复感）
        src_dur = v.duration
        n_use = clip_use_count.get(src.name, 0)
        clip_use_count[src.name] = n_use + 1
        if src_dur < dur:                          # 素材短就循环
            from moviepy.editor import concatenate_videoclips as cat
            v = cat([v] * (int(dur / src_dur) + 1))
            v = v.subclip(0, dur)
        else:
            # 起点：第1次用 0，第2次起往后错开（每步 1/3 素材长，且不超过可错开范围）
            max_offset = max(0.0, src_dur - dur)
            offset = min(n_use * src_dur / 3.0, max_offset)
            if offset > 0.1:
                v = v.subclip(offset, offset + dur)
                print(f"       [错开取段] {src.name} 从 {offset:.1f}s 起（第{n_use+1}次用）")
            else:
                v = v.subclip(0, dur)
        v = fit_clip(v)                            # 统一分辨率

        if USE_ASS:
            # 专业逐字高亮：Whisper 字级时间戳 -> ASS 卡拉OK -> libass 烧录
            print("       [专业逐字高亮字幕]")
            import ass_render
            raw = tmp / f"raw{i}.mp4"
            burned = tmp / f"burned{i}.mp4"
            v.write_videofile(str(raw), fps=FPS, codec="libx264", audio=False,
                              logger=None)
            # 音画同频关键：烧录/编码后的片段时长必须与配音 dur 精确一致。
            # ffmpeg 按 24fps 帧对齐，重编码后每段会比 dur 多 0.01~0.04s，
            # 直接拼接会让画面切点逐句往后漂（实测第7句晚0.23s），声音却准——就是"音画不同步"。
            # 这里把每段强制截到 dur，保证画面时间轴 = 音频时间轴。
            if NO_SUB_VER:
                clean_parts.append(VideoFileClip(str(raw)).subclip(0, dur))   # 无字幕原画
            try:
                ass_render.burn(str(raw), audio_path, line, 0, str(burned),
                                video_w=OUT_W, video_h=OUT_H,
                                scene_name=scene_name, style=SUB_STYLE,
                                template=SUB_TEMPLATE,
                                # 优先级：文案手写 #玩法= > 下拉玩法(settings.style) > 模板自带 style。
                                # 模板(如"经典大字")自带 bold-center，若不加这一层，下拉选的 box
                                # 会被模板 style 盖掉——用户白调。手写仍最高（README 单条覆盖承诺）。
                                style_override=style_name or SUB_STYLE, scene_override=scene_name)
                final_part = VideoFileClip(str(burned)).subclip(0, dur)
                video_parts.append(final_part)
                # 记下这段的字幕 ASS + 起点，稍后合并成全片 ASS 放成片旁，
                # 否则 QC 字幕检查恒 SKIP（烧录后没有独立 .ass 可查）。
                seg_ass = Path(str(burned)).with_suffix(".ass")
                if seg_ass.is_file():
                    ass_segments.append((seg_ass, shot_plan[-1]["start"]))
            except Exception as e:
                print(f"  [ASS烧录失败，回退普通字幕] {str(e)[:60]}")
                video_parts.append(_plain_sub(v, line, tmp, i, dur))
        else:
            video_parts.append(_plain_sub(v, line, tmp, i, dur))
        audio_parts.append(audio)

    if tts_failed:
        print(f"[X] {len(tts_failed)} 句配音失败（第 {','.join(map(str, tts_failed))} 句），不出片、不归档", flush=True)
        return 1
    if not video_parts:
        print("[X] 没有可拼接的片段")
        return 1

    print("拼接中...")
    final_video = concatenate_videoclips(video_parts, method="compose")
    from moviepy.editor import concatenate_audioclips
    final_audio = concatenate_audioclips(audio_parts)
    final = final_video.set_audio(final_audio)

    out = script_path.with_name(script_path.stem + "_final.mp4")
    final.write_videofile(str(out), fps=FPS, codec="libx264", audio_codec="aac",
                          ffmpeg_params=["-movflags", "+faststart", "-pix_fmt", "yuv420p"])
    print("[OK] 输出:", out)

    # 合并分段 ASS 成全片字幕文件放成片旁：QC 的字幕门禁（单行/重叠）才有据可查，
    # 不再因"烧录后无独立 .ass"恒 SKIP。
    if ass_segments:
        try:
            _merge_ass(ass_segments, out.with_suffix(".ass"))
            print("[OK] 全片字幕表:", out.with_suffix(".ass").name)
        except Exception as e:
            print(f"  [ASS合并失败] {str(e)[:60]}")

    # 镜头决策表：跟着成片存一份，出片后 QC 自检画面对配用
    import json as _json
    plan_path = out.with_name(out.stem + "_镜头表.json")
    try:
        plan_path.write_text(_json.dumps({
            "video": out.name,
            "total": round(timeline, 2),
            "source_clips": str(media_dir),   # 素材夹，供自检按画面描述核对（VL 配对精度）
            "shots": shot_plan,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[OK] 镜头决策表:", plan_path.name)
    except Exception as e:
        print("[镜头表写入失败]", e)

    # 先把主片和无字幕版都写出来，再对两个文件统一做同一套音频后处理。
    # 以前只有主片做 BGM 闪避、无字幕版完全裸音，而且全链路没有响度归一化——
    # 结果文案片响度 -19.6 LUFS，过不了自己的 QC 门禁（阈值偏离 >3LU 判 FAIL）。
    nosub = None
    if NO_SUB_VER and len(clean_parts) == len(audio_parts):
        print("额外输出无字幕版...")
        clean_video = concatenate_videoclips(clean_parts, method="compose")
        from moviepy.editor import concatenate_audioclips as cat_a
        clean_final = clean_video.set_audio(cat_a(audio_parts))
        nosub = out.with_name(out.stem + "_无字幕.mp4")
        clean_final.write_videofile(str(nosub), fps=FPS, codec="libx264", audio_codec="aac",
                                    ffmpeg_params=["-movflags", "+faststart", "-pix_fmt", "yuv420p"])
        print("[OK] 无字幕版:", nosub)

    # BGM + 人声闪避 + 响度归一化：主片、无字幕版一视同仁（复用 vlog_make 成熟实现）
    # 从 settings.json 的 vlog 段读配置，和 VLOG 链路共用唯一真相源
    _c = _cfg.load().get("vlog", {})
    _duck = _os.environ.get("WB_DUCK_BGM", str(_c.get("duck_bgm", True))).lower() in ("1", "true", "yes", "on")
    _norm = _os.environ.get("WB_LOUD_NORM", "1").lower() in ("1", "true", "yes", "on")
    _bgm_path = Path(__file__).parent / "vlog/bgm.mp3"
    try:
        import vlog_make
        _vol = float(_os.environ.get("WB_BGM_VOL", _c.get("bgm_vol", 0.15)))
        for tag, fp, dur in (("主片", out, final.duration),
                             ("无字幕版", nosub, clean_final.duration if nosub else 0)):
            if fp is None:
                continue
            if _duck and _bgm_path.exists():
                print(f"[{tag}] BGM: {_bgm_path.name} (音量 {_vol}, 人声闪避)")
                vlog_make.duck_bgm_mix(str(fp), str(_bgm_path), bgm_vol=_vol, duration=dur)
            if _norm:
                print(f"[{tag}] 响度归一化到 -14 LUFS")
                vlog_make.normalize_loudness(str(fp), -14)
    except Exception as e:
        print(f"  [音频后处理跳过] {str(e)[:80]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
