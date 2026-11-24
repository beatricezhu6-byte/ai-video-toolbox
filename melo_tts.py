# -*- coding: utf-8 -*-
"""MeloTTS 本地中文配音引擎（CPU、离线、比 edge-tts 自然）。

供 mix_cut.py 调用，接口和 tts_line 一致：synth(text, out_path, speed)。
模型只加载一次（模块级缓存）；首次需从 hf-mirror 下载权重，已缓存则秒开。
"""
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).parent
PY = str(HERE / ".venv/Scripts/python.exe")

# 关键：必须在 import melo 之前设好，否则各语言模块 import 时会去连 HuggingFace 官方
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("NLTK_ALLOW_PROXIED_URLOPEN", "1")

_model = None
_spk_id = None


def _load():
    global _model, _spk_id
    if _model is None:
        from melo.api import TTS
        _model = TTS(language="ZH", device="cpu")
        _spk_id = _model.hps.data.spk2id["ZH"]
    return _model, _spk_id


def _ffmpeg():
    full = HERE / "ffmpeg_libass.exe"
    if full.exists():
        return str(full)
    import glob
    return glob.glob(str(HERE / ".venv/Lib/site-packages/imageio_ffmpeg/binaries/ffmpeg*.exe"))[0]


def _normalize(src, dst, target_lufs=-16.0):
    """把单段配音拉到统一响度 + 轻压缩，消除段间忽大忽小、提升饱满度。
    loudnorm 单遍 + acompressor；失败则退回原文件。"""
    try:
        filt = (f"loudnorm=I={target_lufs}:TP=-1.5:LRA=7,"
                f"acompressor=threshold=-18dB:ratio=2:attack=15:release=120")
        r = subprocess.run([_ffmpeg(), "-y", "-i", str(src),
                            "-af", filt, "-ar", "44100", "-ac", "1", str(dst)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if r.returncode == 0 and Path(dst).exists() and Path(dst).stat().st_size > 1000:
            # 不删中间 wav：① 项目约定禁止硬删除；② 每句删一次，10句配音+反复出片
            # 会在一个会话内累计触发沙箱 bulk-delete 保护，把正常出片误伤中断。
            # 中间文件用固定名（a0.wav 等），下次运行直接覆盖，不会无限堆积。
            return dst
    except Exception as e:
        print(f"  [响度归一化跳过] {str(e)[:80]}")
    # 失败：把 src 内容挪到 dst
    if str(src) != str(dst):
        Path(dst).write_bytes(Path(src).read_bytes())
    return dst


def synth(text, out_path, speed=1.10, sdp_ratio=0.9, noise_scale=0.9, noise_scale_w=1.1):
    """把中文文本合成到 out_path（wav），统一响度后返回。失败返回 None。
    sdp_ratio/noise_scale/noise_scale_w 控制语调起伏与情感丰富度（用户试听选定 D 档）。"""
    try:
        m, spk = _load()
        raw = Path(str(out_path) + ".raw.wav")     # 先写原始，再归一化到 out_path
        m.tts_to_file(text, spk, str(raw), speed=speed, sdp_ratio=sdp_ratio,
                      noise_scale=noise_scale, noise_scale_w=noise_scale_w)
        if raw.exists() and raw.stat().st_size > 1000:
            return _normalize(raw, out_path)
    except Exception as e:
        print(f"  [MeloTTS失败] {str(e)[:120]}")
    return None


if __name__ == "__main__":
    import sys
    t = sys.argv[1] if len(sys.argv) > 1 else "抖音支付！一张码，全搞定！"
    out = HERE / "_tts" / "melo_engine_test.wav"
    print(synth(t, str(out)))
