# -*- coding: utf-8 -*-
"""统一配置：所有可调参数只有 settings.json 一个真相源。
脚本和 UI 都从这里读写，不再有散落在代码顶部的硬编码。
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
FILE = ROOT / "settings.json"

DEFAULT = {
    "vlog": {
        "bgm_vol": 0.15, "transition": 0.5, "max_clip": 15,
        "sort_by": "time", "smart_crop": True, "loud_norm": True, "auto_trim": False,
    },
    "voice": {
        "mode": "natural", "voice": "zh-CN-XiaoxiaoNeural",
        "rate": "-8%", "pitch": "-2Hz",
        "multi": ["zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural",
                  "zh-CN-XiaoyiNeural", "zh-CN-YunjianNeural"],
    },
    "subtitle": {"scene": "通用", "style": "bold-center", "template": "经典大字"},
}


def load():
    data = json.loads(json.dumps(DEFAULT))  # 深拷贝默认
    if FILE.exists():
        try:
            user = json.loads(FILE.read_text(encoding="utf-8"))
            for section, vals in user.items():
                if isinstance(vals, dict):
                    data.setdefault(section, {}).update(vals)
                else:
                    data[section] = vals
        except Exception as e:
            print(f"[配置读取失败，用默认值] {e}")
    return data


def save(data):
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def get(section, key, fallback=None):
    return load().get(section, {}).get(key, fallback)
