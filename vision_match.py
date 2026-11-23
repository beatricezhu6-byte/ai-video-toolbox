# -*- coding: utf-8 -*-
"""按画面内容给文案选素材（乱命名素材的兜底方案）。

依赖 vision_index.py 建好的索引（互斥类别 + 多帧投票）。纯本地。

匹配策略（分两层）：
  1. 文件名命中：素材命名规范时最准，直接用（不碰 CLIP）。
  2. 画面类别匹配：文件名没命中时，把中文画面意图映射到类别，找该类别分数最高的素材。
     这是给"乱命名素材"用的——文件名 IMG_001.mp4 也能按画面内容选中。

中文意图 -> 类别下标（对齐 vision_index.LABELS 的互斥类别）：
  0 扫码  1 超市收银  2 刷卡POS  3 递手机  4 餐饮档口
  5 码牌立牌  6 人脸特写  7 货架商品  8 人群街景
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
INDEX = HERE / "vision_index.json"

# 中文关键词 -> 类别下标。意图里出现哪个词，就倾向哪个类别。
CN2CAT = {
    "扫码": 0, "扫一扫": 0, "二维码": 0, "扫收款码": 0,
    "收银": 1, "结账": 1, "超市": 1, "打包": 1, "买单": 1,
    "刷卡": 2, "POS": 2, "银行卡": 2, "刷信用卡": 2,
    "递手机": 3, "递过": 3, " handing": 3,
    "餐饮": 4, "小吃": 4, "档口": 4, "早餐": 4, "美食广场": 4, "快餐": 4, "饭店": 4,
    "码牌": 5, "立牌": 5, "聚合码": 5, "收款码立": 5,
    "人脸": 6, "人脸特写": 6, "对着镜头": 6, "自拍": 6,
    "货架": 7, "商品": 7, "陈列": 7,
    "人群": 8, "街景": 8, "走路": 8, " pedestrian": 8,
}
# 匹配不到关键词时的兜底类别
DEFAULT_CAT = 1


def load_index(path=None):
    p = Path(path) if path else INDEX
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _intent_to_cats(hint):
    """把画面意图（支持 | 分隔）转成类别下标列表，按出现顺序去重。"""
    cats = []
    for part in hint.split("|"):
        part = part.strip()
        if not part:
            continue
        hit = None
        # 长词优先匹配，避免"扫码"抢先命中"扫收款码"
        for kw in sorted(CN2CAT, key=len, reverse=True):
            if kw.strip() in part:
                hit = CN2CAT[kw]
                break
        cats.append(hit if hit is not None else DEFAULT_CAT)
    return cats or [DEFAULT_CAT]


def match(hint, index, used_files, candidate_files=None):
    """按画面意图选最匹配的素材文件名。

    hint: 画面描述（中文关键词 / 英文，| 分隔多个候选意图）
    index: vision_index.json 内容
    used_files: 已用文件名集合，尽量避开
    candidate_files: 候选文件名列表（默认全部）
    返回匹配到的文件名，没有索引返回 None。
    """
    if not index or not index.get("items"):
        return None
    items = index.get("items", [])
    cand = [it for it in items if it["file"] in (candidate_files or [x["file"] for x in items])]
    if not cand:
        cand = items

    # 第一层：文件名命中（原文意图逐段匹配文件名，规范命名时最准）
    # 先找没用过的；找不到就允许复用——配错类别比复用画面更糟。
    filename_hits = []
    for t in [t.strip() for t in hint.split("|") if t.strip()]:
        for it in cand:
            if t in it["file"]:
                filename_hits.append((it["file"] in used_files, it["file"]))
    fresh = [f for used_flag, f in filename_hits if not used_flag]
    if fresh:
        return fresh[0]
    if filename_hits:
        return filename_hits[0][1]   # 全是用过的，复用第一个命中

    # 第二层：画面类别匹配（乱命名素材靠这个）
    cats = _intent_to_cats(hint)
    # 多意图时，对每个类别各取最高分素材，再选整体分最高的
    best_file, best_score = None, -1e9
    for cat in cats:
        pool = [(it["scores"][cat], it["file"]) for it in cand
                if cat < len(it.get("scores", []))]
        # 优先没用过的：已用的轻微降权。
        # 降权不能太大（曾因 0.15 导致"码牌"意图把最贴的码牌素材挤掉、配到刷卡机）——
        # 配错类别比复用画面更糟，所以宁可复用也要留在该类别里。
        pool.sort(key=lambda x: (x[0] - (0.04 if x[1] in used_files else 0)), reverse=True)
        if pool and pool[0][0] > best_score:
            best_score, best_file = pool[0][0], pool[0][1]
    return best_file


def describe(index, filename):
    """返回某段素材的画面中文描述，供日志/接触表核对。"""
    if not index:
        return ""
    for it in index.get("items", []):
        if it["file"] == filename:
            return it.get("category_cn", "")
    return ""
