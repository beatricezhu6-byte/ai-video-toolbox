# -*- coding: utf-8 -*-
"""字幕-画面对配自检：判断成片里每句字幕配的画面是否对，错了定位到句/秒。

qc_look 只判断"好不好看"（重复/节奏/晃/曝光），不知道"这张画面配这句字幕对不对"。
本模块读出片时存的镜头决策表（每句的时间/意图/素材），对每句抽帧用 CLIP 识别画面类别，
和意图类别比对，不一致就报出来：第几句、几秒、想要什么、实际是什么。

用法:
  python qc_pairing.py <视频> [--plan 镜头表.json] [--json 报告.json]

依赖镜头表（mix_cut 出片时自动生成 <成片名>_镜头表.json，存 projects/）。
没有镜头表时降级：从素材文件名 + 画面类别粗查，提示"无决策表，精度下降"。
"""
import sys
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).parent
FF = ROOT / "ffmpeg_libass.exe"

# 意图词/素材名 -> 类别（对齐 vision_index 的 9 类）
CN2CAT = {
    "扫码": 0, "二维码": 0, "扫收款码": 0, "扫一下": 0,
    "收银": 1, "结账": 1, "超市": 1, "收款": 1,
    "早餐": 4, 
    "刷卡": 2, "POS": 2, "银行卡": 2,
    "递手机": 3, "餐饮": 4, "美食": 4, "点餐": 4, "档口": 4,
    "聚合码": 5, "码牌": 5, "立牌": 5, "收款码立": 5,
    "人脸": 6, "货架": 7, "商品": 7, "人群": 8,
}
CAT_CN = ["扫码", "超市收银", "刷卡POS", "递手机", "餐饮档口",
          "码牌立牌", "人脸特写", "货架商品", "人群街景"]


def find_plan(video, plan=None):
    """找镜头决策表：显式指定 > 视频同名 > projects 下同名。"""
    if plan:
        p = Path(plan)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    v = Path(video)
    for p in (v.with_name(v.stem + "_镜头表.json"),
              ROOT / "projects" / (v.stem + "_镜头表.json")):
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def intent_cat(intent, clip=None):
    """只从意图词推断期望类别——自检也不能依赖素材文件名。"""
    for part in str(intent or "").split("|"):
        part = part.strip()
        for kw in sorted(CN2CAT, key=len, reverse=True):
            if kw in part:
                return CN2CAT[kw]
    return None


def _related_pool(cat):
    """取该意图的相关类别池（和 vision_match 同源）。支付场景画面相近，
    池内类别算配得上，硬性要求主类别完全一致会误报。"""
    try:
        import vision_match
        return vision_match.POOL.get(cat, {cat})
    except Exception:
        return {cat}


def load_vision_index(source_clips=None, clip_name=None):
    """只找当前素材夹自己的索引。绝不退回根目录全局索引——全局索引和当前素材夹
    对不上，会把画面类别判错（Agent.md 明令禁止）。缺索引就返回 None 让上层明确提示。"""
    if source_clips:
        p = Path(source_clips) / ".vision_index.json"
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def _model():
    """复用 vision_index 的加载方式，模型只加载一次。"""
    if not hasattr(_model, "_cache"):
        import vision_index as vi
        torch, model, proc = vi.load_model()
        ti = proc(text=vi.LABELS, return_tensors="pt", padding=True)
        with torch.no_grad():
            txt_f = vi._feat(model.get_text_features(**ti))
            txt_f = txt_f / txt_f.norm(dim=-1, keepdim=True)
        _model._cache = (torch, model, proc, txt_f)
    return _model._cache


def classify_span(cap, start, end, n_frames=5):
    """一句字幕的时间段内抽 N 帧投票判类别（单帧会误判，多帧才稳）。
    返回 (类别下标, 平均置信度, 各帧类别)。"""
    import cv2
    from PIL import Image
    torch, model, proc, txt_f = _model()
    import vision_index as vi
    cats, confs = [], []
    for k in range(n_frames):
        t = start + (end - start) * (k + 0.5) / n_frames
        cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        ii = proc(images=img, return_tensors="pt")
        with torch.no_grad():
            img_f = vi._feat(model.get_image_features(**ii))
        img_f = img_f / img_f.norm(dim=-1, keepdim=True)
        sims = (img_f @ txt_f.T).flatten().numpy()
        cats.append(int(sims.argmax()))
        confs.append(float(sims.max()))
    if not cats:
        return None, 0.0, []
    # 投票：取出现最多的类别；平票取置信度总和最高的
    from collections import Counter
    cnt = Counter(cats)
    top = cnt.most_common()
    best_cat = top[0][0]
    if len(top) > 1 and top[0][1] == top[1][1]:
        best_cat = max(cnt, key=lambda c: sum(x for x, cc in zip(confs, cats) if cc == c))
    avg_conf = sum(confs) / len(confs)
    return best_cat, avg_conf, cats


