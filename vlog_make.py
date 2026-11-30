# -*- coding: utf-8 -*-
"""vlog 模式：一堆素材 -> 竖直屏成片（自动排序+原声+BGM+转场）。
用法: python vlog_make.py [素材文件夹] [输出名]
默认素材文件夹 = vlog/clips，输出 = vlog/vlog_final.mp4

可选配置（脚本顶部）：
  VERTICAL   True=竖屏9:16 / False=横屏原比例
  KEEP_AUDIO True=保留素材原声 / False=静音
  BGM_VOL    背景音乐音量(0~1)
  TRANSITION 转场秒数(0=硬切)
  MAX_CLIP   单段最长秒数(超了截取前段)
  SORT_BY    'time'=拍摄时间/修改时间 / 'name'=文件名
"""
import sys
import os
import glob
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image
if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.LANCZOS
from moviepy.editor import (
    VideoFileClip, AudioFileClip, CompositeAudioClip,
    concatenate_videoclips,
)

# ===== 可调参数 =====
# 默认值统一从 settings.json 读（唯一真相源）；命令行/环境变量传的值优先。
import config_store as _cfg
_C = _cfg.load().get("vlog", {})

VERTICAL = True          # 竖屏 9:16（1080x1920）；False=保持素材横屏比例
OUT_W, OUT_H = 1080, 1920
FPS = 30
KEEP_AUDIO = True        # 保留每段素材原声
BGM_VOL = _C.get("bgm_vol", 0.15)       # BGM 音量（垫在原声下）
TRANSITION = _C.get("transition", 0.5)  # 片段间叠化转场秒数，0=硬切
MAX_CLIP = _C.get("max_clip", 15)       # 单段素材最长秒数（0=不限制）
SORT_BY = _C.get("sort_by", "time")     # time=拍摄时间 / name=文件名
FADE_IN = 0.5            # 开头淡入
FADE_OUT = 0.8           # 结尾淡出
SMART_CROP = _C.get("smart_crop", True)   # 智能裁剪：跟着人脸走
AUTO_TRIM = _C.get("auto_trim", False)    # 自动剔除长静音段
LOUDNESS_NORM = _C.get("loud_norm", True) # 响度统一到 -14 LUFS
TARGET_LUFS = -14
DUCK_BGM = _C.get("duck_bgm", True)       # 人声出现时 BGM 自动压低（sidechain 闪避）
SILENCE_PAD = _C.get("silence_pad", 0.15) # 切点两侧留白秒数（防切掉字词起始音）
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}
# ====================

# 环境变量覆盖（工作台 UI 传参；命令行直接跑时用 settings.json 的值）
def _env(name, cast, default):
    v = os.environ.get(name)
    if v is None or v == "":
        return default
    try:
        return cast(v)
    except Exception:
        return default

BGM_VOL = _env("WB_BGM_VOL", float, BGM_VOL)
TRANSITION = _env("WB_TRANSITION", float, TRANSITION)
MAX_CLIP = _env("WB_MAX_CLIP", float, MAX_CLIP)
SORT_BY = os.environ.get("WB_SORT_BY", SORT_BY)
SMART_CROP = _env("WB_SMART_CROP", lambda x: x.lower() in ("1","true","yes","on"), SMART_CROP)
AUTO_TRIM = _env("WB_AUTO_TRIM", lambda x: x.lower() in ("1","true","yes","on"), AUTO_TRIM)
LOUDNESS_NORM = _env("WB_LOUD_NORM", lambda x: x.lower() in ("1","true","yes","on"), LOUDNESS_NORM)
DUCK_BGM = _env("WB_DUCK_BGM", lambda x: x.lower() in ("1","true","yes","on"), DUCK_BGM)


