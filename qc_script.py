# -*- coding: utf-8 -*-
"""文案定位体检：出片前扫文案，拦下"写跑偏"的招商/分润稿。

为什么需要：宣传片文案如果写成招商稿（讲分润、下线、加盟、代理），
工具照样会配音出片，错得不明显，整条片报废都没人发现。
这一步在出片前先扫一遍，命中就停，让人确认定位对不对。

用法:
  python qc_script.py <文案.txt> [--json 报告.json]
退出码: 0=通过（正常宣传稿）  2=拦截（疑似招商/内部稿）

判定口径（三层，只看内容特征，不做语义猜测）：
  第1层 强词：明确的招商/传销/多级分销词，单个命中即拦。
  第2层 句式：正则抓"招X代理""发展X下线""X级返利""拉人头""多劳多得不封顶"
             等同义改写句式，躲开强词也拦得住。
  第3层 组合：把特征分三组（招人动作 / 层级结构 / 分钱承诺），
             同时命中≥2组才拦；只占一组（如正常稿只提"收益""费率"）不拦。
  #开头的是配置行，不参与扫描。匹配前去掉【】/#画面= 等标记，防干扰。
"""
import sys
import re
import json
from pathlib import Path

# 第1层：强特征词，明确属于招商/传销/多级分销/内部操作，单个命中即拦。
# 注意：只收招商"专有"词；"招募/团队/等级/收益/费率"这类正常商业常用词一律不收，
# 否则"招募店员""会员等级越高折扣越多"这种正常稿会被误伤（已踩过，见避坑笔记）。
STRONG_WORDS = [
    # 分销/传销身份与动作（招商专有）
    "分润", "分销", "下线", "上家", "下家", "代理", "加盟", "招商", "提成",
    "返佣", "佣金", "抽成", "抽佣", "团队计酬", "发展会员", "拉人头", "层级返利",
    "返利", "招募合伙", "招募代理", "招代理", "招加盟", "招分销",
    "城市合伙", "区域合伙", "招合伙人", "诚招代理", "招募加盟商",
    "零投入创业", "零成本创业", "无本创业", "入门费", "囤货",
    "拉新有奖", "发展团队", "发展下级", "发展下线", "团队奖励",
    "推荐奖励", "邀请奖励", "静态收益", "动态收益",
    # 多级/层级结构（招商专有）
    "多级分销", "二级分销", "三级分销", "三级奖励", "级差", "身份层级",
    # 内部操作手册味（面向客户的宣传稿不该出现）
    "注册流程", "后台操作", "提现", "结算规则",
]
# 兼容旧字段名（有外部脚本可能引用）
DIST_WORDS = STRONG_WORDS

# 弱特征词：只在第3层组合里用，且每组都收"招商导向"的词，不收正常商业词
# 招人动作组：招的是代理/合伙/加盟，不是招店员
RECRUIT_WORDS = ["招募代理", "招募合伙", "招代理", "招加盟", "招分销", "诚招",
                 "发展团队", "发展下级", "发展下线", "拉人头", "拉新有奖",
                 "城市合伙", "区域合伙", "合伙人", "加盟商", "经销伙伴"]
# 层级结构组：多级分销结构，不是会员等级/员工晋升
TIER_WORDS = ["下线", "下家", "级差", "层级返利", "多级分销", "二级分销",
              "三级分销", "三级奖励", "身份层级", "越往上", "层级"]
# 分钱承诺组：靠发展人员拿的钱，不是正常营收/费率/折扣
MONEY_WORDS = ["分润", "返佣", "佣金", "抽成", "抽佣", "提成", "返利", "躺赚",
               "日入", "月入", "被动收入", "睡后收入", "不封顶", "多劳多得",
               "自动赚钱", "静态收益", "动态收益", "拿得越多", "赚得越多",
               "返钱", "拿分成"]

