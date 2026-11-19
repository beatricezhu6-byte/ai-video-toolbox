# -*- coding: utf-8 -*-
"""去填充词 + 去重复镜头（纯本地、零依赖）。

噪音来源两类：
  1) 填充词句：整句几乎都是「嗯、啊、那个、就是说、然后」——没有信息量
  2) 重复 take：相邻两句高度相似（同一句说了两遍），删后一遍

输入是 autocut 生成的 SRT（句级字幕）+ 勾选 md；输出「建议删除的句下标」，
写回勾选 md（把 - [x] 改成 - [ ]），再由 smart_cut 按句末标点安全切掉。

不直接改视频——删除决策以 md 勾选形式暴露，人能看能改（对齐 Agent.md 的
「决策走可复查中间产物」约束）。

用法：
  python filler_words.py <字幕.srt> <勾选.md>          # 分析并更新 md
  python filler_words.py --selftest                    # 逻辑自测
"""
import re
import sys
import difflib
from pathlib import Path

# 中文填充词/口头禅。整句去掉这些后没剩东西才删，不误删有实义的「然后呢我们看这个」
FILLERS = [
    "嗯", "额", "呃", " uh ", "啊", "哎", "唉", "唔", "嘛", "呀", "哈", "呵呵",
    "那个", "这个", "就是说", "然后", "所以说", "反正", "其实吧", "对吧", "是吧",
    "你知道的", "怎么说呢", "怎么说", "怎么说来着", "对不对", "是不是", "好吧",
    "呃啊", "嗯啊", "额那个", "然后就是", "ok", "OK", "嗯哼",
]
# 语气/标点，判断实义内容时忽略
PUNCT = re.compile(r"[\s，。！？!?、；;：:,.~…\-—\"'（）()《》\[\]]+")
# 相似度过阈值判为重复 take
RETAKE_RATIO = 0.82


def _clean(s):
    """去掉标点和填充词，剩下的是"实义内容"。"""
    s = PUNCT.sub("", s)
    for f in FILLERS:
        s = s.replace(f, "")
    return s


def is_filler(text, min_real=2):
    """整句是否填充词句：去掉填充词后实义字数 < 2。"""
    real = _clean(text)
    return len(real) < min_real


def norm_for_compare(text):
    """比较用：只去标点，保留填充词以外的字（重复 take 允许个别填充词差异）。"""
    return PUNCT.sub("", text)


def find_retakes(subs, window=2):
    """找重复 take：相邻 window 句里，与前面某句高度相似的句下标。
    返回 {idx: ('重复take', 与第几句相似)}。保留第一遍，删后一遍。"""
    drop = {}
    texts = [norm_for_compare(s["text"]) for s in subs]
    for i in range(len(texts)):
        if not texts[i] or is_filler(subs[i]["text"]):
            continue
        for j in range(max(0, i - window), i):
            if texts[j] and is_filler(subs[j]["text"]):
                continue
            if not texts[j]:
                continue
            ratio = difflib.SequenceMatcher(None, texts[j], texts[i]).ratio()
            if ratio >= RETAKE_RATIO:
                # 用字幕真实下标做 key，不用列表位置（autocut 的 index 从1起）
                drop[subs[i]["index"]] = ("重复take", subs[j]["index"], round(ratio, 2))
                break
    return drop


def analyze(subs):
    """输入 [{index,start,end,text}]，返回 (drop_dict, report_lines)。
    drop_dict: {srt下标: (reason, detail)}。"""
    drop = {}
    report = []
    for s in subs:
        if is_filler(s["text"]):
            drop[s["index"]] = ("填充词句", s["text"].strip())
            report.append(f"  填充词句 [{s['index']}] {s['text'].strip()[:30]}")
    retakes = find_retakes(subs)
    by_idx = {s["index"]: s for s in subs}
    for idx, (reason, j, ratio) in retakes.items():
        drop[idx] = (reason, f"与[{j}]相似{ratio}")
        report.append(f"  重复take [{j}]≈[{idx}] 相似{ratio}: {by_idx[idx]['text'].strip()[:24]}")
    return drop, report


def parse_srt(path):
    try:
        import srt
    except ImportError:
        return []
    subs = list(srt.parse(Path(path).read_text(encoding="utf-8", errors="replace")))
    return [{"index": s.index, "start": s.start.total_seconds(),
             "end": s.end.total_seconds(), "text": s.content.strip()} for s in subs]


def update_md(md_path, drop_idx):
    """把待删句从 md 勾选里去掉（- [x] -> - [ ]）。返回实际去掉的数量。"""
    p = Path(md_path)
    if not p.exists():
        return 0
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    changed = 0
    out = []
    for line in lines:
        m = re.search(r"- \[x\] \[(\d+)\]", line)
        if m and int(m.group(1)) in drop_idx:
            out.append(line.replace("- [x]", "- [ ]", 1))
            changed += 1
        else:
            out.append(line)
    p.write_text("\n".join(out) + "\n", encoding="utf-8")
    return changed


def selftest():
    # 填充词判定
    assert is_filler("嗯"), "嗯 应判填充词"
    assert is_filler("那个……就是说，嗯。"), "纯填充句应判填充词"
    assert not is_filler("这家店的拿铁真的绝了"), "实义句不能误删"
    assert not is_filler("然后我们去了海边"), "有实义的'然后'句不能误删"
    # 重复 take
    subs = [
        {"index": 1, "text": "这家店的拿铁真的绝了"},
        {"index": 2, "text": "嗯，那个"},
        {"index": 3, "text": "这家店的拿铁真的绝了啊"},  # 重复1
        {"index": 4, "text": "环境也很不错"},
        {"index": 5, "text": "环境也很不错呢"},  # 重复4
    ]
    drop, report = analyze(subs)
    assert 2 in drop and drop[2][0] == "填充词句", drop
    assert 3 in drop and drop[3][0] == "重复take", drop
    assert 5 in drop and drop[5][0] == "重复take", drop
    assert 1 not in drop and 4 not in drop, "保留第一遍"
    print("[selftest] 去填充词/重复take 逻辑通过")
    print("\n".join(report))
    return True


def main():
    if "--selftest" in sys.argv:
        return 0 if selftest() else 1
    if len(sys.argv) < 3:
        print(__doc__)
        return 1
    srt, md = sys.argv[1], sys.argv[2]
    subs = parse_srt(srt)
    if not subs:
        print("[X] 字幕为空或解析失败")
        return 1
    drop, report = analyze(subs)
    if not drop:
        print("[去填充词] 没发现填充词句或重复take")
        return 0
    print(f"[去填充词] 建议删 {len(drop)} 句:")
    print("\n".join(report))
    n = update_md(md, set(drop))
    print(f"[OK] 已在勾选表里取消 {n} 句，重跑 smart_cut 即生效")
    return 0


if __name__ == "__main__":
    sys.exit(main())