def get_ffmpeg():
    here = Path(__file__).parent
    full = here / "ffmpeg_libass.exe"
    if full.exists():
        return str(full)
    return glob.glob(str(here / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0]


def shot_time(p):
    """取素材拍摄时间：优先 EXIF/元数据，退回文件修改时间。"""
    try:
        r = subprocess.run(
            [get_ffmpeg(), "-i", str(p)],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        from datetime import datetime, timezone
        info = r.stderr.decode("utf-8", "replace")
        for line in info.splitlines():
            if "creation_time" in line:
                # ffmpeg 输出形如：  creation_time   : 2026-11-17T02:10:21.000000Z
                # split 后 raw 是 ": 2026-..."，必须去掉冒号，否则 fromisoformat 必失败、
                # "按拍摄时间排序"从未生效。同时统一返回 float——成功分支 float、
                # 失败分支 str 会在混合素材上让 sorted 抛 TypeError。
                raw = line.split("creation_time", 1)[1].strip().lstrip(":").strip()
                try:
                    dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    return float(dt.timestamp())
                except Exception:
                    break
    except Exception:
        pass
    return float(p.stat().st_mtime)


def sort_clips(files):
    if SORT_BY == "name":
        return sorted(files)
    return sorted(files, key=shot_time)


def video_rotation(path):
    """读手机拍摄素材的 rotation 元数据（0/90/180/270），用 PyAV，不额外装 ffprobe。
    手机竖拍常把画面存成横向 + rotation=90，不读它成片会躺倒。"""
    try:
        import av
        with av.open(str(path)) as c:
            for s in c.streams:
                if s.type != "video":
                    continue
                sd = getattr(s, "side_data", {}) or {}
                for k in ("Display Matrix", "rotation"):
                    if k in sd:
                        r = int(sd[k]) if k == "rotation" else int(getattr(sd[k], "rotation", 0))
                        return r % 360
                # 退路：从 display matrix 的 3x3 数据推角度
                dm = sd.get("Display Matrix")
                if dm is not None:
                    data = getattr(dm, "matrix", None)
                    if data and len(data) >= 4:
                        import math
                        a = math.degrees(math.atan2(float(data[1]), float(data[0])))
                        return int(round(a)) % 360
    except Exception:
        pass
    return 0


def fit_frame(v, path=None):
    """统一到输出尺寸。
    - 先按 rotation 元数据转正（手机竖拍常存成横画幅 + rotation=90）。
    - 方向匹配（宽高比差异<=15%）：等比铺满 + 居中裁剪，画面不留边。
    - 方向冲突（如 16:9 片里放 9:16 素材）：模糊铺底 + 原画完整居中，
      少数方向素材不再被硬裁掉画面（老大要求"竖素材完整可见、不变形"）。
    """
    # rotation 转正：90/270 交换宽高，180 直接翻
    rot = video_rotation(path) if path else 0
    if rot:
        v = v.rotate(rot, expand=True)
    vw, vh = v.size
    src_ratio = vw / vh if vh else 1
    out_ratio = OUT_W / OUT_H
    diff = abs(src_ratio - out_ratio) / max(src_ratio, out_ratio)
    if diff <= 0.15:
        # 方向接近：等比铺满居中裁（原来的行为，不变形不留边）
        scale = max(OUT_W / vw, OUT_H / vh)
        nw, nh = int(vw * scale), int(vh * scale)
        v = v.resize((nw, nh))
        x, y = (nw - OUT_W) // 2, (nh - OUT_H) // 2
        return v.crop(x1=x, y1=y, x2=x + OUT_W, y2=y + OUT_H)
    # 方向冲突：背景铺满+模糊，前景等比缩小完整居中（contain）
    from moviepy.editor import CompositeVideoClip
    scale_bg = max(OUT_W / vw, OUT_H / vh)
    bg = v.resize((int(vw * scale_bg), int(vh * scale_bg)))
    bg = bg.crop(x1=(bg.w - OUT_W) // 2, y1=(bg.h - OUT_H) // 2,
                 x2=(bg.w - OUT_W) // 2 + OUT_W, y2=(bg.h - OUT_H) // 2 + OUT_H)
    # 降采样再放大 = 天然模糊，无需额外依赖（把背景虚化，前景才突出）
    bg = bg.resize((max(2, OUT_W // 12), max(2, OUT_H // 12))).resize((OUT_W, OUT_H))
    scale_fg = min(OUT_W / vw, OUT_H / vh)
    fg = v.resize((max(1, int(vw * scale_fg)), max(1, int(vh * scale_fg))))
    fg = fg.set_position(("center", "center"))
    print(f"       [混方向] 原画 {vw}x{vh} 方向差异 {diff:.0%}，模糊铺底+原画居中")
    return CompositeVideoClip([bg, fg], size=(OUT_W, OUT_H))


def smart_crop(v, fps=None):
    """智能裁剪：检测人脸，裁剪框跟着人物走（不是死居中），带平滑防抖。
    检测每隔 N 帧做一次，中间线性插值，避免逐帧检测太慢。"""
    import cv2
    vw, vh = v.size
    scale = max(OUT_W / vw, OUT_H / vh)
    nw, nh = int(vw * scale), int(vh * scale)
    v = v.resize((nw, nh))
    if nw <= OUT_W:                       # 宽度刚好，没得移动，直接居中
        return v.crop(x1=(nw-OUT_W)//2, y1=(nh-OUT_H)//2,
                      x2=(nw-OUT_W)//2+OUT_W, y2=(nh-OUT_H)//2+OUT_H)

    total = int(v.duration * (fps or v.fps or 24))
    sample_step = max(1, int((fps or v.fps or 24) * 0.5))   # 每0.5秒检测一次
    cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    centers = {}
    for fi in range(0, total, sample_step):
        t = min(fi / (fps or v.fps or 24), v.duration - 0.01)
        try:
            frame = v.get_frame(t)
            gray = cv2.cvtColor(frame, cv2.COLOR_RGB2GRAY)
            faces = cascade.detectMultiScale(gray, 1.15, 4, minSize=(40, 40))
            if len(faces):
                # 取最大的人脸
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                centers[fi] = x + w / 2
        except Exception:
            pass

    center0 = nw / 2
    if not centers:
        print("    [未检测到人物，用居中裁剪]")
        return v.crop(x1=(nw-OUT_W)//2, y1=(nh-OUT_H)//2,
                      x2=(nw-OUT_W)//2+OUT_W, y2=(nh-OUT_H)//2+OUT_H)

    keys = sorted(centers)
    vals = [centers[k] for k in keys]
    max_x = nw - OUT_W

    def crop_at(t):
        fi = t * (fps or v.fps or 24)
        # 线性插值出当前帧的人脸中心
        if fi <= keys[0]:   cx = vals[0]
        elif fi >= keys[-1]: cx = vals[-1]
        else:
            for a, b in zip(keys, keys[1:]):
                if a <= fi <= b:
                    r = (fi - a) / (b - a) if b > a else 0
                    cx = centers[a] * (1 - r) + centers[b] * r
                    break
        x = int(max(0, min(max_x, cx - OUT_W / 2)))
        y = (nh - OUT_H) // 2
        return v.get_frame(t)[y:y+OUT_H, x:x+OUT_W]

    from moviepy.editor import VideoClip
    out = VideoClip(crop_at, duration=v.duration)
    out.fps = fps or v.fps or 24
    # 关键：crop_at 造的新 VideoClip 默认不带音频，必须把原声挂回去，
    # 否则开了人脸跟踪后原声丢失（闪避模式下 BGM 不再走 moviepy 混，就会彻底没声音）
    if v.audio is not None:
        out = out.set_audio(v.audio)
    print(f"    [人脸跟踪裁剪: 检测 {len(centers)} 个点]")
    return out


def find_silent_ranges(audio_path, min_silence=2.0, noise_db=-35):
    """用 ffmpeg silencedetect 找出静音区间 [(start,end),...]。"""
    ff = get_ffmpeg()
    r = subprocess.run(
        [ff, "-i", str(audio_path), "-af",
         f"silencedetect=noise={noise_db}dB:d={min_silence}",
         "-f", "null", "-"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    info = r.stderr.decode("utf-8", "replace")
    starts = [float(x) for x in __import__("re").findall(r"silence_start: ([\d.]+)", info)]
    ends = [float(x) for x in __import__("re").findall(r"silence_end: ([\d.]+)", info)]
    return list(zip(starts, ends))


def trim_silence(v, min_silence=2.0, noise_db=-35, keep_edge=0.5):
    """剔除素材中部的长静音段，保留头尾各0.5秒呼吸余量（只剔>=2秒长静音，0.3秒换气不停）。
    短于3秒的碎段丢弃，避免切出没上下文的废片。整段静音则原样返回。"""
    import tempfile
    if v.audio is None:
        return v
    # 把音频导出临时文件供检测
    tmp = Path(__file__).parent / "vlog/_tmp" / f"detect_{id(v)}.wav"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    try:
        v.audio.write_audiofile(str(tmp), fps=16000, logger=None)
    except Exception:
        return v
    ranges = find_silent_ranges(tmp, min_silence, noise_db)
    try: tmp.unlink()
    except Exception: pass
    if not ranges:
        return v

    # 计算要保留的区间：静音段前后各留 keep_edge 秒
    cuts = []
    prev_end = 0.0
    for s, e in ranges:
        cut_start = max(prev_end, s - keep_edge)
        if cut_start > prev_end + 0.3:
            cuts.append((prev_end, cut_start))
        prev_end = min(v.duration, e + keep_edge)
    if prev_end < v.duration - 0.3:
        cuts.append((prev_end, v.duration))

    if not cuts or len(cuts) == 1 and abs(cuts[0][1] - cuts[0][0] - v.duration) < 0.5:
        return v

    # 帖子规则：片段>=3秒才有完整语义，丢弃过短碎段（首尾段即使短也保留）
    filtered = []
    for i, (a, b) in enumerate(cuts):
        if b - a >= 3.0 or i == 0 or i == len(cuts) - 1:
            filtered.append((a, b))
    if not filtered:
        return v
    cuts = filtered

    total_keep = sum(b - a for a, b in cuts)
    if total_keep < v.duration * 0.3:   # 保留不足30%，可能整段静音，别剪
        return v

    from moviepy.editor import concatenate_videoclips
    pieces = [v.subclip(a, b) for a, b in cuts]
    print(f"    [剔除静音 {len(ranges)} 处, {v.duration:.1f}s->{total_keep:.1f}s, 保留{len(pieces)}段]")
    return concatenate_videoclips(pieces, method="chain")


def duck_bgm_mix(video_path, bgm_path, bgm_vol=0.15, duration=None):
    """人声闪避 BGM：说话时把音乐压低，停顿时回升。
    ffmpeg sidechaincompress：0:v 原声作 sidechain 触发，1:a BGM 被压。
    成功后原地替换视频，返回 True。"""
    ff = get_ffmpeg()
    tmp = Path(video_path).with_name("_duck_tmp.mp4")
    # 原声 [0:a] 复制两份：一份最终输出，一份作 sidechain 检测
    # BGM [1:a] 循环到片长、调音量、被 sidechain 压低后与原声 amix
    filt = (f"[0:a]asplit=2[vo][sc];"
            f"[1:a]aloop=loop=-1:size=2e9,atrim=0:{duration:.3f},volume={bgm_vol}[bgraw];"
            f"[bgraw][sc]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=300:makeup=1[bgduck];"
            f"[vo][bgduck]amix=inputs=2:duration=first:normalize=0,atrim=0:{duration:.3f}[aout]")
    cmd = [ff, "-y", "-i", str(video_path), "-stream_loop", "-1", "-i", str(bgm_path),
           "-filter_complex", filt, "-map", "0:v", "-map", "[aout]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest",
           "-movflags", "+faststart", str(tmp)]   # 重封装会抹掉 faststart，这里补回
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    # 必须 returncode==0 且产物有效才替换：以前只看 tmp 存在，
    # ffmpeg 失败留下的半成品临时文件会覆盖原本好的成片。
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 100000:
        os.replace(str(tmp), str(video_path))
        print("  [OK] 人声闪避完成")
        return True
    print("  [闪避失败，保留原混音]", r.stderr.decode("utf-8", "replace")[-200:])
    try:
        if tmp.exists(): tmp.unlink()
    except Exception:
        pass
    return False


def normalize_loudness(video_path, target=-14):
    """EBU R128 响度归一化（loudnorm 两步法），精确拉到目标 LUFS。
    第一步测量 -> 第二步带 measured_* 精确归一化，原地替换音轨。"""
    ff = get_ffmpeg()
    import json, re
    # 第一步：测量原始响度
    r = subprocess.run(
        [ff, "-i", str(video_path), "-af",
         "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json",
         "-f", "null", "-"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    info = r.stderr.decode("utf-8", "replace")
    m = re.search(r"\{\s*\"input_i\"\s*:.*?\}", info, re.S)
    if not m:
        print("  [响度测量失败，跳过]")
        return False
    try:
        st = json.loads(m.group(0))
        af = (f"loudnorm=I={target}:TP=-1.5:LRA=11:"
              f"measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
              f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:"
              f"offset={st['target_offset']}:print_format=summary")
    except Exception as e:
        print(f"  [响度参数解析失败] {e}")
        return False
    # 第二步：精确应用
    tmp = Path(video_path).with_name("_loud_tmp.mp4")
    r = subprocess.run(
        [ff, "-y", "-i", str(video_path), "-af", af,
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-movflags", "+faststart", str(tmp)],   # 重封装会抹掉 faststart，这里补回
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 100000:
        os.replace(str(tmp), str(video_path))
        return True
    print("  [响度归一化失败]", r.stderr.decode("utf-8", "replace")[-200:])
    return False


def main():
    global VERTICAL, OUT_W, OUT_H, TRANSITION
    args = sys.argv[1:]
    # EDL 模式：--make-edl（只出决策表）/ --from-edl <json>（只按表渲染）
    make_edl = "--make-edl" in args
    from_edl = None
    if "--from-edl" in args:
        i = args.index("--from-edl")
        from_edl = args[i + 1] if i + 1 < len(args) else None
    args = [a for a in args if a not in ("--make-edl", "--from-edl") and a != from_edl]

    media_dir = Path(args[0]) if len(args) > 0 else Path(__file__).parent / "vlog/clips"
    out_name = args[1] if len(args) > 1 else "vlog_final.mp4"
    # 第3个参数：方向 vertical(竖屏9:16) / horizontal(横屏16:9)，默认竖屏
    orient = args[2] if len(args) > 2 else "vertical"
    if orient.lower() in ("horizontal", "h", "横屏", "横"):
        VERTICAL, OUT_W, OUT_H = False, 1920, 1080
    else:
        VERTICAL, OUT_W, OUT_H = True, 1080, 1920
    stem, ext = os.path.splitext(out_name)
    if not VERTICAL and "horizontal" not in stem:
        out_name = stem + "_horizontal" + ext
    out = Path(__file__).parent / "vlog" / out_name

    # EDL：只生成决策表，不渲染（人改完再 --from-edl）
    if make_edl:
        if not media_dir.is_dir():
            print(f"[X] 素材文件夹不存在或不是文件夹: {media_dir}")
            return 1
        import edl as _edl
        files = [p for p in media_dir.iterdir() if p.suffix.lower() in VIDEO_EXT]
        e = _edl.build_from_sources(sorted(files),
                                    {"folder": str(media_dir), "orient": orient,
                                     "max_clip": MAX_CLIP, "transition": TRANSITION},
                                    max_clip=MAX_CLIP)
        p = _edl.save(e)
        print(f"[OK] 决策表已生成: {p} ({len(e['clips'])}段)")
        print("改里面每段的 in/out/keep，再用「按决策表渲染」出片。")
        return 0

    # EDL：只按表渲染，不再自己决策切点
    if from_edl:
        import edl as _edl
        e = _edl.load(from_edl)
        segs = _edl.active_clips(e)
        if not segs:
            print("[X] 决策表里没有可渲染的片段（keep 全 false 或区间无效）")
            return 1
        # 决策表是唯一真相源：方向/转场从表里的 params 读，不被 CLI 位置参数或 settings 覆盖。
        # 以前表记横屏却按 CLI 竖屏渲染、表里转场没用，改表改不动成片。
        p = e.get("params") or {}
        e_orient = str(p.get("orient", "")).lower()
        if e_orient in ("horizontal", "h", "横屏", "横"):
            VERTICAL, OUT_W, OUT_H = False, 1920, 1080
        elif e_orient in ("vertical", "v", "竖屏", "竖"):
            VERTICAL, OUT_W, OUT_H = True, 1080, 1920
        if "transition" in p:
            try:
                TRANSITION = float(p["transition"])
            except Exception:
                pass
        # 输出文件名随表的方向重算（横屏加 _horizontal，让工作台按名识别）
        stem, ext = os.path.splitext(out_name)
        base = stem[:-11] if stem.endswith("_horizontal") else stem
        out_name = base + ("" if VERTICAL else "_horizontal") + ext
        out = Path(__file__).parent / "vlog" / out_name
        print(f"按决策表渲染: {from_edl} / {len(segs)}段 / 方向={'横屏' if not VERTICAL else '竖屏'} / 转场={TRANSITION}s")
    else:
        segs = None

    if not media_dir.is_dir() and not from_edl:
        print("[X] 找不到素材文件夹:", media_dir)
        return 1
    # 默认只扫顶层（素材夹出片按夹隔离，不串到子夹）；
    # 新手一键出片设 WB_RECURSE=1 时递归扫子文件夹——one_click 用 rglob 认出子夹素材，
    # 这里必须一致，否则会报"没有视频"却让上游误判成功。
    import os as _os
    recurse = _os.environ.get("WB_RECURSE", "").lower() in ("1", "true", "yes", "on")
    if media_dir.is_dir():
        it = media_dir.rglob("*") if recurse else media_dir.iterdir()
        files = [p for p in it if p.is_file() and p.suffix.lower() in VIDEO_EXT]
        # 递归模式要和新手投料口 one_click.py 的过滤一致（>100KB），
        # 否则 one_click 报"找到 N 段"、这里却多扫进小文件，两边对不上。
        if recurse:
            files = [p for p in files if p.stat().st_size > 100000]
    else:
        files = []
    if not files and not from_edl:
        print("[X] 素材文件夹里没有视频")
        return 1

    clips = sort_clips(files)
    if not from_edl:
        print(f"素材 {len(clips)} 段 / 排序={SORT_BY} / 竖屏={VERTICAL} / 原声={KEEP_AUDIO}")
        for i, c in enumerate(clips):
            print(f"  {i+1}. {c.name}")
    # 素材体检：VFR 会在源端造成音画漂移（成片输出已强制CFR不受影响，此处只提醒）
    try:
        import media_probe
        bad = media_probe.check_sources(str(media_dir))
        for name, note in bad:
            print(f"  [素材提醒] {name}: {note}")
    except Exception:
        pass

    tmp_dir = Path(__file__).parent / "vlog/_tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    # 不主动删旧临时文件（避免触发系统批量删除保护）；固定名覆盖写即可

    # 统一成 [(源文件, 入点, 出点, 说明)]；普通模式=整段，EDL 模式=按表
    if from_edl:
        work = segs
    else:
        work = [(str(c), 0.0, None, "") for c in clips]

    parts = []
    raw_clips = []   # 每段源 clip 句柄，写出后统一 close（段数多时避免句柄/内存线性涨）
    for i, (src, a, b, reason) in enumerate(work):
        srcp = Path(src)
        print(f"[{i+1}/{len(work)}] 处理 {srcp.name} [{a:.1f}-{b if b is not None else 'end'}] {reason}")
        # 逐段 try：一段素材打不开/损坏不该让整批失败，也不该默默跳过——
        # 明确报出是哪一段，用户才知道去换哪段素材。
        try:
            v = VideoFileClip(str(srcp))
            raw_clips.append(v)
            if not KEEP_AUDIO:
                v = v.without_audio()
            # 切点：EDL 用表里的入出点；普通模式用 max_clip
            if from_edl:
                v = v.subclipped(max(0, a), min(v.duration, b)) if hasattr(v, "subclipped") else v.subclip(max(0, a), min(v.duration, b))
            elif MAX_CLIP > 0 and v.duration > MAX_CLIP:
                v = v.subclip(0, MAX_CLIP)
            if AUTO_TRIM and not from_edl:
                v = trim_silence(v)
            if VERTICAL and SMART_CROP:
                v = smart_crop(v, fps=FPS)   # 竖屏+人脸跟踪
            else:
                v = fit_frame(v, str(srcp))  # 传路径以读 rotation + 判断方向是否冲突
            parts.append(v)
        except Exception as e:
            print(f"  [跳过坏素材] 第 {i+1} 段 {srcp.name} 打不开：{str(e)[:100]}")

    if not parts:
        print("[X] 所有素材都打不开，没有可拼接的片段")
        for c in raw_clips:
            try: c.close()
            except Exception: pass
        return 1
    print("拼接 + 转场中...")
    # 转场秒数上限：不超过最短片段的 1/3，否则短段会被叠化吞掉（画面突然跳/片长变短）。
    trans = TRANSITION
    if trans > 0 and len(parts) > 1:
        try:
            min_dur = min(p.duration for p in parts if p.duration > 0)
            cap = min_dur / 3.0
            if trans > cap:
                print(f"  [转场收敛] 设定 {TRANSITION}s 超过最短段 {min_dur:.1f}s 的1/3，改用 {cap:.2f}s")
                trans = cap
        except Exception:
            pass
    if trans > 0 and len(parts) > 1:
        # 用 padding 模式 concatenate，配合每段首景做交叉叠化
        final_video = concatenate_videoclips(parts, method="compose", padding=-trans)
    else:
        final_video = concatenate_videoclips(parts, method="chain")
    final_video = final_video.set_fps(FPS)

    # 音频：原声 + BGM 混音
    # 闪避模式：原声单独作为视频音轨写出，BGM 用 ffmpeg sidechain 后处理压低，
    # 这样说话时音乐自动小声、停顿时回升（moviepy 的 CompositeAudioClip 做不到动态闪避）。
    # 关键：必须用 concatenate 之后 final_video.audio（各段已按时间顺序排好 start），
    # 不能用 parts 里各段的 p.audio——它们的 start 都是 0，CompositeAudioClip 会把
    # 多段原声全叠在 0 秒，播到最长单段之后就没声了（受控测试：440/880Hz 同时响+尾部静音）。
    audios = []
    if KEEP_AUDIO and final_video.audio is not None:
        audios.append(final_video.audio)
    bgm_path = media_dir.parent / "bgm.mp3"
    if not bgm_path.exists():
        bgm_path = Path(__file__).parent / "vlog/bgm.mp3"
    has_bgm = bgm_path.exists()
    duck_done = False
    # BGM 独立于原声开关：以前所有 BGM 逻辑都在 `if audios:` 里，
    # KEEP_AUDIO=False（不要原声）时连 BGM 也没了——其实这种片子更该有配乐。
    if has_bgm and DUCK_BGM and audios:
        # 有原声：只放原声；BGM 留到写出后用 ffmpeg sidechain 闪避混
        mixed = CompositeAudioClip(audios).set_duration(final_video.duration)
    elif has_bgm:
        # 无原声或不开闪避：BGM 固定音量直接混
        print(f"BGM: {bgm_path.name} (音量 {BGM_VOL}, 固定混音)")
        bgm = AudioFileClip(str(bgm_path)).volumex(BGM_VOL)
        bgm = bgm.audio_loop(duration=final_video.duration)
        clip_list = audios + [bgm]
        mixed = CompositeAudioClip(clip_list).set_duration(final_video.duration)
    elif audios:
        mixed = CompositeAudioClip(audios).set_duration(final_video.duration)
    else:
        mixed = None
    if mixed is not None:
        final_video = final_video.set_audio(mixed)

    # 开头淡入 结尾淡出
    if FADE_IN > 0:
        final_video = final_video.fadein(FADE_IN)
    if FADE_OUT > 0:
        final_video = final_video.fadeout(FADE_OUT)

    out.parent.mkdir(parents=True, exist_ok=True)
    print("写出:", out)
    # +faststart 把 moov 移到文件头（网页/平台首帧秒开）；yuv420p 兼容所有播放器。
    final_video.write_videofile(str(out), fps=FPS, codec="libx264",
                                audio_codec="aac", preset="medium",
                                ffmpeg_params=["-movflags", "+faststart", "-pix_fmt", "yuv420p"])
    # 释放素材句柄：段数多时 moviepy 的解码器/内存会线性涨，写出完就可以关了
    for c in raw_clips:
        try: c.close()
        except Exception: pass
    try: final_video.close()
    except Exception: pass

    # 人声闪避 BGM：sidechaincompress——以原声为 sidechain，说话时压低 BGM，
    # 停顿时回升。参考 FFmpeg 官方 sidechaincompress + 实测参数 ratio=8/release=300ms。
    if has_bgm and DUCK_BGM and audios:
        print(f"BGM 人声闪避中: {bgm_path.name} (底噪音量 {BGM_VOL}, 说话时压低)")
        duck_done = duck_bgm_mix(out, bgm_path, BGM_VOL, final_video.duration)

    # 响度统一（多段素材/BGM 音量拉平到标准）
    if LOUDNESS_NORM:
        print("响度统一中...")
        if normalize_loudness(out, TARGET_LUFS):
            print(f"  已归一化到 {TARGET_LUFS} LUFS")

    print("[OK] 完成:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