# 第2层：句式正则（覆盖同义改写），匹配前已去掉标记符号
PATTERNS = [
    (r"招.{0,4}(代理|加盟|经销|合伙|合伙人|分销)", "招募代理/合伙句式"),
    (r"(招募|诚招|诚邀|寻找).{0,6}(志同道合|有识之士|伙伴|合伙人|队友|一同创业|共同创业|一起创业)", "招募伙伴共创句式"),
    (r"(发展|招募|拉|找).{0,4}(下线|下家|会员|团队|人头)", "发展下线/拉人头句式"),
    (r"[\u4e00-\u9fa5]{0,3}级.{0,6}(返利|返钱|奖励|提成|分润|佣金|分成|多级)", "多级返利句式"),
    (r"(越往上|级别越高|等级越高).{0,8}(分润|返利|提成|佣金|抽成|奖励|拿得|赚得)", "层级递增分钱句式"),
    (r"(拉人头|拉新|邀请|推荐).{0,8}(奖励|返钱|佣金|提成|抽成|有奖)", "拉新给钱句式"),
    (r"(躺赚|睡后收入|被动收入|自动赚钱|不封顶|多劳多得)", "躺赚/不封顶话术"),
    (r"(零投入|零成本|无本|不投钱).{0,6}(创业|赚钱|月入|加入)", "零成本创业话术"),
    (r"日入过万|月入过万|月入\d+万|年入\d+万|轻松月入", "高收入承诺话术"),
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


def _clean(text):
    """去标记符号，保留文字，防止 #画面= /【】/| 干扰匹配。"""
    t = re.sub(r"#画面\s*=", "", text)
    t = t.replace("【", "").replace("】", "").replace("|", " ").replace("，", " ").replace("。", " ")
    return t


def check(path):
    """返回 (passed, report)。passed=False 表示应拦截。"""
    # 资料解读豁免：用户明确用 #用途=资料解读 声明这是"把资料原文做成讲解视频"，
    # 里面本来就该讲分润/抽佣/费率，不是宣传片跑偏。普通文案没有这个标记，照常体检。
    raw_all = Path(path).read_text(encoding="utf-8")
    if re.search(r"^\s*#用途\s*=\s*资料解读", raw_all, re.M):
        return True, {"lines": len(load_lines(path)), "reason": "资料解读场景，跳过招商体检",
                      "strong_hits": [], "dist_hits": [], "exempt": True, "file": Path(path).name}

    lines = load_lines(path)
    full = _clean("\n".join(t for _, t in lines))

    # 第1层：强词
    strong_hits = [w for w in STRONG_WORDS if w in full]

    # 第2层：句式
    pattern_hits = [name for pat, name in PATTERNS if re.search(pat, full)]

    # 第3层：三组组合。必须"分钱承诺"+"（招人动作 或 层级结构）"才拦——
    # 只招人不提分钱（招店员）不拦；只提层级分钱但没有招人（正常返利宣传）也交给强词/句式判断。
    groups = {
        "招人动作": [w for w in RECRUIT_WORDS if w in full],
        "层级结构": [w for w in TIER_WORDS if w in full],
        "分钱承诺": [w for w in MONEY_WORDS if w in full],
    }
    hit_groups = [g for g, ws in groups.items() if ws]
    combo_hit = bool(groups["分钱承诺"]) and (bool(groups["招人动作"]) or bool(groups["层级结构"]))

    # 命中即拦的条件
    blocked = bool(strong_hits) or bool(pattern_hits) or combo_hit
    passed = not blocked

    # 汇总命中的词（供报告展示）
    dist_hits = list(strong_hits)
    for ws in groups.values():
        for w in ws:
            if w not in dist_hits:
                dist_hits.append(w)

    if strong_hits:
        reason = "文案含明确的招商/分销/内部操作特征词，疑似定位跑偏（宣传片讲成了招商稿）"
    elif pattern_hits:
        reason = f"文案命中招商话术句式（{'、'.join(pattern_hits)}），改写说法也拦下"
    elif combo_hit:
        reason = f"文案同时含招人/层级 与 分钱承诺（{'、'.join(hit_groups)}），疑似招商稿"
    else:
        reason = "未发现招商/分销特征，正常宣传稿（收益/费率/折扣等正常卖点不误伤）"

    report = {
        "file": Path(path).name,
        "verdict": "拦截" if not passed else "通过",
        "dist_hits": dist_hits,
        "strong_hits": strong_hits,
        "pattern_hits": pattern_hits,
        "hit_groups": hit_groups,
        "money_hits": groups["分钱承诺"],
        "lines": len(lines),
        "reason": reason,
    }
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
        if rep["strong_hits"]:
            print(f"  强特征词: {', '.join(rep['strong_hits'])}")
        if rep["pattern_hits"]:
            print(f"  命中句式: {'、'.join(rep['pattern_hits'])}")
        if rep["hit_groups"]:
            print(f"  特征组合: {'+'.join(rep['hit_groups'])}")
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
