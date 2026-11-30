# -*- coding: utf-8 -*-
"""研究字幕断句：对比旧逻辑 vs 新逻辑，用真实文案。"""
import re

LINES = [
    "开店的老板，收款还在发愁吗？",
    "抖音支付！一张码，全搞定！",
    "微信、支付宝、抖音、银联，四大平台，全覆盖！",
    "顾客扫一下就付款，习惯都不用改，方便！",
    "钱到账快！微信支付宝，次日就到！",
    "费率明明白白，每万元手续费清清楚楚，不玩套路！",
    "再配一台云音箱，收款自动播报，一单都不错过！",
    "顾客还能扫码点餐，自助下单，店里更省心！",
    "一张聚合码，收钱就是这么简单！",
    "抖音支付，让每一笔生意都更好做！",
]

CAP = 9          # 横屏大字号一行约9字
HARD = "。！？"
SOFT = "，、；："


def strip_kw(s):
    return re.sub(r"【|】", "", s)


def old_break(text, cap=CAP):
    """模拟当前逻辑：找范围内最后一个标点切。"""
    out, i = [], 0
    while i < len(text):
        remain = len(text) - i
        if remain <= cap:
            out.append(text[i:]); break
        end = min(i + cap, len(text))
        cut = -1
        for j in range(end - 1, i, -1):
            if text[j] in SOFT + HARD:
                cut = j + 1; break
        if cut <= i:
            cut = end
        # 合并短尾：当前逻辑没有这一步
        out.append(text[i:cut]); i = cut
    return out


def new_break(text, cap=CAP):
    """新逻辑：语义优先 + 短尾前并 + 硬标点后另起。"""
    # 先把句子按硬标点切成"语义块"，每块尽量完整
    chunks = re.findall(r"[^。！？]+[。！？]?", text)
    chunks = [c for c in chunks if c]
    # 太长的语义块再按软标点二次切
    parts = []
    for ch in chunks:
        if len(ch) <= cap:
            parts.append(ch); continue
        sub = re.findall(r"[^，、；：]+[，、；：]?", ch)
        sub = [s for s in sub if s]
        buf = ""
        for s in sub:
            if len(buf) + len(s) <= cap:
                buf += s
            else:
                if buf: parts.append(buf)
                buf = s
        if buf: parts.append(buf)
    # 短尾前并：最后一条若 <4 字，往前一条合并
    if len(parts) >= 2 and len(parts[-1]) < 4:
        parts[-2] += parts[-1]; parts.pop()
    return parts


if __name__ == "__main__":
    for raw in LINES:
        t = strip_kw(raw)
        o = old_break(t)
        n = new_break(t)
        flag = "  <== 改进" if o != n else ""
        print(f"原文: {t}")
        print(f"  旧: {o}")
        print(f"  新: {n}{flag}")
        print()
