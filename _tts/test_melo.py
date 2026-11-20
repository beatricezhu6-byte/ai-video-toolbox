# -*- coding: utf-8 -*-
"""MeloTTS 中文样音测试：生成一句宣传语，试听自然度。"""
import sys
from pathlib import Path

HERE = Path(__file__).parent
OUT = HERE / "melo_sample_passion2.wav"

# 激情版2：把软绵绵的"都能收"换成宣告式短词，一一试听
# 一段里连念 3 个结尾候选，听完挑一个
TEXT = (
    "抖音支付！一张码，全搞定！微信、支付宝、抖音、银联——"
    "一码全收！"
    "四大平台，全覆盖！"
    "一个码，全部拿下！"
)

def main():
    print("加载 MeloTTS 中文模型（首次会下载模型）...")
    from melo.api import TTS
    model = TTS(language="ZH", device="cpu")
    speakers = model.hps.data.spk2id
    print("中文音色:", list(speakers.keys()))
    # 用第一个中文音色
    spk = list(speakers.keys())[0]
    print("使用音色:", spk)
    model.tts_to_file(TEXT, speakers[spk], str(OUT), speed=1.15)
    print("[OK] 样音:", OUT, OUT.stat().st_size if OUT.exists() else "失败")

if __name__ == "__main__":
    main()
