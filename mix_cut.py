# -*- coding: utf-8 -*-
"""智能混剪 v2：文案 + 多段素材 -> 统一分辨率 + 高级字幕 + 配音成片。
用法: python mix_cut.py <文案.txt> <素材文件夹> [顺序|智能]
每条文案：一行一段 -> 一句配音 + 一段画面 + 一条字幕。
"""
import sys
import os
import re
import asyncio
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
OUT_W, OUT_H = 1280, 720          # 统一输出分辨率（16:9）
FPS = 24
FONT_PATH = r"C:\Windows\Fonts\msyhbd.ttc"   # 微软雅黑粗体
FONT_SIZE = 62                    # 字号（抖音风偏大）
SUB_BOTTOM = 68                   # 字幕距底部像素
STROKE = 6                        # 描边粗细（抖音风粗描边）
SUB_FADE = 0.35                   # 字幕淡入淡出秒数
SUB_COLOR = (255, 235, 60, 255)   # 主色：抖音黄
HL_COLOR = (255, 255, 255, 255)   # 强调色：念到后半句变白（黄字里跳白更醒目）
HL_AT = 0.55                      # 从第 55% 时间开始变色
USE_ASS = True                    # 专业逐字高亮字幕（ASS+libass），需 ffmpeg_libass.exe
# ====================


