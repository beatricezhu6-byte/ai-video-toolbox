# -*- coding: utf-8 -*-
"""断点续跑：记录一条龙各步骤的产物签名，重跑时跳过未变的步骤。
纯本地文件，放在 _tmp/resume/。签名=输入文件的内容哈希，输入没变就复用产物。
"""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent
CK = ROOT / "_tmp" / "resume"


def _sig_file(p, chunk=1 << 20):
    """文件签名：大小 + 分片哈希。"""
    p = Path(p)
    h = hashlib.md5()
    size = p.stat().st_size if p.exists() else -1
    if p.exists():
        with open(p, "rb") as f:
            while True:
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
    return f"{size}:{h.hexdigest()}"


def sig_sources(folder, topic=""):
    """素材集签名：目录下所有视频按名排序，逐个哈希 + 主题。"""
    d = Path(ROOT / folder)
    ext = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv"}
    files = sorted([p for p in d.iterdir() if p.suffix.lower() in ext]) if d.is_dir() else []
    parts = [f"{p.name}={_sig_file(p)}" for p in files]
    parts.append(f"topic={topic}")
    raw = "|".join(parts).encode("utf-8")
    return hashlib.md5(raw).hexdigest()[:16]


def _path(key):
    CK.mkdir(parents=True, exist_ok=True)
    return CK / (key + ".json")


def load(key):
    f = _path(key)
    if not f.exists():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None


def save(key, data):
    _path(key).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def clear(key):
    try:
        _path(key).unlink()
    except Exception:
        pass


def can_reuse(key, step, out_file, src_sig):
    """某步骤产物可复用：checkpoint 记录了相同签名 + 产物文件仍有效。
    文本文件（文案）只需非空，视频文件才要求 >100KB 防半成品。"""
    rec = load(key)
    if not rec:
        return False
    entry = rec.get(step)
    if not entry or entry.get("src_sig") != src_sig:
        return False
    out = Path(entry.get("out", ""))
    if not out.is_file():
        return False
    min_size = 100 if out.suffix.lower() in (".txt", ".md", ".json") else 1000
    return out.stat().st_size > min_size


def mark(key, step, out_file, src_sig):
    rec = load(key) or {}
    rec[step] = {"out": str(out_file), "src_sig": src_sig}
    save(key, rec)
