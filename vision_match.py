# -*- coding: utf-8 -*-
"""按画面内容给文案选素材（纯视觉，完全不看文件名）。

依赖 vision_index.py 建好的索引（互斥类别 + 多帧投票）。纯本地、离线。

为什么不用文件名：
  文件名能命中意图只是"名字碰巧对"，不是真看懂画面。素材改名 a.mp4/b.mp4
  就该照样配对。所以匹配只认索引里的视觉分数和主类别，不读文件名做判断。

匹配策略：
  1. 意图词 -> 类别（CN2CAT），得到主类别列表。
  2. 相关类别池（POOL）限定候选范围——支付场景下扫码/收银/码牌/递手机/餐饮
     画面语义相近，可以互相轮换；人脸/货架/街景与收款无关，绝不进池，防配错。
  3. 池内按该意图主类别的视觉分数排序，只保留 >= 最高分*RATIO 的（防低分硬凑）。
  4. 合格的里面按 使用次数少优先 / 同次数分数高优先 轮换，把素材铺开。

中文意图 -> 类别下标（对齐 vision_index.LABELS 的互斥类别）：
  0 扫码  1 超市收银  2 刷卡POS  3 递手机  4 餐饮档口
  5 码牌立牌  6 人脸特写  7 货架商品  8 人群街景
"""
import json
from collections import Counter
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

# 相关类别池：意图主类别 -> 允许轮换的类别集合。
# 支付场景里扫码/收银/码牌/递手机/餐饮画面语义相近，能在池内互相轮换；
# 6人脸/7货架/8街景与收款无关，绝不进池——配过去就是错配。
POOL = {
    0: {0, 5, 3, 1, 4},   # 扫码
    1: {1, 5, 0, 3, 4},   # 收银
    2: {2, 0, 1},         # 刷卡
    3: {3, 0, 5, 1},      # 递手机
    4: {4, 5, 1, 0},      # 餐饮
    5: {5, 0, 3, 1, 4},   # 码牌
    6: {6}, 7: {7}, 8: {8},
}
# 池内相对分数门槛：候选分要 >= 池内最高分*RATIO，太低的不硬凑（宁可复用高分素材）。
# 用 7 条真实成片调出来的：0.65 时 10 句配 9 段不同素材、最多复用 2 次；
# 抬到 0.75 会退回"收银 4 连"，放到 0.5 又会把夜市低分画面硬凑进来。
RATIO = 0.65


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


def _pool_for(cats):
    pool = set()
    for c in cats:
        pool |= POOL.get(c, {c})
    return pool


def match(hint, index, used_files, candidate_files=None):
    """按画面意图选最匹配的素材文件名——全程不读文件名做判断。

    hint: 画面描述（中文关键词 / 英文，| 分隔多个候选意图）
    index: vision_index.json 内容
    used_files: 已用文件名列表（重复出现表示用过多次）
    candidate_files: 候选文件名列表（默认全部；用于限定当前素材文件夹）
    返回匹配到的文件名，没有索引返回 None。
    """
    if not index or not index.get("items"):
        return None
    items = index.get("items", [])
    cand_names = candidate_files or [x["file"] for x in items]
    cand = [it for it in items if it["file"] in cand_names] or items

    use_count = Counter(used_files or [])
    cats = _intent_to_cats(hint)
    pool = _pool_for(cats)
    # 主类别在相关池内的素材才算候选（防配到人脸/货架/街景）
    in_pool = [it for it in cand if it.get("category") in pool] or cand

    scored = []
    for it in in_pool:
        s = it.get("scores", [])
        mains = [s[c] for c in cats if c < len(s)]
        if mains:
            scored.append((max(mains), it["file"]))
    if not scored:
        return None

    scored.sort(key=lambda x: -x[0])
    top = scored[0][0]
    qualified = [x for x in scored if x[0] >= top * RATIO] or scored
    # 使用次数少优先；同次数视觉分高优先
    qualified.sort(key=lambda x: (use_count.get(x[1], 0), -x[0]))
    return qualified[0][1]


def describe(index, filename):
    """返回某段素材的画面中文描述，供日志/接触表核对。"""
    if not index:
        return ""
    for it in index.get("items", []):
        if it["file"] == filename:
            return it.get("category_cn", "")
    return ""
