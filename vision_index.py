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

# 互斥类别（CLIP 英文训练）。关键：每个类别突出不同的物体/动作，语义不许重叠。
# 早期用 15 个重叠标签（扫码/付款/递手机都是"手+手机"），CLIP 分数挤在 0.25~0.33 分不开；
# 改成互斥类别 + 多帧投票后，实测 14 段素材正确分成 5 类。
LABELS = [
    "a person holding up a phone to scan a QR code",                 # 0 扫码
    "a supermarket cashier bagging groceries at a checkout",         # 1 超市收银
    "a hand swiping a plastic card on a POS terminal",               # 2 刷卡POS
    "a customer handing a phone across a counter to a cashier",      # 3 递手机
    "a fast food restaurant service counter",                        # 4 餐饮档口
    "a printed QR code payment sign standing on a counter",          # 5 码牌立牌
    "a person face looking at the camera",                           # 6 人脸特写
    "a shelf of products in a store",                                # 7 货架商品
    "a crowd of pedestrians walking outdoors",                       # 8 人群街景
]
LABEL_CN = ["扫码", "超市收银", "刷卡POS", "递手机", "餐饮档口", "码牌立牌", "人脸特写", "货架商品", "人群街景"]
N_FRAMES = 5   # 每段抽 5 帧投票，抵消单帧误判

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

def extract_frames(video, times=None):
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
    if times is None:
        times = [(i + 0.5) / N_FRAMES for i in range(N_FRAMES)]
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
    use_vl = "--vl" in args   # 加 --vl 才跑视觉大模型生成画面描述（约11秒/段）
    topn = 3
    out_path = INDEX
    for a in args:
        if a.startswith("--top="):
            topn = int(a.split("=", 1)[1])
        elif a.startswith("--out="):
            out_path = Path(a.split("=", 1)[1])
    pos = [a for a in args if not a.startswith("--") and not a.startswith("--out=")]
    if not pos:
        print("用法: python vision_index.py <素材文件夹> [--top 3] [--rebuild]")
        sys.exit(1)
    folder = Path(pos[0])
    if not folder.is_dir():
        print("[X] 不是文件夹:", folder)
        sys.exit(1)

    clips = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXT)

    # 已有索引且非重建：对比当前素材与索引文件列表。
    # 以前见索引就跳过，往素材夹里新增视频后永远不进索引，配对时漏掉新素材。
    if out_path.exists() and not rebuild:
        old = json.loads(out_path.read_text(encoding="utf-8"))
        old_files = {it["file"] for it in old.get("items", [])}
        cur_files = {p.name for p in clips}
        added = cur_files - old_files
        removed = old_files - cur_files
        if old.get("items") and not added and not removed:
            print(f"[跳过] 已有索引 {out_path}（{len(old['items'])} 段），素材无变化。要强制重算加 --rebuild")
            return
        if added or removed:
            print(f"[i] 素材有变化（新增 {len(added)} / 移除 {len(removed)} 段），自动重建索引")
            rebuild = True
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
            # 多帧投票：每帧单独算类别相似度，再取平均（抵消单帧误判）
            per_frame = (ifeat @ tfeat.T)             # [n_frame, n_cat]
            sims = per_frame.mean(dim=0).numpy()
            # 去重特征仍用各帧图像特征平均后归一
            feat = ifeat.mean(dim=0, keepdim=True)
            feat = feat / feat.norm(dim=-1, keepdim=True)
        order = np.argsort(-sims)[:topn]
        labels = [{"label": LABELS[k], "cn": LABEL_CN[k], "score": round(float(sims[k]), 3)} for k in order]
        items.append({
            "file": c.name,
            "duration": round(dur, 2),
            "top_labels": labels,
            "category": int(order[0]),                      # 主类别下标
            "category_cn": LABEL_CN[int(order[0])],         # 主类别中文名
            "scores": [round(float(x), 5) for x in sims],   # 对全部类别的平均相似度
            "feature": [round(float(x), 5) for x in feat[0].numpy()],
        })
        top = labels[0]
        print(f"  {c.name}: {top['cn']} / {top['label']} ({top['score']:.2f})")
        # 可选：用视觉大模型生成画面描述（看得懂具体场景，不是大类标签）
        if use_vl:
            try:
                import cv2, vl_desc
                cap = cv2.VideoCapture(str(c))
                nn = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(nn * 0.5))
                ok, fr = cap.read()
                cap.release()
                if ok:
                    items[-1]["desc"] = vl_desc.describe_frame(fr)
                    print(f"       [画面描述] {items[-1]['desc']}")
            except Exception as e:
                items[-1]["desc"] = ""
                print("       [画面描述失败]", e)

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
        "labels_cn": LABEL_CN,
        "label_features": [round(float(x), 5) for x in tfeat[0].numpy()],  # 占位，下面覆盖为全量
        "items": items,
        "duplicates": dup,
    }
    # 每个 LABEL 的特征（存全部行，供匹配时把意图文本对齐到标签）
    data["label_features"] = [[round(float(x), 5) for x in row] for row in tfeat.numpy()]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 索引已写入 {out_path}（{len(items)} 段，{len(dup)} 对疑似重复）")

if __name__ == "__main__":
    main()
