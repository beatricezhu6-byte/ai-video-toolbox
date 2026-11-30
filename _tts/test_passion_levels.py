# -*- coding: utf-8 -*-
"""激情强度对比：同一句激情文案，三个语速+压缩档位，拼成一段对比样音。"""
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
LEVELS = [
    ("A_当前", 1.15, 2, -16.0),
    ("B_更快", 1.30, 4, -15.0),
    ("C_最强", 1.40, 5, -14.0),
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
for name, speed, ratio, lufs in LEVELS:
    raw = out / f"passion_{name}_raw.wav"
    dst = out / f"passion_{name}.wav"
    m.tts_to_file(TEXT, spk, str(raw), speed=speed)
    filt = (f"loudnorm=I={lufs}:TP=-1.5:LRA=7,"
            f"acompressor=threshold=-20dB:ratio={ratio}:attack=10:release=100")
    subprocess.run([str(FF), "-y", "-i", str(raw), "-af", filt,
                    "-ar", "44100", "-ac", "1", str(dst)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"[OK] {name} speed={speed} ratio={ratio} -> {dst.name}", flush=True)

# 拼成对比：每版前加 0.8s 静音间隔
concat = out / "_concat.txt"
with open(concat, "w", encoding="utf-8") as f:
    for name, _, _, _ in LEVELS:
        f.write(f"file '{out / ('passion_' + name + '.wav')}'\n")
merged = HERE / "projects" / "样音_激情三档对比.wav"
subprocess.run([str(FF), "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
                "-c", "copy", str(merged)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print("[完成]", merged, flush=True)
