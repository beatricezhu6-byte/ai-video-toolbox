# -*- coding: utf-8 -*-
"""单测：字幕硬切不劈开【关键词】。kw_idx 一律用 parse_marked 的真实结果。"""
import ass_render as a


def check(raw, cap):
    """raw 含【】标记；返回 (纯文本切分, 关键词是否被劈开)。"""
    plain, kw_idx = a.parse_marked(raw)
    aligned = [(c, 0, 0, i) for i, c in enumerate(plain)]
    cues = a.split_into_cues(aligned, cap=cap, max_lines=1, kw_idx=kw_idx)
    texts = ["".join(x[0] for x in it) for it, _ in cues]
    # 关键词整词必须完整出现在某一行里
    import re
    kws = re.findall(r"【(.+?)】", raw)
    bad = []
    for kw in kws:
        if not any(kw in t for t in texts):
            bad.append((kw, texts))
    print(f"  {raw!r} cap={cap} kw_idx={sorted(kw_idx)} -> {texts}")
    return bad


cases = [
    ("收入等于名下所有店的【流水】", 11),
    ("帮忙换【收款码】真的方便", 5),
    ("一部手机就能【收款】", 5),
    ("【抖音支付】让生意更好做", 6),
    ("到店顾客扫码【付款】很方便", 4),
    ("帮你省钱又【省心】", 3),
]

all_bad = []
for raw, cap in cases:
    all_bad += check(raw, cap)

if all_bad:
    for kw, texts in all_bad:
        print(f"[FAIL] 关键词[{kw}]被劈开 -> {texts}")
    raise AssertionError(f"{len(all_bad)} 个关键词被劈开")
print("[OK] 所有关键词均未被劈开")
