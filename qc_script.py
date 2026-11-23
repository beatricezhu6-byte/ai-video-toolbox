# -*- coding: utf-8 -*-
"""文案定位体检：出片前扫文案，拦下"写跑偏"的招商/分润稿。

为什么需要：宣传片文案如果写成招商稿（讲分润、下线、加盟、代理），
工具照样会配音出片，错得不明显，整条片报废都没人发现。
这一步在出片前先扫一遍，命中就停，让人确认定位对不对。

用法:
  python qc_script.py <文案.txt> [--json 报告.json]
退出码: 0=通过（正常宣传稿）  2=拦截（疑似招商/内部稿）

判定口径（只看内容特征，不做语义猜测）：
  - 命中"分销/招商特征词"且"分钱/层级词"组合 → 拦截（高置信）
  - 仅命中单个弱特征词 → 提示不拦截（避免误伤正常商业宣传）
  - #开头的是配置行，不参与扫描
"""
import sys
import re
import json
from pathlib import Path

# 招商/分销的强特征：这些词出现在宣传稿里通常意味着定位跑偏
DIST_WORDS = [
    "分润", "分销", "下线", "上家", "代理", "加盟", "招商", "提成",
    "返佣", "佣金", "团队计酬", "发展会员", "拉人头", "层级", "返利",
    # 内部操作手册味（面向客户的宣传稿不该出现）
    "注册流程", "后台操作", "提现", "结算规则", "身份层级",
]
# 分钱/等级词：和强特征组合出现才拦截，单独出现不拦（正常稿也会提"利润""费率"）
MONEY_WORDS = [
    "美元", "万元", "分成", "比例", "等级", "升级", "业绩", "返点",
    "日入", "月入", "躺赚", "被动收入", "收益",
]


def load_lines(path):
    """读文案正文行，跳过 # 配置行和空行。返回 [(行号, 文本)]。"""
    out = []
    for i, raw in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        t = raw.strip()
        if not t or t.startswith("#"):
            continue
        out.append((i, t))
    return out


def check(path):
    """返回 (passed, report)。passed=False 表示应拦截。"""
    lines = load_lines(path)
    full = "\n".join(t for _, t in lines)

    dist_hits = []
    money_hits = []
    for w in DIST_WORDS:
        if w in full:
            dist_hits.append(w)
    for w in MONEY_WORDS:
        if w in full:
            money_hits.append(w)

    # 命中强特征即拦截——这些词本身就不该出现在面向客户的宣传片里
    passed = len(dist_hits) == 0
    # 只有弱的钱/等级词，不拦（"利润""费率"是正常卖点）
    verdict = "拦截" if not passed else "通过"

    report = {
        "file": Path(path).name,
        "verdict": verdict,
        "dist_hits": dist_hits,
        "money_hits": money_hits,
        "lines": len(lines),
        "reason": "",
    }
    if not passed:
        report["reason"] = "文案含招商/分销/内部操作特征词，疑似定位跑偏（宣传片讲成了招商稿）"
    elif money_hits:
        report["reason"] = f"含 {len(money_hits)} 个收益/等级词（{','.join(money_hits)}），属正常商业卖点，放行"
    else:
        report["reason"] = "未发现招商/分销特征，正常宣传稿"
    return passed, report


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1
    script = Path(args[0])
    if not script.is_file():
        print(f"[X] 找不到文案：{script}")
        return 1
    json_out = None
    if "--json" in args:
        json_out = Path(args[args.index("--json") + 1])

    passed, rep = check(script)
    print(f"文案定位体检: {rep['file']} ({rep['lines']} 句)")
    if not passed:
        print(f"[拦截] {rep['reason']}")
        print(f"  命中的招商特征词: {', '.join(rep['dist_hits'])}")
        print("  → 请确认文案定位：宣传片应写客户卖点，不是招商分润。")
        print("  → 如确实要保留，把这些词改掉或重写成面向客户的说法再出片。")
    else:
        print(f"[通过] {rep['reason']}")

    if json_out:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[报告] {json_out}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(main())