def make_doubt_sheet(video, doubt, out_png):
    """给每个存疑句抽一帧中段图，拼成带句号/时间的核对图。人扫一眼就知道该看哪。"""
    if not doubt:
        return None
    import cv2
    from PIL import Image, ImageDraw, ImageFont
    cap = cv2.VideoCapture(str(video))
    cell_w, cell_h, label_h = 360, 202, 34
    cols = min(3, len(doubt))
    rows = (len(doubt) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell_w, rows * (cell_h + label_h)), (245, 245, 245))
    draw = ImageDraw.Draw(sheet)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyhbd.ttc", 16)
    except Exception:
        font = ImageFont.load_default()
    for i, d in enumerate(doubt):
        cap.set(cv2.CAP_PROP_POS_MSEC, d["time"] * 1000)
        ok, frame = cap.read()
        if not ok:
            continue
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        img.thumbnail((cell_w, cell_h))
        x = (i % cols) * cell_w
        y = (i // cols) * (cell_h + label_h)
        sheet.paste(img, (x, y))
        label = f"#{d['index']} {d['time']}s 想{d['want']} 画面{d['got']}"
        draw.text((x + 6, y + cell_h + 6), label, fill=(20, 30, 50), font=font)
    cap.release()
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(str(out_png))
    return out_png


def run(video, plan=None, json_out=None):
    p = find_plan(video, plan)
    if not p or not p.get("shots"):
        print("[X] 找不到镜头决策表——出片时没生成？(需 mix_cut 新版本重出一次)")
        return False
    shots = p["shots"]
    vindex = load_vision_index(p.get("source_clips"))
    if not vindex:
        src = p.get("source_clips") or "（镜头表未记录素材夹）"
        print(f"[提示] 素材夹 {src} 没有自己的 .vision_index.json，本次只按 CLIP 大类粗判；"
              f"要更准请先用「画面识别建索引」给该素材夹建索引。")
    use_desc = bool(vindex and any(it.get("desc") for it in vindex.get("items", [])))
    if use_desc:
        print(f"[描述核对] 已加载素材夹画面描述（{len(vindex.get('items', []))} 段），按具体场景复核")
    print(f"画面对配自检: {Path(video).name} ({p.get('total','?')}s, {len(shots)} 句)")
    print(f"{'句':<5}{'时间':<14}{'意图':<12}{'配的画面':<24}{'判定'}")
    import cv2
    cap = cv2.VideoCapture(str(video))
    bad, doubt, unknown = [], [], []
    for sh in shots:
        want = intent_cat(sh.get("intent"), sh.get("clip"))
        mid = (sh["start"] + sh["end"]) / 2
        got, conf, votes = classify_span(cap, sh["start"], sh["end"])
        # 存疑加密复核：5 帧摇摆的，用 15 帧重投一次，能压掉相似画面的误报
        rechecked = False
        if want is not None and got is not None and got != want:
            got2, conf2, votes2 = classify_span(cap, sh["start"], sh["end"], n_frames=15)
            if got2 is not None:
                majority2 = votes2.count(got2) / len(votes2)
                # 加密后过半 + 置信够 -> 采信新结果；仍摇摆才留存疑
                if majority2 >= 0.65 and conf2 >= 0.26:
                    got, conf, votes = got2, conf2, votes2
                    rechecked = True
        majority = votes.count(got) / len(votes) if votes else 0
        # 判定优先级（只看画面，不看文件名）：
        # ① 识别类别 == 意图类别，或在意图的相关类别池内 -> OK
        # ② 多帧投票过半且类别冲突（池外） -> 配错
        # ③ 其余 -> 存疑
        if want is None or got is None:
            verdict = "? 无法判断"
            unknown.append({"index": sh["index"], "time": round(mid, 1),
                            "text": sh["text"]})
        elif want == got or got in _related_pool(want):
            verdict = "OK"
        elif majority >= 0.6 and conf >= 0.27:
            verdict = f"✗ 配错(想要{CAT_CN[want]}实际{CAT_CN[got]})"
            bad.append({"index": sh["index"], "time": round(mid, 1),
                        "text": sh["text"], "want": CAT_CN[want],
                        "got": CAT_CN[got], "conf": round(conf, 3),
                        "votes": "/".join(CAT_CN[v] for v in votes)})
        else:
            verdict = f"? 存疑(想要{CAT_CN[want]}画面偏{CAT_CN[got]})"
            doubt.append({"index": sh["index"], "time": round(mid, 1),
                          "text": sh["text"], "want": CAT_CN[want],
                          "got": CAT_CN[got], "votes": "/".join(CAT_CN[v] for v in votes)})
        # 描述核对（比 CLIP 大类更具体）：CLIP 判 OK 的句，再看画面描述是否具备
        # 该句要求的要素。想要"收银/码牌"却配到描述里没有收银台/二维码的画面 -> 降级存疑。
        desc_miss = ""
        if use_desc and verdict == "OK":
            try:
                import vl_match
                clip_name = sh.get("clip", "")
                desc = next((it.get("desc", "") for it in vindex.get("items", [])
                             if it["file"] == clip_name), "")
                exp = vl_match.expected_of_sentence(sh.get("text", ""), sh.get("intent", ""))
                got_feats = vl_match.features_of_desc(desc)
                miss = [f for f in exp if f not in got_feats and not (f == "food" and "dine" in got_feats)]
                if exp and len(miss) >= len(exp) and miss:  # 期望要素一个都没命中 -> 真对不上
                    desc_miss = "/".join(miss)
                    verdict = f"? 存疑(画面描述无{desc_miss})"
                    doubt.append({"index": sh["index"], "time": round(mid, 1),
                                  "text": sh["text"], "want": desc_miss,
                                  "got": desc[:24], "votes": "描述核对",
                                  "reason": "desc_only"})
            except Exception:
                pass
        wtxt = CAT_CN[want] if want is not None else "-"
        print(f"{sh['index']:<5}{sh['start']:>5.1f}-{sh['end']:<7.1f}{wtxt:<12}"
              f"{sh.get('clip','')[:22]:<24}{verdict}")
    doubt_img = None
    if doubt:
        print(f"\n[存疑] {len(doubt)} 句画面类别不明确（素材本身相似，不算错配）：")
        for d in doubt[:6]:
            print(f"  第{d['index']}句 {d['time']}s「{d['text'][:18]}」想要{d['want']}，画面在 {d['votes']} 间摇摆")
        doubt_img = make_doubt_sheet(video, doubt, ROOT / "vlog/_tmp/存疑核对图.png")
        if doubt_img:
            print(f"[存疑核对图] {doubt_img} —— 打开扫一眼，对得上就忽略，对不上就该素材")
    cap.release()
    if bad:
        print(f"\n[结论] {len(bad)} 句画面配错：")
        for b in bad[:6]:
            print(f"  第{b['index']}句 {b['time']}s「{b['text'][:20]}」想要{b['want']}，实际{b['got']}")
    elif doubt or unknown:
        # 有存疑/无法判断时不能再报"都对上"——那是没验收，不是通过。
        print(f"\n[结论] 没有配错，但 {len(doubt)} 句存疑、{len(unknown)} 句无法判断，未全部验收（看上方核对图人工扫一眼）")
    else:
        print("\n[结论] 所有句子的画面都对上了")
    if json_out:
        Path(json_out).write_text(json.dumps({
            "video": str(video), "shots": len(shots), "bad": bad, "doubt": doubt,
            "unknown": unknown,
            "doubt_image": str(doubt_img) if doubt_img else None,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[报告] {json_out}")
    return not bad


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    args = sys.argv[1:]
    plan = None
    json_out = None
    if "--plan" in args:
        plan = args[args.index("--plan") + 1]
    if "--json" in args:
        json_out = args[args.index("--json") + 1]
    ok = run(args[0], plan, json_out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
