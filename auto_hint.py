# -*- coding: utf-8 -*-
"""从文案句子自动推断画面意图——客户不写 #画面= 也能配画面对应。

输入一句中文文案，输出 "|" 分隔的画面意图词串，交给 vision_match 去匹配素材。
意图词同时是 vision_match.CN2CAT 的键，也常出现在规范文件名里，
所以文件名命中和画面类别兜底两条路都能走。

纯本地规则，可解释、可调试，不依赖大模型。每行打印命中的词方便核对。

场景词表（对齐 vision_index 的 9 个互斥类别）：
  0 扫码  1 收银  2 刷卡POS  3 递手机  4 餐饮档口
  5 码牌立牌  6 人脸  7 货架  8 人群街景
"""
import re

# 每个类别：命中词 -> 输出意图词（用于文件名匹配 + 类别兜底）
# 输出词用最能命中规范文件名的写法；多个输出词 | 分隔给 vision_match。
SCENE_WORDS = {
    "码牌": {
        "words": ["聚合码", "一张码", "收款码立", "码牌", "立牌", "二维码立牌",
                  "一码", "全平台收款", "四大平台", "四大平台全覆盖", "全覆盖",
                  "全平台", "多平台", "一码通行"],
        "out": ["聚合码", "码牌", "收款码立"],
    },
    "扫码": {
        "words": ["扫二维码", "扫一下", "扫一扫", "扫码", "扫收款码", "顾客扫",
                  "扫一下就付", "扫了就付", "扫"],
        "out": ["扫码", "二维码", "扫收款码"],
    },
    "刷卡": {
        "words": ["刷卡", "POS机", "POS", "银行卡", "信用卡", "刷信用卡", "插卡"],
        "out": ["刷卡", "POS", "银行卡"],
    },
    "收银": {
        "words": ["收银", "结账", "买单", "收款", "开店", "老板", "门店", "店铺",
                  "到账", "费率", "手续费", "钱到账", "次日到账", "生意",
                  "云音箱", "播报", "收款播报", "自动播报"],
        "out": ["收银", "结账", "收款"],
    },
    "餐饮": {
        "words": ["点餐", "扫码点餐", "美食", "早餐", "餐饮", "档口", "饭店",
                  "小吃", "快餐", "外卖"],
        "out": ["餐饮", "早餐", "美食广场"],
    },
    "递手机": {
        "words": ["递手机", "递过手机", " handing", "递过来", "交给收银"],
        "out": ["递手机", "递过"],
    },
    "人脸": {
        "words": ["人脸", "对着镜头", "自拍", "笑容", "对着手机笑"],
        "out": ["人脸", "对着镜头"],
    },
    "货架": {
        "words": ["货架", "商品", "陈列", "上货", "摆货"],
        "out": ["货架", "商品"],
    },
    "人群": {
        "words": ["人群", "街景", "走路", "行人", "逛街", "走动"],
        "out": ["人群", "街景"],
    },
}

# 场景优先级：更具体的画面优先（码牌>扫码>刷卡>餐饮>收银>...）
PRIORITY = {
    "码牌": 100, "扫码": 90, "刷卡": 85, "餐饮": 80,
    "递手机": 70, "收银": 60, "人脸": 50, "货架": 40, "人群": 30,
}

DEFAULT_HINT = "收银|扫码"   # 什么都没命中时的兜底（支付场景最常见画面）


def infer(line, top=3):
    """从一句文案推断画面意图。返回命中信息 dict。
    {hint: '...', hits: [(场景, 命中的词), ...], line: 原文}
    """
    text = line.replace("【", "").replace("】", "")
    text = re.sub(r"^#[^=]+=.*$", "", text)  # 去掉残留的 #指令 行
    scored = []
    for scene, cfg in SCENE_WORDS.items():
        matched = []
        for w in cfg["words"]:
            if w.strip() and w.strip() in text:
                matched.append(w.strip())
        if matched:
            # 分数：场景优先级 + 命中词长度（更具体的词加分）
            score = PRIORITY.get(scene, 0) + max(len(w) for w in matched)
            scored.append((score, scene, matched))
    scored.sort(key=lambda x: x[0], reverse=True)
    hits = [(scene, m) for _, scene, m in scored[:top]]

    # 组装输出词串：每个场景取输出词（最多2个），按场景优先级顺序
    out_words = []
    for _, scene, _ in scored[:top]:
        for ow in SCENE_WORDS[scene]["out"][:2]:
            if ow not in out_words:
                out_words.append(ow)
    hint = "|".join(out_words) if out_words else DEFAULT_HINT
    return {"hint": hint, "hits": hits, "line": line}


def infer_batch(lines):
    """批量推断，返回 [{line, hint, hits}, ...]。"""
    return [infer(ln) for ln in lines]


def fmt(result):
    """可读格式，供日志/调试。"""
    hit_str = ", ".join(f"{s}({'/'.join(m)})" for s, m in result["hits"]) or "无命中"
    return f"{hit_str} -> {result['hint']}"


if __name__ == "__main__":
    import sys
    lines = sys.argv[1:] or [
        "开店的老板，收款还在发愁吗？",
        "【抖音支付】！一张码，全搞定！",
        "微信、支付宝、抖音、银联，四大平台，全覆盖！",
        "顾客扫一下就付款，习惯都不用改，方便！",
        "钱到账快！微信支付宝，次日就到！",
        "费率明明白白，每万元手续费清清楚楚，不玩套路！",
        "再配一台【云音箱】，收款自动播报，一单都不错过！",
        "顾客还能【扫码点餐】，自助下单，店里更省心！",
        "一张聚合码，收钱就是这么简单！",
    ]
    for ln in lines:
        print(f"[{ln}]")
        print("  " + fmt(infer(ln)))
