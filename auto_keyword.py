# -*- coding: utf-8 -*-
"""关键词自动标红：客户文案没写【】时，自动挑出该强调的词。

用户硬规则（Agent.md）：
  - 只标名词 / 数字 / 品牌名 / 具体物件，不标虚词和动词短语
  - 每条字幕最多 1 个关键词
  - 不能劈词（关键词必须完整，ass_render._safe_cut 会保护）

纯本地规则，不用大模型。优先行业词库命中，再数字短语。
"""

# 高价值词库（支付/门店/商业宣传场景）。长词在前，优先匹配更完整的词。
KEYWORDS = [
    # 品牌 / 平台（长组合在前，避免"微信支付宝"被劈成"微信支付+宝"）
    "微信支付宝", "微信支付宝抖音", "抖音支付", "微信支付", "支付宝", "微信", "抖音", "银联", "云音箱",
    # 产品 / 具体物件
    "聚合码", "收款码", "二维码", "一张码", "扫码点餐", "POS机", "刷卡机",
    # 业务名词 / 数字概念
    "手续费", "费率", "次日到账", "到账快", "全平台", "四大平台", "一码通行",
    # 通用可强调的具体名词（兜底）
    "收银台", "老板", "顾客", "门店", "生意",
]

# 不该标红的虚词/泛词（即使匹配也不标）
STOP = {"全搞定", "方便", "简单", "都搞定", "全覆盖", "更省心", "不玩套路"}


def find_keyword(text):
    """从一句纯文本里挑 1 个该标红的词。返回 (词, 起始下标, 结束下标) 或 None。
    下标按字符计，和 parse_marked 的 kw_idx 口径一致。
    """
    # 去掉已有的【】标记（有标记就不用自动标）
    if "【" in text or "】" in text:
        return None
    hits = []
    for kw in KEYWORDS:
        pos = text.find(kw)
        if pos >= 0 and kw not in STOP:
            hits.append((len(kw), pos, kw))   # 长词优先
    if hits:
        _, pos, kw = max(hits)
        return kw, pos, pos + len(kw)
    # 词库没命中：找数字+量词短语（如"每万元""3秒"）
    import re
    m = re.search(r"\d+|每万元|次日|一单", text)
    if m:
        return m.group(0), m.start(), m.end()
    return None


def mark(text):
    """给一句文案自动加【】标记。已有标记原样返回。返回 (带标记文本, 是否新增)。"""
    kw = find_keyword(text)
    if not kw:
        return text, False
    word, s, e = kw
    return text[:s] + "【" + word + "】" + text[e:], True


def mark_lines(lines):
    """批量。返回 [(原文, 标后, 关键词或None)]。"""
    out = []
    for ln in lines:
        if ln.strip().startswith("#"):
            out.append((ln, ln, None))
            continue
        marked, added = mark(ln)
        kw = find_keyword(ln)
        out.append((ln, marked, kw[0] if kw and added else None))
    return out


if __name__ == "__main__":
    lines = [
        "开店的老板，收款还在发愁吗？",
        "抖音支付！一张码，全搞定！",
        "微信、支付宝、抖音、银联，四大平台，全覆盖！",
        "顾客扫一下就付款，习惯都不用改，方便！",
        "钱到账快！微信支付宝，次日就到！",
        "费率明明白白，每万元手续费清清楚楚，不玩套路！",
        "再配一台云音箱，收款自动播报，一单都不错过！",
        "顾客还能扫码点餐，自助下单，店里更省心！",
        "一张聚合码，收钱就是这么简单！",
    ]
    for ln, marked, kw in mark_lines(lines):
        flag = f"[{kw}]" if kw else "[无]"
        print(f"{flag:<12} {ln}  ->  {marked}")
