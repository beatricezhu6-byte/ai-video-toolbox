# -*- coding: utf-8 -*-
"""关键词自动标红：客户文案没写【】时，自动挑出该强调的词。

用户硬规则（Agent.md）：
  - 只标名词 / 数字 / 品牌名 / 具体物件，不标虚词和动词短语
  - 每条字幕最多 1 个关键词
  - 不能劈词（关键词必须完整，ass_render._safe_cut 会保护）

纯本地规则，不用大模型。优先行业词库命中，再数字短语。
"""
from pathlib import Path

# 高价值词库（多行业商业宣传场景）。长词在前，优先匹配更完整的词。
# 客户遇到生僻行业词标不到时，把词加进下面对应分组即可，标点/规则不用动。
KEYWORDS = [
    # 品牌 / 平台（长组合在前，避免"微信支付宝"被劈成"微信支付+宝"）
    "微信支付宝", "微信支付宝抖音", "抖音支付", "微信支付", "支付宝", "微信", "抖音", "银联", "云音箱",
    "美团", "大众点评", "饿了么", "淘宝", "天猫", "京东", "拼多多", "小红书", "快手",
    # 支付 / 收款物件
    "聚合码", "收款码", "二维码", "一张码", "扫码点餐", "POS机", "刷卡机", "收银台",
    # 业务名词 / 数字概念
    "手续费", "费率", "次日到账", "到账快", "全平台", "四大平台", "一码通行",
    "营业额", "流水", "利润", "成本", "折扣", "优惠", "会员", "套餐", "满减",
    # 餐饮 / 美食
    "招牌菜", "特色菜", "新店开业", "外卖", "堂食", "火锅", "奶茶", "咖啡", "烧烤", "早餐",
    "食材", "新鲜", "现做", "限量", "网红店",
    # 零售 / 商超
    "商品", "爆款", "新品", "库存", "进货", "批发", "零售", "专柜", "货架", "生鲜",
    # 美业 / 健身 / 教育 / 宠物 / 汽车 / 房产
    "美甲", "美发", "护肤", "美容", "SPA", "瑜伽", "健身房", "私教", "课程", "培训",
    "托管", "辅导", "宠物", "洗护", "美容院", "4S店", "保养", "洗车", "二手房", "新房", "装修",
    # 旅游 / 出行 / 民宿
    "民宿", "酒店", "景点", "门票", "旅行", "打卡", "路线", "接送",
    # 服务 / 制造 / 通用商业
    "上门服务", "预约", "定制", "工厂", "源头", "工厂价", "批发价", "品质", "口碑", "售后",
    "免费", "限时", "今日", "现场", "同城",
    # 通用可强调的具体名词（兜底）
    "老板", "顾客", "门店", "生意", "客户", "品牌", "服务", "效率", "时间",
]

# 客户自定义词库：根目录"自定义关键词.txt"，一行一个词，改这个文件不用动代码
_CUSTOM = Path(__file__).parent / "自定义关键词.txt"
if _CUSTOM.is_file():
    for _line in _CUSTOM.read_text(encoding="utf-8").splitlines():
        _w = _line.strip()
        if _w and not _w.startswith("#") and _w not in KEYWORDS:
            KEYWORDS.append(_w)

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
        if pos < 0 or kw in STOP:
            continue
        # 词边界保护：纯子串会把"服务器"里的"服务"单独标红（【服务】器）。
        # 命中词左右若还有字能和它拼成更长的词库词/常见词，就跳过这个短命中。
        left = text[pos - 1] if pos > 0 else ""
        right = text[pos + len(kw)] if pos + len(kw) < len(text) else ""
        if left and right and any((left + kw) in k or (kw + right) in k for k in KEYWORDS):
            continue
        if right and (kw + right) in ("服务器", "服务区", "收款码", "付款码", "二维码"):
            continue
        # 长词优先；长度相同时取句中靠前的词（主题词一般在前）。
        # 存 -pos：max 会挑 pos 最小的，即最靠前那个。
        hits.append((len(kw), -pos, kw))
    if hits:
        _, negpos, kw = max(hits)
        pos = -negpos
        return kw, pos, pos + len(kw)
    # 词库没命中：找数字+量词短语。以前 \d+ 只标"3"不标"3秒"，标红半截数字没意义。
    import re
    m = re.search(r"\d+(?:\.\d+)?(?:秒|分钟|小时|天|元|万|块|单|次|个|%|％)?|每万元|次日|一单", text)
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