def tts_line(text, out_audio, voice=None, rate=None, pitch=None, volume=None):
    """配音：优先 edge-tts（在线自然音色），失败自动切系统本地 Huihui（离线）。
    voice 指定音色；rate/pitch/volume 调自然度（如 rate='-8%'、pitch='-2Hz'）。
    不传则用默认值，保持原调用不变。返回实际音频路径，失败返回 None。"""
    import time
    # 本地 MeloTTS 引擎：更自然、离线；输出 wav（改后缀）
    if VOICE_ENGINE == "melo":
        import melo_tts
        wav_path = str(Path(out_audio).with_suffix(".wav"))
        got = melo_tts.synth(text, wav_path, speed=MELO_SPEED,
                             sdp_ratio=MELO_SDP, noise_scale=MELO_NOISE,
                             noise_scale_w=MELO_NOISE_W)
        return got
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
    if use_vision or vpath:
        try:
            import vision_match
            vindex = vision_match.load_index(vpath)
            if not vindex:
                print("[提示] 没有视觉索引，按画面自动配镜头跳过。请先跑「画面识别建索引」")
            else:
                print(f"[视觉兜底] 已加载索引（{vindex.get('count')} 段），按画面内容配镜头")
        except Exception as e:
            print("[提示] 视觉兜底不可用:", e)

    if not script_path.exists():
        print("[X] 找不到文案文件:", script_path)
        return 1
    if not media_dir.is_dir():
        print("[X] 找不到素材文件夹:", media_dir)
        return 1

    raw_lines = [l.strip() for l in script_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 首行 #场景= / #玩法= 是配置，不参与配音和字幕（vlog_talk 也这么处理）
    scene_name = None
    style_name = None
    while raw_lines and (raw_lines[0].startswith("#场景=") or raw_lines[0].startswith("#玩法=")):
        if raw_lines[0].startswith("#场景="):
            scene_name = raw_lines[0].split("=", 1)[1].strip()
            print(f"字幕场景: {scene_name}")
        elif raw_lines[0].startswith("#玩法="):
            style_name = raw_lines[0].split("=", 1)[1].strip()
            print(f"字幕玩法: {style_name}")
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
    if not lines:
        print("[X] 文案是空的")
        return 1
    clips = sorted([p for p in media_dir.iterdir() if p.suffix.lower() in VIDEO_EXT])
    if not clips:
        print("[X] 素材文件夹里没有视频")
        return 1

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

    for i, line in enumerate(lines):
        import ass_render
        plain, _ = ass_render.parse_marked(line)   # 配音用纯文本，不念出【】
        print(f"[{i+1}/{len(lines)}] 配音: {plain[:30]}...")
        audio_path = tts_line(plain, str(tmp / f"a{i}.mp3"),
                              voice=VOICE, rate=VOICE_RATE, pitch=VOICE_PITCH)
        if not audio_path:
            continue

        # 优先级：#画面= 显式映射 > 自动从文案推断 > 智能关键词 > 顺序轮播
        hint = shot_hints[i] if i < len(shot_hints) else ""
        if not hint and i in auto_hints:
            hint = auto_hints[i]
        if hint:
            # 支持 | 分隔多个候选关键词，按出现顺序逐个匹配文件名
            cands = [t.strip() for t in hint.split("|") if t.strip()]
            idx = None
            for t in cands:
                for k, c in enumerate(clips):
                    if k not in used and t in c.name:
                        idx = k
                        break
                if idx is not None:
                    break
            if idx is None:  # 候选都被用了：允许复用第一个命中的
                for t in cands:
                    for k, c in enumerate(clips):
                        if t in c.name:
                            idx = k
                            break
                    if idx is not None:
                        break
            if idx is None and vindex:
                # 文件名没命中 -> 按画面内容匹配（自动推断/乱命名素材靠这个）
                # 注意：有索引就用，不依赖命令行 vision 参数——客户文案零配置时也要能配画面
                try:
                    used_names = [clips[k].name for k in used]
                    picked = vision_match.match(hint, vindex, used_names,
                                                [c.name for c in clips])
                    if picked:
                        idx = next((k for k, c in enumerate(clips) if c.name == picked), None)
                        if idx is not None:
                            cn = next((it.get("category_cn", "") for it in vindex.get("items", [])
                                       if it["file"] == picked), "")
                            print(f"       [画面兜底] {hint} -> {picked}（识别为: {cn}）")
                except Exception as e:
                    print("       [画面兜底失败]", e)
            if idx is None:
                idx = i % len(clips)
            print(f"       [画面映射] {hint}")
        elif mode in ("智能", "zhineng"):
            idx = keyword_match(line, [c.name for c in clips])
            toks = re.findall(r"[\u4e00-\u9fa5]{2,}|[a-zA-Z]{2,}", line.lower())
            if idx in used or not any(t in clips[idx].name.lower() for t in toks):
                idx = next((k for k in range(len(clips)) if k not in used), idx % len(clips))
        else:
            idx = i % len(clips)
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
            if NO_SUB_VER:
                clean_parts.append(VideoFileClip(str(raw)))   # 无字幕原画
            try:
                ass_render.burn(str(raw), audio_path, line, 0, str(burned),
                                scene_name=scene_name, style=SUB_STYLE,
                                template=SUB_TEMPLATE)
                final_part = VideoFileClip(str(burned))
                video_parts.append(final_part)
            except Exception as e:
                print(f"  [ASS烧录失败，回退普通字幕] {str(e)[:60]}")
                video_parts.append(_plain_sub(v, line, tmp, i, dur))
        else:
            video_parts.append(_plain_sub(v, line, tmp, i, dur))
        audio_parts.append(audio)

    if not video_parts:
        print("[X] 没有可拼接的片段")
        return 1

    print("拼接中...")
    final_video = concatenate_videoclips(video_parts, method="compose")
    from moviepy.editor import concatenate_audioclips
    final_audio = concatenate_audioclips(audio_parts)
    final = final_video.set_audio(final_audio)

    out = script_path.with_name(script_path.stem + "_final.mp4")
    final.write_videofile(str(out), fps=FPS, codec="libx264", audio_codec="aac")
    print("[OK] 输出:", out)

    # 镜头决策表：跟着成片存一份，出片后 QC 自检画面对配用
    import json as _json
    plan_path = out.with_name(out.stem + "_镜头表.json")
    try:
        plan_path.write_text(_json.dumps({
            "video": out.name,
            "total": round(timeline, 2),
            "shots": shot_plan,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print("[OK] 镜头决策表:", plan_path.name)
    except Exception as e:
        print("[镜头表写入失败]", e)

    # BGM + 人声闪避：说话时压低音乐、停顿回升（复用 vlog_make 的成熟实现）
    # 从 settings.json 的 vlog 段读配置，和 VLOG 链路共用唯一真相源
    _c = _cfg.load().get("vlog", {})
    _duck = _os.environ.get("WB_DUCK_BGM", str(_c.get("duck_bgm", True))).lower() in ("1", "true", "yes", "on")
    _bgm_path = Path(__file__).parent / "vlog/bgm.mp3"
    if _duck and _bgm_path.exists():
        try:
            import vlog_make
            _vol = float(_os.environ.get("WB_BGM_VOL", _c.get("bgm_vol", 0.15)))
            dur = final.duration
            print(f"BGM: {_bgm_path.name} (音量 {_vol}, 人声闪避)")
            vlog_make.duck_bgm_mix(str(out), str(_bgm_path), bgm_vol=_vol, duration=dur)
        except Exception as e:
            print(f"  [BGM闪避跳过] {str(e)[:80]}")

    if NO_SUB_VER and len(clean_parts) == len(audio_parts):
        print("额外输出无字幕版...")
        clean_video = concatenate_videoclips(clean_parts, method="compose")
        from moviepy.editor import concatenate_audioclips as cat_a
        clean_final = clean_video.set_audio(cat_a(audio_parts))
        nosub = out.with_name(out.stem + "_无字幕.mp4")
        clean_final.write_videofile(str(nosub), fps=FPS, codec="libx264", audio_codec="aac")
        print("[OK] 无字幕版:", nosub)
    return 0


if __name__ == "__main__":
    sys.exit(main())
