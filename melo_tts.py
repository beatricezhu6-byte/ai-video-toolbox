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


def synth(text, out_path, speed=1.15):
    """把中文文本合成到 out_path（wav），返回路径。失败返回 None。"""
    try:
        m, spk = _load()
        m.tts_to_file(text, spk, str(out_path), speed=speed)
        if Path(out_path).exists() and Path(out_path).stat().st_size > 1000:
            return out_path
    except Exception as e:
        print(f"  [MeloTTS失败] {str(e)[:120]}")
    return None


if __name__ == "__main__":
    import sys
    t = sys.argv[1] if len(sys.argv) > 1 else "抖音支付！一张码，全搞定！"
    out = HERE / "_tts" / "melo_engine_test.wav"
    print(synth(t, str(out)))
