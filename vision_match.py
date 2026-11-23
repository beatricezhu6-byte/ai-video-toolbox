# -*- coding: utf-8 -*-
"""按画面意图匹配素材：用 vision_index.json 的 CLIP 特征，把中文/英文画面描述匹配到素材。

依赖 vision_index.py 先建好索引。纯本地。
给 mix_cut 调用：vision_match.match(hint, index, used, clips) -> 素材文件名
"""
import os
import numpy as np
from pathlib import Path

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
HERE = Path(__file__).parent
MODEL = "openai/clip-vit-base-patch32"

_model = None
_proc = None
_torch = None

# 中文画面意图 -> 英文 prompt（CLIP 英文强）。用户写中文也能懂。
CN_HINTS = {
    "收银台": "a checkout counter at a store or restaurant",
    "扫码": "a smartphone scanning a QR code to make a payment",
    "付款": "a customer paying at a checkout counter",
    "支付": "a digital payment with a smartphone",
    "聚合码": "a QR code payment sign standing on a store counter",
    "收款码": "a QR code payment sign on a counter",
    "刷卡": "a cashier operating a POS card machine or card payment",
    "POS": "a cashier operating a POS card machine",
    "递手机": "a customer handing a phone to a cashier",
    "手机": "a person holding a smartphone",
    "超市": "a grocery store checkout counter",
    "结账": "a grocery store checkout and bagging counter",
    "打包": "a receipt or paper bag being handed over",
    "小吃摊": "a street food stall or small shop counter",
    "早餐": "a street food stall or small shop counter",
    "美食广场": "a restaurant or fast food counter",
    "塔斯汀": "a fast food restaurant counter",
    "人群": "a crowd of people walking in a mall or market",
    "货架": "a store shelf with products",
    "人脸": "a person's face talking to the camera",
    "外景": "the outside storefront of a shop",
}

def _to_prompt(text):
    """中文意图翻成 CLIP 友好的英文 prompt；英文原样用。"""
    if any("\u4e00" <= c <= "\u9fff" for c in text):
        parts = [CN_HINTS[k] for k in CN_HINTS if k in text]
        if parts:
            return ", ".join(dict.fromkeys(parts))  # 去重保序
    return text.strip()

def _load():
    global _model, _proc, _torch
    if _model is None:
        import torch
        from transformers import CLIPModel, CLIPProcessor
        _torch = torch
        _model = CLIPModel.from_pretrained(MODEL)
        _proc = CLIPProcessor.from_pretrained(MODEL)
        _model.eval()
    return _torch, _model, _proc

def match(hint, index, used_files, candidate_files=None):
    """按画面意图选最匹配的素材文件名。

    策略：意图文本 -> CLIP文本特征 -> 与场景标签文本特征算相似度 -> 得到"意图在标签上的权重"
          -> 素材的全量标签分数与该权重点积 -> 选最高。
    这样匹配空间与建索引空间完全一致，比直接拿图像特征比更准。

    hint: 画面描述（中文关键词或英文句子），支持 | 分隔多个意图
    index: vision_index.json 内容
    used_files: 已用文件名集合，尽量避开
    candidate_files: 候选文件名列表
    """
    items = index.get("items", [])
    labels = index.get("labels", [])
    lf = index.get("label_features")
    if not items:
        return None
    cand = [it for it in items if it["file"] in (candidate_files or [x["file"] for x in items])]
    if not cand:
        cand = items

    # 策略1：文件名直接命中（素材语义化命名时最准，优先用）
    raw_intents = [t.strip() for t in hint.split("|") if t.strip()]
    for t in raw_intents:
        for it in cand:
            if it["file"] in used_files:
                continue
            if t in it["file"]:
                return it["file"]

    if not labels or not lf:
        return None  # 索引缺全量标签，无法走画面兜底
    intents = [_to_prompt(t) for t in raw_intents]
    if not intents:
        return None

    torch, model, proc = _load()
    with torch.no_grad():
        tin = proc(text=intents, return_tensors="pt", padding=True)
        feat = model.get_text_features(**tin)
        feat = getattr(feat, "pooler_output", feat)
        feat = feat / feat.norm(dim=-1, keepdim=True)          # [n_intent, 512]
        lf_t = torch.tensor(lf, dtype=feat.dtype)              # [n_label, 512]
        lf_t = lf_t / lf_t.norm(dim=-1, keepdim=True)
        w = (feat @ lf_t.T)                                    # [n_intent, n_label]
        # 取意图最匹配的 top-2 标签，避免权重扩散到无关标签导致"万能素材"通吃
        topk = min(2, w.shape[1])
        vals, idxs = torch.topk(w, topk, dim=-1)
        scores_list = []
        for it in cand:
            s = np.array(it.get("scores") or [0]*len(labels))
            # 素材在意图 top 标签上的分数之和
            v = 0.0
            for k in range(w.shape[0]):
                for j in range(topk):
                    li = int(idxs[k, j])
                    if li < len(s):
                        v += float(s[li]) * float(vals[k, j])
            scores_list.append(v)
        score = {it["file"]: v for it, v in zip(cand, scores_list)}
    wp = None
    # 优先没用过的
    unused = [(f, s) for f, s in score.items() if f not in used_files]
    pool = unused or list(score.items())
    pool.sort(key=lambda x: -x[1])
    return pool[0][0] if pool else None

def load_index(path=None):
    p = Path(path) if path else HERE / "vision_index.json"
    if not p.exists():
        return None
    import json
    return json.loads(p.read_text(encoding="utf-8"))
