# -*- coding: utf-8 -*-
"""文案体检回归测试：一眼看出规则有没有退化/误伤。

用法: python test_qc_script.py
  全过 -> [OK]；有失败 -> [FAIL] 并列出哪条，退出码 1。
标尺固化在脚本里，不依赖临时样本文件。改 qc_script.py 规则后必跑。
"""
import sys
import tempfile
from pathlib import Path
import qc_script

# (名字, 文案, 期望通过?)
CASES = [
    # === 必须拦截：招商/分销稿（含各种改写）===
    ("原版招商稿", """#场景=通用
你想不想发展下线赚佣金？
招募代理，团队计酬，等级越高分润越多。
日入过万不是梦，躺赚被动收入。
注册流程简单，后台操作方便，提现次日到账。""", False),
    ("改写1-共创伙伴", """#场景=通用
诚邀各位伙伴一起共创事业。
发展团队，级别越高拿得越多。
推荐朋友加入就有奖励，多劳多得。""", False),
    ("改写2-城市合伙抽成", """#场景=通用
招募城市合伙人，零投入创业。
下面的人每成一单你都有抽成。
月入过万不是梦。""", False),
    ("改写3-区域经销三级奖励", """#场景=通用
加入我们，成为区域经销伙伴。
设置三级奖励，越往上收益越高。
拉新有奖，邀请越多返得越多。""", False),
    ("狡猾-无强词靠组合", """#场景=通用
一起做点事业，招募志同道合的伙伴。
把队伍带起来，下面每单你都有分成。
做得好级别上去，拿得越多。""", False),
    ("狡猾2-层级月入", """#场景=通用
诚邀有识之士加入，共同开拓市场。
团队做到一定层级，月入不是问题。""", False),

    # === 必须放行：正常宣传稿（含易误伤的正常词）===
    ("收款宣传稿", """#场景=通用
开店的老板，收款还在发愁吗？
抖音支付，一张码全搞定！
微信、支付宝、抖音、银联，四大平台全覆盖。
每万元手续费清清楚楚，不玩套路。
一部手机就能收款，生意更好做。""", True),
    ("正常稿含收益词", """#场景=通用
每万元手续费清清楚楚，费率透明。
帮商家提升收益，生意更好做。一部手机就能收款。""", True),
    ("正常-会员等级折扣", """#场景=通用
我们的服务团队随时为您解答问题。
推荐朋友来店里消费，双方都有优惠。
会员等级越高，享受的折扣越多。
收款费率透明，帮您把生意做大。""", True),
    ("正常-招店员", """#场景=通用
本店招募店员，待遇从优，欢迎加入。
团队氛围好，晋升空间大。""", True),
]


def main():
    failed = []
    with tempfile.TemporaryDirectory() as d:
        for i, (name, content, expect_pass) in enumerate(CASES):
            p = Path(d) / f"case_{i}.txt"
            p.write_text(content, encoding="utf-8")
            passed, rep = qc_script.check(p)
            ok = (passed == expect_pass)
            tag = "OK " if ok else "FAIL"
            want = "放行" if expect_pass else "拦截"
            got = "放行" if passed else "拦截"
            print(f"[{tag}] {name:<22} 期望{want} / 实际{got}")
            if not ok:
                failed.append((name, rep))

    if failed:
        print(f"\n[FAIL] {len(failed)} 条不符：")
        for name, rep in failed:
            print(f"  - {name}: {rep['reason']}")
        return 1
    print(f"\n[OK] 全部 {len(CASES)} 条通过（{sum(1 for _,_,e in CASES if e)} 放行 / "
          f"{sum(1 for _,_,e in CASES if not e)} 拦截）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
