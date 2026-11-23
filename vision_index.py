# -*- coding: utf-8 -*-
"""让工具看懂画面：每段素材抽帧 -> CLIP 识别画面内容 -> 生成视觉索引。

纯本地，模型下好后全程离线。输出 vision_index.json：
  每段素材 -> 画面内容标签(top3) + 特征向量 + 时长
并标出画面高度相似的素材对，供去重。

用法:
  python vision_index.py <素材文件夹> [--top 3]
  python vision_index.py <素材文件夹> --rebuild   # 强制重算
"""
import sys
import json
import os
import subprocess
import numpy as np
from pathlib import Path

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
HERE = Path(__file__).parent
INDEX = HERE / "vision_index.json"
FF_WIN = r"C:\sadtalker_work\ffmpeg-9.0.1-essentials_build\bin\ffmpeg.exe"
FF_BASH = "/c/sadtalker_work/ffmpeg-9.0.1-essentials_build/bin/ffmpeg.exe"
VIDEO_EXT = {".mp4", ".mov", ".avi", ".mkv", ".webm"}

# 场景标签用英文（CLIP 英文训练，中文效果差）。覆盖常见收银/扫码/门店/人物场景。
LABELS = [
    "a person paying with a smartphone at a checkout counter",
    "a smartphone scanning a QR code to make a payment",
    "a qr code payment sign on a store counter",
    "a cashier operating a POS card machine",
    "a customer handing a phone to a cashier",
    "a grocery store checkout and bagging counter",
    "a restaurant or fast food counter",
    "a street food stall or small shop counter",
    "a close-up of a hand holding a smartphone",
    "a close-up of a credit card or card machine",
    "a crowd of people walking in a mall or market",
    "a store shelf with products",
    "the outside storefront of a shop at night",
    "a person's face talking to the camera",
    "a receipt or paper bag being handed over",
]

def ffmpeg_bin():
    return FF_WIN if Path(FF_WIN).exists() else (FF_BASH if Path(FF_BASH).exists() else "ffmpeg")

def _feat(out):
    """transformers 5.x 的 get_*_features 返回 ModelOutput，老版本直接是 tensor；统一取 pooler。"""
    if hasattr(out, "pooler_output"):
        return out.pooler_output
    return out

def load_model():
    import torch
    from transformers import CLIPModel, CLIPProcessor
    model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
    proc = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
    model.eval()
    return torch, model, proc

def extract_frames(video, times=(0.2, 0.5, 0.8)):
    """按比例位置抽帧，返回 PIL Image 列表。用 ffprobe 取时长。"""
    from PIL import Image
    import tempfile
    ff = ffmpeg_bin()
    # 取时长
    dur = None
    try:
        r = subprocess.run([ff, "-i", str(video)], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, text=True, errors="ignore")
        import re
        mm = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", r.stdout)
        if mm:
            dur = int(mm.group(1))*3600 + int(mm.group(2))*60 + float(mm.group(3))
    except Exception:
        pass
    if not dur or dur < 0.5:
        dur = 3.0
    frames = []
    with tempfile.TemporaryDirectory() as td:
        for i, frac in enumerate(times):
            t = min(max(dur*frac, 0.05), max(dur-0.05, 0.05))
            out = Path(td) / f"f{i}.jpg"
            subprocess.run([ff, "-y", "-ss", f"{t:.3f}", "-i", str(video),
                            "-frames:v", "1", "-vf", "scale=512:-1",
                            str(out), "-loglevel", "error"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if out.exists():
                try:
                    frames.append(Image.open(out).convert("RGB"))
                except Exception:
                    pass
    return frames, dur

def main():
    args = sys.argv[1:]
    rebuild = "--rebuild" in args
    topn = 3
    for a in args:
        if a.startswith("--top="):
            topn = int(a.split("=", 1)[1])
    pos = [a for a in args if not a.startswith("--")]
    if not pos:
        print("用法: python vision_index.py <素材文件夹> [--top 3] [--rebuild]")
        sys.exit(1)
    folder = Path(pos[0])
    if not folder.is_dir():
        print("[X] 不是文件夹:", folder)
        sys.exit(1)

    # 已有索引且非重建：直接提示
    if INDEX.exists() and not rebuild:
        old = json.loads(INDEX.read_text(encoding="utf-8"))
        if old.get("folder") == str(folder) and old.get("items"):
            print(f"[跳过] 已有索引 {INDEX}（{len(old['items'])} 段）。要重算加 --rebuild")
            return

    clips = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXT)
    if not clips:
        print("[X] 文件夹里没有视频")
        sys.exit(1)

    print(f"[i] 加载 CLIP 模型（首次约 1 分钟）...")
    torch, model, proc = load_model()
    # 预计算文本特征
    with torch.no_grad():
        tinputs = proc(text=LABELS, return_tensors="pt", padding=True)
        tfeat = _feat(model.get_text_features(**tinputs))
        tfeat = tfeat / tfeat.norm(dim=-1, keepdim=True)

    items = []
    for c in clips:
        frames, dur = extract_frames(c)
        if not frames:
            print(f"  [跳过] {c.name}: 抽帧失败")
            continue
        with torch.no_grad():
            iinputs = proc(images=frames, return_tensors="pt")
            ifeat = _feat(model.get_image_features(**iinputs))
            ifeat = ifeat / ifeat.norm(dim=-1, keepdim=True)
            # 每段素材的特征 = 各帧平均后归一
            feat = ifeat.mean(dim=0, keepdim=True)
            feat = feat / feat.norm(dim=-1, keepdim=True)
            sims = (feat @ tfeat.T)[0].numpy()
        order = np.argsort(-sims)[:topn]
        labels = [{"label": LABELS[k], "score": round(float(sims[k]), 3)} for k in order]
        items.append({
            "file": c.name,
            "duration": round(dur, 2),
            "top_labels": labels,
            "scores": [round(float(x), 5) for x in sims],   # 对全部 LABELS 的相似度
            "feature": [round(float(x), 5) for x in feat[0].numpy()],
        })
        top = labels[0]
        print(f"  {c.name}: {top['label']} ({top['score']:.2f})")

    # 去重：特征余弦相似度 > 0.92 视为画面高度相似
    dup = []
    for i in range(len(items)):
        for j in range(i+1, len(items)):
            a = np.array(items[i]["feature"])
            b = np.array(items[j]["feature"])
            s = float(a @ b)
            if s > 0.92:
                dup.append({"a": items[i]["file"], "b": items[j]["file"], "sim": round(s, 3)})
    for d in dup:
        print(f"  [疑似重复] {d['a']} ~ {d['b']} ({d['sim']})")

    data = {
        "folder": str(folder),
        "model": "openai/clip-vit-base-patch32",
        "count": len(items),
        "labels": LABELS,
        "label_features": [round(float(x), 5) for x in tfeat[0].numpy()],  # 占位，下面覆盖为全量
        "items": items,
        "duplicates": dup,
    }
    # 每个 LABEL 的特征（存全部行，供匹配时把意图文本对齐到标签）
    data["label_features"] = [[round(float(x), 5) for x in row] for row in tfeat.numpy()]
    INDEX.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 索引已写入 {INDEX}（{len(items)} 段，{len(dup)} 对疑似重复）")

if __name__ == "__main__":
    main()
