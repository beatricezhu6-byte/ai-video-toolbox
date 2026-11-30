# -*- coding: utf-8 -*-
"""MeloTTS 韵律参数对比：固定语速，只调 sdp_ratio/noise_scale/noise_scale_w，
找出更像真人、更有起伏的组合。四档拼成一段对比样音。

sdp_ratio:     语调起伏程度，越高抑扬顿挫越明显（默认0.2偏平）
noise_scale:   语气丰富度/变化，越高越有情感但过高会飘
noise_scale_w: 节奏/停顿变化，影响断句的自然感
"""
import os, subprocess, sys
from pathlib import Path
HERE = Path(__file__).parent.parent
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("NLTK_ALLOW_PROXIED_URLOPEN", "1")
sys.path.insert(0, str(HERE))

TEXT = (
    "抖音支付！一张码，全搞定！"
    "微信、支付宝、抖音、银联，四大平台，全覆盖！"
    "顾客扫一下就付款，习惯都不用改，方便！"
)
# (名字, sdp, noise, noise_w, speed)
LEVELS = [
    ("A_当前默认", 0.2, 0.6, 0.8, 1.15),
    ("B_轻重起伏", 0.5, 0.7, 0.9, 1.12),
    ("C_情感丰富", 0.7, 0.8, 1.0, 1.12),
    ("D_抑扬最强", 0.9, 0.9, 1.1, 1.10),
]
FF = HERE / "ffmpeg_libass.exe"
if not FF.exists():
    import glob
    FF = Path(glob.glob(str(HERE / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0])

from melo.api import TTS
print("[加载模型]", flush=True)
m = TTS(language="ZH", device="cpu")
spk = m.hps.data.spk2id["ZH"]
out = HERE / "_tts"
wavs = []
for name, sdp, ns, nsw, spd in LEVELS:
    raw = out / f"prosody_{name}_raw.wav"
    dst = out / f"prosody_{name}.wav"
    m.tts_to_file(TEXT, spk, str(raw), sdp_ratio=sdp, noise_scale=ns,
                  noise_scale_w=nsw, speed=spd)
    # 统一响度，避免对比时受音量干扰
    filt = "loudnorm=I=-16:TP=-1.5:LRA=7,acompressor=threshold=-18dB:ratio=2:attack=15:release=120"
    subprocess.run([str(FF), "-y", "-i", str(raw), "-af", filt,
                    "-ar", "44100", "-ac", "1", str(dst)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # 每段前面加 0.6s 静音当分隔
    gap = out / f"gap_{name}.wav"
    subprocess.run([str(FF), "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
                    "-t", "0.6", str(gap)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    wavs += [gap, dst]
    print(f"[OK] {name} sdp={sdp} ns={ns} nsw={nsw} speed={spd}", flush=True)

concat = out / "_prosody_concat.txt"
with open(concat, "w", encoding="utf-8") as f:
    for w in wavs:
        f.write(f"file '{w}'\n")
merged = HERE / "projects" / "样音_韵律四档对比.wav"
subprocess.run([str(FF), "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
                "-c", "copy", str(merged)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
# 顺带出 mp3 方便试听
subprocess.run([str(FF), "-y", "-i", str(merged), "-codec:a", "libmp3lame", "-q:a", "2",
                str(merged.with_suffix(".mp3"))], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("[完成]", merged.with_suffix(".mp3"), flush=True)
