# -*- coding: utf-8 -*-
"""批量剪辑的工程化护栏：幂等输出路径 + 错误分类重试。纯本地。

幂等：同一批输入+参数永远得到同一个输出路径。开跑前若产物已存在且有效，
直接跳过——重跑不会重复劳动，也不会污染已有成片。
错误分类：
  可重试 = 临时故障（磁盘满/进程被杀/内存不足/ffmpeg偶发崩溃）
  不可重试 = 内容问题（素材损坏/编码不支持/参数错/没素材/文案空）
不可重试的错重试一百次也没用，只会浪费时间。
"""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).parent

RETRYABLE = [
    "no space left", "磁盘空间不足", "磁盘满",
    "out of memory", "内存不足", "memoryerror",
    "killed", "被系统杀", " SigKill", "timeout", "超时",
    "broken pipe", "connection reset", "临时不可用",
]
FATAL = [
    "找不到素材", "素材文件夹不存在", "没有素材", "没有可拼接", "文案是空的", "文件不存在",
    "file not found", "invalid data", "素材打不开", "素材损坏",
    "unsupported codec", "不支持的编码", "参数无效", "参数错误",
    "decoder not found", "unknown encoder", "IP address",
    "文案定位体检没过", "疑似写成招商稿", "文案含招商",
]


def input_signature(paths, params=None):
    """输入签名：素材文件(名字+大小+mtime) + 参数，md5。用于幂等路径。"""
    import json
    h = hashlib.md5()
    for p in sorted(str(x) for x in paths):
        pth = Path(p)
        st = pth.stat() if pth.exists() else None
        h.update(f"{pth.name}:{st.st_size if st else -1}:{int(st.st_mtime) if st else 0}|".encode("utf-8", "replace"))
    if params:
        h.update(json.dumps(params, sort_keys=True, ensure_ascii=False).encode("utf-8"))
    return h.hexdigest()[:16]


def out_path(stage, signature, ext=".mp4", folder="_tmp/batch"):
    """幂等输出路径：<目录>/<签名>_<工序><扩展名>。"""
    d = ROOT / folder
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{signature}_{stage}{ext}"


def is_complete(path, min_size=100000):
    """产物完整：存在且非空。视频用体积粗判（<100KB 多半是半成品）。"""
    p = Path(path)
    return p.is_file() and p.stat().st_size >= min_size


def classify(text):
    """返回 (类别, 建议)：retryable / fatal / unknown。"""
    t = (text or "").lower()
    for k in FATAL:
        if k.lower() in t:
            return "fatal", f"内容问题（{k}），重试无用，先修输入或参数"
    for k in RETRYABLE:
        if k.lower() in t:
            return "retryable", f"临时故障（{k.strip()}），可重试 1-2 次"
    return "unknown", "原因不明，先看日志再决定"


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        print(classify(" ".join(sys.argv[1:])))
    else:
        print("示例: python batch.py 'No space left on device'")
        print("示例: python batch.py '找不到素材文件夹'")
